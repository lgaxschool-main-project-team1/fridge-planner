import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/features/dinner/side_basket.dart';

void main() {
  testWidgets('부모가 자리별 반찬을 바꾸거나 빼고 명시적으로 제출한다', (tester) async {
    final submitted = <List<String>>[];
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SideBasket(
            pending: const {
              'menu_name': '닭고기 채소볶음',
              'options': [
                {'menu_id': 's1', 'name': '두부국', 'place': 'soup'},
                {'menu_id': 's2', 'name': '콩나물국', 'place': 'soup'},
                {'menu_id': 'v1', 'name': '시금치무침', 'place': 'vegetable'},
              ],
            },
            sending: false,
            onContinue: submitted.add,
          ),
        ),
      ),
    );

    await tester.tap(find.text('메인만 준비하기'));
    expect(submitted, [[]]);
    await tester.tap(find.text('두부국'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('콩나물국'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('시금치무침'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('반찬 2개와 계속하기'));
    expect(submitted.last, ['s2', 'v1']);
    await tester.tap(find.text('시금치무침'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('반찬 1개와 계속하기'));
    expect(submitted.last, ['s2']);
  });
}
