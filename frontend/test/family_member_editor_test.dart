// 내 가족 › 정보 수정: 사진(이 휴대폰에만), 학교/기관(급식 연결), 도전 채소(가족 공통), 가입 때와 같은 알레르기 입력.
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app_model.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/core/art.dart';
import 'package:mobile/core/widgets.dart';
import 'package:mobile/features/family/family_screen.dart';
import 'package:mobile/features/family/member_photo.dart';
import 'package:mobile/features/lunch/school_meal_screens.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response _json(Object body, [int status = 200]) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json'});

Future<Session> _session() async {
  final exp = DateTime.now().add(const Duration(minutes: 10)).millisecondsSinceEpoch;
  SharedPreferences.setMockInitialValues({'mode': 'live'});
  FlutterSecureStorage.setMockInitialValues({'oneeat_access_token': 'T1', 'oneeat_access_token_exp': '$exp'});
  return Session.create(
    client: MockClient((req) async {
      final path = req.url.path;
      if (path.endsWith('/v1/me')) {
        return _json({
          'user_id': 'u',
          'households': [
            {'household_id': 'H', 'role': 'parent'}
          ]
        });
      }
      if (path.endsWith('/consents')) {
        return _json({
          'household_id': 'H',
          'version': 3,
          'service_use': true,
          'allergy_sensitive_data': true,
          'product_improvement': false,
          'partner_display': false,
          'policy_version': '2026-12-01',
        });
      }
      if (path.endsWith('/profile')) {
        return _json({
          'household_id': 'H',
          'version': 1,
          'members': [
            {'member_id': 'k1', 'kind': 'child', 'nickname': '하늘', 'age': 6, 'affiliation': 'kindergarten'},
          ],
          'adult_count': 1,
          'child_count': 1,
          'adult_goal': null,
          'allergies': [
            {'member_id': 'k1', 'status': 'present', 'ingredients': ['토마토']},
          ],
        });
      }
      return _json({}, 404);
    }),
  );
}

void main() {
  testWidgets('아이 정보 수정: 사진 등록·학교/기관·도전 채소(가족 공통)·가입 때와 같은 알레르기 입력이 있다', (tester) async {
    final m = AppModel(await _session());
    addTearDown(m.dispose);
    tester.view.physicalSize = const Size(1200, 6000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(
      builder: (context, child) => ToastHost(child: child!),
      home: Scaffold(body: AppScope(model: m, child: const FamilyScreen())),
    ));
    await tester.pumpAndSettle();
    await tester.tap(find.text('정보 수정'));
    await tester.pumpAndSettle();

    // 얼굴 사진 등록은 발표 빌드에서 숨긴다(#487 R5 결정)
    expect(find.bySemanticsLabel('사진 등록'), findsNothing);
    expect(find.textContaining('이 휴대폰에만 저장해요'), findsNothing);
    expect(find.text('학교 / 기관'), findsOneWidget);
    expect(find.text('도전 채소 · 가족 공통'), findsOneWidget);
    expect(find.text('알레르기 부모만 수정할 수 있어요'), findsOneWidget);
    expect(find.text('아직 몰라요'), findsOneWidget);
    expect(find.text('저장해 둔 재료'), findsOneWidget, reason: '저장된 알레르기(토마토)를 맨 위에 보인다');
    expect(find.text('토마토'), findsOneWidget);

    await tester.tap(find.text('학교 / 기관'));
    await tester.pumpAndSettle();
    expect(find.byType(MealSourceScreen), findsOneWidget, reason: '아이별 급식 연결 화면에서 학교·기관을 바꾼다');
  });

  testWidgets('사진 기능을 끄면 저장된 사진이 있어도 기본 그림을 보여 준다', (tester) async {
    MemberPhotos.instance.debugSet('k1', '/no/such/face.png');
    addTearDown(() => MemberPhotos.instance.debugSet('k1', null));
    await tester.pumpWidget(const MaterialApp(home: Scaffold(body: MemberFace(memberId: 'k1', kind: 'kid'))));
    expect(find.byType(Avatar), findsOneWidget);
    expect(find.byWidgetPredicate((w) => w is Image && w.image is FileImage), findsNothing);
  });

  testWidgets('사진 기능을 켜면 등록한 사진은 동그랗게, 없으면 기본 그림을 보여 준다', (tester) async {
    memberPhotoEnabled = true;
    addTearDown(() => memberPhotoEnabled = false);
    final dir = Directory.systemTemp.createTempSync('face');
    addTearDown(() => dir.deleteSync(recursive: true));
    final f = File('${dir.path}/k1.png')..writeAsBytesSync(base64Decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='));
    MemberPhotos.instance.debugSet('k1', null);
    await tester.pumpWidget(const MaterialApp(home: Scaffold(body: MemberFace(memberId: 'k1', kind: 'kid'))));
    expect(find.byType(Avatar), findsOneWidget);
    MemberPhotos.instance.debugSet('k1', f.path);
    await tester.pump();
    expect(find.byType(Avatar), findsNothing);
    expect(find.byType(ClipOval), findsOneWidget);
    MemberPhotos.instance.debugSet('k1', null);
    await tester.pump();
    expect(find.byType(Avatar), findsOneWidget);
  });

  test('로그아웃·계정 전환: 이 휴대폰에 둔 가족 사진 경로를 모두 지운다', () async {
    SharedPreferences.setMockInitialValues({'member_photo:k1': '/x/k1.jpg', 'member_photo:k2': '/x/k2.jpg', 'mode': 'live'});
    MemberPhotos.instance.debugSet('k1', '/x/k1.jpg');
    await MemberPhotos.instance.clearAll();
    expect(MemberPhotos.instance.pathOf('k1'), isNull);
    final p = await SharedPreferences.getInstance();
    expect(p.getKeys().where((k) => k.startsWith('member_photo:')), isEmpty);
    expect(p.getString('mode'), 'live', reason: '다른 설정은 건드리지 않는다');
  });
}
