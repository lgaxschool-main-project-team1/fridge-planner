import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/core/widgets.dart';
import 'package:mobile/data/job_backend.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/data/stock_check.dart';
import 'package:mobile/features/dinner/dinner_flow_screen.dart';
import 'package:mobile/features/jobs/job_runner.dart';
import 'package:shared_preferences/shared_preferences.dart';

// 등록 재고를 먼저 쓰는 재료 확인(#331). 형식은 R2 #330·R6 #329 합의안 기준(08 명세 확정 전).

/// confirm_ingredients 대기 하나를 돌려주고, 받은 응답을 기록하는 가짜 백엔드
class _FakeBackend implements JobBackend {
  _FakeBackend(Json pending)
      : snap = JobSnapshot(jobId: 'j1', graph: 'dinner_plan', status: 'needs_input', version: 5, resultStatus: null, result: null, pending: pending);
  final sent = <Json>[];
  final JobSnapshot snap;
  @override
  bool get isMock => true;
  @override
  Future<JobSnapshot> job(String jobId) async => snap;
  @override
  Future<JobSnapshot> respond(JobSnapshot job, String type, Json data) async {
    sent.add({'type': type, ...data});
    return JobSnapshot(jobId: 'j1', graph: 'dinner_plan', status: 'running', version: 6, pending: null, resultStatus: null, result: null);
  }

  @override
  Future<String> startDinner(String mealDate) async => 'j1';
  @override
  Future<DinnerPlanDetail> plan(String planId) => throw UnimplementedError();
  @override
  Future<List<DinnerPlanItem>> plansBetween(String start, String end) async => const [];
  @override
  Future<(List<DinnerPlanItem>, String?)> planPage({String? cursor, int limit = 20}) async => (const <DinnerPlanItem>[], null);
  @override
  Future<String> uploadImage(String imageType, File? file, String action) async => 'img';
}

String _ago(Duration d) => DateTime.now().toUtc().subtract(d).toIso8601String();

Json _item(String id, String name, {Json? stock}) =>
    {'ingredient_id': id, 'name': name, 'source': 'manual', 'pantry': false, 'status': null, 'stock': ?stock};

Json _stockPending() => {
      'type': 'confirm_ingredients',
      'final': false,
      'stock_status': 'ok',
      'photo_option': true,
      'known': [
        {'ingredient_id': 'egg', 'name': '계란', 'stock': {'state': 'recent', 'origin': 'parent', 'present': true, 'checked_at': _ago(Duration.zero)}},
      ],
      'items': [
        _item('tofu', '두부', stock: {'state': 'stale', 'origin': 'parent', 'present': true, 'checked_at': _ago(const Duration(hours: 72))}),
        _item('spinach', '시금치', stock: {'state': 'observed', 'origin': 'vision', 'checked_at': _ago(Duration.zero)}),
        _item('carrot', '당근', stock: {'state': 'recent', 'origin': 'parent', 'present': false, 'checked_at': _ago(const Duration(hours: 24))}),
        _item('radish', '무'),
      ],
    };

Future<(_FakeBackend, JobRunner, DinnerFlow)> _pump(WidgetTester tester, Json pending) async {
  tester.view.physicalSize = const Size(1080, 2400);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  SharedPreferences.setMockInitialValues({});
  final prefs = await SharedPreferences.getInstance();
  final backend = _FakeBackend(pending);
  final flow = DinnerFlow(backend: backend, prefs: prefs, scope: 't', mealDate: '2026-12-01');
  final runner = JobRunner(backend, 'j1');
  await runner.refresh();
  await tester.pumpWidget(MaterialApp(home: Scaffold(body: CheckView(flow: flow, runner: runner))));
  await tester.pump();
  return (backend, runner, flow);
}

void main() {
  group('문구(신선도·소비기한은 말하지 않는다)', () {
    final now = DateTime.utc(2026, 12, 10, 3); // KST 12:00
    test('확인 시점은 KST 날짜 차이로 말한다', () {
      expect(stockWhen(null, now), '');
      expect(stockWhen(DateTime.utc(2026, 12, 9, 16), now), '오늘'); // KST 12/10 01:00
      expect(stockWhen(DateTime.utc(2026, 12, 9, 14), now), '어제'); // KST 12/9 23:00
      expect(stockWhen(DateTime.utc(2026, 12, 7, 3), now), '3일 전');
    });
    test('등록 근거별 질문', () {
      expect(stockAskText(StockInfo(state: 'stale', origin: 'parent', present: true, checkedAt: DateTime.utc(2026, 12, 7, 3)), now),
          '3일 전 확인했어요 · 지금도 있나요?');
      expect(stockAskText(const StockInfo(state: 'observed', origin: 'vision'), now), '사진에서 본 적 있어요 · 지금도 있나요?');
      expect(stockAskText(const StockInfo(state: 'recent', origin: 'parent', present: false), now), "'없어요'로 등록했어요 · 지금은 있나요?");
      expect(stockKnownText(null, now), '등록한 재료로 확인했어요');
    });
    test('필드가 없거나 형식이 다르면 기존 화면으로 둔다', () {
      expect(StockCheck.fromPending({'type': 'confirm_ingredients', 'items': []}).isStockFirst, isFalse);
      expect(StockCheck.fromPending({'known': 'x', 'stock_status': 3, 'photo_option': 'yes'}).isStockFirst, isFalse);
      expect(StockInfo.from({'origin': 'parent'}), isNull);
      expect(StockInfo.from('recent'), isNull);
    });
  });

  testWidgets('등록 재료는 표시만 하고 응답에 넣지 않으며, 나머지는 근거와 함께 한 탭으로 묻는다', (tester) async {
    final (backend, runner, flow) = await _pump(tester, _stockPending());

    expect(find.text('계란'), findsOneWidget);
    expect(find.text('등록한 재료로 확인 · 오늘 확인'), findsOneWidget);
    expect(find.text('3일 전 확인했어요 · 지금도 있나요?'), findsOneWidget);
    expect(find.text('오늘 · 사진에서 본 적 있어요 · 지금도 있나요?'), findsOneWidget);
    expect(find.text("어제 '없어요'로 등록했어요 · 지금은 있나요?"), findsOneWidget);
    expect(find.text('사진 없이 확인해요'), findsOneWidget, reason: '등록 근거가 없는 재료는 일반 질문');
    expect(find.text('확인된 재료 1 / 5', findRichText: true), findsOneWidget, reason: '등록 재료는 확인된 것으로 센다');
    expect(find.text('사진 확인 전'), findsNothing);
    expect(find.text('냉장고 사진을 먼저 확인해 주세요'), findsNothing, reason: '사진 없이 바로 진행');

    final yes = find.byWidgetPredicate((w) => '${w.key}'.contains('ingredient-present:'));
    expect(yes, findsNWidgets(4));
    for (var i = 0; i < 3; i++) {
      await tester.ensureVisible(yes.at(i));
      await tester.tap(yes.at(i));
      await tester.pump();
    }
    expect(backend.sent, isEmpty);
    expect(tester.widget<Btn>(find.byType(Btn).last).onTap, isNull);
    final no = find.text('없어요').last;
    await tester.ensureVisible(no);
    await tester.tap(no);
    await tester.pump();
    expect(find.text('무 부족 확인하고 계속하기'), findsOneWidget, reason: '제출 전에 없다고 답한 재료를 보여 준다');
    await tester.ensureVisible(find.byType(Btn).last);
    await tester.tap(find.byType(Btn).last);
    await tester.pump();

    expect(backend.sent, hasLength(1));
    final items = (backend.sent.single['items'] as List).cast<Map>();
    expect(items.map((e) => e['ingredient_id']), ['tofu', 'spinach', 'carrot', 'radish']);
    expect(items.map((e) => e['present']), [true, true, true, false]);
    expect(backend.sent.single.containsKey('use_photo'), isFalse);
    runner.dispose();
    flow.dispose();
  });

  testWidgets('사진 확인은 보조 선택지이고 use_photo만 보낸다(R2 #330)', (tester) async {
    final (backend, runner, flow) = await _pump(tester, _stockPending());
    // 하나 답해 둬도 사진 선택 응답에는 섞지 않는다
    final yes = find.byWidgetPredicate((w) => '${w.key}'.contains('ingredient-present:'));
    await tester.ensureVisible(yes.first);
    await tester.tap(yes.first);
    await tester.pump();

    await tester.scrollUntilVisible(
      find.text('냉장고 사진으로 확인하기').hitTestable(), 180, scrollable: find.byType(Scrollable),
    );
    await tester.tap(find.text('냉장고 사진으로 확인하기'));
    await tester.pump();

    expect(backend.sent, [
      {'type': 'confirm_ingredients', 'use_photo': true},
    ]);
    runner.dispose();
    flow.dispose();
  });

  testWidgets('재고 조회 실패면 안내 후 사진 없이 일반 질문으로 진행한다', (tester) async {
    final (_, runner, flow) = await _pump(tester, {
      'type': 'confirm_ingredients',
      'final': false,
      'stock_status': 'unavailable',
      'items': [_item('tofu', '두부'), _item('radish', '무')],
    });
    expect(find.text('등록한 재료를 불러오지 못했어요'), findsOneWidget);
    expect(find.text('사진 없이 확인해요'), findsNWidgets(2));
    expect(find.text('냉장고 사진으로 확인하기'), findsNothing);
    expect(find.text('확인된 재료 0 / 2', findRichText: true), findsOneWidget);
    runner.dispose();
    flow.dispose();
  });

  testWidgets('등록 재고가 비어 있으면 그 사실을 알리고 묻는다', (tester) async {
    final (_, runner, flow) = await _pump(tester, {
      'type': 'confirm_ingredients',
      'final': false,
      'stock_status': 'empty',
      'items': [_item('tofu', '두부')],
    });
    expect(find.text('등록한 재료가 아직 없어요'), findsOneWidget);
    expect(find.text('확인된 재료 0 / 1', findRichText: true), findsOneWidget);
    runner.dispose();
    flow.dispose();
  });

  testWidgets('새 필드가 없으면 기존 화면 그대로(안내·사진 선택지 없음)', (tester) async {
    final (_, runner, flow) = await _pump(tester, {
      'type': 'confirm_ingredients',
      'final': false,
      'items': [
        {'ingredient_id': 'radish', 'name': '무', 'source': 'photo', 'pantry': false, 'status': 'not_seen'},
      ],
    });
    expect(find.text('사진에서 찾지 못했어요'), findsOneWidget);
    expect(find.text('냉장고 사진으로 확인하기'), findsNothing);
    expect(find.text('등록한 재료를 불러오지 못했어요'), findsNothing);
    expect(find.text('등록한 재료가 아직 없어요'), findsNothing);
    expect(find.text('확인된 재료 0 / 1', findRichText: true), findsOneWidget);
    runner.dispose();
    flow.dispose();
  });
}
