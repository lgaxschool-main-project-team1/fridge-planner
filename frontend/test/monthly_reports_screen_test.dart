import 'dart:async';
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

const _summary = {
  'report_id': 'j1',
  'child_id': 'k2',
  'month': '2026-11',
  'data_source': 'mock',
};

const _detail = {
  ..._summary,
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
    // graph_d.py MENU_FIELDS와 같은 모양(menu_id·version·name·main_food_group)
    'next_month_menus': [
      {
        'menu_id': 'C001',
        'version': 3,
        'name': '두부 채소 카레',
        'main_food_group': '단백질',
      },
    ],
    'next_month_note': null,
    'next_month_held': {'needs_confirmation': 4, 'excluded': 1},
  },
};

http.Response _job(int version, String status, [String? result]) => _json({
  'job_id': 'j1',
  'graph': 'monthly_report',
  'status': status,
  'result_status': result,
  'version': version,
});

/// 부모 세션으로 화면을 연다. 첫 목록 조회가 끝나기를 기다리지 않는다.
Future<void> _open(
  WidgetTester tester,
  Future<http.Response> Function(http.Request) handler,
) async {
  SharedPreferences.setMockInitialValues({});
  tester.view.physicalSize = const Size(480, 1600);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final session = await Session.create(client: MockClient(handler));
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
}

/// 진행 표시가 돌고 있어 pumpAndSettle을 쓸 수 없을 때 응답(마이크로태스크)만 흘려보낸다.
Future<void> _flush(WidgetTester tester) async {
  for (var i = 0; i < 5; i++) {
    await tester.pump();
  }
}

void main() {
  testWidgets('부모가 종료된 달의 리포트를 생성한 뒤 완료 목록과 상세를 읽는다', (tester) async {
    final requested = <Object?>[];
    int polls = 0;
    await _open(tester, (request) async {
      final path = request.url.path;
      if (path.endsWith('/monthly-reports')) {
        if (request.method == 'POST') {
          requested.add(jsonDecode(request.body));
          return _json({'job_id': 'j1'}, 202);
        }
        return _json({
          'items': [if (polls >= 2) _summary],
          'next_cursor': null,
        });
      }
      if (path.endsWith('/jobs/j1')) {
        polls++;
        return polls == 1
            ? _job(polls, 'queued')
            : _job(polls, 'completed', 'approved');
      }
      if (path.endsWith('/monthly-reports/j1')) return _json(_detail);
      return _json({'items': []});
    });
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
    expect(find.text('두부 채소 카레'), findsOneWidget);
    expect(find.text('확인 필요 4개'), findsOneWidget);
    expect(find.text('2026-11 · 바다'), findsOneWidget);
  });

  testWidgets('첫 목록 조회 중 리포트가 완료되면 그 조회가 끝난 뒤 완료 목록을 다시 읽는다', (tester) async {
    final firstList = Completer<http.Response>();
    int lists = 0;
    int polls = 0;
    await _open(tester, (request) async {
      final path = request.url.path;
      if (path.endsWith('/monthly-reports')) {
        if (request.method == 'POST') return _json({'job_id': 'j1'}, 202);
        lists++;
        // 첫 GET은 리포트가 완료되기 전 시점의 빈 목록을 늦게 돌려준다.
        if (lists == 1) return firstList.future;
        return _json({
          'items': [_summary],
          'next_cursor': null,
        });
      }
      if (path.endsWith('/jobs/j1')) {
        polls++;
        return polls == 1
            ? _job(polls, 'queued')
            : _job(polls, 'completed', 'approved');
      }
      if (path.endsWith('/monthly-reports/j1')) return _json(_detail);
      return _json({'items': []});
    });
    await _flush(tester);
    expect(lists, 1);

    await tester.tap(find.text('바다'));
    await tester.pump();
    await tester.tap(find.text('리포트 생성'));
    await _flush(tester);
    expect(find.text('리포트를 만드는 중이에요'), findsOneWidget);

    await tester.pump(const Duration(seconds: 2));
    await _flush(tester);
    // 상세는 열리고, 완료 후 목록 요청은 진행 중인 첫 조회 뒤로 미뤄진다.
    expect(polls, 2);
    expect(find.text('2026-11-30까지 기준 · 한 달 전체 집계'), findsOneWidget);
    expect(lists, 1);

    firstList.complete(_json({'items': [], 'next_cursor': null}));
    await tester.pumpAndSettle();
    expect(lists, 2);
    expect(find.text('2026-11 · 바다'), findsOneWidget);
    expect(find.text('아직 완료된 리포트가 없어요.'), findsNothing);
    expect(find.text('2026-11-30까지 기준 · 한 달 전체 집계'), findsOneWidget);
  });

  for (final (status, retry) in [('failed', true), ('expired', false)]) {
    testWidgets('작업이 $status로 끝나면 재생성 안내는 failed일 때만 보인다', (tester) async {
      await _open(tester, (request) async {
        final path = request.url.path;
        if (path.endsWith('/monthly-reports')) {
          if (request.method == 'POST') return _json({'job_id': 'j1'}, 202);
          return _json({'items': [], 'next_cursor': null});
        }
        if (path.endsWith('/jobs/j1')) return _job(1, status);
        return _json({'items': []});
      });
      await tester.pumpAndSettle();

      await tester.tap(find.text('리포트 생성'));
      await tester.pumpAndSettle();
      expect(find.text('리포트를 만들지 못했어요'), findsOneWidget);
      expect(
        find.text('같은 아이와 달로 다시 생성할 수 있어요.'),
        retry ? findsOneWidget : findsNothing,
      );
    });
  }
}
