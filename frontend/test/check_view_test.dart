import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/core/widgets.dart';
import 'package:mobile/data/job_backend.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/features/dinner/dinner_flow_screen.dart';
import 'package:mobile/features/jobs/job_runner.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// confirm_ingredients 대기 하나를 돌려주고, 받은 응답을 기록하는 가짜 백엔드
class _FakeBackend implements JobBackend {
  final sent = <Json>[];
  final JobSnapshot snap = JobSnapshot(
    jobId: 'j1',
    graph: 'dinner_plan',
    status: 'needs_input',
    version: 5,
    resultStatus: null,
    result: null,
    pending: {
      'type': 'confirm_ingredients',
      'final': false,
      'items': [
        {'ingredient_id': 'radish', 'name': '무', 'source': 'photo', 'pantry': false, 'status': 'not_seen', 'retake_hint': {'fridge_zone': null, 'frame_region': null}},
        {'ingredient_id': 'soy_sauce', 'name': '간장', 'source': 'manual', 'pantry': true, 'status': null, 'retake_hint': {'fridge_zone': null, 'frame_region': null}},
      ],
    },
  );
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

void main() {
  testWidgets('빈칸·모름이 남으면 확정할 수 없고, 모름은 응답에 실리지 않는다(#199-1·3, state §6)', (tester) async {
    tester.view.physicalSize = const Size(1080, 2400);
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.reset);
    SharedPreferences.setMockInitialValues({});
    final prefs = await SharedPreferences.getInstance();
    final backend = _FakeBackend();
    final flow = DinnerFlow(backend: backend, prefs: prefs, scope: 't', mealDate: '2026-12-01');
    final runner = JobRunner(backend, 'j1');
    await runner.refresh();

    await tester.pumpWidget(MaterialApp(home: Scaffold(body: CheckView(flow: flow, runner: runner))));
    await tester.pump();

    Btn cta() => tester.widget<Btn>(find.byType(Btn).last);
    expect(cta().onTap, isNull);
    expect(find.text('확인이 필요한 재료가 남았어요'), findsOneWidget);

    // 무: 모름 → 위치 안내만, 여전히 확정 불가
    await tester.tap(find.text('모름').first);
    await tester.pump();
    expect(find.textContaining('직접 확인해 주세요'), findsOneWidget);
    expect(cta().onTap, isNull);

    // 기본 양념은 '모두 있어요'로 묶어서 답한다(pantry: true만)
    await tester.scrollUntilVisible(
      find.text('모두 있어요').hitTestable(), 140, scrollable: find.byType(Scrollable),
    );
    await tester.tap(find.text('모두 있어요'));
    await tester.pump();
    expect(find.text('모두 있어요 ✓'), findsOneWidget);
    expect(cta().onTap, isNull, reason: '무가 아직 모름');

    // 무: 이 재료 없이 추천받기
    await tester.scrollUntilVisible(
      find.textContaining('이 재료 없이 추천받기').hitTestable(), -140, scrollable: find.byType(Scrollable),
    );
    await tester.tap(find.textContaining('이 재료 없이 추천받기'));
    await tester.pump();
    expect(find.textContaining('없이 추천받을게요'), findsOneWidget);
    expect(cta().onTap, isNotNull);

    await tester.ensureVisible(find.byType(Btn).last);
    await tester.tap(find.byType(Btn).last);
    await tester.pump();

    expect(backend.sent, hasLength(1));
    final items = (backend.sent.single['items'] as List).cast<Map>();
    expect(items, [
      {'ingredient_id': 'radish', 'without': true},
      {'ingredient_id': 'soy_sauce', 'present': true},
    ]);
    for (final it in items) {
      expect(it.containsKey('present') && it['present'] == null, isFalse);
    }
    runner.dispose();
    flow.dispose();
  });
  testWidgets('미응답 일괄 선택은 없어요와 모름을 유지하고 자동 제출하지 않는다', (tester) async {
    tester.view.physicalSize = const Size(1080, 2400);
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.reset);
    SharedPreferences.setMockInitialValues({});
    final prefs = await SharedPreferences.getInstance();
    final backend = _FakeBackend();
    (backend.snap.pending!['items'] as List).insert(1, {
      'ingredient_id': 'tofu',
      'name': '두부',
      'pantry': false,
    });
    final flow = DinnerFlow(backend: backend, prefs: prefs, scope: 't', mealDate: '2026-12-01');
    final runner = JobRunner(backend, 'j1');
    addTearDown(runner.dispose);
    addTearDown(flow.dispose);
    await runner.refresh();
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: CheckView(flow: flow, runner: runner))));

    final absent = find.text('없어요').first;
    await tester.ensureVisible(absent);
    await tester.tap(absent);
    await tester.pump();
    final unknown = find.text('모름').at(1);
    await tester.ensureVisible(unknown);
    await tester.tap(unknown);
    await tester.pump();
    final bulk = find.text('미응답 재료 모두 있어요');
    await tester.ensureVisible(bulk);
    await tester.tap(bulk);
    await tester.pump();

    expect(backend.sent, isEmpty);
    expect(find.text('없어요로 답했어요'), findsOneWidget);
    expect(find.textContaining('직접 확인해 주세요'), findsOneWidget);
    expect(find.text('모두 있어요 ✓'), findsOneWidget);
    expect(find.widgetWithText(Btn, '확인이 필요한 재료가 남았어요'), findsOneWidget);
    expect(bulk, findsNothing);
  });

}
