// 앱 시작 경험: 첫 설치 때 접근 권한 안내 → 로그인 화면, 첫 실행 때 원잇 흐름 코치마크 5단계(한 번만), 로딩 화면의 원잇 마크.
import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app.dart';
import 'package:mobile/app/launch.dart';
import 'package:mobile/app/session.dart';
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

  testWidgets('첫 실행 때 원잇 흐름 코치마크 5단계를 보여 주고, 끝내면 다시 보이지 않는다', (tester) async {
    final session = await _pumpApp(tester, {permissionNoticeSeenKey: true, 'mode': 'demo'});

    for (final (i, step) in oneEatCoachSteps.indexed) {
      expect(find.text('${i + 1} / 5'), findsOneWidget);
      expect(find.text(step.title), findsOneWidget);
      expect(find.text(step.body), findsOneWidget);
      await tester.tap(find.text(i == 4 ? '시작하기' : '다음'));
      await tester.pumpAndSettle();
    }
    expect(find.text('5 / 5'), findsNothing);
    expect(session.prefs.getBool(coachMarksSeenKey), isTrue);

    // 다시 열어도 코치마크는 나오지 않는다.
    await tester.pumpWidget(const SizedBox());
    await tester.pumpWidget(OneEatApp(session: session));
    await tester.pumpAndSettle();
    expect(find.text('1 / 5'), findsNothing);
  });

  testWidgets('코치마크는 건너뛰기로 바로 끝낼 수 있다', (tester) async {
    final session = await _pumpApp(tester, {permissionNoticeSeenKey: true, 'mode': 'demo'});
    expect(find.text('1 / 5'), findsOneWidget);
    await tester.tap(find.text('건너뛰기'));
    await tester.pumpAndSettle();
    expect(find.text('1 / 5'), findsNothing);
    expect(session.prefs.getBool(coachMarksSeenKey), isTrue);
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
          CoachMarks(targets: keys, steps: oneEatCoachSteps, prefs: prefs, onDone: () => done = true),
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
