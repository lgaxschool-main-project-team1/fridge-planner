// 승인한 '오늘 저녁'의 레시피(#457): 실제 계정은 승인한 메뉴의 검수된 조리 단계를 메뉴 상세 API로 보여 주고
// '요리 시작'으로 추천 메뉴 더 보기와 같은 요리 화면을 연다. 레시피 없음·대체 상품은 안내만, 시연은 예시 그대로.
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app_model.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/core/widgets.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/features/dinner/plan_recipe.dart';
import 'package:mobile/features/dinner/plan_screen.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response _json(Object body, [int status = 200]) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json'});

http.Response _err(int status, String code) => _json({
      'error': {'code': code, 'message': 'x', 'request_id': 'r'}
    }, status);

String _today() => DateTime.now().toUtc().add(const Duration(hours: 9)).toIso8601String().substring(0, 10);

Map<String, Object?> _plan({String status = 'approved', Map<String, Object?>? menu}) => {
      'plan_id': 'P1',
      'meal_date': _today(),
      'version': 1,
      'status': status,
      'menu': menu ?? {'menu_id': 'F0873', 'version': 3, 'name': '고등어구이'},
      'approved_at': null,
      'food_groups': <String>[],
      'meal_record_jobs': <Object>[],
    };

Map<String, Object?> _detail({int version = 3, bool steps = true}) => {
      'menu_id': 'F0873',
      'name': '고등어구이',
      'version': version,
      'ingredients': [
        {'ingredient_id': 'mackerel', 'name': '고등어', 'pantry': false, 'amount': {'min': 1, 'max': 1}, 'unit': '마리'},
      ],
      if (steps)
        'steps': {
          'common': [
            {'no': 1, 'text': '고등어 물기를 닦고 소금을 살짝 뿌려요'},
            {'no': 2, 'text': '팬에 기름을 두르고 앞뒤로 구워요'},
          ],
          'adult': <Object>[],
          'child': <Object>[],
        },
    };

/// 메뉴 상세 요청을 모으고, 정한 응답을 준다
class _Server {
  _Server(this.answer);
  final http.Response Function(http.Request) answer;
  final details = <Uri>[];

  Future<http.Response> call(http.Request req) async {
    final path = req.url.path;
    if (path.endsWith('/v1/me')) {
      return _json({
        'user_id': 'u',
        'households': [
          {'household_id': 'H', 'role': 'parent'}
        ]
      });
    }
    if (path.endsWith('/menus/F0873')) {
      details.add(req.url);
      return answer(req);
    }
    return _json({}, 404);
  }
}

Future<AppModel> _pump(WidgetTester tester, _Server server, Map<String, Object?> plan) async {
  final exp = DateTime.now().add(const Duration(minutes: 10)).millisecondsSinceEpoch;
  SharedPreferences.setMockInitialValues({'mode': 'live'});
  FlutterSecureStorage.setMockInitialValues({'oneeat_access_token': 'T1', 'oneeat_access_token_exp': '$exp'});
  final m = AppModel(await Session.create(client: MockClient(server.call)));
  addTearDown(m.dispose);
  tester.view.physicalSize = const Size(412, 3000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(
    home: AppScope(model: m, child: ToastHost(child: PlanScreen(plan: DinnerPlanDetail.fromJson(plan)))),
  ));
  await _settle(tester);
  return m;
}

Future<void> _settle(WidgetTester tester) async {
  for (var i = 0; i < 8; i++) {
    await tester.pump(const Duration(milliseconds: 50));
  }
}

void main() {
  test('계획 응답의 메뉴 ID·레시피 버전을 읽는다', () {
    final p = DinnerPlanDetail.fromJson(_plan());
    expect(p.menuId, 'F0873');
    expect(p.menuVersion, 3);
    expect(p.withMealJob('c', 'j').menuId, 'F0873');
    final old = DinnerPlanDetail.fromJson(_plan(menu: {'name': '고등어구이'}));
    expect(old.menuId, isNull);
    expect(old.menuVersion, isNull);
  });

  testWidgets('실제 계정: 승인한 메뉴·버전의 검수된 조리 단계를 보여 주고 같은 요리 화면을 연다', (tester) async {
    final s = _Server((_) => _json(_detail()));
    await _pump(tester, s, _plan());

    expect(s.details.single.queryParameters['version'], '3', reason: '승인한 레시피 버전을 받는다');
    expect(find.text('레시피'), findsOneWidget);
    expect(find.text('조리 순서 2단계'), findsOneWidget);
    expect(find.text('조리 확인 전'), findsOneWidget, reason: '팀 조리 확인 전 레시피는 표시한다');
    expect(find.text('1. 고등어 물기를 닦고 소금을 살짝 뿌려요'), findsOneWidget);
    expect(find.text('조리 순서 · 시연용 예시'), findsNothing, reason: '실제 계정에 시연 예시를 섞지 않는다');
    expect(find.text('승인한 뒤 레시피가 바뀌었어요'), findsNothing, reason: '승인한 버전 그대로면 안내하지 않는다');

    await tester.tap(find.text('레시피 보기 · 요리 시작'));
    await _settle(tester);
    expect(find.text('오늘의 레시피'), findsOneWidget);
    expect(find.text('고등어 1마리'), findsOneWidget, reason: '상세의 재료·분량을 그대로 쓴다');
    expect(find.textContaining('팬에 기름을 두르고 앞뒤로 구워요'), findsWidgets);
    expect(s.details, hasLength(1), reason: '이미 받은 상세를 다시 부르지 않는다');
  });

  testWidgets('승인한 버전이 바뀌었으면 최신 검수 버전을 받고, 요리 전에 재료를 다시 확인하라고 알린다', (tester) async {
    final v4 = {
      ..._detail(version: 4),
      'ingredients': [
        {'ingredient_id': 'mackerel', 'name': '고등어', 'pantry': false, 'amount': {'min': 1, 'max': 1}, 'unit': '마리'},
        {'ingredient_id': 'radish', 'name': '무', 'pantry': false, 'amount': {'min': 100, 'max': 100}, 'unit': 'g'},
        {'ingredient_id': 'soy_sauce', 'name': '간장', 'pantry': true},
      ],
      'needs_confirmation': ['label_unconfirmed'],
    };
    final s = _Server((r) => r.url.queryParameters['version'] == '3' ? _err(409, 'VERSION_CONFLICT') : _json(v4));
    await _pump(tester, s, {
      ..._plan(),
      'ingredients': [
        {'ingredient_id': 'mackerel', 'name': '고등어', 'unit': '마리', 'need_min': 1, 'need_max': 1, 'presence': true, 'to_buy': false},
      ],
    });
    expect(s.details.map((u) => u.queryParameters['version']), ['3', null]);
    expect(find.text('조리 순서 2단계'), findsOneWidget);
    expect(find.text('승인한 뒤 레시피가 바뀌었어요'), findsOneWidget);
    expect(find.text('새로 들어간 재료: 무'), findsOneWidget, reason: '승인 때 없던 재료(양념 제외)를 알려 준다');
    expect(find.textContaining('제품 표시를 확인해 주세요'), findsOneWidget);
    expect(find.text('재료를 확인했어요 · 요리 시작'), findsOneWidget);
    expect(find.text('레시피 보기 · 요리 시작'), findsNothing);
  });

  testWidgets('조리 단계가 없는 메뉴와 없는 메뉴(404)는 "레시피 정보가 없어요"', (tester) async {
    final s = _Server((_) => _json(_detail(steps: false)));
    await _pump(tester, s, _plan());
    expect(find.text('레시피 정보가 없어요'), findsOneWidget);
    expect(find.text('레시피 보기 · 요리 시작'), findsNothing);

    final gone = _Server((_) => _err(404, 'MENU_NOT_FOUND'));
    await _pump(tester, gone, _plan());
    expect(find.text('레시피 정보가 없어요'), findsOneWidget);
  });

  testWidgets('대체 상품과 메뉴 ID가 없는 계획은 서버를 부르지 않고 안내만 한다', (tester) async {
    final s = _Server((_) => _json(_detail()));
    await _pump(tester, s, _plan(status: 'substitute'));
    expect(find.text('레시피 정보가 없어요'), findsOneWidget);

    await _pump(tester, s, _plan(menu: {'name': '고등어구이'}));
    expect(find.text('레시피 정보가 없어요'), findsOneWidget);
    expect(s.details, isEmpty);
  });

  testWidgets('불러오지 못하면 다시 시도할 수 있다', (tester) async {
    var fail = true;
    final s = _Server((_) => fail ? _err(503, 'STORE_UNAVAILABLE') : _json(_detail()));
    await _pump(tester, s, _plan());
    expect(find.text('레시피를 불러오지 못했어요'), findsOneWidget);
    fail = false;
    await tester.tap(find.text('다시 시도'));
    await _settle(tester);
    expect(find.text('조리 순서 2단계'), findsOneWidget);
  });

  testWidgets('시연 모드는 지금처럼 시연용 예시 조리 순서를 보이고 레시피 카드는 없다', (tester) async {
    tester.view.physicalSize = const Size(412, 3000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    SharedPreferences.setMockInitialValues({'mode': 'demo'});
    final m = AppModel(await Session.create());
    final plan = DinnerPlanDetail.fromJson(_plan(menu: {'name': '고등어구이'}));
    await tester.pumpWidget(MaterialApp(home: AppScope(model: m, child: ToastHost(child: PlanScreen(plan: plan)))));
    await tester.pump();
    expect(find.text('조리 순서 · 시연용 예시'), findsOneWidget);
    expect(find.byType(PlanRecipeCard), findsNothing);
    await tester.pumpWidget(const SizedBox());
    m.dispose();
    await tester.pump(const Duration(seconds: 5));
  });
}
