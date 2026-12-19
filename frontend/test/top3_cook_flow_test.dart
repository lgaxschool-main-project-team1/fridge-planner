import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/app/app_model.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/core/widgets.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/features/menu_more/recipe_cook_view.dart' show CookDoneView, WobblePlate;
import 'package:mobile/features/today/meal_nudge.dart';
import 'package:shared_preferences/shared_preferences.dart';

DinnerPlanDetail _plan(String id, {List<(String, String)> jobs = const [('k1', 'job-1')]}) => DinnerPlanDetail(
      planId: id,
      mealDate: '2026-12-18',
      version: 1,
      status: 'approved',
      menuName: '두부조림',
      approvedAt: DateTime.utc(2026, 12, 18, 9),
      childTip: null,
      challengeVegetable: '브로콜리',
      foodGroups: const ['단백질'],
      adults: 1,
      kids: 1,
      ingredients: const [],
      toBuy: const [],
      productName: null,
      mealRecordJobs: jobs,
    );

void main() {
  group('식후 기록 다시 묻기(mealNudgePlan)', () {
    final now = DateTime(2026, 12, 18, 20);

    test('오늘 저녁은 요리를 시작하고 2시간이 지나야 묻는다', () {
      final today = _plan('p1');
      DateTime? started(DateTime at) => at;
      expect(mealNudgePlan(today: today, yesterday: null, cookStarted: (_) => started(now.subtract(const Duration(minutes: 119))), now: now), isNull);
      final pick = mealNudgePlan(today: today, yesterday: null, cookStarted: (_) => started(now.subtract(const Duration(hours: 2))), now: now);
      expect(pick?.$1.planId, 'p1');
      expect(pick?.$2, isFalse);
    });

    test('요리 화면을 쓰지 않았거나 식후 기록 작업이 없으면 묻지 않는다', () {
      expect(mealNudgePlan(today: _plan('p1'), yesterday: null, cookStarted: (_) => null, now: now), isNull);
      expect(
        mealNudgePlan(today: _plan('p1', jobs: const []), yesterday: null, cookStarted: (_) => now.subtract(const Duration(hours: 3)), now: now),
        isNull,
      );
    });

    test('어제 저녁(기록 기한 안)을 먼저 묻고, 나중에를 누르면 미룬 시간 동안 묻지 않는다', () {
      final pick = mealNudgePlan(today: _plan('p1'), yesterday: _plan('p0'), cookStarted: (_) => now.subtract(const Duration(hours: 3)), now: now);
      expect(pick?.$1.planId, 'p0');
      expect(pick?.$2, isTrue);
      expect(
        mealNudgePlan(today: null, yesterday: _plan('p0'), cookStarted: (_) => null, now: now, snoozeUntil: now.add(const Duration(minutes: 1))),
        isNull,
      );
    });

    test('요리를 처음 시작한 시각만 남긴다', () async {
      SharedPreferences.setMockInitialValues({});
      final prefs = await SharedPreferences.getInstance();
      await markCookStarted(prefs, 'p1', DateTime(2026, 12, 18, 18));
      await markCookStarted(prefs, 'p1', DateTime(2026, 12, 18, 19));
      expect(cookStartedAt(prefs, 'p1'), DateTime(2026, 12, 18, 18));
    });

    test('팝업 문구: 아이 이름과 도전 채소로 묻는다', () {
      expect(mealNudgeBody(['지우'], '브로콜리'), '지우가 도전 채소 브로콜리를 먹었나요?');
      expect(mealNudgeBody(['서준'], '당근'), startsWith('서준이 도전 채소 당근을 먹었나요?'));
      expect(mealNudgeBody(const [], null), startsWith('아이가 도전 채소를 먹었나요?'));
    });
  });

  testWidgets('요리 완료 화면: 요리 완료! 맛있게 드세요!와 흔들리는 접시, 아래에 식후 기록 안내', (tester) async {
    tester.view.physicalSize = const Size(390, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(
      home: CookDoneView(menuName: '두부조림', afterCook: (_) => const Text('식후 기록 안내'), onBack: () {}),
    ));
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('요리 완료!'), findsOneWidget);
    expect(find.text('맛있게 드세요!'), findsOneWidget);
    expect(find.byType(WobblePlate), findsOneWidget);
    expect(find.text('식후 기록 안내'), findsOneWidget);
    expect(find.text('레시피로 돌아가기'), findsOneWidget);
    // 흔들림은 좌우로 살짝 기울었다 돌아온다
    final rotated = tester.widget<Transform>(find.descendant(of: find.byType(WobblePlate), matching: find.byType(Transform)).first);
    expect(rotated.transform.storage[1], isNot(0));
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('식후 기록을 마치면: 기록 완료 창(도전 채소를 기록했어요!), 바로가기는 도전 달력 탭으로', (tester) async {
    tester.view.physicalSize = const Size(412, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    SharedPreferences.setMockInitialValues({'mode': 'demo'});
    final m = AppModel(await Session.create());
    await tester.pumpWidget(MaterialApp(
      home: AppScope(
        model: m,
        child: ToastHost(child: Builder(builder: (c) => Scaffold(body: TextButton(onPressed: () => showMealRecordDone(c), child: const Text('열기'))))),
      ),
    ));
    await tester.tap(find.text('열기'));
    await tester.pump(const Duration(milliseconds: 400));
    expect(find.text('기록 완료'), findsOneWidget);
    expect(find.text('도전 채소를 기록했어요!'), findsOneWidget);
    expect(find.text('홈으로'), findsOneWidget);
    expect(find.text('기록 고치기'), findsOneWidget);
    await tester.tap(find.textContaining('바로가기', findRichText: true));
    await tester.pump(const Duration(seconds: 2));
    expect(find.text('도전 채소를 기록했어요!'), findsNothing);
    expect(m.tab, AppModel.challengeTab);
    await tester.pumpWidget(const SizedBox());
    m.dispose();
    await tester.pump(const Duration(seconds: 5));
  });
}
