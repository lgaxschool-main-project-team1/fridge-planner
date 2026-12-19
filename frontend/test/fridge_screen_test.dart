// 냉장고 탭 새 화면: 알레르기 기준 주의 재료, 보관 오래된 순 칩(최대 5개), 펼친 재료의 다 먹었어요·보관 시작일 수정,
// 아래로 스크롤하면 나타나는 '재료 추가' 버튼, 알레르기 화면과 같은 3D 아이콘.
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/app/app_model.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/core/widgets.dart';
import 'package:mobile/features/fridge/fridge_screen.dart';
import 'package:shared_preferences/shared_preferences.dart';

Future<AppModel> _pump(WidgetTester tester, {double height = 915}) async {
  tester.view.physicalSize = Size(412, height);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  SharedPreferences.setMockInitialValues({'mode': 'demo'});
  final m = AppModel(await Session.create());
  await tester.pumpWidget(MaterialApp(
    locale: const Locale('ko', 'KR'),
    supportedLocales: const [Locale('ko', 'KR')],
    localizationsDelegates: GlobalMaterialLocalizations.delegates,
    builder: (context, child) => ToastHost(child: child!),
    home: Scaffold(body: AppScope(model: m, child: const FridgeScreen())),
  ));
  await tester.pumpAndSettle();
  return m;
}

// 시연 저녁 작업 타이머까지 정리한다
Future<void> _end(WidgetTester tester, AppModel m) async {
  await tester.pumpWidget(const SizedBox());
  m.dispose();
  await tester.pump(const Duration(seconds: 5));
}

void main() {
  test('알레르기 주의: 재료 이름에 알레르기 재료나 그 재료가 든 음식 이름이 있으면 주의로 본다', () {
    expect(fridgeMatchesAllergy('풀무원 요거톡', '우유'), isTrue);
    expect(fridgeMatchesAllergy('돼지고기', '돼지고기'), isTrue);
    expect(fridgeMatchesAllergy('계란', '달걀'), isTrue);
    expect(fridgeMatchesAllergy('양상추', '우유'), isFalse);
  });

  test('재료 아이콘은 알레르기 화면의 3D 아이콘을 쓴다', () {
    expect(fridgeIconAsset('돼지고기'), 'assets/allergens/pork.webp');
    expect(fridgeIconAsset('계란'), 'assets/allergens/egg.webp');
    expect(fridgeIconAsset('양상추'), 'assets/allergens/lettuce.webp');
    expect(fridgeIconAsset('풀무원 요거톡'), 'assets/allergens/milk.webp');
  });

  testWidgets('위: "우리집 냉장고" 없이 주의 재료 수와 보관 오래된 순 칩(최대 5개), 아래: 보관 중인 재료 목록', (tester) async {
    final m = await _pump(tester, height: 2400);
    expect(find.text('우리집 냉장고'), findsNothing);
    // 시연 가족: 엄마 우유·서준 토마토 알레르기 → 요거트·토마토
    expect(find.textContaining('주의해야 할 재료는'), findsOneWidget);
    expect(find.text('알레르기 주의 재료 2개'), findsOneWidget);
    final chips = find.textContaining(RegExp(r'· D\+\d+$'));
    expect(chips, findsNWidgets(5), reason: '보관 날짜 칩은 최대 5개');
    final labels = [for (final e in chips.evaluate()) (e.widget as Text).data!];
    final days = [for (final l in labels) int.parse(l.split('D+').last)];
    expect(days, [...days]..sort((a, b) => b.compareTo(a)), reason: '보관이 오래된 재료부터');
    expect(labels.first, '달걀 · D+6');
    expect(find.text('보관 중인 재료 8개', findRichText: true), findsOneWidget);
    // 칩 줄은 옆으로 밀어서 본다
    final row = find.ancestor(of: chips.first, matching: find.byType(SingleChildScrollView));
    expect(tester.widget<SingleChildScrollView>(row.first).scrollDirection, Axis.horizontal);
    expect(find.image(const AssetImage('assets/brand/fridge.png')), findsOneWidget);
    expect(find.text('D+4 · 알레르기 주의'), findsOneWidget);
    expect(find.text('보관 중'), findsNWidgets(6));
    expect(find.image(const AssetImage('assets/allergens/egg.webp')), findsWidgets);
    await _end(tester, m);
  });

  testWidgets('재료를 누르면 펼쳐지고, 다 먹었어요 → "재료를 삭제할까요?" → 삭제하면 목록에서 빠진다', (tester) async {
    final m = await _pump(tester, height: 2400);
    await tester.tap(find.text('요거트').last);
    await tester.pumpAndSettle();
    expect(find.text('🧑 엄마 주의 (우유 알레르기)'), findsOneWidget);
    expect(find.textContaining('등록 · 보관 4일째'), findsOneWidget);
    await tester.tap(find.text('다 먹었어요'));
    await tester.pumpAndSettle();
    expect(find.text('재료를 삭제할까요?'), findsOneWidget);
    await tester.tap(find.text('삭제'));
    await tester.pumpAndSettle();
    expect(find.text('보관 중인 재료 7개', findRichText: true), findsOneWidget);
    expect(find.text('알레르기 주의 재료 1개'), findsOneWidget);
    await _end(tester, m);
  });

  testWidgets('수정을 누르면 보관 시작일을 고를 수 있고, 고른 날로 보관 일수가 바뀐다', (tester) async {
    final m = await _pump(tester, height: 2400);
    await tester.tap(find.text('당근').last);
    await tester.pumpAndSettle();
    expect(find.textContaining('오늘 보관 시작'), findsOneWidget);
    await tester.tap(find.text('수정'));
    await tester.pumpAndSettle();
    expect(find.text('보관 시작일'), findsOneWidget);
    await tester.tap(find.byTooltip('지난달'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('28'));
    await tester.tap(find.text('확인'));
    await tester.pumpAndSettle();
    expect(find.textContaining('11월 28일 등록 · 보관 3일째'), findsOneWidget);
    await _end(tester, m);
  });

  testWidgets('재료 추가 버튼은 처음에 숨어 있다가 아래로 스크롤하면 아래에서 올라온다', (tester) async {
    final m = await _pump(tester);
    AnimatedSlide slide() => tester.widget<AnimatedSlide>(find.ancestor(of: find.text('재료 추가'), matching: find.byType(AnimatedSlide)));
    expect(slide().offset, isNot(Offset.zero));
    final pill = tester.widget<Container>(find.ancestor(of: find.text('재료 추가'), matching: find.byType(Container)).first);
    expect((pill.decoration! as BoxDecoration).boxShadow, isNull, reason: '버튼 주변 번짐 효과 없음');
    await tester.drag(find.byType(ListView), const Offset(0, -300));
    await tester.pumpAndSettle();
    expect(slide().offset, Offset.zero);
    await tester.drag(find.byType(ListView), const Offset(0, 600));
    await tester.pumpAndSettle();
    expect(slide().offset, isNot(Offset.zero));
    await _end(tester, m);
  });
}
