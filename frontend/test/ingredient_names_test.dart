import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/data/ingredient_names.dart';
import 'package:mobile/data/ingredient_names_ko.g.dart';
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

    test('성분표 확인(A8)에서는 이름을 못 찾은 재료끼리 구분되게 코드를 함께 보인다', () {
      expect(ingredientCheckLabelOf({'ingredient_id': 'garlic'}), '다진 마늘');
      expect(ingredientCheckLabelOf({'ingredient_id': 'x_sauce', 'name': '굴소스'}), '굴소스');
      expect(ingredientCheckLabelOf({'ingredient_id': 'x_sauce'}), '이름 확인 중인 재료(코드 x_sauce)');
      expect(ingredientCheckLabelOf({}), '이름 확인 중인 재료');
    });

    test('앱 사전이 서버 재료 카탈로그와 같다(다르면 dart run tool/gen_ingredient_names.dart)', () {
      const dir = '../backend/app/planning/data';
      final files = [
        File('$dir/ingredients.json'),
        File('$dir/foodsafety_ingredients.json'),
        File('$dir/mafra_ingredients.json'),
      ];
      if (!files.every((f) => f.existsSync())) {
        markTestSkipped('저장소 밖에서 실행해 서버 카탈로그 파일이 없어요');
        return;
      }
      final expected = <String, String>{};
      for (final file in files) {
        for (final row in (jsonDecode(file.readAsStringSync()) as List).cast<Map<String, dynamic>>()) {
          final id = '${row['ingredient_id']}'.trim();
          final name = '${row['name'] ?? ''}'.trim();
          if (id.isNotEmpty && name.isNotEmpty) expected.putIfAbsent(id, () => name);
        }
      }
      expect(ingredientNamesKo, expected);
    });

    test('서버 사전의 오타는 ID만 오거나 사전 이름 그대로 와도 바로잡아 보인다(#391)', () {
      expect(ingredientLabel('fs_c99a0e46c1'), 'LA갈비');
      expect(ingredientLabel('fs_c99a0e46c1', 'L.A갈비'), 'LA갈비');
      expect(ingredientLabel('fs_3db041d016'), '딸기잼');
      expect(ingredientLabelOf({'ingredient_id': 'fs_44350d19ba', 'name': '크렌베리'}), '크랜베리');
      expect(ingredientCheckLabelOf({'ingredient_id': 'fs_1e47ac6033'}), '케첩');
      expect(PlanIngredient.fromJson({'ingredient_id': 'fs_be42b49a86', 'unit': 'g'}).name, '간 소고기');
    });

    test('서버가 사전과 다른 이름을 주면 교정표를 쓰지 않는다', () {
      expect(ingredientLabel('fs_c99a0e46c1', '갈비'), '갈비');
      expect(ingredientLabel('fs_c99a0e46c1', 'LA갈비'), 'LA갈비');
    });

    test('교정표의 서버 이름이 지금 서버 사전 이름과 같다(다르면 그 줄을 지운다)', () {
      for (final MapEntry(key: id, value: (old, shown)) in ingredientNameFixes.entries) {
        expect(ingredientNamesKo[id], old, reason: id);
        expect(shown, isNot(old), reason: id);
      }
    });

    test('저녁 계획 재료와 메뉴 재료 모델도 같은 규칙을 쓴다', () {
      expect(PlanIngredient.fromJson({'ingredient_id': 'garlic', 'unit': 'g'}).name, '다진 마늘');
      expect(LiveIngredient.fromJson({'ingredient_id': 'garlic'}).name, '다진 마늘');
      expect(LiveIngredient.fromJson({'ingredient_id': 'garlic', 'name': '마늘'}).name, '마늘');
    });
  });

  testWidgets('앱 기본 문구는 기기 언어와 상관없이 한국어다', (tester) async {
    SharedPreferences.setMockInitialValues({'launch.permissionNoticeSeen': true, 'launch.coachMarksSeen': true});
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
