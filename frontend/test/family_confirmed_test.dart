// #386: 가족 확인을 마치지 않은 후보는 '확인 필요 후보'로 보이고 '알레르기 확인'이라고 말하지 않는다.
// 값이 없으면(null)도 확인 필요다(API 명세). 홈 카드·TOP 3 줄·대체 메뉴(A7)를 확인한다.
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app_model.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/features/dinner/dinner_flow_screen.dart';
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

Map<String, Object?> _menu(String id, String name, [bool? family]) => {
      'candidate_id': id,
      'name': name,
      'is_new': true,
      'child_tip': null,
      'main_food_group': '단백질',
      'family_confirmed': ?family,
    };

void main() {
  testWidgets('확인 필요 후보를 고르면 카드에 표시하고, 확인을 마친 후보만 알레르기 확인이라고 한다', (tester) async {
    final m = await _model('choose_menu', [_menu('c1', '새우 두부 계란찜', false), _menu('c2', '닭고기 채소볶음', true), _menu('c3', '두부 채소 카레')]);
    addTearDown(m.dispose);
    await _pump(tester, m, const TodayScreen());

    expect(tester.takeException(), isNull);
    expect(find.text('추천 메뉴 TOP 3'), findsOneWidget);
    // 큰 카드에는 칩이 없고(제목으로 알림), TOP 3 줄의 c1·c3에만 칩이 붙는다
    expect(find.text(familyCheckLabel), findsNWidgets(2));
    expect(find.text('확인 필요 후보 1'), findsOneWidget);
    expect(find.textContaining('알레르기 확인'), findsNothing);
    expect(find.text('메뉴를 고르면 승인 전에 확인할 항목을 안내해 드려요.'), findsOneWidget);

    await tester.tap(find.text('닭고기 채소볶음').last);
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.text('추천 2순위'), findsOneWidget);
    expect(find.textContaining('알레르기 확인'), findsOneWidget);
    expect(find.text(familyCheckLabel), findsNWidgets(2));
  });

  testWidgets('확인을 마친 후보가 하나도 없으면 일반 추천이 없다고 안내한다', (tester) async {
    final m = await _model('choose_menu', [_menu('c1', '새우 두부 계란찜', false), _menu('c2', '닭고기 채소볶음')]);
    addTearDown(m.dispose);
    await _pump(tester, m, const TodayScreen());

    expect(find.text('확인 필요 후보 2개'), findsOneWidget);
    expect(find.text('아직 일반 추천이 없어요. 메뉴를 고르면 승인 전에 확인할 항목을 안내해 드려요.'), findsOneWidget);
    expect(find.textContaining('추천 메뉴'), findsNothing);
  });

  testWidgets('추천 메뉴 더 보기를 켠 빌드도 같은 제목과 승인 조건 안내를 쓴다(#411)', (tester) async {
    menuMoreLiveEnabled = true;
    addTearDown(() => menuMoreLiveEnabled = false);
    final m = await _model('choose_menu', [_menu('c1', '칠곡석류국수', false), _menu('c2', '함초 냉이 국수'), _menu('c3', '산채쌀파스타')]);
    addTearDown(m.dispose);
    await _pump(tester, m, const TodayScreen());

    expect(find.text('추천 메뉴 더 보기'), findsOneWidget);
    expect(find.text('확인 필요 후보 3개'), findsOneWidget);
    expect(find.text('추천 메뉴 TOP 3'), findsNothing);
    expect(find.text('아직 일반 추천이 없어요. 메뉴를 고르면 승인 전에 확인할 항목을 안내해 드려요.'), findsOneWidget);
  });

  testWidgets('추천 메뉴 더 보기를 켠 빌드에서 일반 추천과 확인 필요 후보가 섞여도 같은 안내를 쓴다(#423)', (tester) async {
    menuMoreLiveEnabled = true;
    addTearDown(() => menuMoreLiveEnabled = false);
    final m = await _model('choose_menu', [_menu('c1', '새우 두부 계란찜', false), _menu('c2', '닭고기 채소볶음', true), _menu('c3', '두부 채소 카레', true)]);
    addTearDown(m.dispose);
    await _pump(tester, m, const TodayScreen());

    expect(find.text('추천 메뉴 더 보기'), findsOneWidget);
    expect(find.text('추천 메뉴 TOP 3'), findsOneWidget);
    expect(find.text('메뉴를 고르면 승인 전에 확인할 항목을 안내해 드려요.'), findsOneWidget);
    expect(find.textContaining('아직 일반 추천이 없어요'), findsNothing);
  });

  testWidgets('대체 메뉴도 확인 필요 후보를 표시한다', (tester) async {
    final m = await _model('choose_alternative', [
      {'id': 'menu:a', 'type': 'menu', 'name': '새우 두부 계란찜', 'family_confirmed': false},
      {'id': 'menu:b', 'type': 'menu', 'name': '닭고기 채소볶음', 'family_confirmed': true},
    ]);
    addTearDown(m.dispose);
    await _pump(tester, m, const TodayScreen());
    await _pump(tester, m, const DinnerFlowScreen());

    expect(tester.takeException(), isNull);
    expect(find.text(familyCheckLabel), findsOneWidget);
  });
}
