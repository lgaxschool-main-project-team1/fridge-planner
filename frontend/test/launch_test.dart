// 앱 시작 경험: 첫 설치 때 접근 권한 안내 → 로그인 화면, 첫 실행 때 하단 탭 코치마크 5단계(한 번만), 로딩 화면의 원잇 마크.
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

  testWidgets('첫 실행 때 하단 탭 코치마크 5단계를 보여 주고, 끝내면 다시 보이지 않는다', (tester) async {
    final session = await _pumpApp(tester, {permissionNoticeSeenKey: true, 'mode': 'demo'});

    for (final (i, step) in oneEatCoachSteps.indexed) {
      expect(find.text('${i + 1} / 5'), findsOneWidget);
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

  testWidgets('로딩 화면에 \'우리 아이 편식 솔루션\'과 원잇 마크·이름을 빨간 바탕 위에 보여 준다', (tester) async {
    await tester.pumpWidget(const SplashApp());
    final image = tester.widget<Image>(find.byType(Image));
    expect((image.image as AssetImage).assetName, oneEatLogoTileAsset);
    expect(find.text('원잇'), findsOneWidget);
    expect(find.text('우리 아이 편식 솔루션'), findsOneWidget);
    final scaffold = tester.widget<Scaffold>(
      find.descendant(of: find.byType(OneEatSplash), matching: find.byType(Scaffold)),
    );
    expect(scaffold.backgroundColor, oneEatSplashRed);
  });
}
