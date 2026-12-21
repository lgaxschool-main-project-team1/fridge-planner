import 'dart:async';

import 'package:flutter/widgets.dart';

import '../core/widgets.dart' show showToast;
import '../data/demo/demo_backend.dart';
import '../data/demo/demo_data.dart';
import '../data/demo/demo_school_meal.dart';
import '../data/job_backend.dart';
import '../data/school_meal_backend.dart';
import '../features/challenge/challenge_store.dart';
import '../features/fridge/stock_list.dart';
import '../features/today/home_lunch.dart';
import '../features/jobs/job_runner.dart';
import '../features/meal_views/meal_views.dart';
import 'session.dart';

/// 아이 표시용(시연은 HTML의 지우·서준, 실연동은 프로필 아이 별칭)
class KidView {
  const KidView(this.id, this.name, this.avatar, {this.ageText, this.place, this.allergyText});
  final String id;
  final String name;
  final String avatar;
  final String? ageText;
  final String? place;
  final String? allergyText;
}

/// 로그인·모드가 정해진 뒤의 화면 상태(탭, 저녁 흐름, 도전 달력)
class AppModel extends ChangeNotifier {
  AppModel(this.session) {
    backend = session.isDemo ? DemoJobBackend() : LiveJobBackend(session.api, session.householdId!);
    challenge = session.isDemo
        ? ChallengeStore(demo: true)
        : ChallengeStore(demo: false, api: session.api, hid: session.householdId, isParent: session.isParent);
    // 홈은 AppModel만 구독한다. 도전 조회가 늦게 끝나도 채소 배지·'오늘은 도전 쉬기'가 갱신되게 알림을 잇는다(PR 267 리뷰).
    challenge.addListener(notifyListeners);
    challenge.load(); // 부모만 조회(구성원은 403이라 부르지 않는다)
    challenge.loadRequests(); // 목록에 없는 채소 검수 요청(#213, 부모만)
    if (!isDemo) _handledStockRevision = session.prefs.getInt(_stockRecommendationKey) ?? 0;
    _newDinner();
  }

  /// 도전 달력 탭 번호(app.dart _tabs)
  static const challengeTab = 2;

  final Session session;
  late final JobBackend backend;
  late final ChallengeStore challenge;
  late DinnerFlow dinner;
  int tab = 0;
  int _handledStockRevision = 0;
  bool _refreshingCandidates = false;
  int _candidateRefreshRequests = 0;
  bool _disposed = false;
  String get _stockRecommendationKey => 'stockRecommendationRevision:${session.householdId}';

  void _rememberStockRevision(int revision) {
    if (_handledStockRevision == revision) return;
    _handledStockRevision = revision;
    unawaited(session.prefs.setInt(_stockRecommendationKey, revision).then<void>((_) {}, onError: (_) {}));
  }
  String analysisWho = 'all';

  /// 실연동 주간 균형 카드의 아이(member_id). 월간 리포트 미리 보기(시연 데이터) 아바타와 따로 둔다(PR 303 후속 리뷰).
  String? balanceChildId;

  bool get isDemo => session.isDemo;

  /// 급식(그래프 C): 실연동은 가구 API, 시연은 팀 Mock 시뮬레이터
  late final SchoolMealBackend schoolMeals =
      isDemo ? DemoSchoolMealBackend() : LiveSchoolMealBackend(session.api, session.householdId!, backend);

  /// 냉장고 탭·코치마크의 등록 재고(부모만 조회). 시연·구성원은 null.
  late final StockList? stockList = isDemo || !session.isParent ? null : (StockList(session.api, session.householdId!)..load());

  /// 실연동 홈 급식 카드(#125). 시연 모드는 시연 데이터를 그대로 쓴다.
  late final HomeLunch? homeLunch = isDemo ? null : HomeLunch(schoolMeals.meals);

  void _onDinnerChanged() {
    // A new A1 starts with current stock, so changes before that request are covered.
    if (!isDemo && dinner.starting && dinner.runner == null) {
      _rememberStockRevision(session.api.stockRevision(session.householdId!));
    }
    notifyListeners();
    if (tab == 0) unawaited(refreshRecommendations(stockOnly: true));
  }

  /// 당겨 새로고침 중 복원 알림이 이미 재고 갱신을 시작했다면 다음 후보를 또 요청하지 않는다.
  Future<void> refreshHomeRecommendations() async {
    final flow = dinner;
    if (_refreshingCandidates || flow.runner?.sending == true) return;
    if (flow.snap?.inProgress == true) {
      await flow.runner?.refresh();
      return;
    }
    final before = _candidateRefreshRequests;
    await flow.restore();
    if (!_disposed && identical(flow, dinner) && before == _candidateRefreshRequests) {
      await refreshRecommendations();
    }
  }

  /// 한 화면에서 여러 재고를 저장하더라도 홈 진입 시 한 번만 새 추천을 요청한다.
  Future<void> refreshRecommendations({bool stockOnly = false}) async {
    if (_disposed || isDemo || !session.isParent || _refreshingCandidates) return;
    final hid = session.householdId!;
    final revision = session.api.stockRevision(hid);
    final stockChanged = revision != _handledStockRevision;
    if (stockOnly && !stockChanged) return;
    final flow = dinner;
    final s = flow.snap;
    if (s?.pendingType != 'choose_menu' || dinner.plan != null) {
      // A failed first lookup can still be an A4 job. Keep the revision until state is known.
      if (flow.plan != null || (s != null && !s.inProgress && !flow.starting)) {
        _rememberStockRevision(revision);
      }
      return;
    }
    if (dinner.runner?.sending == true) return;
    final exhausted = s!.pending?['refresh_exhausted'] == true;
    final restored = s.pending?['refresh_restored'] == true;
    final noOptions = (s.pending?['options'] as List? ?? const []).isEmpty;
    if (!stockChanged && exhausted && restored && !noOptions) {
      if (!stockOnly) showToast('새 추천을 모두 봤어요.');
      return;
    }
    // If even the saved list is no longer valid, an explicit pull can rank the new conditions.
    final mode = stockChanged || (exhausted && restored && noOptions) ? 'stock' : exhausted ? 'restore' : 'next';
    _refreshingCandidates = true;
    _candidateRefreshRequests++;
    try {
      final sent = await flow.refreshCandidates(mode);
      if (_disposed || !identical(flow, dinner)) return;
      if (sent) {
        _rememberStockRevision(revision);
        if (stockChanged) showToast('변경된 재고로 메뉴를 다시 추천해요.');
      } else if (stockChanged) {
        showToast('재고가 변경됐어요. 홈을 새로고침해 주세요.');
      }
    } finally {
      _refreshingCandidates = false;
      // A save may have completed while the request (or its reconciliation) was in flight.
      // Only a newer revision triggers another attempt; never retry the same failed input here.
      if (!_disposed && tab == 0 && identical(flow, dinner) && session.api.stockRevision(hid) != revision) {
        unawaited(refreshRecommendations(stockOnly: true));
      }
    }
  }

  /// 기준일: 시연은 2026-12-01(화), 실연동은 한국 시간 오늘
  DateTime get today {
    if (isDemo) return demoToday;
    final k = DateTime.now().toUtc().add(const Duration(hours: 9));
    return DateTime(k.year, k.month, k.day);
  }

  void _newDinner() {
    dinner = DinnerFlow(
      backend: backend,
      prefs: session.prefs,
      scope: isDemo ? 'demo' : session.householdId!,
      mealDate: ymd(today),
    )..addListener(_onDinnerChanged);
    if (isDemo) {
      // 시연은 매번 처음부터: HTML처럼 홈에서 후보가 바로 보이게 시작한다.
      session.prefs.remove('dinnerJob:demo:${ymd(today)}');
      dinner.start();
    } else {
      dinner.restore();
    }
  }

  /// 자정이 지나 날짜가 바뀌었으면 오늘 날짜의 저녁 흐름으로 바꾼다(PR #232 리뷰).
  void ensureToday() {
    if (dinner.mealDate == ymd(today)) return;
    // 어제 시작한 계획이 아직 진행 중(queued·running·needs_input)이면 끝날 때까지 그대로 둔다(승인할 길이 사라지지 않게)
    final s = dinner.snap;
    if (s != null && !s.finished) return;
    dinner.removeListener(_onDinnerChanged);
    dinner.dispose();
    _newDinner();
    notifyListeners();
  }

  List<KidView> get kids {
    if (isDemo) {
      return [
        for (final k in demoKids)
          KidView(k.id, k.name, k.avatar, ageText: k.age, place: k.school, allergyText: k.allergyText)
      ];
    }
    final p = session.profile;
    if (p == null) return const [];
    final out = <KidView>[];
    for (var i = 0; i < p.children.length; i++) {
      final c = p.children[i];
      out.add(KidView(c.memberId, c.nickname, i.isEven ? 'kid' : 'kid2',
          ageText: c.age == null ? null : '만 ${c.age}세', place: null));
    }
    return out;
  }

  /// 실연동 접시 달력·주간 균형 조회(#114). 시연 모드는 시연 데이터를 그대로 쓴다.
  late final MealViews? mealViews = isDemo ? null : MealViews.live(session.api, session.householdId!);

  /// 식단 분석 탭 번호(app.dart _tabs)
  static const analysisTab = 3;

  void setTab(int i) {
    // 가족 조건이 바뀌면 고를 수 있는 채소·상태도 바뀌므로 도전 달력에 들어올 때마다 다시 받는다
    if (i == challengeTab && tab != challengeTab) {
      challenge.load();
      challenge.loadRequests();
    }
    // 식후 기록이 끝난 뒤 홈 도장판·달력·균형에 반영되게 세 탭에 들어올 때마다 다시 받는다
    if ((i == 0 || i == challengeTab || i == analysisTab) && tab != i) mealViews?.invalidate();
    // 가족 탭 등에서 급식을 등록한 뒤 홈에 돌아오면 급식 카드를 다시 받는다
    if (i == 0 && tab != 0) homeLunch?.invalidate();
    tab = i;
    notifyListeners();
    if (i == 0) unawaited(refreshRecommendations(stockOnly: true));
  }

  /// [who]: 시연은 아바타 키(all·mom·dad·kid·kid2), 실연동은 아이 member_id
  void openAnalysisFor(String who) {
    analysisWho = who;
    if (!isDemo) balanceChildId = who;
    if (tab != analysisTab) mealViews?.invalidate();
    tab = analysisTab;
    notifyListeners();
  }

  // ── 시연 시나리오(HTML 시나리오 버튼) ──
  Future<void> demoBefore() async {
    await dinner.reset();
    await dinner.start();
    tab = 0;
    notifyListeners();
  }

  Future<void> demoAfter() async {
    final b = backend as DemoJobBackend;
    await dinner.reset();
    final planId = b.seedApprovedPlan(ymd(today));
    await dinner.loadPlan(planId);
    challenge.setToday(null);
    tab = 0;
    notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    dinner.dispose();
    challenge.dispose();
    mealViews?.dispose();
    homeLunch?.dispose();
    stockList?.dispose();
    super.dispose();
  }
}

class AppScope extends InheritedNotifier<AppModel> {
  const AppScope({super.key, required AppModel model, required super.child}) : super(notifier: model);
  static AppModel of(BuildContext context) => context.dependOnInheritedWidgetOfExactType<AppScope>()!.notifier!;
  static AppModel read(BuildContext context) => context.getInheritedWidgetOfExactType<AppScope>()!.notifier!;
}
