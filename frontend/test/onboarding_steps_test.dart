// 처음 설치 온보딩 3단계: ① 약관 동의(필수 2개 + 민감정보 선택, 알릴 네 가지) ② 보호자 등록 ③ 아이 등록(학교·기관 → 급식 정보 가져오기),
// 진행 노드, 완료 폭죽. 보호자·아이는 같은 입력 틀(구성원 칩 → 이름 → 알레르기)을 쓴다.
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/core/theme.dart';
import 'package:mobile/core/widgets.dart';
import 'package:mobile/features/family/allergen_catalog.dart';
import 'package:mobile/features/family/allergy_editor.dart';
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

  testWidgets('보호자 등록: 아이 등록과 같은 틀로 이름·나이·알레르기를 받고, 완료하면 다음 단계로 간다', (tester) async {
    final d = AdultDraft();
    addTearDown(d.dispose);
    var done = 0;
    await _pump(tester, AdultRegisterStep(draft: d, demo: true, onDone: () => done++));
    expect(find.text('보호자 등록 중'), findsOneWidget);
    expect(find.text('보호자 정보 입력'), findsOneWidget);
    expect(find.text('이름(별명)'), findsOneWidget);
    expect(find.widgetWithText(TextField, '이름 입력'), findsOneWidget);
    expect(find.textContaining('별명을 입력해도'), findsNothing);
    expect(find.text('나이'), findsOneWidget);
    expect(find.text('알레르기 부모만 수정할 수 있어요'), findsOneWidget);
    expect(d.allergy.status, 'absent');
    await tester.enterText(find.byType(TextField).first, '엄마');
    await tester.pump();
    expect(find.text('나 엄마'), findsOneWidget);
    tester.view.physicalSize = const Size(412, 4000);
    await tester.pumpAndSettle();
    await tester.tap(find.text('있어요'));
    await tester.pump();
    await tester.tap(find.text('우유'));
    await tester.pump();
    expect(d.allergy.status, 'present');
    expect(d.allergy.ingredients, ['우유']);
    await tester.tap(find.text('보호자 등록 완료'));
    await tester.pump();
    expect(done, 1);
    expect(d.name.text, '엄마');
  });

  testWidgets('아이 등록: 학교/기관 등록이 알레르기보다 위에 있다', (tester) async {
    await _pump(tester, KidRegisterStep(demo: true, onDone: (_) {}));
    tester.view.physicalSize = const Size(412, 4000);
    await tester.pumpAndSettle();
    expect(tester.getTopLeft(find.text('학교 / 기관 등록')).dy < tester.getTopLeft(find.text('알레르기 부모만 수정할 수 있어요')).dy, isTrue);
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

  testWidgets('아이 알레르기: 있어요·없어요·아직 몰라요 순서와 기본 없음, 있어요일 때만 재료 목록을 쓴다', (tester) async {
    await _pump(tester, KidRegisterStep(demo: true, onDone: (_) {}));
    tester.view.physicalSize = const Size(412, 6000);
    await tester.pumpAndSettle();
    expect(find.text('보호자(나) 알레르기'), findsNothing, reason: '보호자 알레르기는 보호자 등록에서 받는다');
    expect(find.textContaining('저녁 승인 전에 한 번 더'), findsNothing);
    expect(find.textContaining('도전 채소는 가족 모두'), findsNothing);
    expect(find.text('모름'), findsNothing, reason: "'아직 몰라요'로 바꿨다");
    expect(tester.getTopLeft(find.text('있어요')).dx < tester.getTopLeft(find.text('없어요')).dx, isTrue);
    expect(tester.getTopLeft(find.text('없어요')).dx < tester.getTopLeft(find.text('아직 몰라요')).dx, isTrue);
    Tap status(String t) => tester.widget<Tap>(find.widgetWithText(Tap, t));
    expect(status('없어요').selected, isTrue, reason: '신규 입력의 기본은 없어요');
    // 아직 몰라요·없어요일 때 탭·검색은 흐리게 눌리지 않고, 재료 목록은 펼치지 않는다
    expect(find.text('우유'), findsNothing);
    await tester.tap(find.widgetWithText(Tap, '전체'), warnIfMissed: false);
    await tester.tap(find.text('없어요'));
    await tester.pump();
    expect(find.text('알레르기가 없다고 저장해요.'), findsOneWidget);
    expect(find.text('우유'), findsNothing);
    expect(status('없어요').selected, isTrue);
    await tester.tap(find.text('있어요'));
    await tester.pump();
    // 위에서부터: 있어요·없어요·아직 몰라요 → 분류 탭 → 검색 → 재료 목록
    final ySeg = tester.getTopLeft(find.text('있어요')).dy;
    final yTab = tester.getTopLeft(find.text('전체')).dy;
    final yInput = tester.getTopLeft(find.widgetWithText(TextField, '재료나 음식 이름 (예: 치즈)')).dy;
    final yMilk = tester.getTopLeft(find.text('우유')).dy;
    expect(ySeg < yTab && yTab < yInput && yInput < yMilk, isTrue);
    expect(status('있어요').selected, isTrue);
    expect(status('없어요').selected, isFalse);
    expect(status('아직 몰라요').selected, isFalse);
    expect(find.textContaining('고르지 않으면 "모름"으로 저장해요'), findsOneWidget);
    await tester.tap(find.text('우유'));
    await tester.pump();
    expect(find.textContaining('저녁 계획에서 빼요'), findsOneWidget);
    expect(find.text('선택된 재료 1개 · 우유'), findsOneWidget);
    expect(status('있어요').selected, isTrue);
    await tester.tap(find.text('아직 몰라요'));
    await tester.pump();
    expect(status('아직 몰라요').selected, isTrue, reason: '아직 몰라요를 누르면 고른 재료를 비우고 모름으로 돌아간다');
    expect(find.text('우유'), findsNothing);
    expect(status('있어요').selected, isFalse);
  });

  testWidgets('알레르기 목록: 분류 탭을 누르면 그 분류만 보이고, 재료마다 3D 아이콘·예시 음식·동그라미 체크가 있다', (tester) async {
    final d = AdultDraft();
    addTearDown(d.dispose);
    await _pump(tester, AdultRegisterStep(draft: d, demo: true, onDone: () {}));
    tester.view.physicalSize = const Size(412, 4000);
    await tester.pumpAndSettle();
    await tester.tap(find.text('있어요'));
    await tester.pump();
    await tester.ensureVisible(find.widgetWithText(Tap, '갑각류'));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(Tap, '갑각류'));
    await tester.pump();
    expect(find.text('우유'), findsNothing, reason: '다른 분류의 재료는 숨긴다');
    expect(find.text('꽃게탕 · 게장 · 국물 육수'), findsOneWidget);
    expect(find.image(const AssetImage('assets/allergens/crab.webp')), findsOneWidget);
    await tester.tap(find.text('게'));
    await tester.tap(find.text('새우'));
    await tester.pump();
    expect(d.allergy.ingredients, ['게', '새우']);
    expect(find.text('선택된 재료 2개 · 게, 새우'), findsOneWidget);
    expect(find.byIcon(Icons.check_rounded), findsNWidgets(2));
    await tester.tap(find.text('게'));
    await tester.pump();
    expect(d.allergy.ingredients, ['새우']);
    await tester.ensureVisible(find.widgetWithText(Tap, '전체'));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(Tap, '전체'));
    await tester.pump();
    expect(find.text('우유'), findsOneWidget);
  });

  testWidgets('알레르기 검색: 음식 이름(치즈)으로 찾으면 그 재료(우유)가 나오고, 목록에 없으면 직접 추가한다', (tester) async {
    final d = AdultDraft();
    addTearDown(d.dispose);
    await _pump(tester, AdultRegisterStep(draft: d, demo: true, onDone: () {}));
    tester.view.physicalSize = const Size(412, 4000);
    await tester.pumpAndSettle();
    await tester.tap(find.text('있어요'));
    await tester.pump();
    final search = find.widgetWithText(TextField, '재료나 음식 이름 (예: 치즈)');
    await tester.enterText(search, '치즈');
    await tester.pump();
    expect(find.text('우유'), findsOneWidget);
    expect(find.text('고등어'), findsNothing);
    await tester.tap(find.text('우유'));
    await tester.pump();
    expect(d.allergy.ingredients, ['우유']);
    await tester.enterText(search, '키위주스');
    await tester.pump();
    await tester.tap(find.text("'키위주스' 직접 추가"));
    await tester.pump();
    expect(d.allergy.ingredients, ['우유', '키위주스']);
    expect(find.text('저장해 둔 재료'), findsOneWidget, reason: '직접 추가한 재료는 맨 위에 둔다');
    expect(find.text('직접 추가한 재료'), findsOneWidget);
  });

  testWidgets("이미 저장된 재료는 '저장해 둔 재료'로 맨 위에 체크된 채 보인다", (tester) async {
    final draft = AllergyDraft('present', ['토마토']);
    await _pump(tester, Scaffold(body: SingleChildScrollView(child: MemberAllergyPicker(draft: draft))));
    expect(find.text('저장해 둔 재료'), findsOneWidget);
    expect(tester.getTopLeft(find.text('저장해 둔 재료')).dy < tester.getTopLeft(find.text('토마토')).dy, isTrue);
    expect(find.text('토마토'), findsOneWidget, reason: '아래 채소류 목록에 다시 두지 않는다');
    expect(tester.widget<Tap>(find.widgetWithText(Tap, '토마토')).selected, isTrue);
    expect(find.text('선택된 재료 1개 · 토마토'), findsOneWidget);
  });

  test('알레르기 목록: 서버가 받는 재료만 보이고(식약처 표시 대상 포함), 모든 재료에 아이콘 파일이 있다', () {
    final shown = [for (final i in allergenItems) if (i.saveable) i.value];
    expect(shown.toSet().length, shown.length);
    expect(shown.toSet().containsAll({
      '달걀', '우유', '메밀', '땅콩', '대두', '밀', '고등어', '게', '새우', '돼지고기', '복숭아',
      '토마토', '아황산류', '호두', '닭고기', '소고기', '오징어', '조개류', '잣',
    }), isTrue);
    expect(shown.length, 34);
    for (final i in allergenItems) {
      expect(File(i.asset).existsSync(), isTrue, reason: i.asset);
      expect(allergenGroups.any((g) => g.id == i.group), isTrue, reason: i.value);
    }
    expect(File(allergenCustomAsset).existsSync(), isTrue);
  });

  testWidgets('고른 칸은 검은 바탕이다(아직 몰라요·없어요·나이)', (tester) async {
    await _pump(tester, KidRegisterStep(demo: true, onDone: (_) {}));
    tester.view.physicalSize = const Size(412, 4000);
    await tester.pumpAndSettle();
    Color? bg(String t) => (tester.widget<Container>(find.descendant(of: find.widgetWithText(Tap, t), matching: find.byType(Container)).first).decoration! as BoxDecoration).color;
    expect(bg('없어요'), C.ink);
    await tester.tap(find.text('아직 몰라요'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    expect(bg('아직 몰라요'), C.ink);
    expect(bg('없어요'), Colors.transparent);
    await tester.tap(find.text('만 6세'));
    await tester.pump();
    expect(bg('만 6세'), C.ink);
    expect(find.text('알레르기 부모만 수정할 수 있어요'), findsOneWidget);
  });

  testWidgets('약관 동의: "동의하지 않아도 시작할 수 있어요." 다음 줄에 알레르기 동의 변경 안내를 둔다', (tester) async {
    await _pump(tester, ConsentStep(demo: true, onDone: (_) async {}));
    await _show(tester, find.textContaining('동의하지 않아도 시작할 수 있어요'));
    expect(find.text('동의하지 않아도 시작할 수 있어요.\n알레르기 동의는 내 가족 탭에서 언제든 바꿀 수 있어요.'), findsOneWidget);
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

  testWidgets('진행 중인 노드에만 퍼지는 고리(아우라)가 돈다', (tester) async {
    OnboardingNodes.pulse = true;
    addTearDown(() => OnboardingNodes.pulse = false);
    // 고리가 계속 돌아서 pumpAndSettle 대신 시간을 정해 넘긴다
    await tester.pumpWidget(const MaterialApp(home: Scaffold(body: OnboardingNodes(step: 1))));
    await tester.pump(const Duration(milliseconds: 400));
    int transforms() => find.descendant(of: find.byType(OnboardingNodes), matching: find.byType(Transform)).evaluate().length;
    final on = transforms();
    OnboardingNodes.pulse = false;
    await tester.pumpWidget(const MaterialApp(home: Scaffold(body: OnboardingNodes(step: 1, key: ValueKey('off')))));
    expect(on - transforms(), 2, reason: '두 겹의 고리가 진행 중인 노드(보호자 등록) 하나에만 있다');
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
    expect(find.text('아직 몰라요'), findsOneWidget, reason: '알레르기 입력도 가입 화면과 같다');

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
