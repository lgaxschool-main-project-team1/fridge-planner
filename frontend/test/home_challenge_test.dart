// PR 267 R2 리뷰: 홈 화면의 도전 표시 회귀 테스트(모의 API 실연동 세션).
// 1) 서버가 앱 기본 8종 밖의 채소(미나리)를 돌려줘도 홈 배지·아이별 카드가 깨지지 않는다.
// 2) GET /challenge가 저녁 작업 복원보다 늦게 끝나도 '오늘은 도전 쉬기'가 나타난다.
import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/app_model.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/features/today/today_screen.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response _json(Object body, [int status = 200]) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json'});

Map<String, Object?> _challenge(String vegetable) => {
      'current': {'vegetable': vegetable, 'start_date': '2026-11-30', 'previous_vegetables': <String>[], 'version': 3},
      'version': 3,
      'challenge_status': {'status': 'keep', 'vegetable': vegetable, 'menu_id': 'C001'},
      'options': {'status': 'ok', 'total': 0, 'items': <Object>[], 'next_offset': null, 'hidden': <String>[]},
    };

/// 저장된 토큰으로 복원한 부모 실연동 세션. [challengeGate]가 있으면 도전 조회 응답을 그때까지 붙잡는다.
Future<Session> _liveSession({required String vegetable, Completer<void>? challengeGate, Map<String, List<Map<String, Object?>>>? plates, FutureOr<http.Response?> Function(http.Request)? overrideRequest}) async {
  final exp = DateTime.now().add(const Duration(minutes: 10)).millisecondsSinceEpoch;
  SharedPreferences.setMockInitialValues({'mode': 'live'});
  FlutterSecureStorage.setMockInitialValues({'oneeat_access_token': 'T1', 'oneeat_access_token_exp': '$exp'});
  return Session.create(
    client: MockClient((req) async {
      final path = req.url.path;
      final overridden = await overrideRequest?.call(req);
      if (overridden != null) return overridden;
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
      if (path.endsWith('/challenge')) {
        if (challengeGate != null) await challengeGate.future;
        return _json(_challenge(vegetable));
      }
      if (path.endsWith('/dinner-plans')) return _json({'items': <Object>[], 'next_cursor': null});
      if (plates != null && path.endsWith('/plate-calendar')) {
        final month = req.url.queryParameters['month']!;
        return _json({'child_id': req.url.queryParameters['child_id'], 'month': month, 'days': plates[month] ?? const []});
      }
      return _json({}, 404);
    }),
  );
}

Future<void> _pumpHome(WidgetTester tester, AppModel m) async {
  // 홈 맨 아래 '한 입 도전'까지 한 화면에 그려지도록 세로를 넉넉히 둔다.
  tester.view.physicalSize = const Size(1200, 5000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(home: Scaffold(body: AppScope(model: m, child: const TodayScreen()))));
  await tester.pump(const Duration(milliseconds: 50));
}

void main() {
  testWidgets('첫 작업 조회 실패 후 A4를 복원하면 미반영 재고로 자동 추천한다', (tester) async {
    var lookups = 0, version = 1;
    final refreshes = <String>[];
    Map<String, Object?> snapshot() => {
      'job_id': 'j1', 'graph': 'dinner_plan', 'status': 'needs_input', 'version': version,
      'pending_input': {'type': 'choose_menu'}, 'result_status': null, 'result': null,
    };
    final session = await _liveSession(vegetable: '브로콜리', overrideRequest: (req) {
      if (req.url.path.endsWith('/jobs/j1')) {
        lookups++;
        return lookups == 1 ? _json({}, 503) : _json(snapshot());
      }
      if (req.url.path.endsWith('/jobs/j1/responses')) {
        refreshes.add(jsonDecode(req.body)['data']['refresh'] as String);
        version++;
        return _json(snapshot(), 202);
      }
      return null;
    });
    final today = DateTime.now().toUtc().add(const Duration(hours: 9)).toIso8601String().substring(0, 10);
    await session.prefs.setString('dinnerJob:H:$today', 'j1');
    await session.prefs.setInt('stockRevision:H', 1);
    final m = AppModel(session);
    addTearDown(m.dispose);
    await tester.pump();
    expect(session.prefs.getInt('stockRecommendationRevision:H'), isNull);
    await m.dinner.runner!.refresh();
    await tester.pumpAndSettle();
    expect(refreshes, ['stock']);
    expect(session.prefs.getInt('stockRecommendationRevision:H'), 1);
    await tester.pump(const Duration(seconds: 3));
  });

  testWidgets('요청 중 추가 저장이 겹쳐 응답 시간 초과 조정 뒤 최신 revision도 반영한다', (tester) async {
    final gate = Completer<void>();
    var version = 1;
    final refreshes = <String>[];
    Map<String, Object?> snapshot() => {
      'job_id': 'j1', 'graph': 'dinner_plan', 'status': 'needs_input', 'version': version,
      'pending_input': {'type': 'choose_menu'}, 'result_status': null, 'result': null,
    };
    final session = await _liveSession(vegetable: '브로콜리', overrideRequest: (req) async {
      if (req.method == 'POST' && req.url.path.endsWith('/dinner-plans')) return _json({'job_id': 'j1'}, 202);
      if (req.url.path.endsWith('/jobs/j1')) return _json(snapshot());
      if (req.url.path.endsWith('/jobs/j1/responses')) {
        refreshes.add(jsonDecode(req.body)['data']['refresh'] as String);
        if (refreshes.length == 1) {
          await gate.future;
          version++;
          throw http.ClientException('connection lost after acceptance');
        }
        version++;
        return _json(snapshot(), 202);
      }
      if (req.method == 'PUT' && req.url.path.contains('/stock/')) return _json({});
      return null;
    });
    final m = AppModel(session);
    addTearDown(m.dispose);
    await tester.pump();
    await m.dinner.start();
    m.setTab(1);
    await session.api.putStock('H', 'pork', true, 0);
    m.setTab(0);
    await tester.pump();
    expect(refreshes, ['stock']);
    m.setTab(1);
    await session.api.putStock('H', 'tofu', true, 0);
    m.setTab(0);
    gate.complete();
    await tester.pumpAndSettle();
    expect(refreshes, ['stock', 'stock']);
    expect(session.prefs.getInt('stockRecommendationRevision:H'), 2);
    await tester.pump(const Duration(seconds: 3));
  });

  testWidgets('수동 당겨 새로고침 중 자동 재고 갱신이 먼저 끝나도 다음 추천을 보내지 않는다', (tester) async {
    Completer<void>? planGate;
    var version = 1;
    final refreshes = <String>[];
    Map<String, Object?> snapshot() => {
      'job_id': 'j1', 'graph': 'dinner_plan', 'status': 'needs_input', 'version': version,
      'pending_input': {'type': 'choose_menu'}, 'result_status': null, 'result': null,
    };
    final session = await _liveSession(vegetable: '브로콜리', overrideRequest: (req) async {
      if (req.method == 'POST' && req.url.path.endsWith('/dinner-plans')) return _json({'job_id': 'j1'}, 202);
      if (req.method == 'GET' && req.url.path.endsWith('/dinner-plans') && planGate != null) await planGate.future;
      if (req.url.path.endsWith('/jobs/j1')) return _json(snapshot());
      if (req.url.path.endsWith('/jobs/j1/responses')) {
        refreshes.add(jsonDecode(req.body)['data']['refresh'] as String);
        version++;
        return _json(snapshot(), 202);
      }
      if (req.method == 'PUT' && req.url.path.contains('/stock/')) return _json({});
      return null;
    });
    final m = AppModel(session);
    addTearDown(m.dispose);
    await tester.pump();
    await m.dinner.start();
    m.setTab(1);
    await session.api.putStock('H', 'pork', true, 0);
    m.tab = 0; // the pending revision is first observed by the pull's restore notification
    planGate = Completer<void>();
    final pull = m.refreshHomeRecommendations();
    await tester.pumpAndSettle();
    expect(refreshes, ['stock']);
    planGate.complete();
    await pull;
    expect(refreshes, ['stock']);
    await m.refreshHomeRecommendations();
    expect(refreshes, ['stock', 'next']);
    await tester.pump(const Duration(seconds: 3));
  });

  testWidgets('소진된 마지막 추천이 비어도 홈에서 최초 추천 복원 버튼이 표시된다', (tester) async {
    var restored = false;
    Map<String, Object?> snapshot() => {
      'job_id': 'j1', 'graph': 'dinner_plan', 'status': 'needs_input', 'version': restored ? 2 : 1,
      'pending_input': {'type': 'choose_menu', 'refresh_exhausted': true,
        'refresh_restored': restored, 'options': restored ? [{'candidate_id': 'C001', 'name': '두부볶음', 'family_confirmed': true}] : []},
      'result_status': null, 'result': null,
    };
    final session = await _liveSession(vegetable: '브로콜리', overrideRequest: (req) {
      if (req.method == 'POST' && req.url.path.endsWith('/dinner-plans')) return _json({'job_id': 'j1'}, 202);
      if (req.url.path.endsWith('/jobs/j1')) return _json(snapshot());
      if (req.url.path.endsWith('/jobs/j1/responses')) {
        expect(jsonDecode(req.body)['data']['refresh'], 'restore');
        restored = true;
        return _json(snapshot(), 202);
      }
      return null;
    });
    final m = AppModel(session);
    addTearDown(m.dispose);
    await tester.pump();
    await m.dinner.start();
    await _pumpHome(tester, m);
    expect(find.text('처음 추천 목록 보기'), findsOneWidget);
    await tester.tap(find.text('처음 추천 목록 보기'));
    await tester.pumpAndSettle();
    expect(restored, isTrue);
    expect(find.text('두부볶음'), findsWidgets);
    await tester.pump(const Duration(seconds: 3));
  });
  testWidgets('재고 저장 후 홈은 A4만 자동 갱신하고 직접 새로고침은 다음 추천을 요청한다', (tester) async {
    var version = 1;
    var pending = 'choose_menu';
    final refreshes = <String>[];
    var failStock = false;
    Map<String, Object?> snapshot() => {
      'job_id': 'recommend-job', 'graph': 'dinner_plan', 'status': 'needs_input',
      'version': version, 'pending_input': {'type': pending}, 'result_status': null, 'result': null,
    };
    final session = await _liveSession(vegetable: '브로콜리', overrideRequest: (req) {
      final path = req.url.path;
      if (req.method == 'POST' && path.endsWith('/dinner-plans')) return _json({'job_id': 'recommend-job'}, 202);
      if (path.endsWith('/jobs/recommend-job')) return _json(snapshot());
      if (path.endsWith('/jobs/recommend-job/responses')) {
        final data = (jsonDecode(req.body) as Map)['data'] as Map;
        if (data['refresh'] case final String mode) {
          refreshes.add(mode);
        } else {
          pending = 'submit_fridge_image';
        }
        version++;
        return _json(snapshot(), 202);
      }
      if (req.method == 'PUT' && path.contains('/stock/')) return _json({}, failStock ? 503 : 200);
      return null;
    });
    final m = AppModel(session);
    addTearDown(m.dispose);
    await tester.pump();
    await m.dinner.start();
    expect(m.dinner.snap?.pendingType, 'choose_menu');
    m.setTab(1);
    await session.api.putStock('H', 'pork', true, 0);
    await session.api.putStock('H', 'tofu', true, 0);
    m.setTab(0);
    await tester.pumpAndSettle();
    expect(refreshes, ['stock']);
    expect(m.dinner.runner?.jobId, 'recommend-job');
    await m.refreshRecommendations();
    expect(refreshes, ['stock', 'next']);
    m.setTab(1);
    failStock = true;
    await expectLater(session.api.putStock('H', 'tofu', false, 1), throwsA(anything));
    m.setTab(0);
    await tester.pumpAndSettle();
    expect(refreshes, ['stock', 'next']);
    await m.dinner.runner!.respond('choose_menu', {'candidate_id': 'C001'});
    expect(m.dinner.snap?.pendingType, 'submit_fridge_image');
    m.setTab(1);
    failStock = false;
    await session.api.putStock('H', 'pork', false, 1);
    m.setTab(0);
    await tester.pumpAndSettle();
    await m.refreshRecommendations();
    expect(refreshes, ['stock', 'next']);
    await tester.pump(const Duration(seconds: 3));
  });
  testWidgets('서버가 기본 8종 밖 채소(미나리)를 돌려줘도 홈 배지와 아이별 도전 카드가 보인다', (tester) async {
    final s = await _liveSession(vegetable: '미나리');
    final m = AppModel(s);
    addTearDown(m.dispose);
    await _pumpHome(tester, m);

    expect(tester.takeException(), isNull);
    expect(m.challenge.vegId, '미나리');
    expect(find.text('🥬 미나리 · 가구 공통'), findsOneWidget); // 섹션 제목 옆 배지
    expect(find.text('미나리'), findsOneWidget); // 아이별 도전 카드
    expect(find.text('하늘'), findsWidgets);
  });

  testWidgets('도전 조회가 저녁 복원보다 늦게 끝나도 홈에 "오늘은 도전 쉬기"가 나타난다', (tester) async {
    final gate = Completer<void>();
    final s = await _liveSession(vegetable: '브로콜리', challengeGate: gate);
    final m = AppModel(s);
    addTearDown(m.dispose);
    var notified = 0;
    m.addListener(() => notified++);
    await _pumpHome(tester, m);

    // 저녁 복원은 끝났고(오늘 계획 없음) 도전 조회는 아직 대기 중
    expect(m.dinner.snap, isNull);
    expect(m.challenge.challengeStatus, isNull);
    expect(find.text('오늘은 도전 쉬기'), findsNothing);

    final before = notified;
    gate.complete();
    await tester.pump(const Duration(milliseconds: 50));

    expect(m.challenge.challengeStatus, 'keep');
    expect(notified, greaterThan(before)); // 도전 상태 변경이 홈 구독자(AppModel)에게 전달된다
    expect(find.text('오늘은 도전 쉬기'), findsOneWidget);
    expect(find.text('🥦 브로콜리 · 가구 공통'), findsOneWidget);
  });

  testWidgets('실연동 홈 도장 수는 서버 접시 달력의 맛봄 기록(도전 14일·지금 채소)으로 센다', (tester) async {
    Map<String, Object?> d(String date, String status, String veg) =>
        {'date': date, 'status': status, 'meal_status': 'confirmed', 'vegetable': veg, 'image_id': null};
    // 도전 시작 2026-11-30(브로콜리) → 11월·12월을 함께 본다
    final s = await _liveSession(vegetable: '브로콜리', plates: {
      '2026-11': [d('2026-11-29', 'tasted', '브로콜리'), d('2026-11-30', 'tasted', '브로콜리')], // 11/29는 시작 전
      '2026-12': [d('2026-12-01', 'not_tasted', '브로콜리'), d('2026-12-02', 'tasted', '당근'), d('2026-12-03', 'tasted', '브로콜리')],
    });
    final m = AppModel(s);
    addTearDown(m.dispose);
    await _pumpHome(tester, m);
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.textContaining('한 입 도장 2', findRichText: true), findsOneWidget); // 11/30·12/3
    expect(m.challenge.tastedCount('k1'), 0); // 기기 안 기록은 쓰지 않는다
  });

  testWidgets('서버 접시 달력을 받기 전에는 도장 수를 0으로 단정하지 않는다', (tester) async {
    final s = await _liveSession(vegetable: '브로콜리'); // 접시 달력 조회는 404(받지 못함)
    final m = AppModel(s);
    addTearDown(m.dispose);
    await _pumpHome(tester, m);
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.textContaining('한 입 도장 –', findRichText: true), findsOneWidget);
    expect(find.textContaining('한 입 도장 0', findRichText: true), findsNothing);
  });
}
