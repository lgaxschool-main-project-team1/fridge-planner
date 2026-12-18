// #459·#464: 후보 카드에 서버가 준 냉장고 재고 요약(stock_summary)을 보인다. 앱은 계산하지 않는다.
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

Future<AppModel> _model(String type, List<Map<String, Object?>> options) async {
  final k = DateTime.now().toUtc().add(const Duration(hours: 9));
  final today = '${k.year}-${k.month.toString().padLeft(2, '0')}-${k.day.toString().padLeft(2, '0')}';
  final exp = DateTime.now().add(const Duration(minutes: 10)).millisecondsSinceEpoch;
  SharedPreferences.setMockInitialValues({'mode': 'live', 'dinnerJob:H:$today': 'a1'});
  FlutterSecureStorage.setMockInitialValues({'oneeat_access_token': 'T1', 'oneeat_access_token_exp': '$exp'});
  return AppModel(await Session.create(client: MockClient((req) async {
    final path = req.url.path;
    if (path.endsWith('/v1/me')) {
      return _json({'user_id': 'u', 'households': [{'household_id': 'H', 'role': 'parent'}]});
    }
    if (path.endsWith('/consents')) {
      return _json({'household_id': 'H', 'version': 1, 'service_use': true, 'allergy_sensitive_data': true, 'product_improvement': false, 'partner_display': false, 'policy_version': null});
    }
    if (path.endsWith('/jobs/a1')) {
      return _json({'job_id': 'a1', 'graph': 'dinner_plan', 'status': 'needs_input', 'version': 2, 'pending_input': {'type': type, 'options': options}, 'result_status': null, 'result': null});
    }
    if (path.endsWith('/dinner-plans')) return _json({'items': [], 'next_cursor': null});
    return _json({}, 404);
  })));
}

Future<void> _pump(WidgetTester tester, AppModel m, Widget screen) async {
  tester.view.physicalSize = const Size(412, 4000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(home: Scaffold(body: AppScope(model: m, child: screen))));
  for (var i = 0; i < 6; i++) {
    await tester.pump(const Duration(milliseconds: 50));
  }
}

Map<String, Object?> _menu(String id, String name, [Map<String, Object?>? stock]) => {
      'candidate_id': id,
      'name': name,
      'is_new': false,
      'child_tip': null,
      'main_food_group': '단백질',
      'family_confirmed': true,
      'stock_summary': ?stock,
    };

void main() {
  test('재고 요약 한 줄은 보유 수·냉장고에 없는 재료·확인 안 한 재료를 구분한다', () {
    expect(stockSummaryLine({'stock_summary': {'have': 3, 'total': 5, 'missing_names': ['두부'], 'unknown_count': 1}}),
        '냉장고 재료 3/5 · 냉장고에 없는 재료: 두부 · 확인 안 한 재료 1개');
    expect(stockSummaryLine({'stock_summary': {'have': 3, 'total': 3, 'missing_names': [], 'unknown_count': 0}}), '냉장고 재료 3/3');
    expect(stockSummaryLine({'stock_summary': {'have': 1, 'total': 5, 'missing_names': ['두부', '애호박', '대파'], 'unknown_count': 0}}),
        '냉장고 재료 1/5 · 냉장고에 없는 재료: 두부, 애호박 외 1개');
    // 미확인만 있으면 냉장고에 없는 재료로 말하지 않는다
    expect(stockSummaryLine({'stock_summary': {'have': 2, 'total': 4, 'missing_names': [], 'unknown_count': 2}}),
        '냉장고 재료 2/4 · 확인 안 한 재료 2개');
    // 재고 미등록(필드 없음)·잘못된 값은 표시하지 않는다
    expect(stockSummaryLine({}), isNull);
    expect(stockSummaryLine({'stock_summary': {'have': 1, 'total': 0}}), isNull);
    expect(stockSummaryLine({'stock_summary': {'have': 6, 'total': 5}}), isNull);
    expect(stockSummaryLine({'stock_summary': 'x'}), isNull);
  });

  testWidgets('TOP 3 줄과 큰 카드에 냉장고 재고 요약을 보이고, 요약이 없는 후보는 비운다(#459)', (tester) async {
    final m = await _model('choose_menu', [
      _menu('c1', '고등어구이', {'have': 3, 'total': 3, 'missing_names': [], 'unknown_count': 0}),
      _menu('c2', '두부조림', {'have': 3, 'total': 5, 'missing_names': ['두부'], 'unknown_count': 1}),
      _menu('c3', '감자 달걀국'),
    ]);
    addTearDown(m.dispose);
    await _pump(tester, m, const TodayScreen());

    expect(tester.takeException(), isNull);
    expect(find.text('냉장고 재료 3/3'), findsNWidgets(2), reason: '큰 카드 칩과 TOP 3 줄');
    expect(find.text('냉장고 재료 3/5 · 냉장고에 없는 재료: 두부 · 확인 안 한 재료 1개'), findsOneWidget);
    expect(find.textContaining('냉장고 재료'), findsNWidgets(3), reason: '요약 없는 감자 달걀국은 표시하지 않는다');

    await tester.tap(find.text('두부조림').last);
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.text('냉장고 재료 3/5'), findsOneWidget, reason: '큰 카드는 보유 수만 짧게');
  });

  testWidgets('재고를 등록하지 않은 가족(요약 없음)은 재고 표시가 없다', (tester) async {
    final m = await _model('choose_menu', [_menu('c1', '고등어구이'), _menu('c2', '두부조림')]);
    addTearDown(m.dispose);
    await _pump(tester, m, const TodayScreen());
    expect(find.textContaining('냉장고 재료'), findsNothing);
  });
}
