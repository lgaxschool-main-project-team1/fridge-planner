import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app_model.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/features/analysis/monthly_reports_screen.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Model extends AppModel {
  _Model(super.session);

  @override
  DateTime get today => DateTime(2026, 12, 8);
}

http.Response _json(Object value, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(value)),
  status,
  headers: {'content-type': 'application/json'},
);

void main() {
  testWidgets('부모가 종료된 달의 리포트를 생성한 뒤 완료 목록과 상세를 읽는다', (tester) async {
    SharedPreferences.setMockInitialValues({});
    tester.view.physicalSize = const Size(480, 1500);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final requested = <Object?>[];
    int polls = 0;
    const summary = {
      'report_id': 'j1',
      'child_id': 'k2',
      'month': '2026-11',
      'data_source': 'mock',
    };
    final session = await Session.create(
      client: MockClient((request) async {
        final path = request.url.path;
        if (path.endsWith('/monthly-reports')) {
          if (request.method == 'POST') {
            requested.add(jsonDecode(request.body));
            return _json({'job_id': 'j1'}, 202);
          }
          return _json({
            'items': [if (polls >= 2) summary],
            'next_cursor': null,
          });
        }
        if (path.endsWith('/jobs/j1')) {
          polls++;
          return _json({
            'job_id': 'j1',
            'graph': 'monthly_report',
            'status': polls == 1 ? 'queued' : 'completed',
            'result_status': polls == 1 ? null : 'approved',
            'version': polls,
          });
        }
        if (path.endsWith('/monthly-reports/j1')) {
          return _json({
            ...summary,
            'report': {
              'end_date': '2026-11-30',
              'complete': true,
              'school_lunch': {
                'confirmed_meals': 17,
                'food_groups': {'채소': 12},
              },
              'dinner': {'confirmed_meals': 19, 'unconfirmed_meals': 2},
              'tastes': {'브로콜리': 3},
              'taste_total': 3,
              'next_month_note': 'needs_confirmation',
              'next_month_held': {'needs_confirmation': 4, 'excluded': 1},
            },
          });
        }
        return _json({'items': []});
      }),
    );
    session
      ..mode = AppMode.live
      ..role = 'parent'
      ..householdId = 'h'
      ..profile = Profile.fromJson({
        'members': [
          {'member_id': 'k1', 'kind': 'child', 'nickname': '하늘'},
          {'member_id': 'k2', 'kind': 'child', 'nickname': '바다'},
        ],
      });
    final model = _Model(session);
    addTearDown(model.dispose);
    await tester.pumpWidget(
      MaterialApp(home: MonthlyReportsScreen(model: model)),
    );
    await tester.pumpAndSettle();

    expect(find.text('2026년 11월'), findsOneWidget);
    await tester.tap(find.text('바다'));
    await tester.pump();
    await tester.tap(find.text('리포트 생성'));
    await tester.pumpAndSettle();
    expect(requested, [
      {'child_id': 'k2', 'month': '2026-11', 'data_source': 'demo_30d'},
    ]);
    expect(find.text('리포트를 만드는 중이에요'), findsOneWidget);

    await tester.pump(const Duration(seconds: 2));
    await tester.pumpAndSettle();
    expect(find.text('2026-11-30까지 기준 · 한 달 전체 집계'), findsOneWidget);
    expect(find.text('부모가 확인한 급식 점심 17끼'), findsOneWidget);
    expect(find.text('먹었다고 확인한 저녁 19끼'), findsOneWidget);
    expect(find.text('집계 제외 · 미확인 2끼 · 먹지 않음 0끼 · 기록 없음 0일'), findsOneWidget);
    expect(find.text('확인 필요 4개'), findsOneWidget);
    expect(find.text('2026-11 · 바다'), findsOneWidget);
  });
}
