import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/core/widgets.dart';
import 'package:mobile/data/oneeat_api.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/features/dinner/recipe_stock_use_card.dart';
import 'package:mobile/features/fridge/stock_screen.dart';
import 'package:mobile/features/recipes/recipe_search_screen.dart';
import 'package:shared_preferences/shared_preferences.dart';

const _household = '/v1/households/home';

http.Response _json(Object? body, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  status,
  headers: {'content-type': 'application/json'},
);

Future<OneEatApi> _api(MockClient client) async {
  SharedPreferences.setMockInitialValues({});
  return OneEatApi(
    ApiClient(
      baseUrl: 'https://example.test',
      token: () async => 'token',
      onUnauthorized: (_) {},
      client: client,
    ),
    IdempotencyKeys(await SharedPreferences.getInstance()),
  );
}

void main() {
  testWidgets('사진 재고 등록 버튼은 스위치를 켰을 때만 보인다', (tester) async {
    final api = await _api(
      MockClient((request) async {
        if (request.method == 'GET' && request.url.path == '$_household/stock') {
          return _json({'items': []});
        }
        throw StateError('Unexpected request ${request.url}');
      }),
    );
    addTearDown(() => showStockScan = false);

    for (final on in [false, true]) {
      showStockScan = on;
      await tester.pumpWidget(
        MaterialApp(
          key: ValueKey(on),
          home: StockScreen(api: api, householdId: 'home'),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('냉장고 사진으로 등록'), on ? findsOneWidget : findsNothing);
    }
  });

  testWidgets('등록 재고가 있어도 사진 등록을 선택할 수 있다', (tester) async {
    var items = <Object>[];
    final api = await _api(
      MockClient((request) async {
        if (request.method == 'GET' && request.url.path == '$_household/stock') {
          return _json({'items': items});
        }
        throw StateError('Unexpected request ${request.url}');
      }),
    );
    addTearDown(() {
      showStockScan = false;
      showStockVideo = false;
    });
    showStockScan = true;
    showStockVideo = true;
    await tester.pumpWidget(MaterialApp(key: const ValueKey('empty'), home: StockScreen(api: api, householdId: 'home')));
    await tester.pumpAndSettle();
    expect(find.text('냉장고 사진으로 등록'), findsOneWidget);
    expect(find.text('냉장고 영상 가져오기'), findsNWidgets(2)); // 제목과 버튼
    expect(find.text('LG 연계 제안'), findsOneWidget);

    items = [
      {'ingredient_id': 'egg', 'name': '달걀', 'present': true, 'state': 'recent', 'origin': 'parent', 'version': 1, 'checked_at': '2026-12-15T00:00:00Z'},
    ];
    for (final videoOn in [true, false]) {
      showStockVideo = videoOn;
      await tester.pumpWidget(
        MaterialApp(
          key: ValueKey(videoOn),
          home: StockScreen(api: api, householdId: 'home'),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('냉장고 사진으로 등록'), findsOneWidget);
      expect(find.text('냉장고 영상 가져오기'), videoOn ? findsNWidgets(2) : findsNothing);
    }
  });

  testWidgets('새로 산 두부의 남은 양만 사진 없이 재고에 기록한다', (tester) async {
    final writes = <Object?>[];
    Map<String, dynamic>? registered;
    final api = await _api(
      MockClient((request) async {
        if (request.url.path.endsWith('/ingredients')) {
          return _json([
            {'ingredient_id': 'tofu', 'name': '두부'},
          ]);
        }
        if (request.method == 'PUT') {
          writes.add(jsonDecode(request.body));
          registered = {
            'ingredient_id': 'tofu',
            'name': '두부',
            'present': true,
            'version': 1,
            'quantity': 150,
            'quantity_unit': 'g',
            'state': 'recent',
            'checked_at': '2026-12-10T12:00:00Z',
          };
          return _json(registered!);
        }
        return _json({
          'items': [?registered],
        });
      }),
    );
    await tester.pumpWidget(
      MaterialApp(
        home: StockScreen(api: api, householdId: 'home'),
      ),
    );
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '두부');
    await tester.tap(find.byTooltip('재료 검색'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('양 기록'));
    await tester.pumpAndSettle();
    await tester.enterText(find.widgetWithText(TextField, '직접 확인한 양'), '150');
    await tester.pumpAndSettle();
    await tester.tap(find.text('남은 양 저장'));
    await tester.pumpAndSettle();
    expect(writes, [
      {
        'present': true,
        'expected_version': 0,
        'quantity': {'unit': 'g', 'value': 150},
      },
    ]);
    expect(find.text('등록 수량 150g'), findsOneWidget);
  });

  testWidgets('부모 조리 확인을 보내고 달걀 예상 잔량을 표시한다', (tester) async {
    final requests = <String>[];
    final api = await _api(
      MockClient((request) async {
        expect(request.url.path, '$_household/stock/recipe-use/plan');
        requests.add(request.method);
        if (request.method == 'GET') return _json(null);
        expect(jsonDecode(request.body), {'confirmed': true});
        return _json({
          'plan_id': 'plan',
          'deductions': [
            {'ingredient_id': 'egg', 'unit': '개', 'used': 2, 'remaining': 6},
          ],
        });
      }),
    );
    final plan = DinnerPlanDetail.fromJson({
      'plan_id': 'plan',
      'ingredients': [
        {'ingredient_id': 'egg', 'name': '달걀', 'unit': '개'},
      ],
    });
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: RecipeStockUseCard(api: api, householdId: 'home', plan: plan),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(requests, ['GET']);
    await tester.tap(find.text('레시피대로 사용했어요'));
    await tester.pumpAndSettle();
    expect(requests, ['GET', 'PUT']);
    expect(find.text('달걀 · 예상 잔량 6개'), findsOneWidget);
    expect(find.text('레시피대로 사용했어요'), findsNothing);
  });

  testWidgets('재고를 등록하고 저장 충돌 후 다시 조회한 버전으로 변경한다', (tester) async {
    final saves = <Map<String, dynamic>>[];
    const ingredient = {'ingredient_id': 'tofu', 'name': '두부'};
    Map<String, dynamic>? stock;
    final api = await _api(
      MockClient((request) async {
        expect(request.headers['Authorization'], 'Bearer token');
        switch ((request.method, request.url.path)) {
          case ('GET', '$_household/stock'):
            return _json({
              'items': [?stock],
            });
          case ('GET', '$_household/stock/ingredients'):
            expect(request.url.queryParameters['q'], '두부');
            return _json([ingredient]);
          case ('PUT', '$_household/stock/tofu'):
            final body = jsonDecode(request.body) as Map<String, dynamic>;
            saves.add(body);
            stock = {
              ...ingredient,
              'present': body['present'],
              'version': saves.length,
              'state': 'recent',
              'checked_at': '2026-12-10T12:00:00Z',
            };
            if (saves.length == 2) {
              stock!['present'] = true;
              return _json({
                'error': {'code': 'VERSION_CONFLICT'},
              }, 409);
            }
            return _json(stock!);
          default:
            throw StateError('Unexpected request ${request.url}');
        }
      }),
    );
    await tester.pumpWidget(
      MaterialApp(
        home: StockScreen(api: api, householdId: 'home'),
      ),
    );
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '두부');
    await tester.tap(find.byTooltip('재료 검색'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('두부 있어요'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('두부 없어요'));
    await tester.pumpAndSettle();
    expect(find.text('다른 곳에서 먼저 바뀌었어요. 다시 확인해 주세요.'), findsOneWidget);
    await tester.tap(find.byTooltip('두부 없어요'));
    await tester.pumpAndSettle();
    expect(saves, [
      {'present': true, 'expected_version': 0},
      {'present': false, 'expected_version': 1},
      {'present': false, 'expected_version': 2},
    ]);
    expect(
      tester
          .widget<ChoiceChip>(find.widgetWithText(ChoiceChip, '없어요'))
          .selected,
      isTrue,
    );
    await tester.tap(find.byTooltip('두부 없어요'));
    await tester.pumpAndSettle();
    expect(saves.last, {'present': false, 'expected_version': 3});
  });

  testWidgets('구형 메뉴 API에서는 이름 검색과 버전이 있는 상세를 읽는다', (tester) async {
    const menu = {
      'menu_id': 'C001',
      'name': '두부 조림',
      'version': 2,
      'confirmation': {'status': 'not_confirmed'},
    };
    final api = await _api(
      MockClient((request) async {
        expect(request.method, 'GET');
        if (request.url.path == '$_household/menus') {
          expect(request.url.queryParameters['course'], isNull);
          return _json({
            'status': 'ok',
            'next_offset': null,
            'items': [if (request.url.queryParameters['q'] == '두부') menu],
          });
        }
        expect(request.url.path, '$_household/menus/C001');
        expect(request.url.queryParameters['version'], '2');
        return _json({
          ...menu,
          'ingredients': [
            {'ingredient_id': 'sauce', 'name': '간장', 'display_amount': '1작은술'},
          ],
          'product_checks': [
            {'ingredient_id': 'sauce'},
          ],
          'steps': {
            'common': [
              {'no': 1, 'text': '두부를 썰어요.'},
            ],
          },
        });
      }),
    );
    await tester.pumpWidget(
      MaterialApp(
        home: RecipeSearchScreen(api: api, householdId: 'home'),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('사이드'), findsNothing);
    await tester.enterText(find.byType(TextField), '두부');
    await tester.tap(find.byTooltip('메뉴 검색'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('두부 조림'));
    await tester.pumpAndSettle();
    expect(find.text('1. 두부를 썰어요.'), findsOneWidget);
    expect(find.text('성분표 확인 필요'), findsOneWidget);
    expect(find.text('1작은술'), findsOneWidget);
    await tester.tap(find.bySemanticsLabel('뒤로').last);
    await tester.pumpAndSettle();
    expect(find.text('두부 조림'), findsOneWidget);
  });

  testWidgets('레시피 버전 충돌은 최신 상세로 복구하고 아이 몫 대기를 표시한다', (tester) async {
    int listReads = 0;
    final detailVersions = <String?>[];
    final api = await _api(MockClient((request) async {
      if (request.url.path == '$_household/menus') {
        listReads += 1;
        return _json({
          'status': 'ok',
          'next_offset': null,
          'items': [{'menu_id': 'C001', 'name': '두부 조림', 'version': listReads}],
        });
      }
      final version = request.url.queryParameters['version'];
      detailVersions.add(version);
      if (version == '1') {
        return _json({'error': {'code': 'VERSION_CONFLICT', 'message': '버전 변경'}}, 409);
      }
      return _json({
        'version': 2,
        'name': '새 두부 조림',
        'child_split': 'pending',
        'ingredients': [],
        'product_checks': [],
      });
    }));
    await tester.pumpWidget(MaterialApp(
      home: RecipeSearchScreen(api: api, householdId: 'home'),
    ));
    await tester.pumpAndSettle();
    await tester.tap(find.text('두부 조림'));
    await tester.pumpAndSettle();
    expect(listReads, 2);
    expect(detailVersions, ['1', null]);
    expect(find.text('새 두부 조림'), findsOneWidget);
    expect(find.text('아이 몫을 나누는 방법은 아직 확인 중이에요'), findsOneWidget);
  });

  testWidgets('401 이후 재고 화면과 그 위의 수량 대화상자를 닫는다', (tester) async {
    SharedPreferences.setMockInitialValues({'mode': 'live', 'launch.permissionNoticeSeen': true, 'launch.coachMarksSeen': true});
    final expiry = DateTime.now().add(const Duration(minutes: 10)).millisecondsSinceEpoch;
    FlutterSecureStorage.setMockInitialValues({
      'oneeat_access_token': 'test-token',
      'oneeat_access_token_exp': '$expiry',
    });
    final session = await Session.create(client: MockClient((request) async {
      final path = request.url.path;
      if (path.endsWith('/v1/me')) {
        return _json({'user_id': 'u', 'households': []});
      }
      if (path.endsWith('/stock')) {
        return _json({
          'stock_status': 'ok',
          'items': [{'ingredient_id': 'tofu', 'name': '두부', 'present': true, 'version': 1}],
        });
      }
      return _json({'error': {'code': 'UNAUTHENTICATED', 'message': '세션 만료'}}, 401);
    }));
    await tester.pumpWidget(OneEatApp(session: session));
    await tester.pumpAndSettle();
    tester.state<NavigatorState>(find.byType(Navigator).first).push(
      MaterialPageRoute<void>(builder: (_) => StockScreen(api: session.api, householdId: 'home')),
    );
    await tester.pumpAndSettle();
    expect(find.text('두부'), findsOneWidget);
    await tester.tap(find.text('양 기록'));
    await tester.pumpAndSettle();
    expect(find.byType(AlertDialog), findsOneWidget);
    await expectLater(session.api.stockIngredients('home', '두부'), throwsA(isA<ApiException>()));
    await tester.pumpAndSettle();
    expect(find.byType(StockScreen), findsNothing);
    expect(find.byType(AlertDialog), findsNothing);
    expect(find.byType(StartScreen), findsOneWidget);
  });

  testWidgets('분류를 지원하는 메뉴 API에 사이드 필터를 보낸다', (tester) async {
    final courses = <String?>[];
    final api = await _api(
      MockClient((request) async {
        courses.add(request.url.queryParameters['course']);
        return _json({
          'status': 'ok',
          'next_offset': null,
          'items': [
            {
              'menu_id': 'C001',
              'name': '두부 조림',
              'version': 2,
              'course': 'side',
            },
          ],
        });
      }),
    );
    await tester.pumpWidget(
      MaterialApp(
        home: RecipeSearchScreen(api: api, householdId: 'home'),
      ),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.descendant(
      of: find.byType(Seg),
      matching: find.text('사이드'),
    ));
    await tester.pumpAndSettle();
    expect(courses, [null, 'side']);
  });
}
