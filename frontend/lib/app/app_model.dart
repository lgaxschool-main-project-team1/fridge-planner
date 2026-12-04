import 'package:flutter/widgets.dart';

import '../data/demo/demo_backend.dart';
import '../data/demo/demo_data.dart';
import '../data/demo/demo_school_meal.dart';
import '../data/job_backend.dart';
import '../data/school_meal_backend.dart';
import '../features/challenge/challenge_store.dart';
import '../features/jobs/job_runner.dart';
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
    challenge = ChallengeStore(demo: session.isDemo);
    _newDinner();
  }

  final Session session;
  late final JobBackend backend;
  late final ChallengeStore challenge;
  late DinnerFlow dinner;
  int tab = 0;
  String analysisWho = 'all';

  bool get isDemo => session.isDemo;

  /// 급식(그래프 C): 실연동은 가구 API, 시연은 팀 Mock 시뮬레이터
  late final SchoolMealBackend schoolMeals =
      isDemo ? DemoSchoolMealBackend() : LiveSchoolMealBackend(session.api, session.householdId!, backend);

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
    )..addListener(notifyListeners);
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
    dinner.removeListener(notifyListeners);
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

  void setTab(int i) {
    tab = i;
    notifyListeners();
  }

  void openAnalysisFor(String who) {
    analysisWho = who;
    tab = 3;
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
    dinner.dispose();
    challenge.dispose();
    super.dispose();
  }
}

class AppScope extends InheritedNotifier<AppModel> {
  const AppScope({super.key, required AppModel model, required super.child}) : super(notifier: model);
  static AppModel of(BuildContext context) => context.dependOnInheritedWidgetOfExactType<AppScope>()!.notifier!;
  static AppModel read(BuildContext context) => context.getInheritedWidgetOfExactType<AppScope>()!.notifier!;
}
