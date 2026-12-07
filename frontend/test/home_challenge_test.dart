// PR 267 R2 리뷰: 홈 화면의 도전 표시 회귀 테스트(모의 API 실연동 세션).
// 1) 서버가 앱 기본 8종 밖의 채소(미나리)를 돌려줘도 홈 배지·아이별 카드가 깨지지 않는다.
// 2) GET /challenge가 저녁 작업 복원보다 늦게 끝나도 '오늘은 도전 쉬기'가 나타난다.
import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app_model.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/features/today/today_screen.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response _json(Object body, [int status = 200]) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json'});

Map<String, Object?> _challenge(String vegetable) => {
      'current': {'vegetable': vegetable, 'start_date': '2026-11-30', 'previous_vegetables': <String>[], 'version': 3},
      'version': 3,
      'challenge_status': {'status': 'keep', 'vegetable': vegetable, 'menu_id': 'C001'},
      'options': {'status': 'ok', 'total': 0, 'items': <Object>[], 'next_offset': null, 'hidden': <String>[]},
    };

/// 저장된 토큰으로 복원한 부모 실연동 세션. [challengeGate]가 있으면 도전 조회 응답을 그때까지 붙잡는다.
Future<Session> _liveSession({required String vegetable, Completer<void>? challengeGate}) async {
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
          'version': 1,
          'service_use': true,
          'allergy_sensitive_data': true,
          'product_improvement': false,
          'partner_display': false,
          'policy_version': null,
        });
      }
      if (path.endsWith('/profile')) {
        return _json({
          'household_id': 'H',
          'version': 1,
          'members': [
            {'member_id': 'k1', 'kind': 'child', 'nickname': '하늘', 'age': 5, 'affiliation': 'kindergarten'},
          ],
          'adult_count': 1,
          'child_count': 1,
          'adult_goal': null,
          'allergies': [],
        });
      }
      if (path.endsWith('/challenge')) {
        if (challengeGate != null) await challengeGate.future;
        return _json(_challenge(vegetable));
      }
      if (path.endsWith('/dinner-plans')) return _json({'items': <Object>[], 'next_cursor': null});
      return _json({}, 404);
    }),
  );
}

Future<void> _pumpHome(WidgetTester tester, AppModel m) async {
  // 홈 맨 아래 '한 입 도전'까지 한 화면에 그려지도록 세로를 넉넉히 둔다.
  tester.view.physicalSize = const Size(1200, 5000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(home: Scaffold(body: AppScope(model: m, child: const TodayScreen()))));
  await tester.pump(const Duration(milliseconds: 50));
}

void main() {
  testWidgets('서버가 기본 8종 밖 채소(미나리)를 돌려줘도 홈 배지와 아이별 도전 카드가 보인다', (tester) async {
    final s = await _liveSession(vegetable: '미나리');
    final m = AppModel(s);
    addTearDown(m.dispose);
    await _pumpHome(tester, m);

    expect(tester.takeException(), isNull);
    expect(m.challenge.vegId, '미나리');
    expect(find.text('🥬 미나리 · 가구 공통'), findsOneWidget); // 섹션 제목 옆 배지
    expect(find.text('미나리'), findsOneWidget); // 아이별 도전 카드
    expect(find.text('하늘'), findsWidgets);
  });

  testWidgets('도전 조회가 저녁 복원보다 늦게 끝나도 홈에 "오늘은 도전 쉬기"가 나타난다', (tester) async {
    final gate = Completer<void>();
    final s = await _liveSession(vegetable: '브로콜리', challengeGate: gate);
    final m = AppModel(s);
    addTearDown(m.dispose);
    var notified = 0;
    m.addListener(() => notified++);
    await _pumpHome(tester, m);

    // 저녁 복원은 끝났고(오늘 계획 없음) 도전 조회는 아직 대기 중
    expect(m.dinner.snap, isNull);
    expect(m.challenge.challengeStatus, isNull);
    expect(find.text('오늘은 도전 쉬기'), findsNothing);

    final before = notified;
    gate.complete();
    await tester.pump(const Duration(milliseconds: 50));

    expect(m.challenge.challengeStatus, 'keep');
    expect(notified, greaterThan(before)); // 도전 상태 변경이 홈 구독자(AppModel)에게 전달된다
    expect(find.text('오늘은 도전 쉬기'), findsOneWidget);
    expect(find.text('🥦 브로콜리 · 가구 공통'), findsOneWidget);
  });
}
