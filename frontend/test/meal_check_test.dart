// 끝난 식후 기록의 부모 정정(#212, R6 #273): POST dinner-plans/{plan_id}/meal-check → 새 B 작업으로 이어서 묻는다.
// 접시 달력 taste_unknown은 "식사 확인 · 맛봄 미확인"으로 보인다(08 명세 접시 달력).
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app_model.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/data/meal_record_models.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/features/today/meal_record_card.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response _json(Object body, [int status = 200]) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json'});

Map<String, Object?> _job(String id, String status, int version, {Map<String, Object?>? pending, Map<String, Object?>? result}) => {
      'job_id': id,
      'graph': 'meal_record',
      'status': status,
      'version': version,
      'pending_input': pending,
      'result_status': status == 'completed' ? 'approved' : null,
      'result': result,
    };

class _Server {
  _Server({this.role = 'parent', this.mealCheck});
  final String role;
  /// meal-check 응답. null이면 새 작업 b2를 돌려준다.
  final http.Response Function()? mealCheck;
  final checks = <(Object?, String?)>[]; // (본문, Idempotency-Key)

  Future<http.Response> handle(http.Request req) async {
    final path = req.url.path;
    if (path.endsWith('/v1/me')) {
      return _json({
        'user_id': 'u',
        'households': [
          {'household_id': 'H', 'role': role}
        ]
      });
    }
    if (path.endsWith('/consents')) {
      return _json({
        'household_id': 'H',
        'version': 1,
        'service_use': true,
        'allergy_sensitive_data': true,
        'product_improvement': false,
        'partner_display': false,
        'policy_version': null,
      });
    }
    if (path.endsWith('/profile')) {
      return _json({
        'household_id': 'H',
        'version': 1,
        'members': [
          {'member_id': 'k1', 'kind': 'child', 'nickname': '하늘', 'age': 5, 'affiliation': 'kindergarten'},
        ],
        'adult_count': 1,
        'child_count': 1,
        'adult_goal': null,
        'allergies': [],
      });
    }
    if (path.endsWith('/dinner-plans/p1/meal-check')) {
      checks.add((jsonDecode(req.body), req.headers['Idempotency-Key'] ?? req.headers['idempotency-key']));
      return mealCheck?.call() ?? _json({'job_id': 'b2', 'status': 'needs_input'}, 202);
    }
    if (path.endsWith('/jobs/b1')) {
      return _json(_job('b1', 'completed', 4, result: {'meal_status': 'confirmed', 'tasted_knowingly': false}));
    }
    if (path.endsWith('/jobs/b2')) {
      return _json(_job('b2', 'needs_input', 1, pending: {
        'type': 'confirm_meal',
        'menu': {'name': '두부 채소 카레'},
      }));
    }
    if (path.endsWith('/plate-calendar')) return _json({'child_id': 'k1', 'month': '2026-12', 'days': <Object>[]});
    if (path.endsWith('/dinner-plans')) return _json({'items': <Object>[], 'next_cursor': null});
    return _json({}, 404);
  }
}

Future<AppModel> _model(_Server server) async {
  final exp = DateTime.now().add(const Duration(minutes: 10)).millisecondsSinceEpoch;
  SharedPreferences.setMockInitialValues({'mode': 'live'});
  FlutterSecureStorage.setMockInitialValues({'oneeat_access_token': 'T1', 'oneeat_access_token_exp': '$exp'});
  final s = await Session.create(client: MockClient(server.handle));
  return AppModel(s);
}

Future<void> _pump(WidgetTester tester, AppModel m, {String? planId = 'p1'}) async {
  await tester.pumpWidget(MaterialApp(
    home: Scaffold(
      body: AppScope(
        model: m,
        child: SingleChildScrollView(
          child: MealRecordCard(
            jobId: 'b1',
            kid: const KidView('k1', '하늘', 'kid'),
            vegetable: '브로콜리',
            mealDate: '2026-12-01',
            planId: planId,
          ),
        ),
      ),
    ),
  ));
  await tester.pump(const Duration(milliseconds: 50));
  await tester.pump(const Duration(milliseconds: 50));
}

void main() {
  testWidgets('부모가 끝난 기록을 고치면 meal-check로 새 작업을 열고 같은 카드에서 다시 묻는다', (tester) async {
    final server = _Server();
    final m = await _model(server);
    addTearDown(m.dispose);
    await _pump(tester, m);
    expect(find.text('기록했어요'), findsOneWidget);

    await tester.tap(find.text('기록 고치기'));
    await tester.pump(const Duration(milliseconds: 50));
    await tester.pump(const Duration(milliseconds: 50));

    expect(server.checks.length, 1);
    expect(server.checks.single.$1, {'child_id': 'k1'});
    expect(server.checks.single.$2, isNotNull); // 요청 키 필수
    expect(find.text('하늘이 저녁을 먹었나요?'), findsOneWidget);
    expect(find.text('먹었어요'), findsOneWidget);
    expect(find.text('기록 고치기'), findsNothing);
  });

  testWidgets('정정할 수 없는 상태(409)면 이유를 알리고 기존 기록을 그대로 보여 준다', (tester) async {
    final server = _Server(
      mealCheck: () => _json({
        'error': {'code': 'MEAL_CHECK_CONFLICT', 'message': '현재 식후 기록과 작업 상태를 다시 확인해 주세요.', 'request_id': 'r'}
      }, 409),
    );
    final m = await _model(server);
    addTearDown(m.dispose);
    await _pump(tester, m);

    await tester.tap(find.text('기록 고치기'));
    await tester.pump(const Duration(milliseconds: 50));
    await tester.pump(const Duration(milliseconds: 50));

    expect(server.checks.length, 1);
    expect(find.text('기록했어요'), findsOneWidget);
    expect(find.textContaining('현재 식후 기록과 작업 상태를 다시 확인해 주세요'), findsOneWidget);
  });

  testWidgets('계획을 모르거나 부모가 아니면 기록 고치기를 보이지 않는다', (tester) async {
    final noPlan = await _model(_Server());
    addTearDown(noPlan.dispose);
    await _pump(tester, noPlan, planId: null);
    expect(find.text('기록했어요'), findsOneWidget);
    expect(find.text('기록 고치기'), findsNothing);

    final member = await _model(_Server(role: 'member'));
    addTearDown(member.dispose);
    await _pump(tester, member);
    expect(find.text('기록했어요'), findsOneWidget);
    expect(find.text('기록 고치기'), findsNothing);
  });

  testWidgets('저녁 이력에서 고친 뒤 홈으로 돌아와도 홈 카드가 같은 새 작업의 질문을 보여 준다(PR 333 리뷰)', (tester) async {
    final server = _Server();
    final m = await _model(server);
    addTearDown(m.dispose);
    await tester.pump(const Duration(milliseconds: 50));
    // 홈이 들고 있는 어제 계획(b1)과, 같은 계획을 연 저녁 이력 화면의 카드
    m.dinner.yesterdayPlan = DinnerPlanDetail.fromJson({
      'plan_id': 'p1',
      'meal_date': '2026-12-01',
      'version': 1,
      'status': 'approved',
      'menu': {'name': '두부 채소 카레'},
      'meal_record_jobs': [
        {'child_id': 'k1', 'job_id': 'b1'}
      ],
    });
    const kid = KidView('k1', '하늘', 'kid');
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: AppScope(
          model: m,
          child: SingleChildScrollView(
            child: Column(children: [
              ListenableBuilder(
                listenable: m.dinner,
                builder: (context, _) => Column(children: [
                  for (final (_, jobId) in m.dinner.yesterdayPlan!.mealRecordJobs)
                    MealRecordCard(key: ValueKey('home-$jobId'), jobId: jobId, kid: kid, mealDate: '2026-12-01', planId: 'p1'),
                ]),
              ),
              const MealRecordCard(key: ValueKey('history'), jobId: 'b1', kid: kid, mealDate: '2026-12-01', planId: 'p1'),
            ]),
          ),
        ),
      ),
    ));
    await tester.pump(const Duration(milliseconds: 50));
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.text('기록했어요'), findsNWidgets(2));

    // 이력 화면 카드에서 고친다
    await tester.tap(find.text('기록 고치기').last);
    await tester.pump(const Duration(milliseconds: 50));
    await tester.pump(const Duration(milliseconds: 50));
    await tester.pump(const Duration(milliseconds: 50));

    expect(server.checks.length, 1);
    expect(m.dinner.yesterdayPlan!.mealRecordJobs, [('k1', 'b2')]);
    expect(find.text('하늘이 저녁을 먹었나요?'), findsNWidgets(2));
    expect(find.text('기록했어요'), findsNothing);
  });

  testWidgets('다른 계획이나 이미 같은 작업이면 홈 계획을 바꾸지 않는다', (tester) async {
    final m = await _model(_Server());
    addTearDown(m.dispose);
    final p = DinnerPlanDetail.fromJson({
      'plan_id': 'p1',
      'meal_date': '2026-12-01',
      'version': 1,
      'status': 'approved',
      'menu': {'name': '두부 채소 카레'},
      'meal_record_jobs': [
        {'child_id': 'k1', 'job_id': 'b1'},
        {'child_id': 'k2', 'job_id': 'c1'}
      ],
    });
    m.dinner.yesterdayPlan = p;
    m.dinner.mealJobChanged('p9', 'k1', 'b2');
    m.dinner.mealJobChanged('p1', 'k1', 'b1');
    expect(identical(m.dinner.yesterdayPlan, p), isTrue);
    m.dinner.mealJobChanged('p1', 'k1', 'b2');
    expect(m.dinner.yesterdayPlan!.mealRecordJobs, [('k1', 'b2'), ('k2', 'c1')]);
    expect(m.dinner.yesterdayPlan!.menuName, '두부 채소 카레');
  });

  test('접시 달력의 taste_unknown은 식사 확인 · 맛봄 미확인으로 보인다', () {
    final day = PlateDay.fromJson({'date': '2026-12-01', 'status': 'taste_unknown', 'meal_status': 'confirmed', 'vegetable': '브로콜리'});
    final (title, body) = plateDayText(day, '브로콜리');
    expect(title, '식사 확인 · 맛봄 미확인');
    // 도전 채소가 없던 날(vegetable 없음)은 맛봄을 묻지 않은 날로 구분한다(#452)
    final noChallenge = PlateDay.fromJson({'date': '2026-12-17', 'status': 'taste_unknown', 'meal_status': 'confirmed', 'vegetable': null});
    final (otherTitle, otherBody) = plateDayText(noChallenge, '브로콜리');
    expect(otherTitle, '식사 확인 · 도전 채소 없는 날');
    expect(otherBody, contains('도전 채소가 없어 맛봄은 묻지 않았어요'));
    expect(otherTitle, isNot(contains('미확인')));
    expect(body, contains('맛봄은 확인하지 못했어요'));
    expect(day.tasted, isFalse);
  });
}
