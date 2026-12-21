// 앱 시작 경험: 첫 설치 때 접근 권한 안내 → 로그인 화면, 첫 실행 때 코치마크(냉장고·도전 채소는 필수, 한 번만), 로딩 화면의 원잇 마크.
import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app.dart';
import 'package:mobile/app/app_model.dart';
import 'package:mobile/app/launch.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/core/widgets.dart';
import 'package:mobile/features/family/favorite_menus_screen.dart';
import 'package:shared_preferences/shared_preferences.dart';

Future<Session> _pumpApp(WidgetTester tester, Map<String, Object> prefs) async {
  SharedPreferences.setMockInitialValues(prefs);
  FlutterSecureStorage.setMockInitialValues({});
  tester.view.physicalSize = const Size(412, 915);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final session = await Session.create(client: MockClient((_) async => http.Response('{}', 404)));
  await tester.pumpWidget(OneEatApp(session: session));
  await tester.pumpAndSettle();
  return session;
}

void main() {
  testWidgets('홈에서 명시적으로 처음 상태로 되돌리면 시연 단골도 비워진다', (tester) async {
    DemoFavoriteMenus.reset();
    addTearDown(DemoFavoriteMenus.reset);
    final saving = DemoFavoriteMenus().save(['M01'], 0);
    await tester.pump(const Duration(milliseconds: 300));
    await saving;
    final session = await _pumpApp(tester, {
      'mode':'demo', permissionNoticeSeenKey:true,
      coachMarksSeenKey:true, coachSeenKey('demo'):true,
    });
    expect((await DemoFavoriteMenus().current()).$2,['M01']);
    // Normal logout/demo entry keeps the session-local choices.
    await session.signOut();
    session.enterDemo();
    await tester.pumpAndSettle();
    expect((await DemoFavoriteMenus().current()).$2,['M01']);
    await tester.tap(find.byWidgetPredicate((w)=>w is IconTap && w.label=='시연 시나리오'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('처음 상태로'));
    await tester.pumpAndSettle();
    final reset = await DemoFavoriteMenus().current();
    expect(reset.$1,0);
    expect(reset.$2,isEmpty);
    expect(find.byType(MainShell),findsOneWidget);
  });

  testWidgets('첫 설치의 첫 화면은 로그인 화면이고, 권한 안내는 로그인 전에 나오지 않는다', (tester) async {
    await _pumpApp(tester, {});
    expect(find.byType(StartScreen), findsOneWidget);
    expect(find.text('카카오로 시작하기'), findsOneWidget);
    expect(find.text('회원가입'), findsOneWidget);
    expect(find.text('아이디로 로그인'), findsOneWidget);
    expect(find.textContaining('앱 접근 권한 안내'), findsNothing);
  });

  testWidgets('로그인과 처음 설정을 마치고 앱에 들어가기 전에 접근 권한 안내를 한 번 보여 준다', (tester) async {
    final session = await _pumpApp(tester, {'mode': 'demo', coachMarksSeenKey: true, coachSeenKey('demo'): true});

    expect(find.textContaining('앱 접근 권한 안내'), findsOneWidget);
    expect(find.text('카메라 (선택)'), findsOneWidget);
    expect(find.text('사진 (선택)'), findsOneWidget);
    expect(find.text('마이크 (선택)'), findsOneWidget);
    // 마이크가 정식 앱 권한에 들어가므로, 음성 명령을 켤 때만 쓰고 기기 안에서 인식한다는 점을 미리 알린다(#447)
    expect(find.textContaining('음성 명령을 켤 때만 써요'), findsOneWidget);
    expect(find.textContaining('휴대폰 안에서 인식하고 저장하거나 보내지 않아요'), findsOneWidget);
    expect(find.textContaining('화면 버튼으로 조리 단계를 넘길 수 있어요'), findsOneWidget);
    expect(find.byType(MainShell), findsNothing);

    await tester.tap(find.text('확인'));
    await tester.pumpAndSettle();
    expect(find.byType(MainShell), findsOneWidget);
    expect(session.prefs.getBool(permissionNoticeSeenKey), isTrue);
  });

  testWidgets('코치마크는 가구마다 기록한다: 기기에서 예전 코치마크를 봤어도 새 코치마크는 나온다', (tester) async {
    await _pumpApp(tester, {permissionNoticeSeenKey: true, 'mode': 'demo', coachMarksSeenKey: true, coachSeenKey('other-household'): true});
    expect(find.text('1 / ${oneEatCoachSteps.length}'), findsOneWidget);
    expect(find.text(oneEatCoachSteps.first.title), findsOneWidget);
  });

  testWidgets('첫 실행 코치마크: 시연에서는 냉장고 단계를 설명만 하고, 끝까지 보면 다시 보이지 않는다', (tester) async {
    final session = await _pumpApp(tester, {permissionNoticeSeenKey: true, 'mode': 'demo'});
    final n = oneEatCoachSteps.length;

    int tab() => AppScope.read(tester.element(find.byType(CoachMarks))).tab;
    for (final (i, step) in oneEatCoachSteps.indexed) {
      expect(find.text('${i + 1} / $n'), findsOneWidget);
      // 제목이 탭 이름과 같을 수 있어(식단 분석·내 가족) 코치마크 카드 안에서만 찾는다
      expect(find.descendant(of: find.byType(CoachMarks), matching: find.text(step.title)), findsOneWidget);
      expect(find.text(step.body), findsOneWidget);
      expect(tab(), step.tab, reason: '설명하는 탭으로 화면을 옮긴다');
      expect(find.text('✓ 완료했어요'), findsNothing, reason: '이미 끝낸 단계도 완료 표시는 따로 두지 않는다');
      // 시연 냉장고 단계는 재고를 저장하지 않아 설명만, 시연 도전 채소는 이미 골라 둔 상태다.
      await tester.tap(find.text(i == n - 1 ? '시작하기' : '다음'));
      await tester.pumpAndSettle();
    }
    expect(find.text('$n / $n'), findsNothing);
    expect(session.prefs.getBool(coachSeenKey('demo')), isTrue);
    expect(find.text('오늘 저녁'), findsWidgets, reason: '끝나면 오늘 저녁 탭으로 돌아온다');
    expect(oneEatCoachSteps.map((s) => s.tab), isNot(contains(4)), reason: '내 가족 탭은 안내하지 않는다');

    // 다시 열어도 코치마크는 나오지 않는다.
    await tester.pumpWidget(const SizedBox());
    await tester.pumpWidget(OneEatApp(session: session));
    await tester.pumpAndSettle();
    expect(find.text('1 / $n'), findsNothing);
  });

  testWidgets('도전 채소 단계는 다음·건너뛰기 대신 고르러 가기와 나중에가 있고, 고르면 다음 안내로 넘어간다', (tester) async {
    SharedPreferences.setMockInitialValues({});
    final prefs = await SharedPreferences.getInstance();
    tester.view.physicalSize = const Size(412, 915);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final keys = List.generate(5, (_) => GlobalKey());
    final stock = ValueNotifier(false);
    var acted = 0;
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: Stack(children: [
          Align(alignment: Alignment.bottomCenter, child: Row(children: [for (final k in keys) Expanded(key: k, child: const SizedBox(height: 50))])),
          CoachMarks(
            targets: keys,
            steps: oneEatCoachSteps,
            prefs: prefs,
            onDone: () {},
            watch: stock,
            isDone: (s) => oneEatCoachSteps.indexOf(s) == coachChallengeStep ? stock.value : true,
            canAct: (s) => true,
            onAction: (s) => acted++,
          ),
        ]),
      ),
    ));
    await tester.pumpAndSettle();
    // 하단 탭 순서: 1 오늘 저녁 → 2 냉장고(안내만, 필수 아님) → 3 도전 채소(바로 고르거나 나중에)
    expect(find.text('오늘 저녁 추천'), findsOneWidget);
    await tester.tap(find.text('다음'));
    await tester.pumpAndSettle();
    expect(find.text('냉장고 재료 등록'), findsOneWidget);
    expect(find.text('다음'), findsOneWidget);
    await tester.tap(find.text('다음'));
    await tester.pumpAndSettle();
    // 도전 채소: 카드 안에서 고르지 않고 도전 달력 탭으로 안내한다. 다음·건너뛰기 대신 '나중에 고를게요'로 미룰 수 있다(지훈님 결정)
    expect(find.text('3 / ${oneEatCoachSteps.length}'), findsOneWidget);
    expect(find.text('건너뛰기'), findsNothing);
    expect(find.text('다음'), findsNothing);
    expect(find.text('나중에 고를게요'), findsOneWidget);
    expect(find.textContaining('[필수]'), findsNothing);
    await tester.tap(find.text('도전 채소 고르러 가기'));
    await tester.pumpAndSettle();
    expect(acted, 1, reason: '도전 달력 탭으로 옮긴다');
    // 탭에서 고르는 동안에는 화면을 가리지 않고 위쪽 띠만 보인다
    expect(find.text('아래 목록에서 채소를 하나 골라 주세요(검색도 돼요)'), findsOneWidget);
    expect(find.text('3 / ${oneEatCoachSteps.length}'), findsNothing);
    stock.value = true; // 도전 달력 탭에서 채소를 골라 저장함
    await tester.pumpAndSettle();
    expect(find.text('4 / ${oneEatCoachSteps.length}'), findsOneWidget);
    expect(find.text('도전 달력 기록'), findsOneWidget);
  });

  testWidgets('도전 채소 단계는 버튼만 비춰 안내한다: 고르기 버튼 → 채소 고르기 → 시작 버튼 → 다음 안내', (tester) async {
    SharedPreferences.setMockInitialValues({});
    final prefs = await SharedPreferences.getInstance();
    tester.view.physicalSize = const Size(412, 915);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final keys = List.generate(5, (_) => GlobalKey());
    final pick = GlobalKey();
    final start = GlobalKey();
    final draft = ValueNotifier(false); // 채소를 골랐는지
    final chosen = ValueNotifier(false); // 도전을 저장했는지
    var pressed = 0, started = 0;
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: Stack(children: [
          Align(
            alignment: const Alignment(0, -0.5),
            child: KeyedSubtree(key: pick, child: ElevatedButton(onPressed: () => pressed++, child: const Text('도전할 채소 고르기'))),
          ),
          Align(
            alignment: const Alignment(0, 0.1),
            child: TextButton(onPressed: () => draft.value = true, child: const Text('브로콜리')),
          ),
          Align(
            alignment: const Alignment(0, 0.7),
            child: KeyedSubtree(
              key: start,
              child: ElevatedButton(
                onPressed: () {
                  started++;
                  chosen.value = true;
                },
                child: const Text('브로콜리로 2주 도전 시작하기'),
              ),
            ),
          ),
          Align(alignment: Alignment.bottomCenter, child: Row(children: [for (final k in keys) Expanded(key: k, child: const SizedBox(height: 50))])),
          CoachMarks(
            targets: keys,
            steps: oneEatCoachSteps,
            prefs: prefs,
            onDone: () {},
            watch: Listenable.merge([draft, chosen]),
            isDone: (s) => oneEatCoachSteps.indexOf(s) == coachChallengeStep ? chosen.value : true,
            canAct: (s) => true,
            onAction: (s) {},
            spot: (s) => oneEatCoachSteps.indexOf(s) != coachChallengeStep
                ? null
                : draft.value
                    ? (start, '밝게 표시된 버튼을 눌러 등록을 마쳐 주세요!')
                    : (pick, '아이 도전 채소를 등록하세요!'),
          ),
        ]),
      ),
    ));
    await tester.pumpAndSettle();
    for (var i = 0; i < coachChallengeStep; i++) {
      await tester.tap(find.text('다음'));
      await tester.pumpAndSettle();
    }
    // ① 도전 달력: '도전할 채소 고르기' 버튼만 비춘다
    expect(find.text('3 / ${oneEatCoachSteps.length}'), findsOneWidget);
    expect(find.text('아이 도전 채소를 등록하세요!'), findsOneWidget);
    expect(find.text('도전 채소 고르러 가기'), findsNothing, reason: '비춘 버튼을 직접 누른다');
    expect(find.text('다음'), findsNothing);
    expect(find.text('건너뛰기'), findsNothing);
    expect(find.text('나중에 고를게요'), findsOneWidget, reason: '버튼을 비출 때도 미룰 수 있다');
    // 비춘 곳 밖(다른 버튼)은 눌러도 반응하지 않는다
    await tester.tap(find.text('브로콜리 '.trim()), warnIfMissed: false);
    await tester.pumpAndSettle();
    expect(draft.value, isFalse);
    // ② 비춘 버튼을 누르면 그 버튼이 동작하고, 위쪽 안내 띠만 남아 화면에서 채소를 고른다
    await tester.tap(find.text('도전할 채소 고르기'));
    await tester.pumpAndSettle();
    expect(pressed, 1);
    expect(find.text('3 / ${oneEatCoachSteps.length}'), findsNothing);
    expect(find.text('아래 목록에서 채소를 하나 골라 주세요(검색도 돼요)'), findsOneWidget);
    await tester.tap(find.text('브로콜리'));
    await tester.pumpAndSettle();
    // ③ 채소를 고르면 '도전 시작하기' 버튼을 비춘다
    expect(find.text('3 / ${oneEatCoachSteps.length}'), findsOneWidget);
    expect(find.text('밝게 표시된 버튼을 눌러 등록을 마쳐 주세요!'), findsOneWidget);
    expect(find.text('다른 채소 고르기'), findsOneWidget);
    // ④ 시작 버튼을 누르면 저장되고 다음 안내로 넘어간다
    await tester.tap(find.text('브로콜리로 2주 도전 시작하기'));
    await tester.pumpAndSettle();
    expect(started, 1);
    expect(find.text('4 / ${oneEatCoachSteps.length}'), findsOneWidget);
  });

  testWidgets("도전 채소는 '나중에 고를게요'로 미룰 수 있고, 도전 달력에서 고르면 된다고 알린다(#463·#477 지훈님 결정)", (tester) async {
    SharedPreferences.setMockInitialValues({});
    final prefs = await SharedPreferences.getInstance();
    tester.view.physicalSize = const Size(412, 915);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final keys = List.generate(5, (_) => GlobalKey());
    final picked = ValueNotifier(false);
    await tester.pumpWidget(MaterialApp(
      home: ToastHost(
        child: Scaffold(
          body: Stack(children: [
            Align(alignment: Alignment.bottomCenter, child: Row(children: [for (final k in keys) Expanded(key: k, child: const SizedBox(height: 50))])),
            CoachMarks(
              targets: keys,
              steps: oneEatCoachSteps,
              prefs: prefs,
              onDone: () {},
              watch: picked,
              isDone: (s) => oneEatCoachSteps.indexOf(s) == coachChallengeStep ? picked.value : true,
              canAct: (s) => true,
              onAction: (s) {},
            ),
          ]),
        ),
      ),
    ));
    await tester.pumpAndSettle();
    await tester.tap(find.text('다음'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('다음'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('나중에 고를게요'));
    await tester.pump();
    expect(find.text(coachChallengeLaterNote), findsOneWidget);
    await tester.pumpAndSettle();
    expect(picked.value, isFalse, reason: '고르지 않고 넘어간다');
    expect(find.text('4 / ${oneEatCoachSteps.length}'), findsOneWidget);
    expect(find.text('도전 달력 기록'), findsOneWidget);
    await tester.pump(const Duration(seconds: 3)); // 토스트 타이머 정리
  });

  testWidgets("도전 채소를 고를 수 없으면(알레르기 '모름' 등) 빈 화면 대신 이유를 보이고 '다음'으로 넘어간다", (tester) async {
    SharedPreferences.setMockInitialValues({});
    final prefs = await SharedPreferences.getInstance();
    tester.view.physicalSize = const Size(412, 915);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final keys = List.generate(5, (_) => GlobalKey());
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: Stack(children: [
          Align(alignment: Alignment.bottomCenter, child: Row(children: [for (final k in keys) Expanded(key: k, child: const SizedBox(height: 50))])),
          CoachMarks(
            targets: keys,
            steps: oneEatCoachSteps,
            prefs: prefs,
            onDone: () {},
            isDone: (s) => oneEatCoachSteps.indexOf(s) == coachChallengeStep ? false : true,
            canAct: (s) => false,
            onAction: (s) {},
            content: (s) => oneEatCoachSteps.indexOf(s) == coachChallengeStep ? const Text('알레르기를 정한 뒤 골라 주세요') : null,
          ),
        ]),
      ),
    ));
    await tester.pumpAndSettle();
    await tester.tap(find.text('다음'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('다음'));
    await tester.pumpAndSettle();
    expect(find.text('3 / ${oneEatCoachSteps.length}'), findsOneWidget);
    expect(find.text('알레르기를 정한 뒤 골라 주세요'), findsOneWidget);
    await tester.tap(find.text('다음'));
    await tester.pumpAndSettle();
    expect(find.text('4 / ${oneEatCoachSteps.length}'), findsOneWidget);
  });

  testWidgets('로딩 화면에 발표 문구와 원잇 마크·이름을 빨간 바탕 위에 보여 준다', (tester) async {
    await tester.pumpWidget(const SplashApp());
    final image = tester.widget<Image>(find.byType(Image));
    expect((image.image as AssetImage).assetName, oneEatLogoTileAsset);
    expect(find.text('원잇'), findsOneWidget);
    expect(find.text(oneEatSplashTagline), findsOneWidget);
    final scaffold = tester.widget<Scaffold>(
      find.descendant(of: find.byType(OneEatSplash), matching: find.byType(Scaffold)),
    );
    expect(scaffold.backgroundColor, oneEatSplashRed);
  });

  for (final scale in [1.0, 2.0]) {
    testWidgets('작은 화면에서 로딩 문구와 코치마크 버튼이 넘치지 않는다 (글자 $scale배)', (tester) async {
      SharedPreferences.setMockInitialValues({});
      final prefs = await SharedPreferences.getInstance();
      tester.view.physicalSize = const Size(320, 568);
      tester.view.devicePixelRatio = 1;
      tester.platformDispatcher.textScaleFactorTestValue = scale;
      addTearDown(tester.view.reset);
      addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);

      await tester.pumpWidget(const SplashApp());
      await tester.pump();
      expect(tester.takeException(), isNull);
      expect(find.text(oneEatSplashTagline), findsOneWidget);

      // 하단 탭 5개만 있는 작은 화면에 코치마크를 띄운다(홈 화면 내용과 무관하게 코치마크만 본다).
      final keys = List.generate(5, (_) => GlobalKey());
      var done = false;
      await tester.pumpWidget(MaterialApp(
        home: Stack(children: [
          Scaffold(
            bottomNavigationBar: SizedBox(
              height: 64,
              child: Row(children: [for (final k in keys) Expanded(key: k, child: const SizedBox.expand())]),
            ),
          ),
          // 필수 단계(도전 채소)는 이미 끝낸 상태로 두고 버튼 줄만 본다
          CoachMarks(targets: keys, steps: oneEatCoachSteps, prefs: prefs, onDone: () => done = true, isDone: (_) => true),
        ]),
      ));
      await tester.pumpAndSettle();
      for (var i = 0; i < oneEatCoachSteps.length; i++) {
        expect(tester.takeException(), isNull);
        expect(find.text(oneEatCoachSteps[i].body), findsOneWidget);
        final next = find.text(i == oneEatCoachSteps.length - 1 ? '시작하기' : '다음');
        expect(tester.getBottomRight(next).dy, lessThanOrEqualTo(568));
        await tester.tap(next);
        await tester.pumpAndSettle();
      }
      expect(done, isTrue);
    });
  }
}
