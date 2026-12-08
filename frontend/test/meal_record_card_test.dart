// PR 303 R2 리뷰: 식후 기록 카드의 만료·기한 초과 표시(그래프 B 만료 계약, 이슈 210·PR 284)
// 1) B1이 만료돼도 다른 계획으로 저장된 끼니는 미확인이라고 하지 않는다(서버 보존).
// 2) 기한 초과 뒤 '새로 확인' 조회가 실패하면 오류를 함께 보여 준다.
// 3) B2·B5가 기한으로 먼저 끝나 새 응답이 VERSION_CONFLICT를 받으면, 다시 조회한 저장 결과를 보여 준다.
import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app_model.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/features/today/meal_record_card.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response _json(Object body, [int status = 200]) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json'});

http.Response _err(int status, String code) => _json({'error': {'code': code, 'message': code, 'request_id': 'r'}}, status);

Map<String, Object?> _job(String status, int version, {Map<String, Object?>? pending, Map<String, Object?>? result}) => {
      'job_id': 'b1',
      'graph': 'meal_record',
      'status': status,
      'version': version,
      'pending_input': pending,
      'result_status': status == 'completed' ? 'approved' : null,
      'result': result,
    };

const _taste = {'type': 'confirm_taste', 'vegetable': '브로콜리', 'plate_state': null};

/// 응답 순서를 시험마다 정하는 모의 서버. [jobs]는 작업 조회 응답을 차례로 꺼내고, 마지막 값은 계속 쓴다.
class _Server {
  _Server({required this.jobs, this.respond, List<Map<String, Object?>>? plateDays, List<FutureOr<http.Response> Function()>? plates})
      : plates = plates ?? (plateDays == null ? null : [() => _plate(plateDays)]);
  final List<http.Response Function()> jobs;
  final http.Response Function()? respond;
  /// 2026-12 접시 달력 조회 응답(차례로 꺼내고 마지막 값은 계속 쓴다). null이면 접시 달력 조회는 404
  final List<FutureOr<http.Response> Function()>? plates;
  int jobReads = 0;
  int responds = 0;
  int plateReads = 0;

  Future<http.Response> handle(http.Request req) async {
    final path = req.url.path;
    if (path.endsWith('/v1/me')) {
      return _json({
        'user_id': 'u',
        'households': [
          {'household_id': 'H', 'role': 'parent'}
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
    if (path.endsWith('/jobs/b1/responses')) {
      responds++;
      return respond!();
    }
    if (path.endsWith('/jobs/b1')) {
      final i = jobReads < jobs.length ? jobReads : jobs.length - 1;
      jobReads++;
      return jobs[i]();
    }
    final ps = plates;
    if (ps != null && path.endsWith('/plate-calendar')) {
      final i = plateReads < ps.length ? plateReads : ps.length - 1;
      plateReads++;
      return ps[i]();
    }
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

Future<void> _pumpCard(WidgetTester tester, AppModel m) async {
  await tester.pumpWidget(MaterialApp(
    home: Scaffold(
      body: AppScope(
        model: m,
        child: SingleChildScrollView(
          child: MealRecordCard(jobId: 'b1', kid: const KidView('k1', '하늘', 'kid'), vegetable: '브로콜리', mealDate: '2026-12-01'),
        ),
      ),
    ),
  ));
  await tester.pump(const Duration(milliseconds: 50));
  await tester.pump(const Duration(milliseconds: 50));
}

http.Response _plate(List<Map<String, Object?>> days) => _json({'child_id': 'k1', 'month': '2026-12', 'days': days});

Map<String, Object?> _day(String? meal) =>
    {'date': '2026-12-01', 'status': meal == 'confirmed' ? 'not_tasted' : 'unrecorded', 'meal_status': meal, 'vegetable': null, 'image_id': null};

void main() {
  group('B1 만료', () {
    testWidgets('다른 계획으로 저장된 끼니가 있으면 미확인이라고 하지 않고 저장된 기록을 알린다', (tester) async {
      final server = _Server(jobs: [() => _json(_job('expired', 2))], plateDays: [_day('confirmed')]);
      final m = await _model(server);
      addTearDown(m.dispose);
      await _pumpCard(tester, m);

      expect(find.textContaining('응답 기한(다음날 12시)이 지났어요'), findsOneWidget);
      expect(find.textContaining('먹었다고 저장된 기록이 있어 그대로 두었어요'), findsOneWidget);
      expect(find.textContaining('미확인'), findsNothing);
      expect(find.textContaining('기록 안 됨'), findsNothing);
    });

    testWidgets('그날 끼니가 미확인으로 저장됐을 때만 미확인·집계 제외를 말한다', (tester) async {
      final server = _Server(jobs: [() => _json(_job('expired', 2))], plateDays: [_day('unconfirmed')]);
      final m = await _model(server);
      addTearDown(m.dispose);
      await _pumpCard(tester, m);

      expect(find.textContaining('하늘 · 기록 안 됨'), findsOneWidget);
      expect(find.textContaining('미확인이라 집계(기록된 끼니 기준)에서 빠져요'), findsOneWidget);
    });

    testWidgets('이전에 받은 달력 값(미확인)이 남아 있어도 재조회가 503이면 끼니 상태를 말하지 않는다(PR 303 재리뷰)', (tester) async {
      final server = _Server(
        jobs: [() => _json(_job('expired', 2))],
        plates: [() => _plate([_day('unconfirmed')]), () => _err(503, 'MEAL_RECORD_STORE_UNAVAILABLE')],
      );
      final m = await _model(server);
      addTearDown(m.dispose);
      // 만료 전에 도전 달력 등에서 받아 둔 값: 미확인
      m.mealViews!.ensurePlate('k1', '2026-12');
      await tester.pump(const Duration(milliseconds: 20));
      expect(m.mealViews!.plate('k1', '2026-12')!.day('2026-12-01')!.mealStatus, 'unconfirmed');

      await _pumpCard(tester, m);
      expect(server.plateReads, 2); // 만료를 보고 다시 받았고, 실패했다
      expect(m.mealViews!.plate('k1', '2026-12')!.day('2026-12-01')!.mealStatus, 'unconfirmed'); // 이전 값은 남아 있다
      expect(find.textContaining('응답 기한(다음날 12시)이 지났어요'), findsOneWidget);
      expect(find.textContaining('미확인'), findsNothing);
      expect(find.textContaining('기록 안 됨'), findsNothing);
      expect(find.textContaining('도전 달력에서 확인할 수 있어요'), findsOneWidget);
    });

    testWidgets('달력을 다시 받는 중에는 작업 기한만 알리고, 받은 뒤 끼니 상태를 말한다(PR 303 재리뷰)', (tester) async {
      final gate = Completer<void>();
      final server = _Server(
        jobs: [() => _json(_job('expired', 2))],
        plates: [
          () => _plate([_day('unconfirmed')]),
          () async {
            await gate.future;
            return _plate([_day('confirmed')]);
          },
        ],
      );
      final m = await _model(server);
      addTearDown(m.dispose);
      m.mealViews!.ensurePlate('k1', '2026-12');
      await tester.pump(const Duration(milliseconds: 20));

      await _pumpCard(tester, m);
      expect(server.plateReads, 2);
      expect(find.textContaining('미확인'), findsNothing); // 이전 값(미확인)을 쓰지 않는다
      expect(find.textContaining('저장된 기록'), findsNothing);

      gate.complete();
      await tester.pump(const Duration(milliseconds: 50));
      await tester.pump(const Duration(milliseconds: 50));
      expect(find.textContaining('먹었다고 저장된 기록이 있어 그대로 두었어요'), findsOneWidget);
    });

    testWidgets('만료 카드가 화면에 다시 올라와도 같은 작업으로 달력을 다시 받지 않는다(PR 303 후속 리뷰)', (tester) async {
      final server = _Server(jobs: [() => _json(_job('expired', 2))], plateDays: [_day('confirmed')]);
      final m = await _model(server);
      addTearDown(m.dispose);
      await _pumpCard(tester, m);
      expect(server.plateReads, 1);
      expect(find.textContaining('먹었다고 저장된 기록이 있어 그대로 두었어요'), findsOneWidget);

      await tester.pumpWidget(const SizedBox()); // 카드가 내려갔다가
      await _pumpCard(tester, m); // 다시 올라온다
      expect(server.jobReads, 2);
      expect(server.plateReads, 1);
      expect(find.textContaining('먹었다고 저장된 기록이 있어 그대로 두었어요'), findsOneWidget);
    });

    testWidgets('끼니 기록을 확인하지 못하면 작업 만료만 알리고 끼니 상태는 단정하지 않는다', (tester) async {
      final server = _Server(jobs: [() => _json(_job('expired', 2))]); // 접시 달력 404
      final m = await _model(server);
      addTearDown(m.dispose);
      await _pumpCard(tester, m);

      expect(find.textContaining('응답 기한(다음날 12시)이 지났어요'), findsOneWidget);
      expect(find.textContaining('미확인'), findsNothing);
      expect(find.textContaining('저장된 기록'), findsNothing);
    });
  });

  testWidgets('기한 초과 뒤 새로 확인 조회가 실패하면 오류와 새로 확인을 함께 보여 준다', (tester) async {
    final server = _Server(
      jobs: [
        () => _json(_job('needs_input', 3, pending: _taste)), // 처음 조회
        () => _json(_job('needs_input', 3, pending: _taste)), // DEADLINE_PASSED 직후 조회(만료 처리 전)
        () => _err(503, 'JOB_STORE_UNAVAILABLE'), // '새로 확인' 실패
        () => _json(_job('completed', 4, result: {'meal_status': 'confirmed', 'tasted_knowingly': null, 'deadline_passed': true})),
      ],
      respond: () => _err(409, 'DEADLINE_PASSED'),
    );
    final m = await _model(server);
    addTearDown(m.dispose);
    await _pumpCard(tester, m);

    await tester.tap(find.text('맛봤어요'));
    await tester.pump(const Duration(milliseconds: 50));
    expect(server.responds, 1);
    expect(find.textContaining('기록 결과를 정리하고 있어요'), findsOneWidget);

    await tester.tap(find.text('새로 확인'));
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.textContaining('기록 결과를 정리하고 있어요'), findsOneWidget);
    expect(find.text('잠시 후 다시 시도해 주세요.'), findsOneWidget); // 503 조회 오류
    expect(find.text('새로 확인'), findsOneWidget);

    await tester.tap(find.text('새로 확인'));
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.textContaining('기한이 지나 먹은 것까지만 기록했어요'), findsOneWidget);
    expect(server.responds, 1); // 같은 응답은 다시 보내지 않았다
    await tester.pump(const Duration(seconds: 3)); // 안내 토스트 타이머 정리
  });

  testWidgets('B2·B5가 기한으로 먼저 끝나 VERSION_CONFLICT를 받으면 다시 조회한 저장 결과를 보여 준다', (tester) async {
    final server = _Server(
      jobs: [
        () => _json(_job('needs_input', 3, pending: _taste)),
        () => _json(_job('completed', 4, result: {'meal_status': 'confirmed', 'tasted_knowingly': null, 'deadline_passed': true})),
      ],
      respond: () => _err(409, 'VERSION_CONFLICT'),
    );
    final m = await _model(server);
    addTearDown(m.dispose);
    await _pumpCard(tester, m);

    await tester.tap(find.text('맛봤어요'));
    await tester.pump(const Duration(milliseconds: 50));
    expect(server.responds, 1);
    expect(find.text('기록했어요'), findsOneWidget);
    expect(find.textContaining('기한이 지나 먹은 것까지만 기록했어요'), findsOneWidget);
    expect(find.textContaining('기록 결과를 정리하고 있어요'), findsNothing);
    await tester.pump(const Duration(seconds: 3));
  });

  testWidgets('B2·B5 기한 처리에서 기존 기록을 보존했으면 그대로 두었다고 알린다', (tester) async {
    final server = _Server(jobs: [
      () => _json(_job('completed', 4, result: {'meal_status': 'confirmed', 'deadline_passed': true, 'record_preserved': true})),
    ]);
    final m = await _model(server);
    addTearDown(m.dispose);
    await _pumpCard(tester, m);

    expect(find.text('이미 확인된 기록을 그대로 두었어요.'), findsOneWidget);
  });
}
