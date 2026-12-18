// 처음 설치 온보딩 3단계: ① 약관 동의(필수 2개 + 민감정보 선택, 알릴 네 가지) ② 보호자 등록 ③ 아이 등록(학교·기관 → 급식 정보 가져오기),
// 진행 노드, 완료 폭죽. 보호자·아이는 같은 입력 틀(구성원 칩 → 이름 → 알레르기)을 쓴다.
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/core/widgets.dart';
import 'package:mobile/features/family/onboarding_steps.dart';

Future<void> _pump(WidgetTester tester, Widget child) async {
  tester.view.physicalSize = const Size(412, 915);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(home: child));
  await tester.pumpAndSettle();
}

Future<void> _show(WidgetTester tester, Finder f) => tester.scrollUntilVisible(f, 150, scrollable: find.byType(Scrollable).first);

Btn _btn(WidgetTester tester, String label) => tester.widget<Btn>(find.widgetWithText(Btn, label));

void main() {
  testWidgets('약관 동의: 필수 2개만 고르면 다음으로 가고, 민감정보는 선택이며 알릴 네 가지와 법정대리인 안내를 보여 준다', (tester) async {
    final done = <bool>[];
    await _pump(tester, ConsentStep(demo: true, onDone: (sen) async => done.add(sen)));

    expect(find.text('약관 동의 중'), findsOneWidget);
    expect(find.text('아이 등록'), findsOneWidget);
    for (final (k, v) in sensitiveNotice) {
      expect(find.text(k), findsOneWidget);
      expect(find.text(v), findsOneWidget);
    }
    expect(find.textContaining('동의하지 않아도 원잇을 쓸 수 있어요'), findsOneWidget);
    await tester.scrollUntilVisible(find.text(guardianNotice), 200, scrollable: find.byType(Scrollable).first);
    expect(find.text(guardianNotice), findsOneWidget);
    expect(find.text('알레르기 재료를 빼고 추천하므로 꼭 체크해 주세요!'), findsOneWidget);
    expect(_btn(tester, '다음').onTap, isNull);

    // 전체 동의는 필수 약관 2개만 고르고, 그것만으로 다음으로 갈 수 있다(민감정보는 선택).
    await tester.tap(find.text('전체 동의하기'));
    await tester.pump();
    expect(_btn(tester, '다음').onTap, isNotNull, reason: '민감정보는 선택이다');
    expect(find.text('[필수] 민감정보(알레르기) 수집·이용'), findsNothing);

    final sen = find.text('[선택] 민감정보(알레르기) 수집·이용');
    await _show(tester, sen);
    await tester.tap(find.text('다음'));
    await tester.pumpAndSettle();
    expect(done, [false], reason: '민감정보를 고르지 않으면 동의 안 함으로 넘긴다');

    await tester.tap(sen);
    await tester.pump();
    await tester.tap(find.text('다음'));
    await tester.pumpAndSettle();
    expect(done, [false, true]);
  });

  testWidgets('진행 노드 3단계: 아이 등록 단계에서는 약관 동의·보호자 등록이 완료(빨간 체크), 아이 등록은 진행 중이다', (tester) async {
    await _pump(tester, const Scaffold(body: OnboardingNodes(step: 2)));
    expect(find.text('약관 동의 완료'), findsOneWidget);
    expect(find.text('보호자 등록 완료'), findsOneWidget);
    expect(find.text('아이 등록 중'), findsOneWidget);
    final circles = tester.widgetList<AnimatedContainer>(find.byType(AnimatedContainer)).map((c) => c.decoration! as BoxDecoration).toList();
    expect(circles[0].color, onboardRed, reason: '끝낸 단계는 빨간 채움');
    expect(circles[1].color, onboardRed);
    expect(circles[2].color, Colors.white, reason: '진행 중인 단계는 빨간 채움이 아니다');
    expect((circles[2].border! as Border).top.color, onboardRed);
  });

  testWidgets('보호자 등록: 아이 등록과 같은 틀로 이름·알레르기를 받고(나이 없음), 완료하면 다음 단계로 간다', (tester) async {
    final d = AdultDraft();
    addTearDown(d.dispose);
    var done = 0;
    await _pump(tester, AdultRegisterStep(draft: d, demo: true, onDone: () => done++));
    expect(find.text('보호자 등록 중'), findsOneWidget);
    expect(find.text('보호자 정보 입력'), findsOneWidget);
    expect(find.text('이름(별명)'), findsOneWidget);
    expect(find.text('나이'), findsOneWidget);
    expect(find.text('알레르기'), findsOneWidget);
    await tester.enterText(find.byType(TextField).first, '엄마');
    await tester.pump();
    expect(find.text('나 엄마'), findsOneWidget);
    await tester.tap(find.text('우유'));
    await tester.pump();
    expect(d.allergy.status, 'present');
    expect(d.allergy.ingredients, ['우유']);
    await tester.tap(find.text('보호자 등록 완료'));
    await tester.pump();
    expect(done, 1);
    expect(d.name.text, '엄마');
  });

  testWidgets('아이 등록: 민감정보에 동의하지 않았으면 알레르기를 받지 않고 모름으로 둔다고 알려 준다', (tester) async {
    await _pump(tester, KidRegisterStep(demo: true, sensitive: false, onDone: (_) {}));
    expect(find.text('우유'), findsNothing);
    expect(find.textContaining('"모름"으로 둬요'), findsOneWidget);
  });

  testWidgets('아이 등록: 기관을 적으면 급식 정보 가져오기 버튼이 생기고, 아이를 추가·전환할 수 있다', (tester) async {
    List<String>? names;
    await _pump(tester, KidRegisterStep(demo: true, onDone: (n) => names = n));

    expect(find.text('급식 정보 가져오기'), findsNothing);
    await tester.enterText(find.byType(TextField).first, '민준');
    await tester.pump();
    expect(find.text('첫째 민준'), findsOneWidget);

    final kinder = find.text('유치원');
    await tester.drag(find.byType(Scrollable).first, const Offset(0, -2000));
    await tester.pumpAndSettle();
    await tester.tap(kinder);
    await tester.pump();
    final inst = find.widgetWithText(TextField, '유치원 이름 (예: 우리 유치원)');
    await _show(tester, inst);
    await tester.enterText(inst, '해님 유치원');
    await tester.pump();
    expect(find.text('급식 정보 가져오기'), findsOneWidget);

    // 둘째 추가: 이름이 비면 완료할 수 없고 그 아이로 돌아온다
    await tester.drag(find.byType(Scrollable).first, const Offset(0, 2000));
    await tester.pumpAndSettle();
    await tester.tap(find.text('아이 추가'));
    await tester.pump();
    expect(find.text('둘째'), findsOneWidget);
    await tester.tap(find.text('아이 등록 완료'));
    await tester.pump();
    expect(find.text('둘째의 이름(별명)을 입력해 주세요.'), findsOneWidget);
    expect(names, isNull);

    await tester.enterText(find.byType(TextField).first, '서연');
    await tester.pump();
    await tester.tap(find.text('아이 등록 완료'));
    await tester.pump();
    expect(names, ['민준', '서연']);
  });

  testWidgets('아이 알레르기: 모름·없어요는 재료 칩과 다른 상태 칩이고, 직접 입력은 그 아래, 재료 칩은 맨 아래다', (tester) async {
    await _pump(tester, KidRegisterStep(demo: true, onDone: (_) {}));
    tester.view.physicalSize = const Size(412, 3000);
    await tester.pumpAndSettle();
    expect(find.text('보호자(나) 알레르기'), findsNothing, reason: '보호자 알레르기는 보호자 등록에서 받는다');
    expect(find.textContaining('저녁 승인 전에 한 번 더'), findsNothing);
    expect(find.textContaining('도전 채소는 가족 모두'), findsNothing);
    // 위에서부터: 모름·없어요 → 직접 입력 → 피해야 할 재료
    final yUnknown = tester.getTopLeft(find.text('모름')).dy;
    final yInput = tester.getTopLeft(find.widgetWithText(TextField, '다른 재료 직접 입력 (예: 브로콜리)')).dy;
    final yMilk = tester.getTopLeft(find.text('우유')).dy;
    expect(yUnknown < yInput && yInput < yMilk, isTrue);
    Tap status(String t) => tester.widget<Tap>(find.widgetWithText(Tap, t));
    expect(status('모름').selected, isTrue, reason: '기본은 모름');
    await tester.tap(find.text('없어요'));
    await tester.pump();
    expect(find.text('알레르기가 없다고 저장해요.'), findsOneWidget);
    await tester.tap(find.text('우유'));
    await tester.pump();
    expect(find.textContaining('저녁 계획에서 빼요'), findsOneWidget);
    expect(status('모름').selected, isFalse);
    expect(status('없어요').selected, isFalse);
    await tester.tap(find.text('모름'));
    await tester.pump();
    expect(status('모름').selected, isTrue, reason: '모름을 누르면 고른 재료를 비우고 모름으로 돌아간다');
    expect(status('우유').selected, isFalse);
  });

  testWidgets('알레르기는 분류 칩으로 고른다: 갑각류를 누르면 게·새우가 나오고, 고른 수가 분류 칩에 붙는다', (tester) async {
    final d = AdultDraft();
    addTearDown(d.dispose);
    await _pump(tester, AdultRegisterStep(draft: d, demo: true, onDone: () {}));
    expect(find.text('갑각류(게·새우)'), findsNothing, reason: '묶음과 재료를 같은 줄에 겹쳐 두지 않는다');
    expect(find.text('게'), findsNothing, reason: '다른 분류의 재료는 숨긴다');
    await _show(tester, find.text('갑각류'));
    await tester.tap(find.text('갑각류'));
    await tester.pump();
    await tester.tap(find.text('게'));
    await tester.tap(find.text('새우'));
    await tester.pump();
    expect(d.allergy.ingredients, ['게', '새우']);
    expect(find.bySemanticsLabel('갑각류 2개 고름'), findsOneWidget);
    expect(find.text('고른 재료 2개'), findsOneWidget);
    await tester.tap(find.bySemanticsLabel('게 빼기'));
    await tester.pump();
    expect(d.allergy.ingredients, ['새우']);
  });

  test('알레르기 분류는 서버가 받는 식약처 표시 대상 22개를 모두 담는다(조개류는 굴·전복·홍합 포함)', () {
    final all = [for (final (_, items) in allergenCategories) ...items];
    expect(all.toSet().length, all.length, reason: '같은 재료를 두 분류에 넣지 않는다');
    expect(all.toSet(), {
      '달걀', '우유', '메밀', '땅콩', '대두', '밀', '고등어', '게', '새우', '돼지고기', '복숭아',
      '토마토', '아황산류', '호두', '닭고기', '소고기', '오징어', '조개류', '굴', '전복', '홍합', '잣',
    });
    expect(allergenChipLabel('조개류'), '조개류 전체');
  });

  testWidgets('조개류 분류에서 굴을 고르면 굴로 저장한다', (tester) async {
    final d = AdultDraft();
    addTearDown(d.dispose);
    await _pump(tester, AdultRegisterStep(draft: d, demo: true, onDone: () {}));
    await _show(tester, find.text('조개류'));
    await tester.tap(find.text('조개류'));
    await tester.pump();
    expect(find.text('조개류 전체'), findsOneWidget);
    await tester.tap(find.text('굴'));
    await tester.pump();
    expect(d.allergy.ingredients, ['굴']);
  });

  testWidgets('알레르기 모름·없어요는 고르면 재료 칩과 같은 다홍이다', (tester) async {
    await _pump(tester, KidRegisterStep(demo: true, onDone: (_) {}));
    Color? bg(String t) => (tester.widget<Container>(find.descendant(of: find.widgetWithText(Tap, t), matching: find.byType(Container)).first).decoration! as BoxDecoration).color;
    expect(bg('모름'), onboardRed);
    await tester.tap(find.text('없어요'));
    await tester.pump();
    expect(bg('없어요'), onboardRed);
    expect(bg('모름'), isNot(onboardRed));
  });

  testWidgets('보호자 등록: 나이는 연령대 칩으로 고르고, 이전 단계로 돌아갈 수 있다', (tester) async {
    final d = AdultDraft();
    addTearDown(d.dispose);
    var back = 0;
    await _pump(tester, AdultRegisterStep(draft: d, demo: true, onBack: () => back++, onDone: () {}));
    for (final a in adultAgeBands) {
      expect(find.text(a), findsOneWidget);
    }
    await tester.tap(find.text('40대'));
    await tester.pump();
    expect(d.ageBand, '40대');
    await tester.tap(find.byTooltip('이전 단계'));
    expect(back, 1);
  });

  testWidgets('아이 칩(첫째·둘째)은 고르면 검은 바탕이다', (tester) async {
    await _pump(tester, KidRegisterStep(demo: true, onDone: (_) {}));
    final box = tester.widget<Container>(find.descendant(of: find.widgetWithText(Tap, '첫째'), matching: find.byType(Container)).first);
    expect((box.decoration! as BoxDecoration).color, const Color(0xFF111111));
  });

  testWidgets('완료 화면은 우리 가족 저녁을 함께 정하자고 말한다', (tester) async {
    await _pump(tester, OnboardingCelebration(kidNames: const ['민준'], onStart: () async {}));
    expect(find.text('우리 가족 저녁을\n원잇과 함께 정해 볼까요?'), findsOneWidget);
    await tester.pump(const Duration(seconds: 3));
  });

  testWidgets('내 가족 시트: 가입 때와 같은 입력 칸을 한 아이만 보여 주고(노드·아이 추가 없음), 기관을 적으면 급식 정보 가져오기가 생긴다', (tester) async {
    List<String>? names;
    await _pump(
      tester,
      Scaffold(
        body: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            Flexible(child: KidRegisterStep(demo: true, inSheet: true, onDone: (n) => names = n)),
          ]),
        ),
      ),
    );
    expect(find.text('아이 등록'), findsOneWidget);
    expect(find.text('약관 동의 완료'), findsNothing);
    expect(find.text('아이 추가'), findsNothing);
    expect(find.text('우유'), findsOneWidget, reason: '알레르기 칩도 가입 화면과 같다');

    await tester.tap(find.text('저장하기'));
    await tester.pump();
    expect(find.text('이름(별명)을 입력해 주세요.'), findsOneWidget);
    expect(names, isNull);

    await tester.enterText(find.byType(TextField).first, '하린');
    final kinder = find.text('어린이집');
    await _show(tester, kinder);
    await tester.tap(kinder);
    await tester.pump();
    final inst = find.widgetWithText(TextField, '어린이집 이름 (예: 우리 어린이집)');
    await _show(tester, inst);
    await tester.enterText(inst, '해님 어린이집');
    await tester.pump();
    expect(find.text('급식 정보 가져오기'), findsOneWidget);

    await tester.tap(find.text('저장하기'));
    await tester.pump();
    expect(names, ['하린']);
  });

  testWidgets('완료 화면: 폭죽이 터지고 원잇 시작하기를 누를 수 있다', (tester) async {
    var started = 0;
    await tester.pumpWidget(MaterialApp(home: OnboardingCelebration(kidNames: const ['민준'], onStart: () async => started++)));
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.byType(Confetti), findsOneWidget);
    expect(tester.widget<Confetti>(find.byType(Confetti)).duration, const Duration(milliseconds: 1600), reason: '짧고 빠르게 터진다');
    expect(find.text('준비가 끝났어요!'), findsOneWidget);
    await tester.pumpAndSettle();
    await tester.tap(find.text('원잇 시작하기'));
    await tester.pumpAndSettle();
    expect(started, 1);
  });
}
