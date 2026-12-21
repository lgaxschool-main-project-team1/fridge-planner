import 'dart:io';

import '../core/api.dart';
import 'models.dart';
import 'oneeat_api.dart';

/// 그래프 작업(A 저녁 계획·B 식후 기록)과 계획 조회. 실연동과 시연 시뮬레이터가 같은 계약을 따른다.
abstract class JobBackend {
  bool get isMock;
  Future<String> startDinner(String mealDate);
  Future<JobSnapshot> job(String jobId);
  Future<JobSnapshot> respond(JobSnapshot job, String type, Json data);
  Future<DinnerPlanDetail> plan(String planId);
  Future<List<DinnerPlanItem>> plansBetween(String start, String end);

  /// 이력 목록 한 쪽(식사일 최신순, limit 최대 100, 마지막 쪽은 next_cursor null, #211)
  Future<(List<DinnerPlanItem>, String?)> planPage({String? cursor, int limit = 20});

  /// 사진 업로드. 시연 모드에서 [file]이 null이면 예시 사진으로 처리한다.
  Future<String> uploadImage(String imageType, File? file, String action);
}

/// '오늘은 도전 쉬기'로 저녁 계획을 시작할 수 있는 백엔드(#213, R2 #235).
/// JobBackend의 형태를 바꾸지 않으려고 따로 둔다(테스트용 가짜 백엔드는 구현하지 않아도 된다).
abstract class ChallengeSkipStart {
  /// 이 저녁만 도전 채소 없이 추천한다. 가구의 2주 도전 설정은 그대로다. 부모만 보낼 수 있다.
  Future<String> startDinnerSkippingChallenge(String mealDate);
}

/// 끝난 식후 기록(B)을 부모가 다시 여는 백엔드(#212, R6 #273). 시연 백엔드는 구현하지 않아 정정 버튼이 보이지 않는다.
abstract class MealCheckStart {
  /// [fromJobId]는 지금 보고 있는 끝난 작업이다. 새 작업 ID를 돌려준다.
  Future<String> startMealCheck(String planId, String childId, String fromJobId);
}

class LiveJobBackend implements JobBackend, ChallengeSkipStart, MealCheckStart {
  LiveJobBackend(this.api, this.hid);
  final OneEatApi api;
  final String hid;

  @override
  bool get isMock => false;
  @override
  Future<String> startDinner(String mealDate) => api.startDinnerPlan(hid, mealDate);
  @override
  Future<String> startDinnerSkippingChallenge(String mealDate) => api.startDinnerPlan(hid, mealDate, skipChallenge: true);
  @override
  Future<JobSnapshot> job(String jobId) => api.job(hid, jobId);
  @override
  Future<JobSnapshot> respond(JobSnapshot job, String type, Json data) => api.respond(hid, job, type, data);
  @override
  Future<DinnerPlanDetail> plan(String planId) => api.dinnerPlan(hid, planId);
  @override
  Future<String> startMealCheck(String planId, String childId, String fromJobId) =>
      api.startMealCheck(hid, planId, childId, fromJobId);
  @override
  Future<List<DinnerPlanItem>> plansBetween(String start, String end) async =>
      (await api.dinnerPlans(hid, start: start, end: end, limit: 20)).$1;
  @override
  Future<(List<DinnerPlanItem>, String?)> planPage({String? cursor, int limit = 20}) =>
      api.dinnerPlans(hid, limit: limit, cursor: cursor);
  @override
  Future<String> uploadImage(String imageType, File? file, String action) {
    if (file == null) throw ApiException(422, code: 'INVALID_IMAGE', message: '사진을 골라 주세요.');
    return api.uploadImage(hid, type: imageType, file: file, action: action);
  }
}

/// 재촬영 안내 문구(#209). 서버 메시지가 있으면 그대로 쓴다.
String photoRejectMessage(ApiException e) {
  // Nginx가 먼저 돌려준 413·415는 공통 오류 JSON이 없을 수 있어 HTTP 상태를 먼저 본다(#209, #226).
  if (e.status == 413) return '10MiB 이하 사진을 올려 주세요.';
  if (e.status == 415 && e.code == null) return 'JPEG·PNG 사진만 올릴 수 있어요.';
  if (e.message != null && e.status == 422) return e.message!;
  return switch (e.code) {
    'IMAGE_TOO_SMALL' => '사진이 너무 작아요. 더 가까이에서 다시 찍어 주세요.',
    'IMAGE_LIGHTING' => '사진이 너무 어둡거나 밝아요. 밝은 곳에서 다시 찍어 주세요.',
    'IMAGE_BLURRY' => '사진이 흐려요. 휴대폰을 잠시 멈추고 다시 찍어 주세요.',
    'FACE_DETECTED' => '사진에 얼굴이 보여요. 아이 얼굴이 나오지 않게 다시 찍어 주세요.',
    'INVALID_IMAGE' => '사진을 읽지 못했어요. 다른 사진으로 다시 시도해 주세요.',
    'IMAGE_TOO_LARGE' => '사진이 너무 커요(10MB까지). 다른 사진을 골라 주세요.',
    'UNSUPPORTED_IMAGE_FORMAT' => 'JPEG·PNG 사진만 올릴 수 있어요.',
    'IMAGE_UPLOAD_PENDING' => '사진을 처리하고 있어요. 잠시 뒤 같은 사진으로 다시 시도할게요.',
    'IMAGE_STORE_UNAVAILABLE' || 'IMAGE_INSPECTION_UNAVAILABLE' => '사진 저장이 잠시 어려워요. 같은 사진으로 다시 시도해 주세요.',
    _ => e.userMessage,
  };
}

/// 업로드 거절과 같은 코드가 재촬영 대기의 reason으로 소문자로 온다(R6 #244). 같은 문구로 보여 준다.
const _uploadRejectCodes = {
  'IMAGE_TOO_SMALL',
  'IMAGE_LIGHTING',
  'IMAGE_BLURRY',
  'FACE_DETECTED',
  'INVALID_IMAGE',
  'IMAGE_TOO_LARGE',
  'UNSUPPORTED_IMAGE_FORMAT',
};

/// 냉장고 사진 재촬영 안내(submit_fridge_image의 reason·retake_target, #210).
/// - 품질 검사 코드(image_blurry 등, 대소문자 무관): 업로드 거절(#209)과 같은 문구
/// - Vision 사유(fridge_vision §2)·사진 문제(photo_issues.type): 이유 + 다시 찍을 위치
/// 신선도·상태를 판단하는 말은 쓰지 않는다.
String fridgeRetakeText(Object? reason, Object? target) {
  const limit = ' (재촬영·질문은 합쳐서 최대 2번이에요)';
  final code = reason is String ? reason.toUpperCase() : null;
  if (code != null && _uploadRejectCodes.contains(code)) {
    return '${photoRejectMessage(ApiException(422, code: code))}$limit';
  }
  final where = target is Map ? (fridgeZoneText[target['fridge_zone']] ?? frameRegionText[target['frame_region']]) : null;
  final why = switch (reason is String ? reason.toLowerCase() : null) {
    'blur' || 'blurry' => '사진이 흐려요.',
    'dark' => '사진이 어두워요.',
    'cropped' => '일부가 잘렸어요.',
    'occluded' || 'partially_occluded' => '다른 물건에 가려졌어요.',
    'region_unclear' => '그 부분이 잘 안 보였어요.',
    'label_unreadable' => '포장 글씨를 읽기 어려웠어요.',
    'ambiguous_item' => '비슷한 재료와 구별하기 어려웠어요.',
    'unreadable' => '사진을 읽기 어려웠어요.',
    'photo_unavailable' => '사진을 불러오지 못했어요.',
    'vision_unavailable' => '사진 확인을 지금 쓸 수 없어요.',
    _ => '재료가 잘 안 보였어요.',
  };
  final place = where == null ? '냉장고 전체가 보이게' : '$where${_iga(where)} 잘 보이게';
  return '$why $place 다시 찍어 주세요.$limit';
}

/// 접시 사진 재요청(submit_plate_image)의 issues → 안내(그래프 B3, #212).
/// 서버는 품질 코드(image_blurry 등)를 소문자로, 검사 실패는 check_failed, 그 밖은 plate_unreadable로 준다.
/// 사진은 선택이라 건너뛰어도 된다는 점을 함께 알린다.
/// B3는 이미 올라간 원본을 검사한 뒤 삭제를 시도하고, 저장소 장애면 정리 대기에 남을 수 있어 '저장하지 않았어요'로 단정하지 않는다(PR 268 리뷰).
String plateIssueText(List<String> issues) {
  final codes = [for (final i in issues) i.toUpperCase()];
  if (codes.contains('FACE_DETECTED')) return '얼굴이 보여 이 사진을 사용할 수 없어요. 접시만 나오게 다시 찍거나 건너뛰어도 괜찮아요.';
  for (final c in codes) {
    if (_uploadRejectCodes.contains(c)) return photoRejectMessage(ApiException(422, code: c));
  }
  if (codes.contains('CHECK_FAILED')) return '사진 확인이 잠시 어려웠어요. 다시 올리거나 건너뛰어도 괜찮아요.';
  return '사진을 확인하기 어려웠어요. 밝은 곳에서 접시 전체가 보이게 다시 찍어 주세요.';
}

/// 재료 확인 질문(confirm_ingredients)의 reason(#244): 사진으로 확인하지 못한 이유 → (제목, 안내).
/// 이 질문은 재촬영 없이 묻는 최종 재료 확인이다. 모르는 값이면 null(기본 안내를 쓴다).
(String, String)? confirmReasonText(Object? reason) => switch (reason is String ? reason.toLowerCase() : null) {
      'vision_unavailable' => ('사진 확인을 지금 쓸 수 없어요', '한 탭으로 확인해 주세요. 모르면 "이 재료 없이"를 고를 수 있어요.'),
      'photo_unavailable' => ('사진을 불러오지 못했어요', '한 탭으로 확인해 주세요. 모르면 "이 재료 없이"를 고를 수 있어요.'),
      _ => null,
    };

/// Vision 재촬영 사유·위치 → 안내(state §6 '모르겠어요' 처리, fridge_vision enum)
const fridgeZoneText = {
  'upper_shelf': '위 칸',
  'middle_shelf': '가운데 칸',
  'lower_shelf': '아래 칸',
  'produce_drawer': '야채칸',
  'door_shelf': '문 칸',
  'freezer': '냉동실',
};
const frameRegionText = {
  'upper_left': '사진 왼쪽 위',
  'upper_right': '사진 오른쪽 위',
  'lower_left': '사진 왼쪽 아래',
  'lower_right': '사진 오른쪽 아래',
  'full_frame': '사진 전체',
};

String whereToLook(String name, Json? hint) {
  final zone = fridgeZoneText[hint?['fridge_zone']];
  final region = frameRegionText[hint?['frame_region']];
  if (zone != null) return '$zone을 한 번 봐 주세요. $name${_iga(name)} 있으면 있어요를 눌러 주세요.';
  if (region != null) return '$region 쪽을 직접 확인해 주세요.';
  return '냉장고에 $name${_iga(name)} 있는지 직접 확인해 주세요.';
}

String _iga(String w) {
  if (w.isEmpty) return '가';
  final c = w.codeUnitAt(w.length - 1);
  if (c < 0xAC00 || c > 0xD7A3) return '가';
  return (c - 0xAC00) % 28 == 0 ? '가' : '이';
}

/// 보류(held) 사유 → 부모 안내(state §7)
/// 보류 결과의 세부 사유(result.details.issues[].message, R6 #231). 부모는 사유별 문구를, 구성원은 공개 가능한 사유
/// (가전 부족·급식 겹침 등)만 받는다. 알레르기 항목은 구성원 응답에서 빠진다. 같은 문구는 한 번만 보여 준다.
List<String> holdIssueTexts(Json? result) {
  final details = result?['details'];
  final issues = details is Map ? details['issues'] : null;
  final seen = <String>{};
  return [
    for (final i in issues is List ? issues : const [])
      if (i is Map && i['message'] is String && (i['message'] as String).trim().isNotEmpty && seen.add((i['message'] as String).trim()))
        (i['message'] as String).trim(),
  ];
}

/// 보류 카드 본문: 사유 안내 + 세부 사유. 세부 사유가 없는 구성원에게는 부모 확인이 필요하다고 알린다(08 명세 작업 조회).
///
/// - [allergyUnknown]: 알레르기 '모름' 가족이 있으면 '표시 확인했어요'를 고를 수 없어 다시 해도 보류된다 → 알레르기를 정하도록 안내(#438 1번)
/// - 재료가 모두 있는데 뺀 재료 때문에 메뉴가 없으면 장보기 대신 다른 메뉴를 고르도록 안내(#438 4번)
String holdBody(String? reason, Json? result, {required bool isParent, bool allergyUnknown = false}) {
  final issues = holdIssueTexts(result);
  final base = holdText(reason, allergyUnknown: allergyUnknown, nothingMissing: holdNothingMissing(result));
  if (issues.isNotEmpty) return [base, for (final t in issues) '· $t'].join('\n');
  return isParent ? base : '$base 자세한 내용은 부모 확인이 필요해요.';
}

/// 보류 결과의 재료 확인이 모두 '있어요'인지(빠진 재료가 없는데 메뉴가 없으면, 뺀 재료 때문이다)
bool holdNothingMissing(Json? result) {
  final details = result?['details'];
  final presence = details is Map ? details['presence'] : null;
  return presence is Map && presence.isNotEmpty && presence.values.every((v) => v == true);
}

String holdText(String? reason, {bool allergyUnknown = false, bool nothingMissing = false}) => switch (reason) {
      'no_candidate' => '오늘 조건에 맞는 메뉴를 찾지 못했어요. 같은 조건으로는 다시 추천하지 않아요. 가족 조건을 확인한 뒤 새로 시작해 주세요.',
      'needs_confirmation' when allergyUnknown =>
        "알레르기가 '모름'인 가족이 있어 승인하지 않았어요. 내 가족에서 알레르기를 '있어요' 또는 '없어요'로 정한 뒤 새로 시작해 주세요.",
      'needs_confirmation' => '아직 확인이 필요한 성분이나 알레르기가 있어서 승인하지 않았어요. 제품 표시를 확인한 뒤 새로 시작해 주세요.',
      'no_safe_menu' when nothingMissing => '뺀 재료 없이 만들 수 있는 메뉴가 없어요. 새로 시작해서 다른 메뉴를 골라 주세요.',
      'validation_failed' => '안전 확인을 통과하지 못해 보류했어요. 가족 조건을 확인한 뒤 새로 시작해 주세요.',
      'alternative_declined' => '대체 메뉴를 고르지 않아 오늘 계획을 멈췄어요.',
      'service_consent_required' => '저녁 계획을 이용하려면 서비스 이용에 동의해 주세요.',
      'no_safe_menu' => '확인된 재료만으로 만들 수 있는 메뉴가 없어요. 장을 본 뒤 새로 시작해 주세요.',
      'no_substitute' => '지금 고를 수 있는 대체 상품이 없어요.',
      'next_step_not_built' => '이 단계는 아직 준비 중이에요.',
      _ => '오늘 계획을 보류했어요.',
    };
