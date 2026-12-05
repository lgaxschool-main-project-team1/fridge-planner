import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/data/job_backend.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/data/oneeat_api.dart';
import 'package:mobile/features/dinner/plan_history_screen.dart';
import 'package:mobile/features/jobs/job_runner.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// 같은 날 다시 승인한 저녁 계획의 순서와 승인 시각 표시(#211, R6 답변)
void main() {
  late SharedPreferences prefs;
  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    prefs = await SharedPreferences.getInstance();
  });

  DinnerPlanItem item(String id, String date, String? at) => DinnerPlanItem(id, date, 'approved', '메뉴 $id', at == null ? null : DateTime.parse(at));

  Json planJson(String id, String date, String at) => {
        'plan_id': id,
        'meal_date': date,
        'version': 1,
        'status': 'approved',
        'menu': {'name': '메뉴 $id'},
        'approved_at': at,
      };

  test('같은 식사일 안에서는 승인 시각 최신순, 날짜 순서는 그대로', () {
    final sorted = byLatestApproval([
      item('a', '2026-12-04', '2026-12-04T08:00:00Z'),
      item('b', '2026-12-04', '2026-12-04T09:30:00Z'),
      item('c', '2026-12-03', '2026-12-03T09:00:00Z'),
    ]);
    expect([for (final x in sorted) x.planId], ['b', 'a', 'c']);
  });

  test('승인 시각을 모르면 서버 순서를 유지한다', () {
    final sorted = byLatestApproval([item('a', '2026-12-04', null), item('b', '2026-12-04', null)]);
    expect([for (final x in sorted) x.planId], ['a', 'b']);
  });

  test('같은 날 계획이 여럿이면 최근 승인과 이전 승인을 구분하고, 하나면 표시하지 않는다', () {
    final items = byLatestApproval([
      item('a', '2026-12-04', '2026-12-04T08:00:00Z'),
      item('b', '2026-12-04', '2026-12-04T09:30:00Z'),
      item('c', '2026-12-03', '2026-12-03T09:00:00Z'),
    ]);
    expect(sameDayLabel(items, 0), '최근 승인');
    expect(sameDayLabel(items, 1), '이전 승인');
    expect(sameDayLabel(items, 2), isNull);
  });

  test('승인 시각은 한국 시간으로 보여 준다', () {
    expect(approvalTimeText(DateTime.parse('2026-12-04T09:05:00Z')), '12월 4일 18:05');
    expect(approvalTimeText(DateTime.parse('2026-12-04T16:30:00Z')), '12월 5일 01:30');
  });

  test('홈은 같은 날 여러 계획 중 가장 최근에 승인한 계획을 불러온다', () async {
    final opened = <String>[];
    final api = OneEatApi(
      ApiClient(
        baseUrl: 'https://example.test/api',
        token: () async => 'tkn',
        onUnauthorized: (_) {},
        client: MockClient((req) async {
          final path = req.url.path;
          if (path.endsWith('/dinner-plans')) {
            // 서버는 같은 날 안에서 무작위 ID 순: 이전 승인이 먼저 올 수 있다
            return http.Response.bytes(
                utf8.encode(jsonEncode({
                  'items': [planJson('old', '2026-12-04', '2026-12-04T08:00:00Z'), planJson('new', '2026-12-04', '2026-12-04T09:30:00Z')],
                  'next_cursor': null,
                })),
                200,
                headers: {'content-type': 'application/json'});
          }
          final id = path.split('/').last;
          opened.add(id);
          return http.Response.bytes(utf8.encode(jsonEncode({...planJson(id, '2026-12-04', '2026-12-04T09:30:00Z'), 'approved_by': 'u1'})), 200,
              headers: {'content-type': 'application/json'});
        }),
      ),
      IdempotencyKeys(prefs),
    );
    final flow = DinnerFlow(backend: LiveJobBackend(api, 'hid'), prefs: prefs, scope: 'hid', mealDate: '2026-12-04');
    await flow.restore();
    expect(opened.first, 'new');
    expect(flow.plan?.planId, 'new');
    flow.dispose();
  });
}
