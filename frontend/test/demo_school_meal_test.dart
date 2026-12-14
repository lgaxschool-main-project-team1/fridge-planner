import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/data/demo/demo_school_meal.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/features/lunch/schedule_draft.dart';

/// 시연 모드 급식 등록(팀 Mock): 출처 설정 → NEIS·식단표 사진 등록 → 칸 확인 → 저장/보류
void main() {
  Future<JobSnapshot> waitInput(DemoSchoolMealBackend b, String jobId) async {
    for (var i = 0; i < 40; i++) {
      final s = await b.jobs.job(jobId);
      if (s.status != 'queued' && s.status != 'running') return s;
      await Future<void>.delayed(const Duration(milliseconds: 100));
    }
    fail('시연 작업이 끝나지 않았어요');
  }

  test('처음 출처는 시연 유치원(사진 경로)이고, NEIS는 초등학교를 정해야 쓸 수 있다', () async {
    final b = DemoSchoolMealBackend();
    final st = await b.source('jiwoo');
    expect(st.source!.institutionName, '해맑은유치원');
    expect(st.source!.isNeis, isFalse);
    await expectLater(b.importNeis('jiwoo', '2026-12-01', '2026-12-31'),
        throwsA(isA<ApiException>().having((e) => e.code, 'code', 'NEIS_MEAL_SOURCE_REQUIRED')));
  });

  test('학교를 검색해 출처로 정하면 버전이 오르고, 이전 버전으로 저장하면 충돌이다', () async {
    final b = DemoSchoolMealBackend();
    final st = await b.source('jiwoo');
    final (schools, _) = await b.searchSchools('원잇');
    expect(schools.first.name, '원잇초등학교');
    final saved = await b.putSource('jiwoo', expectedVersion: st.version, kind: 'elementary_school', schoolId: schools.first.schoolId);
    expect(saved.version, st.version + 1);
    expect(saved.source!.isNeis, isTrue);
    await expectLater(b.putSource('jiwoo', expectedVersion: st.version, kind: 'kindergarten', institutionName: '다른 유치원'),
        throwsA(isA<ApiException>().having((e) => e.code, 'code', 'VERSION_CONFLICT')));
  });

  test('NEIS 체험: 읽지 못한 칸을 부모가 확인하면 5끼가 저장된다', () async {
    final b = DemoSchoolMealBackend();
    final st = await b.source('jiwoo');
    final (schools, _) = await b.searchSchools('원잇');
    await b.putSource('jiwoo', expectedVersion: st.version, kind: 'elementary_school', schoolId: schools.first.schoolId);
    final id = await b.importNeis('jiwoo', '2026-12-01', '2026-12-31');
    final s = await waitInput(b, id);
    expect(s.pendingType, 'confirm_schedule_cells');
    final d = ScheduleDraft.fromPending(s.pending!);
    expect(d.cells, hasLength(5));
    expect(d.openCount, 1, reason: '셋째 날은 메뉴가 없어 부모 확인이 필요하다');
    expect(d.cells.first.menus!.first.allergyNumbers, isNull, reason: '밥류는 번호가 없어 미확인');
    d.cells[2]
      ..empty = true
      ..reviewed = true;
    expect(d.ready, isTrue);
    await b.jobs.respond(s, 'confirm_schedule_cells', d.toAnswer());
    final done = await waitInput(b, id);
    expect(done.status, 'completed');
    expect(done.result!['saved_count'], 5);
    expect(schoolMealResultText(done).$2, contains('5끼'));
  });

  test('식단표 사진 체험: 잘린 범위·날짜 없는 칸을 확인해야 저장되고, 아니면 보류된다', () async {
    final b = DemoSchoolMealBackend();
    final imageId = await b.jobs.uploadImage('meal_schedule', null, 'demo');
    final id = await b.importPhoto('jiwoo', '해맑은유치원', imageId);
    final s = await waitInput(b, id);
    final d = ScheduleDraft.fromPending(s.pending!);
    expect(d.standardNumbers, isFalse);
    expect(d.ranges.single.issueId, 'range-1');
    expect(d.imageIssues, ['glare']);
    expect(d.cells.where((c) => c.date == null), hasLength(1));
    expect(d.ready, isFalse);

    // 칸은 채웠지만 잘린 범위를 확인하지 않고 보내면(앱은 막지만) 서버처럼 보류한다
    d.cells.firstWhere((c) => c.date == null)
      ..date = '2026-12-03'
      ..reviewed = true;
    await b.jobs.respond(s, 'confirm_schedule_cells', d.toAnswer());
    final held = await waitInput(b, id);
    expect(held.result!['status'], 'held');
    expect(held.result!['reason'], 'needs_confirmation');
  });

  test('식단표 사진 체험: 모두 확인하면 저장된다', () async {
    final b = DemoSchoolMealBackend();
    final id = await b.importPhoto('jiwoo', '해맑은유치원', 'demo-image');
    final s = await waitInput(b, id);
    final d = ScheduleDraft.fromPending(s.pending!);
    d.cells.firstWhere((c) => c.date == null)
      ..date = '2026-12-03'
      ..reviewed = true;
    d.ranges.single.resolved = true;
    expect(d.ready, isTrue);
    await b.jobs.respond(s, 'confirm_schedule_cells', d.toAnswer());
    final done = await waitInput(b, id);
    expect(done.result!['status'], 'approved');
    expect(done.result!['saved_count'], 5);
  });

  test('다른 기관 이름으로 사진을 등록하면 출처 불일치다', () async {
    final b = DemoSchoolMealBackend();
    await expectLater(b.importPhoto('jiwoo', '다른 유치원', 'demo-image'),
        throwsA(isA<ApiException>().having((e) => e.code, 'code', 'MEAL_SOURCE_MISMATCH')));
  });

  test('아이마다 다른 기관: 지우는 유치원, 서준은 어린이집이고 한 아이를 바꿔도 다른 아이는 그대로다', () async {
    final b = DemoSchoolMealBackend();
    final all = await b.sources();
    expect([for (final s in all) (s.childId, s.source!.institutionName)], [('jiwoo', '해맑은유치원'), ('seojun', '새싹어린이집')]);
    expect(all[1].source!.kind, 'daycare');

    final (schools, _) = await b.searchSchools('원잇');
    await b.putSource('jiwoo', expectedVersion: all[0].version, kind: 'elementary_school', schoolId: schools.first.schoolId);
    expect((await b.source('jiwoo')).source!.isNeis, isTrue);
    expect((await b.source('seojun')).source!.institutionName, '새싹어린이집');
    // 서준의 버전은 지우 저장으로 오르지 않는다
    expect((await b.source('seojun')).version, all[1].version);

    final (jiwooSrc, jiwooDays) = await b.meals('jiwoo', '2026-12-01', '2026-12-01');
    final (seojunSrc, seojunDays) = await b.meals('seojun', '2026-12-01', '2026-12-01');
    expect(jiwooSrc, schools.first.schoolId);
    expect(seojunSrc, 'photo:새싹어린이집');
    expect(jiwooDays.single.items.first.menu, isNot(seojunDays.single.items.first.menu));

    // 서준 기관 이름으로는 지우 급식을 등록할 수 없다
    await expectLater(b.importPhoto('jiwoo', '새싹어린이집', 'demo-image'),
        throwsA(isA<ApiException>().having((e) => e.code, 'code', 'MEAL_SOURCE_MISMATCH')));
    await expectLater(b.importNeis('seojun', '2026-12-01', '2026-12-31'),
        throwsA(isA<ApiException>().having((e) => e.code, 'code', 'NEIS_MEAL_SOURCE_REQUIRED')));
  });
}
