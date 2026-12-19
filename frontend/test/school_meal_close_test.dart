import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app_model.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/data/demo/demo_school_meal.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/features/lunch/schedule_draft.dart';
import 'package:mobile/features/lunch/school_meal_screens.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// 처음 설정의 아이 등록: 급식을 저장하면 결과 화면('급식을 저장했어요') 없이 바로 돌아온다.
/// 급식 탭에서 열면 지금처럼 결과 화면을 보여 준다.
void main() {
  Future<String> savedJob(DemoSchoolMealBackend b) async {
    final st = await b.source('jiwoo');
    final (schools, _) = await b.searchSchools('원잇');
    await b.putSource('jiwoo', expectedVersion: st.version, kind: 'elementary_school', schoolId: schools.first.schoolId);
    final id = await b.importNeis('jiwoo', '2026-12-01', '2026-12-31');
    Future<JobSnapshot> wait() async {
      for (var i = 0; i < 40; i++) {
        final s = await b.jobs.job(id);
        if (s.status != 'queued' && s.status != 'running') return s;
        await Future<void>.delayed(const Duration(milliseconds: 100));
      }
      fail('시연 작업이 끝나지 않았어요');
    }

    final s = await wait();
    final d = ScheduleDraft.fromPending(s.pending!);
    d.cells[2]
      ..empty = true
      ..reviewed = true;
    await b.jobs.respond(s, 'confirm_schedule_cells', d.toAnswer());
    expect((await wait()).status, 'completed');
    return id;
  }

  Future<(AppModel, String)> setUp(WidgetTester tester) async {
    SharedPreferences.setMockInitialValues({'mode': 'demo'});
    FlutterSecureStorage.setMockInitialValues({});
    final s = await Session.create(client: MockClient((_) async => http.Response('{}', 404)));
    final m = AppModel(s);
    final id = (await tester.runAsync(() => savedJob(m.schoolMeals as DemoSchoolMealBackend)))!;
    return (m, id);
  }

  Future<bool?> open(WidgetTester tester, AppModel m, String id, {required bool close}) async {
    bool? result;
    await tester.pumpWidget(AppScope(
      model: m,
      child: MaterialApp(
        home: Builder(
          builder: (context) => TextButton(
            onPressed: () async => result = await Navigator.of(context)
                .push<bool>(MaterialPageRoute(builder: (_) => AppScope(model: m, child: SchoolMealJobScreen(jobId: id, closeWhenSaved: close)))),
            child: const Text('열기'),
          ),
        ),
      ),
    ));
    await tester.tap(find.text('열기'));
    for (var i = 0; i < 10; i++) {
      await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 50)));
      await tester.pump();
    }
    await tester.pumpAndSettle();
    return result;
  }

  testWidgets('아이 등록에서 열면 저장 뒤 결과 화면 없이 바로 돌아온다', (tester) async {
    final (m, id) = await setUp(tester);
    final result = await open(tester, m, id, close: true);
    expect(result, isTrue);
    expect(find.text('급식을 저장했어요'), findsNothing);
    expect(find.text('급식 화면으로'), findsNothing);
    expect(find.text('열기'), findsOneWidget);
    await _finish(tester, m);
  });

  testWidgets('급식 탭에서 열면 지금처럼 결과 화면을 보여 준다', (tester) async {
    final (m, id) = await setUp(tester);
    await open(tester, m, id, close: false);
    expect(find.text('급식을 저장했어요'), findsOneWidget);
    expect(find.text('급식 화면으로'), findsOneWidget);
    await _finish(tester, m);
  });
}

/// 화면과 상태를 닫고 남은 타이머(작업 조회 등)를 흘려보낸다
Future<void> _finish(WidgetTester tester, AppModel m) async {
  await tester.pumpWidget(const SizedBox());
  m.dispose();
  await tester.pump(const Duration(minutes: 1));
}
