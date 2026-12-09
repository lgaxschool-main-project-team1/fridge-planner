// PR 303 후속 리뷰(R6): 실연동 화면 표시 회귀 테스트(모의 API 세션)
// 1) 도전 화면 도장 수는 서버 기록을 받기 전·첫 조회 실패 때 0이 아니라 '–'로 보여 준다(홈 카드와 같음).
// 2) 월간 리포트 미리 보기(시연 데이터)에서 가족 아바타를 눌러도 실연동 주간 균형의 아이 선택은 바뀌지 않는다.
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app_model.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/features/analysis/analysis_screen.dart';
import 'package:mobile/features/challenge/challenge_screen.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response _json(Object body, [int status = 200]) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json'});

/// 아이 두 명(하늘 k1·바다 k2)인 부모 실연동 세션. 접시 달력 조회는 404(받지 못함).
Future<AppModel> _model(List<String> balanceAsked) async {
  final exp = DateTime.now().add(const Duration(minutes: 10)).millisecondsSinceEpoch;
  SharedPreferences.setMockInitialValues({'mode': 'live'});
  FlutterSecureStorage.setMockInitialValues({'oneeat_access_token': 'T1', 'oneeat_access_token_exp': '$exp'});
  final s = await Session.create(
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
            {'member_id': 'k2', 'kind': 'child', 'nickname': '바다', 'age': 7, 'affiliation': 'elementary'},
          ],
          'adult_count': 1,
          'child_count': 2,
          'adult_goal': null,
          'allergies': [],
        });
      }
      if (path.endsWith('/challenge')) {
        return _json({
          'current': {'vegetable': '브로콜리', 'start_date': '2026-11-30', 'previous_vegetables': <String>[], 'version': 3},
          'version': 3,
          'challenge_status': {'status': 'keep', 'vegetable': '브로콜리', 'menu_id': 'C001'},
          'options': {'status': 'ok', 'total': 0, 'items': <Object>[], 'next_offset': null, 'hidden': <String>[]},
        });
      }
      if (path.endsWith('/weekly-balance')) {
        final child = req.url.queryParameters['child_id']!;
        final ws = req.url.queryParameters['week_start']!;
        balanceAsked.add(child);
        return _json({'child_id': child, 'start_date': ws, 'end_date': ws, 'as_of': ws, 'message': '$child 주간 안내'});
      }
      if (path.endsWith('/dinner-plans')) return _json({'items': <Object>[], 'next_cursor': null});
      return _json({}, 404);
    }),
  );
  return AppModel(s);
}

Future<void> _pump(WidgetTester tester, AppModel m, Widget screen) async {
  tester.view.physicalSize = const Size(1200, 5000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(home: Scaffold(body: AppScope(model: m, child: screen))));
  await tester.pump(const Duration(milliseconds: 50));
  await tester.pump(const Duration(milliseconds: 50));
}

void main() {
  testWidgets('도전 화면은 서버 접시 달력을 받기 전에는 도장 수를 0으로 단정하지 않는다', (tester) async {
    final m = await _model([]);
    addTearDown(m.dispose);
    await _pump(tester, m, const ChallengeScreen());

    expect(m.challenge.active, isTrue);
    expect(find.textContaining('– / ', findRichText: true), findsOneWidget);
    expect(find.textContaining('0 / ', findRichText: true), findsNothing);
  });

  testWidgets('미리 보기에서 엄마를 눌러도 주간 균형은 고른 아이(둘째)를 그대로 보여 준다', (tester) async {
    final asked = <String>[];
    final m = await _model(asked);
    addTearDown(m.dispose);
    await _pump(tester, m, const AnalysisScreen());
    expect(find.text('k1 주간 안내'), findsOneWidget);

    await tester.tap(find.text('바다'));
    await tester.pump(const Duration(milliseconds: 50));
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.text('k2 주간 안내'), findsOneWidget);

    await tester.tap(find.text('시연 데이터로 미리 보기'));
    await tester.pump(const Duration(milliseconds: 50));
    await tester.tap(find.text('엄마'));
    await tester.pump(const Duration(milliseconds: 50));
    m.setTab(m.tab); // 다른 이유로 화면 전체가 다시 그려져도
    await tester.pump(const Duration(milliseconds: 50));
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.text('k2 주간 안내'), findsOneWidget);
    expect(find.text('k1 주간 안내'), findsNothing);
    expect(asked, ['k1', 'k2']);
  });
}
