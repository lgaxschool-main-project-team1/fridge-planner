import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/core/widgets.dart';
import 'package:mobile/features/family/allergy_editor.dart';

// #424 (가): '있어요/없어요'를 크게, '아직 몰라요'는 작은 보조 선택지로 둔다. 저장값은 그대로다.
void main() {
  testWidgets("큰 버튼은 있어요·없어요뿐이고 '아직 몰라요'는 작은 선택지로 unknown을 고른다", (tester) async {
    final d = AllergyDraft('absent', []);
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(body: AllergyEditor(draft: d, enabled: true)),
    ));

    final big = tester.widgetList<OptBtn>(find.byType(OptBtn)).map((b) => b.label).toList();
    expect(big, ['있어요', '없어요']);
    expect(find.text('아직 몰라요'), findsOneWidget);
    expect(tester.getTopLeft(find.text('아직 몰라요')).dy, greaterThan(tester.getTopLeft(find.text('없어요')).dy));

    await tester.tap(find.text('아직 몰라요'));
    await tester.pump();
    expect(d.status, 'unknown', reason: "'아직 몰라요'는 '없음'이 아니라 unknown으로 저장한다");
    expect(find.textContaining('없음으로 처리하지 않고'), findsOneWidget);

    await tester.tap(find.text('없어요'));
    await tester.pump();
    expect(d.status, 'absent');
  });
}
