// 첫 화면의 아이디 로그인·회원가입 시트와 내 가족의 카카오 연동 표시: 순서, 입력 검증, 처리 중 잠금, 작은 화면·큰 글자 넘침.
import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app.dart';
import 'package:mobile/app/app_model.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/core/widgets.dart';
import 'package:mobile/features/family/family_screen.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response _json(Object body, [int status = 200]) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json'});

void _view(WidgetTester tester, Size size, {double scale = 1, double keyboard = 0}) {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  tester.view.viewInsets = FakeViewPadding(bottom: keyboard);
  tester.platformDispatcher.textScaleFactorTestValue = scale;
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
}

Future<void> _pumpStart(WidgetTester tester, MockClientHandler handler) async {
  SharedPreferences.setMockInitialValues({'launch.permissionNoticeSeen': true, 'launch.coachMarksSeen': true});
  FlutterSecureStorage.setMockInitialValues({});
  await tester.pumpWidget(OneEatApp(session: await Session.create(client: MockClient(handler))));
  await tester.pumpAndSettle();
}

Future<void> _openSheet(WidgetTester tester, String label) async {
  await tester.ensureVisible(find.text(label));
  await tester.tap(find.text(label));
  await tester.pumpAndSettle();
}

Future<void> _pumpFamily(WidgetTester tester, {bool? linked}) async {
  final exp = DateTime.now().add(const Duration(minutes: 10)).millisecondsSinceEpoch;
  SharedPreferences.setMockInitialValues({'mode': 'live'});
  FlutterSecureStorage.setMockInitialValues({'oneeat_access_token': 'T1', 'oneeat_access_token_exp': '$exp'});
  final session = await Session.create(client: MockClient((req) async {
    final path = req.url.path;
    if (path.endsWith('/v1/me')) {
      return _json({'user_id': 'u', 'households': [{'household_id': 'H', 'role': 'member'}], 'kakao_linked': ?linked});
    }
    if (path.endsWith('/consents')) {
      return _json({'household_id': 'H', 'version': 1, 'service_use': true, 'allergy_sensitive_data': true, 'product_improvement': false, 'partner_display': false, 'policy_version': null});
    }
    return _json({}, 404);
  }));
  await tester.pumpWidget(MaterialApp(
      home: Scaffold(body: SessionScope(session: session, child: AppScope(model: AppModel(session), child: const FamilyScreen())))));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('카카오 버튼, 시연 모드, 회원가입·아이디 로그인 순서다', (tester) async {
    _view(tester, const Size(412, 915));
    await _pumpStart(tester, (_) async => _json({}, 404));
    final kakao = tester.getCenter(find.byType(KakaoLoginButton));
    final login = tester.getCenter(find.text('아이디로 로그인'));
    final signup = tester.getCenter(find.text('회원가입'));
    final demo = tester.getCenter(find.text('시연 모드로 둘러보기'));
    expect(kakao.dy, lessThan(demo.dy));
    expect(demo.dy, lessThan(login.dy));
    expect(login.dy, signup.dy);
    expect(signup.dx, lessThan(login.dx));
  });

  for (final signup in [false, true]) {
    testWidgets('입력이 틀리면 안내하고 요청을 보내지 않는다 (가입: $signup)', (tester) async {
      _view(tester, const Size(412, 915));
      var posts = 0;
      await _pumpStart(tester, (_) async {
        posts++;
        return _json({}, 404);
      });
      await _openSheet(tester, signup ? '회원가입' : '아이디로 로그인');
      final fields = tester.widgetList<EditableText>(find.byType(EditableText)).toList();
      expect(fields.first.autofillHints, [AutofillHints.username]);
      expect(fields.last.autofillHints, [signup ? AutofillHints.newPassword : AutofillHints.password]);
      expect(fields.first.obscureText, isFalse);
      expect(fields.last.obscureText, isTrue);
      await tester.enterText(find.byType(TextFormField).first, 'ab');
      await tester.tap(find.widgetWithText(Btn, signup ? '가입하기' : '로그인'));
      await tester.pumpAndSettle();
      expect(find.text('영문·숫자·밑줄 4~32자로 입력해 주세요.'), findsOneWidget);
      expect(find.text(signup ? '비밀번호를 12~128자로 입력해 주세요.' : '비밀번호를 확인해 주세요.'), findsOneWidget);
      await tester.tap(find.widgetWithText(Btn, '취소'));
      await tester.pumpAndSettle();
      expect(find.byType(TextFormField), findsNothing);
      expect(posts, 0);
    });
  }

  testWidgets('처리 중에는 아이디·시연 버튼을 잠그고, 거절되면 안내한 뒤 다시 연다', (tester) async {
    _view(tester, const Size(412, 915));
    final reply = Completer<http.Response>();
    final bodies = <Object?>[];
    await _pumpStart(tester, (req) {
      bodies.add(jsonDecode(req.body));
      return reply.future;
    });
    await _openSheet(tester, '아이디로 로그인');
    await tester.enterText(find.byType(TextFormField).first, ' tester01 ');
    await tester.enterText(find.byType(TextFormField).last, 'pw');
    await tester.tap(find.widgetWithText(Btn, '로그인'));
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));
    expect(find.text('로그인하고 있어요'), findsOneWidget);
    expect(find.text('아이디로 로그인'), findsNothing);
    expect(tester.widget<KakaoLoginButton>(find.byType(KakaoLoginButton)).busy, isFalse);
    expect(tester.widget<Btn>(find.widgetWithText(Btn, '시연 모드로 둘러보기')).onTap, isNull);
    reply.complete(_json({'error': {'code': 'PASSWORD_LOGIN_REJECTED', 'message': 'x'}}, 401));
    await tester.pumpAndSettle();
    expect(bodies, [{'username': 'tester01', 'password': 'pw'}]);
    expect(find.text('아이디 또는 비밀번호를 확인해 주세요.'), findsOneWidget);
    expect(tester.widget<TextButton>(find.widgetWithText(TextButton, '아이디로 로그인')).onPressed, isNotNull);
  });

  for (final scale in [1.0, 2.0]) {
    testWidgets('작은 화면에서 키보드·오류가 있어도 넘치지 않는다 (글자 $scale배)', (tester) async {
      _view(tester, const Size(320, 568), scale: scale);
      await _pumpStart(tester, (_) async => _json({}, 404));
      expect(tester.takeException(), isNull);
      for (final (label, submit) in [('아이디로 로그인', '로그인'), ('회원가입', '가입하기')]) {
        _view(tester, const Size(320, 568), scale: scale);
        await tester.pumpAndSettle();
        await _openSheet(tester, label);
        _view(tester, const Size(320, 568), scale: scale, keyboard: 260);
        await tester.pumpAndSettle();
        await tester.tap(find.widgetWithText(Btn, submit));
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        expect(tester.getBottomLeft(find.widgetWithText(Btn, submit)).dy, lessThanOrEqualTo(568 - 260));
        await tester.tap(find.widgetWithText(Btn, '취소'));
        await tester.pumpAndSettle();
      }
    });

    for (final (linked, text) in [(true, '연동됨'), (false, '연동 안 됨'), (null, '확인 안 됨')]) {
      testWidgets('카카오 연동 상태를 보여 준다: $text (글자 $scale배)', (tester) async {
        _view(tester, const Size(320, 800), scale: scale);
        await _pumpFamily(tester, linked: linked);
        await tester.scrollUntilVisible(find.text('카카오 연동'), 300);
        expect(find.text(text), findsOneWidget);
      });
    }
  }
}
