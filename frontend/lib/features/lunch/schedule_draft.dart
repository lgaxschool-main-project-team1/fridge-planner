import '../../core/api.dart';
import '../../data/job_backend.dart';
import '../../data/models.dart';
import '../../data/school_meal_models.dart';

/// 급식 칸 확인(그래프 C confirm_schedule_cells)의 편집 상태와 응답 만들기.
/// 계약: docs/contracts/state.md confirm_schedule_cells, backend graph_c.schedule_answer_rows.
/// - 질문한 칸은 모두 답한다(날짜·끼니·메뉴, 또는 '급식 없음').
/// - 잘린 범위(issue_id)는 부모가 확인했다고 표시해야 확인 완료다.
/// - 알레르기 번호는 원래 메뉴 이름 그대로일 때만 유지하고, 고치거나 새로 쓴 메뉴는 미확인(null)이다.

class MenuDraft {
  MenuDraft(this.name, this.allergyNumbers, {String? original}) : original = original ?? name;
  String name;
  final List<int>? allergyNumbers;
  final String original; // 서버가 준 이름(바뀌면 번호를 버린다)

  /// 고치지 않은 메뉴만 번호를 보낸다. 번호가 없으면 미확인(null, '없음'이 아님).
  List<int>? get numbersToSend => name.trim() == original.trim() ? allergyNumbers : null;
}

class CellDraft {
  CellDraft(
      {this.cellId, this.date, this.meal, this.mealLabel, this.menus, this.empty = false, this.needsReview = false, this.reasons = const [], bool? reviewed})
      : reviewed = reviewed ?? !needsReview;
  final String? cellId; // 새로 더한 칸은 null(응답에서 키를 뺀다)
  String? date; // YYYY-MM-DD
  String? meal; // lunch | dinner | snack | am_snack | pm_snack
  final String? mealLabel; // 식단표 원문 끼니 이름
  List<MenuDraft>? menus; // null: 읽지 못함
  bool empty; // 부모가 '급식 없음'으로 확인
  final bool needsReview;
  final List<String> reasons;
  /// 확인이 필요한 칸은 부모가 '맞아요'나 고치기로 직접 확인해야 한다
  bool reviewed;

  bool get hasMenus => menus != null && menus!.any((m) => m.name.trim().isNotEmpty);
  /// 날짜·끼니·메뉴(또는 급식 없음)가 모두 있다
  bool get complete => date != null && meal != null && (empty || hasMenus);
  /// 저장해도 되는 칸: 내용이 다 있고 부모가 확인했다
  bool get settled => complete && reviewed;

  /// 지금 칸에서 부모가 더 할 일(화면 안내용). 없으면 null.
  String? get missing {
    if (date == null) return '날짜를 골라 주세요';
    if (meal == null) return '끼니를 골라 주세요';
    if (!empty && !hasMenus) return '메뉴를 적거나 "급식 없음"을 골라 주세요';
    return null;
  }

  Json toAnswer() => {
        if (cellId != null) 'cell_id': cellId,
        'date': date,
        'meal': meal,
        if (empty) ...{'menus': <Json>[], 'confirmed_empty': true}
        else
          'menus': [
            for (final m in menus ?? const <MenuDraft>[])
              if (m.name.trim().isNotEmpty) {'name': m.name.trim(), 'allergy_numbers': m.numbersToSend},
          ],
      };

  factory CellDraft.fromPending(Json c) {
    final raw = c['menus'];
    return CellDraft(
      cellId: c['cell_id'] as String?,
      date: c['date'] as String?,
      meal: mealNames.containsKey(c['meal']) ? c['meal'] as String : null,
      mealLabel: c['meal_label'] as String?,
      menus: raw is List
          ? [
              for (final m in raw)
                if (m is Map && m['name'] is String)
                  MenuDraft('${m['name']}', m['allergy_numbers'] is List ? [for (final n in m['allergy_numbers'] as List) if (n is num) n.toInt()] : null),
            ]
          : null,
      needsReview: c['needs_review'] == true,
      reasons: [for (final r in (c['reason_codes'] as List? ?? const [])) '$r'],
    );
  }
}

class RangeDraft {
  RangeDraft(this.issueId, this.region);
  final String issueId;
  final String? region;
  bool resolved = false;
}

class ScheduleDraft {
  ScheduleDraft({
    required this.sourceType,
    required this.year,
    required this.month,
    required this.cells,
    required this.ranges,
    required this.imageIssues,
    required this.standardNumbers,
    this.start,
    this.end,
  });

  final String sourceType; // neis | photo
  int? year;
  int? month;
  final List<CellDraft> cells;
  final List<RangeDraft> ranges; // 잘린 범위(부모 확인 필요)
  final List<String> imageIssues; // 잘린 범위 밖의 사진 문제(안내만)
  final bool standardNumbers; // 표준 알레르기 번호(1~19)로 읽었는지
  final String? start; // NEIS 조회 범위
  final String? end;

  bool get isPhoto => sourceType == 'photo';

  /// 사진에서 연·월을 읽지 못하면 부모가 정한다(정하지 않으면 서버가 보류한다).
  bool get needsPeriod => isPhoto && (year == null || month == null);

  factory ScheduleDraft.fromPending(Json p) {
    final period = p['period'] is Map ? p['period'] as Map : const {};
    final issues = [for (final i in (p['image_issues'] as List? ?? const [])) if (i is Map) Json.from(i)];
    return ScheduleDraft(
      sourceType: '${p['source_type']}',
      year: (period['year'] as num?)?.toInt(),
      month: (period['month'] as num?)?.toInt(),
      cells: [for (final c in (p['cells'] as List? ?? const [])) if (c is Map) CellDraft.fromPending(Json.from(c))],
      ranges: [for (final i in issues) if (i['issue_id'] is String) RangeDraft('${i['issue_id']}', i['region'] as String?)],
      imageIssues: [for (final i in issues) if (i['issue_id'] == null) '${i['reason_code']}'],
      standardNumbers: p['standard_numbers_confirmed'] == true,
      start: p['start'] as String?,
      end: p['end'] as String?,
    );
  }

  /// 같은 날짜·끼니가 두 칸 이상이면 서버가 거절한다(한 끼에 한 칸).
  Set<String> get duplicateKeys {
    final seen = <String>{}, dup = <String>{};
    for (final c in cells) {
      if (c.date == null || c.meal == null) continue;
      final k = '${c.date}|${c.meal}';
      if (!seen.add(k)) dup.add(k);
    }
    return dup;
  }

  bool isDuplicate(CellDraft c) => c.date != null && c.meal != null && duplicateKeys.contains('${c.date}|${c.meal}');

  /// NEIS 칸은 조회 범위 안의 날짜만 저장된다.
  bool outOfRange(CellDraft c) =>
      sourceType == 'neis' && c.date != null && start != null && end != null && (c.date!.compareTo(start!) < 0 || c.date!.compareTo(end!) > 0);

  /// 확인이 더 필요한 항목 수(0이면 저장할 수 있다)
  int get openCount =>
      cells.where((c) => !c.settled || isDuplicate(c) || outOfRange(c)).length +
      ranges.where((r) => !r.resolved).length +
      (needsPeriod ? 1 : 0);

  bool get ready => cells.isNotEmpty && openCount == 0;

  Json toAnswer() => {
        'period': {'year': year, 'month': month},
        'cells': [for (final c in cells) c.toAnswer()],
        'ranges': [for (final r in ranges) {'issue_id': r.issueId, 'resolved': r.resolved}],
      };
}

/// 식단표 사진 재요청 사유(submit_schedule_image의 issues) → 안내
String scheduleIssueText(List<String> issues) {
  final codes = [for (final i in issues) i.toLowerCase()];
  if (codes.contains('face_detected')) return '사진에 얼굴이 보여요. 식단표만 나오게 다시 찍어 주세요.';
  if (codes.contains('not_target')) return '식단표가 아닌 사진 같아요. 식단표 전체가 보이게 다시 찍어 주세요.';
  for (final c in codes) {
    const upload = {'image_too_small', 'image_lighting', 'image_blurry', 'invalid_image', 'image_too_large', 'unsupported_image_format'};
    if (upload.contains(c)) return photoRejectMessage(ApiException(422, code: c.toUpperCase()));
  }
  return '식단표를 읽기 어려웠어요. 표 전체가 반듯하게 보이게 다시 찍어 주세요.';
}

/// 사진 문제(image_issues.reason_code) → 짧은 안내
String scheduleImageIssueText(String code) => switch (code) {
      'period_unknown' => '식단표의 연·월을 읽지 못했어요',
      'cropped' => '식단표 일부가 잘렸어요',
      'small_text' => '글씨가 작아 읽기 어려운 부분이 있어요',
      'blur' => '흐린 부분이 있어요',
      'glare' => '빛이 반사된 부분이 있어요',
      'not_target' => '식단표가 아닌 부분이 있어요',
      _ => '확인이 필요한 부분이 있어요',
    };

/// 이전 서버 결과는 `cleanup_pending_image_ids`로, 새 결과는 `cleanup_status`로 구분한다.
/// 정리가 완료됐거나 이전 응답의 대기 목록이 비었을 때 삭제 완료로 본다.
bool? scheduleImagesDeleted(Json result) {
  if (result['cleanup_status'] == 'completed') return true;
  if (result['cleanup_status'] == 'queued' || result['cleanup_status'] == 'deferred') return false;
  final pending = result['cleanup_pending_image_ids'];
  if (pending is! List) return null;
  return pending.isEmpty;
}

const _cleanupPendingText = '사진 삭제는 아직 끝나지 않았어요. 사진은 비공개로 보관돼 다른 사람에게 보이지 않아요.';

/// 그래프 C 결과 → (제목, 안내)
(String, String) schoolMealResultText(JobSnapshot s) {
  final r = s.result ?? const {};
  if (s.status == 'expired') return ('확인 기한이 지났어요', '이번 등록은 저장하지 않았어요. 다시 가져와 주세요.');
  if (s.status == 'failed') return ('급식을 등록하지 못했어요', '잠시 후 다시 시도해 주세요. 급식 정보가 없어도 저녁 추천은 계속돼요.');
  final deleted = scheduleImagesDeleted(r);
  final cleanupText = switch (r['cleanup_status']) {
    'queued' => '사진은 삭제 대기 중이에요. 처리되면 원본이 지워져요.',
    'deferred' => '지금은 사진을 삭제하지 못했어요. 원본은 비공개로 보관돼요.',
    _ => deleted == false ? _cleanupPendingText : '',
  };
  if (r['status'] == 'held') {
    return switch (r['reason']) {
      'schedule_unreadable' => (
          '식단표를 읽지 못했어요',
          '세 번 찍어도 읽기 어려웠어요. 저장하지 않았어요. '
              '${deleted == true ? '사진은 지웠어요.' : cleanupText}'
                  .trimRight()
        ),
      'needs_confirmation' => ('확인하지 않은 칸이 있어 저장하지 않았어요', '모든 칸과 잘린 부분을 확인해야 저장돼요. 다시 가져와 주세요.'),
      _ => ('급식을 저장하지 않았어요', '다시 가져와 주세요.'),
    };
  }
  switch (r['lookup_status']) {
    case 'no_data':
      return ('이 기간 급식 정보가 없어요', 'NEIS에 등록된 급식이 없어요. 급식 정보 없이도 저녁 추천은 계속돼요.');
    case 'unavailable':
      return ('NEIS 조회를 지금 할 수 없어요', '새 급식은 저장하지 않았어요. 잠시 후 다시 가져오거나 식단표 사진으로 등록해 주세요.');
    case 'cached':
      return ('전에 확인한 급식을 그대로 써요', 'NEIS 조회가 어려워 부모가 확인했던 같은 학교·날짜 급식만 사용해요.');
  }
  final n = (r['saved_count'] as num?)?.toInt();
  final cleanup = cleanupText.isEmpty ? '' : ' $cleanupText';
  // 0이어도 approved다. 같은 급식을 이미 더 최신 확인으로 저장해 둔 경우(state.md C 결과)
  if (n == 0) return ('급식을 확인했어요', '이번 요청으로 변경된 급식이 없어요. 저녁 추천은 확인된 점심을 참고해요.$cleanup');
  return ('급식을 저장했어요', '${n == null ? '' : '확인한 급식 $n끼를 저장했어요. '}저녁 추천은 확인된 점심을 참고해요.$cleanup');
}
