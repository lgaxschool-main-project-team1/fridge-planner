// '추천 메뉴 더 보기'(새 화면 디자인 v12): 시연 모드 홈 링크와 메뉴 담기 → 바구니 → 레시피 흐름.
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/app/app_model.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/core/widgets.dart';
import 'package:mobile/features/menu_more/menu_more_data.dart';
import 'package:mobile/features/menu_more/menu_more_screen.dart';
import 'package:mobile/features/today/today_screen.dart';
import 'package:shared_preferences/shared_preferences.dart';

Future<MenuMoreStore> _pump(WidgetTester tester, {bool sideSheet = false}) async {
  tester.view.physicalSize = const Size(1236, 7800);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  final store = MenuMoreStore(null, sideSheet);
  addTearDown(store.dispose);
  await tester.pumpWidget(
    MaterialApp(
      builder: (context, child) => ToastHost(child: child!),
      home: MenuMoreScreen(store: store),
    ),
  );
  await tester.pump();
  return store;
}

Future<void> _tap(WidgetTester tester, Finder f) async {
  await tester.ensureVisible(f);
  await tester.pumpAndSettle();
  await tester.tap(f);
  await tester.pumpAndSettle();
}

/// 메뉴 카드 오른쪽 버튼(담기·검수 등)
Finder _cardBtn(String menu, String label) => find.descendant(
  of: find.ancestor(of: find.text(menu), matching: find.byType(Row)).last,
  matching: find.text(label),
);

void main() {
  test('데이터: 검수 완료 메뉴만 담기고, 사이드 추천은 검수 완료 먼저 최대 3개다', () {
    final s = MenuMoreStore();
    expect(s.add(s.byId('M05')), isFalse, reason: '검수 전 메뉴는 바로 담지 않는다');
    expect(s.add(s.byId('M01')), isTrue);
    expect(s.sidesFor(s.byId('M01')).map((x) => x.id), ['S01', 'S02', 'S03']);
    expect(s.byId('M02').cookSteps.last, ('아이 몫을 먼저 덜고, 어른 몫에만 고춧가루를 넣어요', true));
    s.dispose();
  });

  testWidgets('분류 탭(#456): 처음엔 전체, 메인 요리 탭의 추천·후보 구역과 숨긴 메뉴 수, 검색과 필터', (tester) async {
    final s = await _pump(tester);
    expect(s.tab, 'all');
    for (final t in ['전체', '한 끼 요리', '메인 요리', '국·탕·찌개·전골', '반찬']) {
      expect(find.text(t), findsWidgets, reason: '$t 탭');
    }
    expect(find.text('모든 조리법'), findsOneWidget, reason: "조리법 칩은 탭 '전체'와 겹치지 않게 부른다");
    await _tap(tester, find.text('국·탕·찌개·전골').first);
    expect(s.shown.map((x) => x.name), containsAll(['애호박 된장찌개', '감자 달걀국', '순두부찌개', '소고기 미역국']));
    expect(s.shown.every((x) => x.category == 'soup'), isTrue);
    await _tap(tester, find.text('한 끼 요리').first);
    expect(s.shown.map((x) => x.name), ['새우 채소덮밥'], reason: '제육덮밥은 아이 몫 판정 전이라 숨긴다');
    await _tap(tester, find.text('메인 요리').first);
    expect(find.text('4개 메뉴'), findsOneWidget);
    expect(find.textContaining('추천 메뉴', findRichText: true), findsOneWidget);
    expect(find.textContaining('후보 메뉴', findRichText: true), findsOneWidget);
    expect(find.text('제육덮밥'), findsNothing, reason: '분리 판정 전 메뉴는 숨긴다');

    await tester.enterText(find.byType(TextField), '브로콜리');
    await tester.pump();
    expect(find.text('1개 메뉴'), findsOneWidget);
    expect(find.text('닭고기 채소볶음'), findsOneWidget);

    await _tap(tester, find.bySemanticsLabel('검색어 지우기'));
    expect(s.query, '');

    // 반찬 탭 · 미리 만들어 두는 반찬만
    await _tap(tester, find.text('반찬').first);
    // 조건은 한 줄 칩에서 바로 켜고 끈다
    await _tap(tester, find.text('미리 만들어 두는 반찬'));
    expect(s.filters['조건'], ['미리 만들어 두는 반찬']);
    expect(find.text('5개 메뉴 · 아이 몫 분리 판정 전 1개는 숨겼어요').evaluate().isEmpty, isTrue);
    expect(find.text('4개 메뉴 · 아이 몫 분리 판정 전 1개는 숨겼어요'), findsOneWidget);
    expect(find.text('초기화'), findsOneWidget, reason: '적용 중이면 아래 줄에 초기화가 보인다');

    // 묶음 칩(재료 ∨)은 그 묶음만 담은 시트를 연다
    await _tap(tester, find.bySemanticsLabel('재료 고르기'));
    expect(find.text('고기·해산물'), findsOneWidget);
    await _tap(tester, find.text('채소').last);
    expect(s.filters['재료'], ['채소']);
    await _tap(tester, find.textContaining('개 메뉴 보기'));
    expect(find.bySemanticsLabel('채소 필터 빼기'), findsOneWidget);

    // 아래 줄 '초기화'로 모두 비운다
    await _tap(tester, find.text('초기화'));
    expect(s.filters.values.expand((v) => v).toList(), isEmpty);
    expect(find.text('${s.shown.length}개 메뉴 · 아이 몫 분리 판정 전 1개는 숨겼어요'), findsOneWidget);
    expect(s.shown.length, greaterThan(4));
    expect(find.text('아이 몫 덜기'), findsNothing, reason: '아이 몫 덜기 배지는 쓰지 않는다');
    await tester.pump(const Duration(seconds: 3)); // 토스트 타이머 정리
  });

  testWidgets('기본(12/14 제출): 메인을 담아도 사이드 시트가 열리지 않는다', (tester) async {
    final s = await _pump(tester);
    await _tap(tester, _cardBtn('고등어구이', '담기'));
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pumpAndSettle();
    expect(find.text('고등어구이와 어울리는 사이드'), findsNothing, reason: '반찬 담기는 제출 뒤 후속(#339)');
    expect(s.basket, ['M01']);
    await tester.pump(const Duration(seconds: 3)); // 토스트 타이머 정리
  });

  testWidgets('사이드 시트를 켜면 메인을 담을 때 어울리는 사이드 시트가 열리고, 담은 수가 바구니에 반영된다', (tester) async {
    final s = await _pump(tester, sideSheet: true);
    await _tap(tester, _cardBtn('고등어구이', '담기'));
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pumpAndSettle();
    expect(find.text('고등어구이와 어울리는 사이드'), findsOneWidget);
    expect(find.text('건너뛰기'), findsOneWidget);

    await tester.tap(find.text('담기').hitTestable().first);
    await tester.pumpAndSettle();
    expect(find.text('완료'), findsOneWidget);
    await _tap(tester, find.text('완료'));
    expect(s.basket, ['M01', 'S01']);
    expect(find.text('2'), findsWidgets, reason: '바구니 버튼 숫자');
    await tester.pump(const Duration(seconds: 3)); // 토스트 타이머 정리
  });

  testWidgets('검수: 알레르기 확인 질문 없이 레시피만 보고, 제외하거나 검수 완료로 담는다', (tester) async {
    final s = await _pump(tester);
    await _tap(tester, _cardBtn('새우 채소덮밥', '검수'));
    expect(find.text('확인해 주세요'), findsNothing, reason: '알레르기는 내 가족 정보에서 관리한다');
    expect(find.textContaining('알레르기'), findsNothing);
    await _tap(tester, find.text('오늘은 제외하기'));
    expect(s.byId('M06').status, 'ex');
    expect(s.basket, isEmpty);

    await _tap(tester, _cardBtn('새우 채소덮밥', '다시 검수'));
    await _tap(tester, find.text('검수 완료 · 담기'));
    expect(s.byId('M06').status, 'done');
    expect(s.reviews['M06']?.when, '방금');
    expect(s.basket, ['M06']);
    await tester.pump(const Duration(seconds: 3)); // 토스트 타이머 정리
  });

  testWidgets('바구니 → 레시피(필요한 재료·조리 순서)를 차례로 보고 마치면 처음 화면으로 돌아간다', (tester) async {
    final s = await _pump(tester);
    s.add(s.byId('M02'));
    s.add(s.byId('S01'));
    await tester.pump();

    await _tap(tester, find.byWidgetPredicate((w) => w is Tap && w.label == '레시피 바구니, 2개 담김'));
    expect(find.text('메인 1'), findsOneWidget);
    expect(find.text('사이드 1'), findsOneWidget);
    await _tap(tester, find.text('2개 메뉴로 요리 시작하기'));

    // 재료 확인 준비 화면 없이 바로 레시피: 필요한 재료 → 조리 순서
    expect(find.text('재료 확인 준비'), findsNothing);
    expect(find.text('메인 · 볶음 · 1/2'), findsOneWidget);
    expect(find.text('필요한 재료'), findsOneWidget);
    expect(find.text('조리 순서'), findsOneWidget);
    expect(tester.getTopLeft(find.text('필요한 재료')).dy, lessThan(tester.getTopLeft(find.text('조리 순서')).dy));
    // 재료 칩은 글자 폭만큼이라 한 줄에 이어 붙는다(한 칩이 한 줄을 다 차지하지 않는다)
    expect(tester.getTopLeft(find.text('브로콜리')).dy, tester.getTopLeft(find.text('닭고기')).dy);
    expect(tester.getSize(find.ancestor(of: find.text('닭고기'), matching: find.byType(MoreChip))).width, lessThan(150));
    expect(find.textContaining('어른 몫에만 고춧가루를 넣어요', findRichText: true), findsOneWidget);
    await _tap(tester, find.text('다음 레시피 · 시금치나물'));
    expect(find.text('사이드 · 나물·무침 · 2/2'), findsOneWidget);
    await _tap(tester, find.text('요리 마치기'));
    expect(find.byType(MenuMoreScreen), findsOneWidget);
    expect(find.text('맛있게 드세요! 식후 기록은 오늘 저녁 탭에서 남길 수 있어요'), findsOneWidget);
    await tester.pump(const Duration(seconds: 3)); // 토스트 타이머 정리
  });

  testWidgets('시연 모드 홈 TOP 3 카드에 "추천 메뉴 더 보기"가 있고 누르면 메뉴 담기 화면이 열린다', (tester) async {
    tester.view.physicalSize = const Size(1236, 5000);
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.reset);
    SharedPreferences.setMockInitialValues({'mode': 'demo'});
    final session = await Session.create();
    final m = AppModel(session);
    addTearDown(m.dispose);
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: AppScope(model: m, child: const TodayScreen()),
        ),
      ),
    );
    await tester.pump(const Duration(milliseconds: 50));
    await m.dinner.start();
    // 시연 작업은 실제 시계로 진행된다(후보 준비 1.3초)
    for (var i = 0; i < 10 && m.dinner.snap?.pendingType != 'choose_menu'; i++) {
      await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 500)));
      await tester.pump(const Duration(seconds: 2));
    }
    await tester.pump();
    expect(tester.takeException(), isNull);
    expect(find.text('추천 메뉴 더 보기'), findsOneWidget);
    expect(find.text('시연용 예시'), findsWidgets);
    // 제목이 링크와 폭을 반씩 나눠 '추천 메뉴 TO…'로 잘리지 않는다(에뮬레이터 확인 후 수정)
    final title = tester.renderObject<RenderParagraph>(find.text('추천 메뉴 TOP 3'));
    expect(title.didExceedMaxLines, isFalse);

    await tester.tap(find.text('추천 메뉴 더 보기'));
    await tester.pumpAndSettle();
    expect(find.text('오늘 저녁 메뉴 담기'), findsOneWidget);
  });
}
