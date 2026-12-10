// #309 R2 확인: 홈 화면에서 아이 몫 안내(child_tip)가 말줄임으로 잘리지 않고 승인 화면과 같은 문장으로 끝까지 보인다.
// 휴대전화 너비(412 논리 픽셀)에서 C001·C009의 분리 안내를 확인한다. 안내가 없으면(null) 홈 후보 줄은 식품군을 한 줄로 보여 준다.
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app_model.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/features/today/today_screen.dart';
import 'package:shared_preferences/shared_preferences.dart';

// backend/app/planning/data/combos.json의 split.instruction(menu_tools._child_tip이 child_tip으로 보낸다)
const _c001 = '간장 양념까지 한 상태에서 아이 몫을 먼저 덜어 낸다';
const _c009 = '구운 고기에서 아이 몫(꼬치 없는 조각)을 덜어 낸다';

http.Response _json(Object body, [int status = 200]) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json'});

String _kstToday() {
  final k = DateTime.now().toUtc().add(const Duration(hours: 9));
  return '${k.year}-${k.month.toString().padLeft(2, '0')}-${k.day.toString().padLeft(2, '0')}';
}

/// 부모 실연동 세션. [savedJob]이 있으면 오늘 저녁 작업으로 복원하고, [plan]이 있으면 오늘 승인된 계획으로 보여 준다.
Future<Session> _session({String? savedJob, Map<String, Object?>? plan}) async {
  final exp = DateTime.now().add(const Duration(minutes: 10)).millisecondsSinceEpoch;
  SharedPreferences.setMockInitialValues({
    'mode': 'live',
    'dinnerJob:H:${_kstToday()}': ?savedJob,
  });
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
      if (path.endsWith('/jobs/a1')) {
        return _json({
          'job_id': 'a1',
          'graph': 'dinner_plan',
          'status': 'needs_input',
          'version': 2,
          'pending_input': {
            'type': 'choose_menu',
            'options': [
              {'candidate_id': 'c1', 'name': '닭고기 채소볶음', 'is_new': false, 'child_tip': _c001, 'main_food_group': '단백질'},
              {'candidate_id': 'c2', 'name': '소고기 채소 꼬치구이', 'is_new': false, 'child_tip': _c009, 'main_food_group': '단백질'},
              {'candidate_id': 'c3', 'name': '두부 채소 카레', 'is_new': true, 'child_tip': null, 'main_food_group': '채소'},
            ],
          },
          'result_status': null,
          'result': null,
        });
      }
      if (plan != null && path.endsWith('/dinner-plans/P1')) return _json(plan);
      if (path.endsWith('/dinner-plans')) {
        return _json({
          'items': [
            if (plan != null) {'plan_id': 'P1', 'meal_date': _kstToday(), 'status': 'approved', 'menu': plan['menu'], 'approved_at': null},
          ],
          'next_cursor': null,
        });
      }
      return _json({}, 404);
    }),
  );
}

Map<String, Object?> _plan(String? tip) => {
      'plan_id': 'P1',
      'meal_date': _kstToday(),
      'version': 1,
      'status': 'approved',
      'menu': {'menu_id': 'C001', 'name': '닭고기 채소볶음'},
      'child_tip': tip,
      'meal_record_jobs': <Object>[],
    };

/// 휴대전화 너비 412에서 홈을 그린다.
Future<void> _pumpPhone(WidgetTester tester, AppModel m) async {
  tester.view.physicalSize = const Size(412, 4000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(home: Scaffold(body: AppScope(model: m, child: const TodayScreen()))));
  for (var i = 0; i < 4; i++) {
    await tester.pump(const Duration(milliseconds: 50));
  }
}

RenderParagraph _para(WidgetTester tester, String text) => tester.renderObject<RenderParagraph>(find.text(text));

void main() {
  testWidgets('홈 TOP 3 후보 줄은 C001·C009 아이 몫 안내를 자르지 않고, 안내가 없으면 식품군을 한 줄로 보여 준다', (tester) async {
    final m = AppModel(await _session(savedJob: 'a1'));
    addTearDown(m.dispose);
    await _pumpPhone(tester, m);

    expect(tester.takeException(), isNull);
    expect(find.text('추천 메뉴 TOP 3'), findsOneWidget);
    final fallback = _para(tester, '채소 식품군');
    expect(fallback.maxLines, 1); // 안내가 없을 때는 기존처럼 한 줄
    for (final tip in [_c001, _c009]) {
      final p = _para(tester, tip);
      expect(p.maxLines, isNull, reason: '$tip: 줄 수 제한 없이 끝까지 보여야 한다');
      expect(p.didExceedMaxLines, isFalse, reason: '$tip: 말줄임 없음');
      // 같은 글꼴의 한 줄 표시보다 높다 = 이 너비에서 실제로 줄바꿈됐다(전에는 이 자리에서 잘렸다)
      expect(p.size.height, greaterThan(fallback.size.height), reason: '$tip: 412 너비에서 두 줄 이상');
    }
  });

  testWidgets('승인 후 홈 요약 카드도 아이 몫 안내를 끝까지 보여 주고, 안내가 없으면 그 줄을 숨긴다', (tester) async {
    final m = AppModel(await _session(plan: _plan(_c009)));
    addTearDown(m.dispose);
    await _pumpPhone(tester, m);

    expect(tester.takeException(), isNull);
    expect(find.text('오늘 저녁으로 정했어요'), findsOneWidget);
    final p = _para(tester, '아이 몫 · $_c009');
    expect(p.maxLines, isNull);
    expect(p.didExceedMaxLines, isFalse);
  });

  testWidgets('승인 후 요약에서 child_tip이 null이면 아이 몫 줄이 없다', (tester) async {
    final m = AppModel(await _session(plan: _plan(null)));
    addTearDown(m.dispose);
    await _pumpPhone(tester, m);

    expect(find.text('오늘 저녁으로 정했어요'), findsOneWidget);
    expect(find.textContaining('아이 몫 ·'), findsNothing);
  });
}
