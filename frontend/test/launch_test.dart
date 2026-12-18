// 앱 시작 경험: 첫 설치 때 접근 권한 안내 → 로그인 화면, 첫 실행 때 코치마크(냉장고·도전 채소는 필수, 한 번만), 로딩 화면의 원잇 마크.
import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app.dart';
import 'package:mobile/app/launch.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/core/widgets.dart';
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
  testWidgets('첫 설치 때는 로그인 전에 접근 권한 안내를 보여 주고, 확인하면 로그인 화면으로 간다', (tester) async {
    final session = await _pumpApp(tester, {});

    expect(find.textContaining('앱 접근 권한 안내'), findsOneWidget);
    expect(find.text('카메라 (선택)'), findsOneWidget);
    expect(find.text('사진 (선택)'), findsOneWidget);
    expect(find.text('마이크 (선택)'), findsOneWidget);
    // 마이크가 정식 앱 권한에 들어가므로, 음성 명령을 켤 때만 쓰고 기기 안에서 인식한다는 점을 미리 알린다(#447)
    expect(find.textContaining('음성 명령을 켤 때만 써요'), findsOneWidget);
    expect(find.textContaining('휴대폰 안에서 인식하고 저장하거나 보내지 않아요'), findsOneWidget);
    expect(find.textContaining('화면 버튼으로 조리 단계를 넘길 수 있어요'), findsOneWidget);
    expect(find.byType(StartScreen), findsNothing);

    await tester.tap(find.text('확인'));
    await tester.pumpAndSettle();
    expect(find.byType(StartScreen), findsOneWidget);
    expect(session.prefs.getBool(permissionNoticeSeenKey), isTrue);
  });

  testWidgets('안내를 이미 봤으면 바로 로그인 화면을 보여 준다', (tester) async {
    await _pumpApp(tester, {permissionNoticeSeenKey: true});
    expect(find.textContaining('앱 접근 권한 안내'), findsNothing);
    expect(find.byType(StartScreen), findsOneWidget);
  });

  testWidgets('코치마크는 가구마다 기록한다: 기기에서 예전 코치마크를 봤어도 새 코치마크는 나온다', (tester) async {
    await _pumpApp(tester, {permissionNoticeSeenKey: true, 'mode': 'demo', coachMarksSeenKey: true, coachSeenKey('other-household'): true});
    expect(find.text('1 / ${oneEatCoachSteps.length}'), findsOneWidget);
    expect(find.text(oneEatCoachSteps.first.title), findsOneWidget);
  });

  testWidgets('첫 실행 코치마크: 시연에서는 냉장고 단계를 설명만 하고, 끝까지 보면 다시 보이지 않는다', (tester) async {
    final session = await _pumpApp(tester, {permissionNoticeSeenKey: true, 'mode': 'demo'});
    final n = oneEatCoachSteps.length;

    for (final (i, step) in oneEatCoachSteps.indexed) {
      expect(find.text('${i + 1} / $n'), findsOneWidget);
      expect(find.text(step.title), findsOneWidget);
      expect(find.text(step.body), findsOneWidget);
      // 시연 냉장고 단계는 재고를 저장하지 않아 설명만, 시연 도전 채소는 이미 골라 둔 상태다.
      await tester.tap(find.text(i == n - 1 ? '시작하기' : '다음'));
      await tester.pumpAndSettle();
    }
    expect(find.text('$n / $n'), findsNothing);
    expect(session.prefs.getBool(coachSeenKey('demo')), isTrue);

    // 다시 열어도 코치마크는 나오지 않는다.
    await tester.pumpWidget(const SizedBox());
    await tester.pumpWidget(OneEatApp(session: session));
    await tester.pumpAndSettle();
    expect(find.text('1 / $n'), findsNothing);
  });

  testWidgets('도전 채소 단계는 고르면 다음 안내로 넘어가고, 고르기 전에는 다음·건너뛰기가 없다', (tester) async {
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
            content: (s) => s.required ? const Text('채소 고르기 칸') : null,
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
    // 도전 채소: 카드 안에서 바로 고르거나 '나중에 고를게요'로 미룬다. 다음·건너뛰기는 없다(위쪽 띠 말풍선도 없다)
    expect(find.text('3 / ${oneEatCoachSteps.length}'), findsOneWidget);
    expect(find.text('채소 고르기 칸'), findsOneWidget);
    expect(find.text('건너뛰기'), findsNothing);
    expect(find.text('다음'), findsNothing);
    expect(find.text('나중에 고를게요'), findsOneWidget);
    stock.value = true; // 카드 안에서 도전 채소를 고름
    await tester.pumpAndSettle();
    expect(acted, 0);
    expect(find.text('4 / ${oneEatCoachSteps.length}'), findsOneWidget);
    expect(find.text('도전 달력 기록'), findsOneWidget);
    expect(find.text('채소 고르기 칸'), findsNothing);
  });

  testWidgets("도전 채소는 '나중에 고를게요'로 미룰 수 있고, 도전 달력에서 고르면 된다고 알린다(#463 지훈님 결정)", (tester) async {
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
              content: (s) => s.required ? const Text('채소 고르기 칸') : null,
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
    expect(find.text('채소 고르기 칸'), findsOneWidget);
    await tester.tap(find.text('나중에 고를게요'));
    await tester.pump();
    expect(find.text(coachChallengeLaterNote), findsOneWidget);
    await tester.pumpAndSettle();
    expect(picked.value, isFalse, reason: '고르지 않고 넘어간다');
    expect(find.text('4 / ${oneEatCoachSteps.length}'), findsOneWidget);
    expect(find.text('도전 달력 기록'), findsOneWidget);
    await tester.pump(const Duration(seconds: 3)); // 토스트 타이머 정리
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
