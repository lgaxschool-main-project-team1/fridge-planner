import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/core/widgets.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/data/job_backend.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/features/jobs/job_runner.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:mobile/data/demo/demo_backend.dart';
import 'package:mobile/features/challenge/challenge_store.dart';
import 'package:mobile/features/family/allergy_editor.dart';
import 'package:mobile/features/today/today_screen.dart' show visibleCandidateIndex;

// PR #232 CodeRabbit 리뷰 회귀 테스트
void main() {
  test('알레르기 재료 하나를 지워도 남은 재료의 오류 표시는 유지되고 위치가 당겨진다', () {
    final d = AllergyDraft('present', ['브로콜리', '우유', '가지'])..invalid.addAll({0, 2});
    d.removeAt(0);
    expect(d.ingredients, ['우유', '가지']);
    expect(d.invalid, {1}, reason: '가지(원래 2)는 1로 당겨지고 오류 표시 유지');
  });

  test('이전에 고른 후보가 새 목록에 없으면 첫 후보를 보이고 보낸다', () {
    final opts = [
      {'candidate_id': 'a'},
      {'candidate_id': 'b'},
    ];
    expect(visibleCandidateIndex(opts, 'b'), 1);
    expect(visibleCandidateIndex(opts, 'old'), 0);
    expect(visibleCandidateIndex(opts, null), 0);
  });

  test('도전 채소를 바꾸면 새 도장판은 이전 채소 기록을 세지 않는다', () {
    final c = ChallengeStore(demo: true);
    expect(c.tastedCount('jiwoo'), greaterThan(0));
    c
      ..stop()
      ..pick('carrot')
      ..start();
    expect(c.tastedCount('jiwoo'), 0);
    c
      ..stop()
      ..pick('broccoli')
      ..start();
    expect(c.tastedCount('jiwoo'), greaterThan(0), reason: '이전 기록은 보존');
  });

  test('시연 이력도 limit만큼 주고 남으면 다음 커서를 준다', () async {
    final b = DemoJobBackend();
    b.seedApprovedPlan('2026-11-30');
    b.seedApprovedPlan('2026-12-01');
    final (p1, next) = await b.planPage(limit: 1);
    expect(p1.map((e) => e.mealDate), ['2026-12-01']);
    expect(next, isNotNull);
    final (p2, last) = await b.planPage(limit: 1, cursor: next);
    expect(p2.map((e) => e.mealDate), ['2026-11-30']);
    expect(last, isNull);
  });

  test('#231 폴링 간격: 처음 30초는 2초, 이후 5초', () {
    expect(pollDelay(Duration.zero), const Duration(seconds: 2));
    expect(pollDelay(const Duration(seconds: 29)), const Duration(seconds: 2));
    expect(pollDelay(const Duration(seconds: 30)), const Duration(seconds: 5));
  });

  test('늦게 도착한 낮은 버전의 조회 결과는 최신 상태를 덮어쓰지 않는다', () async {
    final b = _Fake();
    final r = JobRunner(b, 'j1');
    b.version = 5;
    await r.refresh();
    expect(r.snap!.version, 5);
    b.version = 3; // 응답 전에 보낸 조회가 늦게 도착
    await r.refresh();
    expect(r.snap!.version, 5);
    r.dispose();
  });

  test('복원 때 첫 조회 503 뒤 재조회가 404면 저장된 작업과 메뉴 기억을 정리한다', () async {
    SharedPreferences.setMockInitialValues({'dinnerJob:t:2026-12-01': 'gone', 'dinnerJob:t:2026-12-01:menu': '두부조림'});
    final prefs = await SharedPreferences.getInstance();
    final b = _Fake()..script = [503, 404];
    final f = DinnerFlow(backend: b, prefs: prefs, scope: 't', mealDate: '2026-12-01');
    await f.restore();
    expect(prefs.getString('dinnerJob:t:2026-12-01'), 'gone');
    await Future.delayed(const Duration(milliseconds: 3400));
    expect(prefs.getString('dinnerJob:t:2026-12-01'), isNull);
    expect(prefs.getString('dinnerJob:t:2026-12-01:menu'), isNull);
    expect(f.runner, isNull);
    f.dispose();
  });

  test('첫 작업 조회가 503이면 같은 작업을 다시 조회한다', () async {
    final b = _Fake()..failFirst = true;
    final r = JobRunner(b, 'j1');
    await r.refresh();
    expect(r.snap, isNull);
    expect(r.error?.status, 503);
    await Future.delayed(const Duration(milliseconds: 3300));
    expect(r.snap?.status, 'needs_input');
    expect(b.jobCalls, 2);
    r.dispose();
  });

  testWidgets('선택형 버튼은 화면 읽기 프로그램에 선택 상태를 전달한다', (tester) async {
    final handle = tester.ensureSemantics();
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: Column(children: [
          OptBtn('있어요', selected: true, onTap: () {}),
          OptBtn('없어요', onTap: () {}),
        ]),
      ),
    ));
    final yes = tester.getSemantics(find.bySemanticsLabel('있어요')).getSemanticsData();
    final no = tester.getSemantics(find.bySemanticsLabel('없어요')).getSemanticsData();
    expect(yes.label, '있어요', reason: '이름을 한 번만 읽는다');
    expect(yes.flagsCollection.isSelected.toString(), contains('isTrue'));
    expect(no.flagsCollection.isSelected.toString(), isNot(contains('isTrue')));
    handle.dispose();
  });

  test('시작 응답 전에 흐름이 폐기되면 작업을 연결하지 않는다', () async {
    SharedPreferences.setMockInitialValues({});
    final prefs = await SharedPreferences.getInstance();
    final b = _Fake()..startGate = Completer<void>();
    final f = DinnerFlow(backend: b, prefs: prefs, scope: 't', mealDate: '2026-12-01');
    final started = f.start();
    f.dispose();
    b.startGate!.complete();
    await started;
    expect(f.runner, isNull);
    expect(b.jobCalls, 0);
    expect(prefs.getString('dinnerJob:t:2026-12-01'), isNull);
  });
}

class _Fake implements JobBackend {
  bool failFirst = false;
  int jobCalls = 0;
  int version = 2;
  List<int> script = [];
  Completer<void>? startGate;

  @override
  bool get isMock => true;
  @override
  Future<JobSnapshot> job(String jobId) async {
    jobCalls++;
    if (failFirst && jobCalls == 1) throw ApiException(503, code: 'JOB_STORE_UNAVAILABLE');
    if (script.isNotEmpty) {
      final st = script.removeAt(0);
      throw ApiException(st, code: st == 404 ? 'JOB_NOT_FOUND' : 'JOB_STORE_UNAVAILABLE');
    }
    return JobSnapshot(jobId: jobId, graph: 'dinner_plan', status: 'needs_input', version: version, pending: {'type': 'choose_menu'}, resultStatus: null, result: null);
  }

  @override
  Future<String> startDinner(String mealDate) async {
    await startGate?.future;
    return 'j1';
  }

  @override
  Future<List<DinnerPlanItem>> plansBetween(String start, String end) async => const [];

  @override
  dynamic noSuchMethod(Invocation invocation) => throw UnimplementedError();
}
