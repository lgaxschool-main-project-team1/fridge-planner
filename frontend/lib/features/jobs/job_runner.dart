import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../../core/api.dart';
import '../../core/widgets.dart';
import '../../data/job_backend.dart';
import '../../data/models.dart';

/// 작업 하나의 상태를 조회로 따라간다(SSE 전, #109). 재접속하면 작업 조회로 최신 상태를 복원한다.
class JobRunner extends ChangeNotifier {
  JobRunner(this.backend, this.jobId);
  final JobBackend backend;
  final String jobId;

  JobSnapshot? snap;
  ApiException? error;
  bool sending = false; // 중복 탭 방지
  bool _disposed = false;
  Timer? _timer;
  DateTime? _pollStart; // queued·running이 시작된 시각
  int? _deadlineVersion; // DEADLINE_PASSED를 받은 대기 버전

  /// 서버가 기한 초과(409 DEADLINE_PASSED)라고 답한 대기 단계에 아직 머물러 있다(만료 처리 전).
  /// 이때는 같은 응답을 다시 보내지 않고, 최신 상태 조회로 기록 결과(미확인·저장된 식사)를 확인한다.
  bool get deadlinePassed {
    final s = snap;
    return s != null && s.status == 'needs_input' && s.version == _deadlineVersion;
  }

  Future<void> refresh() async {
    try {
      final next = await backend.job(jobId);
      // 폴링·앱 복귀·응답 직후 조회가 겹칠 수 있다. 늦게 온 더 낮은 버전은 버린다(이미 답한 질문이 다시 보이지 않게).
      if (snap != null && next.version < snap!.version) return;
      snap = next;
      error = null;
    } on ApiException catch (e) {
      error = e;
    }
    _notify();
    _schedule();
  }

  void _schedule() {
    _timer?.cancel();
    final s = snap;
    if (_disposed) return;
    if (s == null) {
      // 첫 조회가 일시 오류(네트워크·503 등)면 같은 작업을 다시 조회한다. 없는 작업(404)은 재시도하지 않는다.
      if (error?.retryable == true) _timer = Timer(const Duration(seconds: 3), refresh);
      return;
    }
    if (!s.inProgress) {
      _pollStart = null; // 입력 대기·종료면 조회를 멈춘다
      return;
    }
    _pollStart ??= DateTime.now();
    _timer = Timer(pollDelay(DateTime.now().difference(_pollStart!)), refresh);
  }

  /// 확인 응답. 같은 내용의 재시도에는 같은 Idempotency-Key가 쓰인다(OneEatApi.respond).
  /// [onlyVersion]: 그 버전(단계)일 때만 보낸다. 업로드 중 단계가 바뀌면 이전 사진을 새 단계에 보내지 않는다.
  Future<bool> respond(String type, Json data, {int? onlyVersion}) async {
    final s = snap;
    if (s == null || sending || s.status != 'needs_input') return false;
    if (deadlinePassed) {
      // 기한이 지난 같은 단계에는 응답을 다시 보내지 않는다. 서버 만료 처리가 끝났는지만 다시 본다(이슈 210, PR 284).
      showToast('응답 기한이 지났어요.');
      await refresh();
      return false;
    }
    if (onlyVersion != null && (s.version != onlyVersion || s.pendingType != type)) return false;
    sending = true;
    error = null;
    _notify();
    try {
      snap = await backend.respond(s, type, data);
      _pollStart = null;
      sending = false;
      _notify();
      // 응답 제출 직후에는 바로 한 번 조회하고, 그다음부터 명세 간격을 따른다(#231)
      unawaited(refresh());
      return true;
    } on ApiException catch (e) {
      sending = false;
      error = e;
      if (e.isTimeoutOrNetwork) {
        // 서버는 받았는데 응답만 늦었을 수 있다. 바로 한 번 조회해 단계가 넘어갔는지 본다(#210).
        // 넘어갔으면 보낸 것으로 보고, 그대로면 '응답을 받지 못했어요' 안내를 두고 같은 키로 다시 보내게 한다.
        _notify();
        await refresh();
        if ((snap?.version ?? s.version) > s.version) return true;
        error = e;
        _notify();
        return false;
      }
      switch (e.code) {
        case 'VERSION_CONFLICT':
        case 'IDEMPOTENCY_CONFLICT':
        case 'DEADLINE_PASSED':
          if (e.code == 'DEADLINE_PASSED') _deadlineVersion = s.version;
          showToast(e.userMessage);
          await refresh(); // 최신 상태로 다시 그린다
        default:
          _notify();
      }
      return false;
    }
  }

  void _notify() {
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    _timer?.cancel();
    super.dispose();
  }
}

/// 작업 조회 간격(docs/08_API명세.md, #231): queued·running이면 처음 30초는 2초, 이후 5초.
Duration pollDelay(Duration sinceStart) => Duration(seconds: sinceStart < const Duration(seconds: 30) ? 2 : 5);

String ymd(DateTime d) =>
    '${d.year}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

/// 오늘 저녁 계획 흐름: 작업 시작·복구, 승인된 계획 조회.
class DinnerFlow extends ChangeNotifier {
  DinnerFlow({required this.backend, required this.prefs, required this.scope, required this.mealDate});
  final JobBackend backend;
  final SharedPreferences prefs;
  final String scope; // 가구 ID 또는 demo
  final String mealDate;

  JobRunner? runner;
  DinnerPlanDetail? plan;
  /// 어제 승인한 계획: 식후 기록 기한이 다음날 12:00(KST)이라 오전에는 홈에 남긴다(#212)
  DinnerPlanDetail? yesterdayPlan;
  ApiException? error;
  bool starting = false;
  bool loadingPlan = false;
  int _gen = 0; // reset()마다 증가: 이전 흐름의 늦은 응답을 버린다
  List<Json> fridgeRequired = const []; // 사진 요청 때 받은 필요 재료(전체 목록 표시용)
  String? selectedCandidate;
  /// 시작 전 부모가 고른 '오늘은 도전 쉬기'(#213). 이번 시작 요청에만 쓰고 저장하지 않는다.
  bool skipChallenge = false;

  void toggleSkipChallenge() {
    skipChallenge = !skipChallenge;
    _notify();
  }

  /// 부모 정정(meal-check)으로 아이의 식후 기록 작업이 바뀌었다. 홈이 들고 있는 오늘·어제 계획에도 새 작업을 반영해,
  /// 이력 화면에서 고친 뒤 홈으로 돌아와도 같은 새 작업의 질문을 보여 준다(서버 계획 상세도 새 작업을 가리킨다, PR 333 리뷰).
  void mealJobChanged(String planId, String childId, String jobId) {
    DinnerPlanDetail? swap(DinnerPlanDetail? p) =>
        p != null && p.planId == planId && p.mealRecordJobs.any((x) => x.$1 == childId && x.$2 != jobId) ? p.withMealJob(childId, jobId) : p;
    final today = swap(plan), yesterday = swap(yesterdayPlan);
    if (identical(today, plan) && identical(yesterday, yesterdayPlan)) return;
    plan = today;
    yesterdayPlan = yesterday;
    _notify();
  }

  bool _disposed = false;

  String get _key => 'dinnerJob:$scope:$mealDate';
  JobSnapshot? get snap => runner?.snap;

  Future<void> restore() async {
    final saved = prefs.getString(_key);
    if (saved != null) {
      _attach(saved);
      final r = runner!;
      await r.refresh();
      if (_jobGone(r)) {
        // 없는 작업(다른 가구·삭제): 폴링 404와 같은 정리를 쓰고 끝날 때까지 기다린다.
        // 작업·메뉴 기억만 지우고, 이미 불러온 오늘 계획은 지우지 않는다(PR #265 리뷰)
        await _forgetJob(r);
      }
      final s = runner?.snap;
      if (s != null && s.status == 'completed' && s.result?['plan_id'] != null) {
        await loadPlan('${s.result!['plan_id']}');
      }
    }
    if (plan == null) {
      // 다른 기기에서 승인한 오늘 계획이 있으면 보여 준다.
      try {
        final items = await backend.plansBetween(mealDate, mealDate);
        if (items.isNotEmpty) await loadPlan(items.first.planId);
      } on ApiException catch (e) {
        error = e;
      }
    }
    final kst = DateTime.now().toUtc().add(const Duration(hours: 9));
    if (kst.hour < 12 && !backend.isMock) {
      final y = ymd(DateTime.parse(mealDate).subtract(const Duration(days: 1)));
      try {
        final items = await backend.plansBetween(y, y);
        if (items.isNotEmpty) yesterdayPlan = await backend.plan(items.first.planId);
      } on ApiException {
        // 어제 기록은 보조 정보라 실패해도 홈을 막지 않는다
      }
    }
    _notify();
  }

  void _attach(String jobId) {
    runner?.removeListener(_onJob);
    runner?.dispose();
    runner = JobRunner(backend, jobId)..addListener(_onJob);
  }

  /// 서버가 이 작업을 없다고 답했는지(첫 조회·재조회 모두)
  bool _jobGone(JobRunner r) => r.snap == null && (r.error?.code == 'JOB_NOT_FOUND' || r.error?.status == 404);

  void _onJob() {
    final r = runner;
    if (r != null && _jobGone(r)) {
      // 재조회에서 없는 작업으로 확인됨(503 → 404 포함): 저장된 작업·메뉴 기억만 정리한다.
      // 다른 기기에서 승인한 오늘 계획을 이미 불러왔다면 그 계획은 지우지 않는다(PR #232 리뷰).
      // runner가 알림을 보내는 중이라 바로 폐기하지 않고, 알림이 끝난 뒤 정리한다
      scheduleMicrotask(() => _forgetJob(r));
      return;
    }
    final s = runner?.snap;
    if (s?.pendingType == 'submit_fridge_image') {
      fridgeRequired = [for (final x in (s!.pending!['required'] as List? ?? const [])) Json.from(x as Map)];
    }
    if (s != null && s.status == 'completed' && s.result?['plan_id'] != null && plan == null && !loadingPlan) {
      loadPlan('${s.result!['plan_id']}');
    }
    _notify();
  }

  /// [skipChallenge]: 부모의 '오늘은 도전 쉬기'(#213). 이 저녁만 도전 채소 없이 추천하고 2주 설정은 그대로 둔다.
  Future<void> start({bool skipChallenge = false}) async {
    if (starting) return;
    starting = true;
    error = null;
    _notify();
    try {
      final gen = _gen;
      final b = backend;
      final id = (skipChallenge && b is ChallengeSkipStart)
          ? await (b as ChallengeSkipStart).startDinnerSkippingChallenge(mealDate)
          : await b.startDinner(mealDate);
      // 그사이 흐름이 폐기·초기화됐으면 작업을 연결하지 않는다(폐기된 흐름의 폴링 방지)
      if (_disposed || gen != _gen) return;
      await prefs.setString(_key, id);
      if (_disposed || gen != _gen) {
        // 저장하는 사이 폐기·초기화됨: 오래된 작업 ID를 남기지 않고 연결하지 않는다
        if (prefs.getString(_key) == id) await prefs.remove(_key);
        return;
      }
      _attach(id);
      await runner!.refresh();
    } on ApiException catch (e) {
      if (!_disposed) error = e;
    } finally {
      starting = false;
    }
    _notify();
  }

  /// A4에서만 서버 추천을 갱신한다. 응답 버전 검사가 다른 기기의 메뉴 선택도 보호한다.
  Future<bool> refreshCandidates(String mode) async {
    final r = runner;
    final s = r?.snap;
    if (r == null || s == null || s.pendingType != 'choose_menu' || plan != null || r.sending) return false;
    final ok = await r.respond('choose_menu', {'refresh': mode}, onlyVersion: s.version);
    if (ok && runner == r) {
      selectedCandidate = null;
      _notify();
    }
    return ok && runner == r;
  }

  Future<void> loadPlan(String planId) async {
    final gen = _gen;
    loadingPlan = true;
    error = null;
    _notify();
    try {
      final p = await backend.plan(planId);
      if (gen == _gen) plan = p;
    } on ApiException catch (e) {
      if (gen == _gen) error = e;
    }
    loadingPlan = false;
    _notify();
  }

  /// 대체 메뉴로 바뀌면 이전 메뉴의 사진 요청 재료를 쓰지 않는다(관측하지 않은 재료를 '사진에서 확인'으로 보이지 않게)
  void switchMenu(String name, String? tip) {
    rememberMenu(name, tip);
    fridgeRequired = const [];
    _notify();
  }

  /// 보류·실패·만료 뒤 새 작업으로 다시 시작(같은 입력 재추천은 서버가 하지 않는다).
  /// 없는 작업의 기억(작업 ID·메뉴·runner)만 지운다. 불러온 계획(plan)은 유지한다.
  Future<void>? _forgetting;

  /// 404로 확인된 작업 [r]의 기억만 지운다. 첫 조회(restore)와 폴링 알림이 같은 정리를 함께 기다리며 한 번만 실행한다.
  /// 그사이 다른 작업이 연결됐으면(runner가 바뀜) 새 작업은 건드리지 않는다.
  Future<void> _forgetJob(JobRunner r) {
    if (runner != r) return _forgetting ?? Future<void>.value();
    return _forgetting ??= () async {
      // 세대(_gen)는 올리지 않는다: 진행 중인 계획 조회 응답까지 버리면 안 되므로
      r.removeListener(_onJob);
      r.dispose();
      runner = null;
      fridgeRequired = const [];
      selectedCandidate = null;
      await prefs.remove(_key);
      await prefs.remove('$_key:menu');
      await prefs.remove('$_key:tip');
      _notify();
    }()
        .whenComplete(() => _forgetting = null);
  }

  Future<void> reset() async {
    _gen++;
    await prefs.remove(_key);
    await prefs.remove('$_key:menu');
    await prefs.remove('$_key:tip');
    runner?.removeListener(_onJob);
    runner?.dispose();
    runner = null;
    plan = null;
    fridgeRequired = const [];
    selectedCandidate = null;
    skipChallenge = false;
    error = null;
    _notify();
  }

  void select(String candidateId) {
    selectedCandidate = candidateId;
    _notify();
  }

  /// 사진·재료 확인 화면 제목용(대기 데이터에 메뉴 이름이 없어서 고른 메뉴를 기억한다)
  String? get menuName => prefs.getString('$_key:menu');
  String? get menuTip => prefs.getString('$_key:tip');
  void rememberMenu(String name, String? tip) {
    prefs.setString('$_key:menu', name);
    if (tip != null) prefs.setString('$_key:tip', tip);
  }

  void _notify() {
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    _gen++;
    runner?.removeListener(_onJob);
    runner?.dispose();
    super.dispose();
  }
}
