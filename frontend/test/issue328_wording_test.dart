import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/data/job_backend.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/features/dinner/dinner_flow_screen.dart';
import 'package:mobile/features/jobs/job_runner.dart';
import 'package:mobile/features/today/meal_record_card.dart';
import 'package:shared_preferences/shared_preferences.dart';

// #328 R2 V1(격리 앱 A7 흐름, 12/11)에서 찾은 화면 문구 4건.

class _FakeBackend implements JobBackend {
  _FakeBackend(Json pending)
      : snap = JobSnapshot(jobId: 'j1', graph: 'dinner_plan', status: 'needs_input', version: 5, resultStatus: null, result: null, pending: pending);
  final JobSnapshot snap;
  @override
  bool get isMock => true;
  @override
  Future<JobSnapshot> job(String jobId) async => snap;
  @override
  Future<JobSnapshot> respond(JobSnapshot job, String type, Json data) async => snap;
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

Future<void> _pump(WidgetTester tester, Json pending) async {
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
}

Json _item(String id, String name, {String source = 'photo', String? status}) =>
    {'ingredient_id': id, 'name': name, 'source': source, 'pantry': false, 'status': status};

void main() {
  testWidgets('재료 아래 상태 설명을 생략하고 미응답 여부는 확인 필요로 표시한다', (tester) async {
    await _pump(tester, {
      'type': 'confirm_ingredients',
      'final': false,
      'items': [_item('beef', '소고기 등심'), _item('onion', '양파')],
    });
    expect(find.text('아직 확인하지 않았어요'), findsNothing);
    expect(find.text('확인 필요'), findsNWidgets(2));

    await tester.tap(find.text('있어요').first);
    await tester.pump();
    expect(find.text('있어요로 확인했어요'), findsNothing);
    expect(find.text('아직 확인하지 않았어요'), findsNothing);
    expect(find.text('확인 필요'), findsOneWidget, reason: '고르지 않은 양파만 남는다');

    await tester.tap(find.text('없어요').last);
    await tester.pump();
    expect(find.text('없어요로 답했어요'), findsNothing);
    expect(find.text('확인 필요'), findsNothing);
    expect(find.text('아직 확인하지 않았어요'), findsNothing);
  });

  testWidgets('사진 없이 확인하는 마지막 질문에는 사진 문구를 쓰지 않는다', (tester) async {
    await _pump(tester, {
      'type': 'confirm_ingredients',
      'final': true,
      'items': [_item('beef', '소고기 등심'), _item('rice', '밥')],
    });
    expect(find.text('마지막 확인이에요'), findsOneWidget);
    expect(find.textContaining('사진으로 찾지 못한'), findsNothing);
    expect(find.textContaining('있어요/없어요를 눌러 주세요.'), findsOneWidget);
  });

  testWidgets('사진 출처가 아닌 재료는 status가 있어도 사진 문구를 쓰지 않는다(#376 리뷰)', (tester) async {
    await _pump(tester, {
      'type': 'confirm_ingredients',
      'final': true,
      'items': [_item('beef', '소고기 등심', source: 'stock', status: 'not_seen')],
    });
    expect(find.textContaining('사진으로 찾지 못한'), findsNothing);
  });

  testWidgets('사진에서 못 찾은 재료가 있는 마지막 질문은 사진 문구를 그대로 쓴다', (tester) async {
    await _pump(tester, {
      'type': 'confirm_ingredients',
      'final': true,
      'items': [_item('tofu', '두부', status: 'not_seen')],
    });
    expect(find.textContaining('사진으로 찾지 못한 재료를 직접 골라 주세요'), findsOneWidget);
  });

  test('장보기 문구는 받침에 맞춰 을/를을 붙인다', () {
    expect(alternativeBuyLine(['다진 마늘']), '다진 마늘을 사서 원래 메뉴로');
    expect(alternativeBuyLine(['설탕', '두부']), '설탕, 두부를 사서 원래 메뉴로');
    expect(alternativeBuyLine([]), '필요한 재료를 사서 원래 메뉴로');
  });

  test('식후 기록 머리말은 계획 날짜에 맞춰 오늘·어제·날짜로 쓴다', () {
    final today = DateTime(2026, 12, 11, 9);
    expect(dinnerDayLabel('2026-12-11', today), '오늘 저녁');
    expect(dinnerDayLabel('2026-12-10', today), '어제 저녁');
    expect(dinnerDayLabel('2026-12-08', today), '12월 8일 저녁');
    expect(dinnerDayLabel(null, today), '저녁');
    expect(dinnerDayLabel('2026-01-01', DateTime(2026, 1, 2)), '어제 저녁');
  });
}
