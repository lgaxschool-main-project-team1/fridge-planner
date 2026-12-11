import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/data/ingredient_names.dart';
import 'package:mobile/data/menu_api.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/data/oneeat_api.dart';
import 'package:mobile/features/fridge/stock_screen.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  group('재료 이름은 한국어로 보인다', () {
    test('서버가 이름을 주면 그대로 쓴다', () {
      expect(ingredientLabel('garlic', '마늘'), '마늘');
    });

    test('서버가 재료 ID만 주면 한국어 사전에서 찾는다', () {
      expect(ingredientLabel('garlic'), '다진 마늘');
      expect(ingredientLabel('garlic', null), '다진 마늘');
      expect(ingredientLabel('garlic', 'garlic'), '다진 마늘');
      expect(ingredientLabel('garlic', 'null'), '다진 마늘');
      expect(ingredientLabelOf({'ingredient_id': 'garlic'}), '다진 마늘');
    });

    test('변환 레시피 재료 ID도 한국어로 보인다', () {
      expect(ingredientLabel('fs_00343f24ed'), '흑임자');
    });

    test('사전에 없는 영문 ID는 영어 대신 안내 문구로 보인다', () {
      expect(ingredientLabel('unknown_thing'), '이름 확인 중인 재료');
      expect(ingredientLabel(null), '이름 확인 중인 재료');
    });

    test('한글 ID는 그대로 보인다', () {
      expect(ingredientLabel('시금치'), '시금치');
    });

    test('저녁 계획 재료와 메뉴 재료 모델도 같은 규칙을 쓴다', () {
      expect(PlanIngredient.fromJson({'ingredient_id': 'garlic', 'unit': 'g'}).name, '다진 마늘');
      expect(LiveIngredient.fromJson({'ingredient_id': 'garlic'}).name, '다진 마늘');
      expect(LiveIngredient.fromJson({'ingredient_id': 'garlic', 'name': '마늘'}).name, '마늘');
    });
  });

  testWidgets('앱 기본 문구는 기기 언어와 상관없이 한국어다', (tester) async {
    SharedPreferences.setMockInitialValues({});
    FlutterSecureStorage.setMockInitialValues({});
    final session = await Session.create(client: MockClient((_) async => http.Response('{}', 404)));
    await tester.pumpWidget(OneEatApp(session: session));
    await tester.pumpAndSettle();
    final context = tester.element(find.byType(StartScreen));
    expect(Localizations.localeOf(context), const Locale('ko', 'KR'));
    expect(MaterialLocalizations.of(context).pasteButtonLabel, '붙여넣기');
  });

  testWidgets('재고 화면은 이름 없이 온 재료도 한국어로 보여 준다', (tester) async {
    SharedPreferences.setMockInitialValues({});
    final client = MockClient((request) async {
      if (request.url.path.endsWith('/stock')) {
        return http.Response(
            jsonEncode({
              'stock_status': 'ok',
              'items': [{'ingredient_id': 'garlic', 'present': true, 'version': 1}],
            }),
            200,
            headers: {'content-type': 'application/json; charset=utf-8'});
      }
      return http.Response('{}', 404);
    });
    final api = OneEatApi(
      ApiClient(baseUrl: 'https://example.test', token: () async => 'token', onUnauthorized: (_) {}, client: client),
      IdempotencyKeys(await SharedPreferences.getInstance()),
    );
    await tester.pumpWidget(MaterialApp(home: StockScreen(api: api, householdId: 'home')));
    await tester.pumpAndSettle();
    expect(find.text('다진 마늘'), findsOneWidget);
    expect(find.text('garlic'), findsNothing);
  });
}
