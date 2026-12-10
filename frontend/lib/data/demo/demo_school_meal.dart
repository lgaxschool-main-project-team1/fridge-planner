import 'dart:io';

import '../../core/api.dart';
import '../job_backend.dart';
import '../models.dart';
import '../school_meal_backend.dart';
import '../school_meal_models.dart';
import 'demo_data.dart';

String _ymd(DateTime d) => '${d.year}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

/// 시연 모드 급식(그래프 C) 시뮬레이터. 아이별 출처 설정·학교 검색·NEIS/식단표 등록과 칸 확인 대기를 서버 계약대로 흉내 낸다.
/// 결과는 팀 Mock이며 서버에 저장되지 않는다. 학교·급식·알레르기 번호는 모두 시연용 예시다.
class DemoSchoolMealBackend extends SchoolMealBackend {
  DemoSchoolMealBackend() {
    // 시연 아이마다 다니는 기관(지우 해맑은유치원, 서준 새싹어린이집): 식단표 사진 경로
    for (final k in demoKids) {
      final kind = k.school.contains('어린이집') ? 'daycare' : 'kindergarten';
      _sources[k.id] = MealSourceState(1, MealSource(kind: kind, institutionName: k.school, sourceId: 'photo:${k.school}'), childId: k.id);
    }
  }

  @override
  final DemoSchoolJobs jobs = DemoSchoolJobs();
  @override
  bool get isMock => true;

  final Map<String, MealSourceState> _sources = {};

  MealSourceState _of(String childId) {
    if (!demoKids.any((k) => k.id == childId)) throw ApiException(404, code: 'CHILD_NOT_FOUND', message: '아이를 찾을 수 없습니다.');
    return _sources[childId] ?? MealSourceState(0, null, childId: childId);
  }

  static final _schools = [
    SchoolSummary(schoolId: 'neis:Z99:0000001', name: '원잇초등학교', officeCode: 'Z99', region: '시연용 예시'),
    SchoolSummary(schoolId: 'neis:Z99:0000002', name: '원잇숲초등학교', officeCode: 'Z99', region: '시연용 예시'),
    SchoolSummary(schoolId: 'neis:Z99:0000003', name: '해맑은초등학교', officeCode: 'Z99', region: '시연용 예시'),
  ];

  Future<void> _lag([int ms = 300]) => Future.delayed(Duration(milliseconds: ms));

  @override
  Future<List<MealSourceState>> sources() async {
    await _lag(150);
    return [for (final k in demoKids) _of(k.id)];
  }

  @override
  Future<MealSourceState> putSource(String childId,
      {required int expectedVersion, required String kind, String? schoolId, String? institutionName}) async {
    await _lag();
    final cur = _of(childId);
    if (expectedVersion != cur.version) throw ApiException(409, code: 'VERSION_CONFLICT', message: '급식 출처를 다시 조회해 주세요.');
    final MealSource next;
    if (kind == 'elementary_school') {
      final s = _schools.where((x) => x.schoolId == schoolId).firstOrNull;
      if (s == null) throw ApiException(404, code: 'SCHOOL_NOT_FOUND', message: '초등학교를 찾을 수 없습니다.');
      next = MealSource(kind: kind, institutionName: s.name, sourceId: s.schoolId);
    } else {
      final name = institutionName!.trim();
      next = MealSource(kind: kind, institutionName: name, sourceId: 'photo:$name');
    }
    return _sources[childId] = MealSourceState(cur.version + 1, next, childId: childId);
  }

  @override
  Future<(List<SchoolSummary>, int?)> searchSchools(String q, {int page = 1}) async {
    await _lag();
    final key = q.replaceAll(' ', '');
    return ([for (final s in _schools) if (s.name.contains(key) || key.contains('초')) s], null);
  }

  @override
  Future<(String?, List<SchoolMealDay>)> meals(String childId, String start, String end) async {
    await _lag(150);
    final src = _of(childId).source;
    final out = <SchoolMealDay>[];
    for (var d = DateTime.parse(start); src != null && !d.isAfter(DateTime.parse(end)); d = d.add(const Duration(days: 1))) {
      final l = demoLunchOf(childId, d);
      if (l == null) continue;
      out.add(SchoolMealDay(date: _ymd(d), meal: 'lunch', confirmedEmpty: false, items: [for (final m in l.items) SchoolMealMenu(m, null)]));
    }
    return (src?.sourceId, out);
  }

  @override
  Future<String> importNeis(String childId, String start, String end) async {
    await _lag();
    final s = _of(childId).source;
    if (s == null || !s.isNeis) {
      throw ApiException(409, code: 'NEIS_MEAL_SOURCE_REQUIRED', message: '급식 조회에 사용할 초등학교를 먼저 설정해 주세요.');
    }
    return jobs.start(_neisPending(childId, s.sourceId, start, end));
  }

  @override
  Future<String> importPhoto(String childId, String institutionName, String imageId) async {
    await _lag();
    final s = _of(childId).source;
    if (s != null && s.institutionName != institutionName.trim()) {
      throw ApiException(409, code: 'MEAL_SOURCE_MISMATCH', message: '설정된 급식 출처를 확인해 주세요.');
    }
    return jobs.start(_photoPending(childId, s?.sourceId ?? 'photo:$institutionName'));
  }

  /// 시연 알레르기 번호(예시): 밥류는 번호가 없어 미확인(null)으로 둔다
  static List<int>? _numbers(String menu, int i) {
    if (menu.contains('밥')) return null;
    const sample = [
      [5, 6, 13],
      [1, 5, 6, 10, 16],
      [12],
      [2],
    ];
    return sample[i % sample.length];
  }

  /// NEIS: 조회 범위 첫 주 평일 5일. 셋째 날은 NEIS 행에 메뉴가 없어 부모 확인이 필요한 칸이다.
  Json _neisPending(String childId, String sourceId, String start, String end) {
    final cells = <Json>[];
    for (var d = DateTime.parse(start); cells.length < 5 && !d.isAfter(DateTime.parse(end)); d = d.add(const Duration(days: 1))) {
      final l = demoLunchOf(childId, d);
      if (l == null) continue;
      final unread = cells.length == 2;
      cells.add({
        'cell_id': 'neis:${_ymd(d)}:lunch',
        'date': _ymd(d),
        'meal': 'lunch',
        'meal_label': 'lunch',
        'menus': unread
            ? null
            : [
                for (var i = 0; i < l.items.length; i++)
                  {'name': l.items[i], 'allergy_numbers': _numbers(l.items[i], i), 'allergy_marking_raw': l.items[i]},
              ],
        'needs_review': unread,
        'reason_codes': <String>[],
      });
    }
    final first = DateTime.parse(start);
    return {
      'source_type': 'neis',
      'source_id': sourceId,
      'start': start,
      'end': end,
      'period': {'year': first.year, 'month': first.month},
      'standard_numbers_confirmed': true,
      'not_target': false,
      'image_issues': <Json>[],
      'cells': cells,
    };
  }

  /// 식단표 사진: 표준 번호 확인 전(번호 모두 미확인), 잘린 금요일 칸과 빛 반사, 날짜를 못 읽은 칸·오후 간식 칸
  Json _photoPending(String childId, String sourceId) {
    final monday = DateTime(2026, 11, 30);
    final cells = <Json>[];
    for (var i = 0; i < 4; i++) {
      final d = monday.add(Duration(days: i));
      final l = demoLunchOf(childId, d)!;
      final dateUnread = i == 3;
      cells.add({
        'cell_id': 'cell-${cells.length + 1}',
        'date': dateUnread ? null : _ymd(d),
        'meal': 'lunch',
        'meal_label': '중식',
        'menus': [for (final m in l.items) {'name': m, 'allergy_numbers': null, 'allergy_marking_raw': null}],
        'needs_review': dateUnread,
        'reason_codes': dateUnread ? ['day_unreadable'] : <String>[],
        'region': null,
      });
    }
    cells.add({
      'cell_id': 'cell-${cells.length + 1}',
      'date': _ymd(monday),
      'meal': 'pm_snack',
      'meal_label': '오후간식',
      'menus': [
        {'name': '찐고구마', 'allergy_numbers': null, 'allergy_marking_raw': null},
        {'name': '우유', 'allergy_numbers': null, 'allergy_marking_raw': '②'},
      ],
      'needs_review': false,
      'reason_codes': <String>[],
      'region': null,
    });
    return {
      'source_type': 'photo',
      'source_id': sourceId,
      'period': {'year': 2026, 'month': 11},
      'standard_numbers_confirmed': false,
      'not_target': false,
      'image_issues': [
        {'reason_code': 'cropped', 'region': '금요일 칸', 'issue_id': 'range-1'},
        {'reason_code': 'glare', 'region': '오른쪽 위'},
      ],
      'cells': cells,
    };
  }
}

class _SJob {
  _SJob(this.id);
  final String id;
  String status = 'queued';
  int version = 1;
  Json? pending;
  String? resultStatus;
  Json? result;
  DateTime readyAt = DateTime.now();
  void Function()? next;

  void tick() {
    if (status == 'queued') {
      status = 'running';
      version++;
    }
    if (next != null && DateTime.now().isAfter(readyAt)) {
      final n = next!;
      next = null;
      n();
    }
  }

  void wait(String type, Json payload) {
    status = 'needs_input';
    version++;
    pending = {'type': type, ...payload};
  }

  void finish(String rs, Json res) {
    status = 'completed';
    version++;
    resultStatus = rs;
    result = res;
  }

  JobSnapshot snap() =>
      JobSnapshot(jobId: id, graph: 'school_meal', status: status, version: version, pending: pending, resultStatus: resultStatus, result: result);
}

/// 급식 등록 작업 조회·응답(JobRunner용). 저녁 계획 기능은 쓰지 않는다.
class DemoSchoolJobs implements JobBackend {
  final Map<String, _SJob> _jobs = {};
  int _seq = 0;

  @override
  bool get isMock => true;

  String start(Json confirmPending) {
    final j = _SJob('demo-school-${++_seq}')..readyAt = DateTime.now().add(const Duration(milliseconds: 1500));
    _jobs[j.id] = j;
    j.next = () => j.wait('confirm_schedule_cells', confirmPending);
    return j.id;
  }

  @override
  Future<JobSnapshot> job(String jobId) async {
    await Future.delayed(const Duration(milliseconds: 120));
    final j = _jobs[jobId];
    if (j == null) throw ApiException(404, code: 'JOB_NOT_FOUND', message: '작업을 찾을 수 없어요.');
    j.tick();
    return j.snap();
  }

  @override
  Future<JobSnapshot> respond(JobSnapshot snap, String type, Json data) async {
    await Future.delayed(const Duration(milliseconds: 350));
    final j = _jobs[snap.jobId]!;
    if (j.status != 'needs_input' || j.version != snap.version) {
      throw ApiException(409, code: 'VERSION_CONFLICT', message: '최신 상태를 다시 조회해 주세요.');
    }
    if (type != j.pending!['type']) throw ApiException(422, code: 'INVALID_JOB_RESPONSE', message: '지금 받을 수 없는 응답이에요.');
    final pending = j.pending!;
    j
      ..status = 'running'
      ..version += 1
      ..pending = null
      ..readyAt = DateTime.now().add(const Duration(milliseconds: 900));
    if (type == 'submit_schedule_image') {
      j.next = () => j.wait('confirm_schedule_cells', pending);
    } else {
      // 서버(graph_c)처럼 질문한 칸·잘린 범위를 모두 답해야 저장한다
      final answered = {for (final c in (data['cells'] as List? ?? const [])) if (c is Map) c['cell_id']};
      final asked = {for (final c in (pending['cells'] as List)) (c as Map)['cell_id']};
      final ranges = {for (final r in (data['ranges'] as List? ?? const [])) if (r is Map && r['resolved'] == true) r['issue_id']};
      final needRanges = {for (final i in (pending['image_issues'] as List)) if ((i as Map)['issue_id'] != null) i['issue_id']};
      final complete = asked.every(answered.contains) && needRanges.every(ranges.contains);
      final count = (data['cells'] as List? ?? const []).length;
      j.next = complete
          ? () => j.finish('approved', {'status': 'approved', 'saved_count': count, 'cleanup_pending_image_ids': <String>[]})
          : () => j.finish('held', {'status': 'held', 'reason': 'needs_confirmation', 'retained_image_ids': <String>[]});
    }
    return j.snap();
  }

  @override
  Future<String> uploadImage(String imageType, File? file, String action) async => 'demo-image-${++_seq}';

  @override
  Future<String> startDinner(String mealDate) => throw UnsupportedError('급식 시연 작업에서는 저녁 계획을 시작하지 않아요');
  @override
  Future<DinnerPlanDetail> plan(String planId) => throw UnsupportedError('급식 시연 작업에는 저녁 계획이 없어요');
  @override
  Future<List<DinnerPlanItem>> plansBetween(String start, String end) async => const [];
  @override
  Future<(List<DinnerPlanItem>, String?)> planPage({String? cursor, int limit = 20}) async => (const <DinnerPlanItem>[], null);
}
