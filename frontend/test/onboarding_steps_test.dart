// 처음 설치 온보딩 2단계: ① 약관 동의(필수 2개 + 민감정보 선택, 알릴 네 가지) ② 아이 등록(학교·기관 → 급식 정보 가져오기), 진행 노드, 완료 폭죽.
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

  testWidgets('진행 노드: 아이 등록 단계에서는 약관 동의가 완료(빨간 체크), 아이 등록은 진행 중(흰 바탕·빨간 테두리)이다', (tester) async {
    await _pump(tester, const Scaffold(body: OnboardingNodes(step: 1)));
    expect(find.text('약관 동의 완료'), findsOneWidget);
    expect(find.text('아이 등록 중'), findsOneWidget);
    final circles = tester.widgetList<AnimatedContainer>(find.byType(AnimatedContainer)).map((c) => c.decoration! as BoxDecoration).toList();
    expect(circles[0].color, onboardRed, reason: '끝낸 단계는 빨간 채움');
    expect(circles[1].color, Colors.white, reason: '진행 중인 단계는 빨간 채움이 아니다');
    expect((circles[1].border! as Border).top.color, onboardRed);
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
    await _show(tester, kinder);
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

  testWidgets('아이 알레르기: 아무것도 고르지 않으면 모름, 없어요를 고르면 없음으로 안내한다(보호자 알레르기 칸도 같은 칩)', (tester) async {
    await _pump(tester, KidRegisterStep(demo: true, onDone: (_) {}));
    tester.view.physicalSize = const Size(412, 3000); // 아이 칸과 보호자 칸을 한 화면에
    await tester.pumpAndSettle();
    // 아이 칸과 보호자(나) 칸 모두 기본은 '모름'
    expect(find.text('보호자(나) 알레르기'), findsOneWidget);
    expect(find.textContaining('"모름"으로 저장하고'), findsNWidgets(2));
    expect(find.text('모름'), findsNWidgets(2));
    Tap kidUnknown() => tester.widget<Tap>(find.widgetWithText(Tap, '모름').first);
    expect(kidUnknown().selected, isTrue);
    final none = find.text('없어요').first;
    await _show(tester, none);
    await tester.tap(none);
    await tester.pump();
    expect(find.text('알레르기가 없다고 저장해요.'), findsOneWidget);
    expect(find.textContaining('"모름"으로 저장하고'), findsOneWidget, reason: '보호자 칸은 그대로 모름');
    await tester.tap(find.text('우유').first);
    await tester.pump();
    expect(find.textContaining('저녁 계획에서 빼요'), findsOneWidget);
    expect(kidUnknown().selected, isFalse);
    await tester.tap(find.text('모름').first);
    await tester.pump();
    expect(find.textContaining('"모름"으로 저장하고'), findsNWidgets(2), reason: '모름을 누르면 고른 재료를 비우고 모름으로 돌아간다');
  });

  testWidgets('민감정보에 동의하지 않았으면 보호자 알레르기 칸도 없다', (tester) async {
    await _pump(tester, KidRegisterStep(demo: true, sensitive: false, onDone: (_) {}));
    expect(find.text('보호자(나) 알레르기'), findsNothing);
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
    expect(find.text('준비가 끝났어요!'), findsOneWidget);
    await tester.pumpAndSettle();
    await tester.tap(find.text('원잇 시작하기'));
    await tester.pumpAndSettle();
    expect(started, 1);
  });
}
