// 도전 채소 설정 API 연결(#213, R6 #233)과 '오늘은 도전 쉬기'(R2 #235) 회귀 테스트.
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/data/demo/demo_backend.dart';
import 'package:mobile/data/job_backend.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/data/oneeat_api.dart';
import 'package:mobile/features/challenge/challenge_store.dart';
import 'package:mobile/features/jobs/job_runner.dart';
import 'package:shared_preferences/shared_preferences.dart';

Json _overview({
  Json? current,
  int version = 0,
  String status = 'no_current',
  String? statusVeg,
  List<Json>? items,
  int? nextOffset,
  List<String> hidden = const [],
  String optionsStatus = 'ok',
}) =>
    {
      'current': current,
      'version': version,
      'challenge_status': {'status': status, 'vegetable': statusVeg, 'menu_id': null},
      'options': {
        'status': optionsStatus,
        'total': (items ?? const []).length,
        'items': items ??
            [
              {'ingredient_id': 'ing_broccoli', 'vegetable': '브로콜리', 'menu_ids': ['C001'], 'selectable': true, 'reason': null},
              {'ingredient_id': 'ing_carrot', 'vegetable': '당근', 'menu_ids': ['C001'], 'selectable': true, 'reason': null},
              {'ingredient_id': 'ing_pumpkin', 'vegetable': '단호박', 'menu_ids': <String>[], 'selectable': false, 'reason': 'menu_pending'},
            ],
        'next_offset': nextOffset,
        'hidden': hidden,
      },
    };

http.Response _json(Object body, [int status = 200]) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json'});

void main() {
  late SharedPreferences prefs;
  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    prefs = await SharedPreferences.getInstance();
  });

  OneEatApi apiWith(MockClient client) => OneEatApi(
      ApiClient(baseUrl: 'https://example.test/api', token: () async => 'tkn', onUnauthorized: (_) {}, client: client),
      IdempotencyKeys(prefs));

  group('API', () {
    test('도전 설정 조회는 query·offset·limit를 보내고 상태·후보를 읽는다', () async {
      late http.Request seen;
      final api = apiWith(MockClient((req) async {
        seen = req;
        return _json(_overview(nextOffset: 20, hidden: ['토마토']));
      }));
      final o = await api.challenge('hid', query: ' 당 ', offset: 20);
      expect(seen.url.path, '/api/v1/households/hid/challenge');
      expect(seen.url.queryParameters, {'query': '당', 'offset': '20', 'limit': '20'});
      expect(o.current, isNull);
      expect(o.version, 0);
      expect(o.challengeStatus, 'no_current');
      expect(o.options.map((x) => x.vegetable), ['브로콜리', '당근', '단호박']);
      expect(o.options.last.selectable, isFalse);
      expect(o.options.last.reason, 'menu_pending');
      expect(o.nextOffset, 20);
      expect(o.hidden, ['토마토']);
    });

    test('빈 검색어는 query를 보내지 않는다', () async {
      late http.Request seen;
      final api = apiWith(MockClient((req) async {
        seen = req;
        return _json(_overview());
      }));
      await api.challenge('hid', query: '  ');
      expect(seen.url.queryParameters.containsKey('query'), isFalse);
    });

    test('저장은 vegetable·expected_version과 UUID 키를 보내고, 네트워크 오류 뒤 재시도는 같은 키를 쓴다', () async {
      final keys = <String>[];
      late Map body;
      var calls = 0;
      final api = apiWith(MockClient((req) async {
        expect(req.method, 'PUT');
        keys.add(req.headers['Idempotency-Key']!);
        body = jsonDecode(req.body) as Map;
        if (++calls == 1) throw http.ClientException('offline');
        return _json({'vegetable': '당근', 'start_date': '2026-12-04', 'previous_vegetables': <String>[], 'version': 1});
      }));
      await expectLater(api.putChallenge('hid', '당근', 0), throwsA(isA<ApiException>()));
      final s = await api.putChallenge('hid', '당근', 0);
      expect(body, {'vegetable': '당근', 'expected_version': 0});
      expect(keys, hasLength(2));
      expect(keys[0], keys[1]);
      expect(s.vegetable, '당근');
      expect(s.version, 1);
      expect(s.startDate, DateTime(2026, 12, 4));
    });

    test('오늘은 도전 쉬기면 skip_challenge_today: true를 싣고, 평소 시작 본문에는 넣지 않는다', () async {
      final bodies = <Map>[];
      final api = apiWith(MockClient((req) async {
        bodies.add(jsonDecode(req.body) as Map);
        return _json({'job_id': 'job-${bodies.length}'}, 202);
      }));
      await api.startDinnerPlan('hid', '2026-12-04');
      await api.startDinnerPlan('hid', '2026-12-04', skipChallenge: true);
      expect(bodies[0].containsKey('skip_challenge_today'), isFalse);
      expect(bodies[1]['skip_challenge_today'], isTrue);
    });
  });

  group('ChallengeStore 실연동', () {
    test('저장된 채소를 앱 채소로 연결하고, keep이면 다른 채소로 바꿀 수 없다', () async {
      final api = apiWith(MockClient((req) async => _json(_overview(
            current: {'vegetable': '브로콜리', 'start_date': '2026-11-30', 'previous_vegetables': <String>[], 'version': 3},
            version: 3,
            status: 'keep',
            statusVeg: '브로콜리',
          ))));
      final c = ChallengeStore(demo: false, api: api, hid: 'hid');
      await c.load();
      expect(c.loaded, isTrue);
      expect(c.vegId, 'broccoli');
      expect(c.startDate, DateTime(2026, 11, 30));
      expect(c.version, 3);
      expect(c.active, isTrue);
      expect(c.canRepick, isFalse);
      c.beginRepick();
      expect(c.picking, isFalse);
    });

    // 시작한 날(KST)에는 잘못 고른 채소를 바꿀 수 있다(R5 승인 2026-12-14). 서버도 같은 날만 허용한다.
    test('keep이어도 오늘 시작한 도전이면 채소를 바꿀 수 있다', () async {
      final now = DateTime.now().toUtc().add(const Duration(hours: 9));
      final today = '${now.year}-${now.month.toString().padLeft(2, '0')}-${now.day.toString().padLeft(2, '0')}';
      final api = apiWith(MockClient((req) async => _json(_overview(
            current: {'vegetable': '브로콜리', 'start_date': today, 'previous_vegetables': <String>[], 'version': 3},
            version: 3,
            status: 'keep',
            statusVeg: '브로콜리',
          ))));
      final c = ChallengeStore(demo: false, api: api, hid: 'hid');
      await c.load();
      expect(c.startedToday, isTrue);
      expect(c.canRepick, isTrue);
      c.beginRepick();
      expect(c.picking, isTrue);
      final byId = {for (final v in c.liveVeggies) v.id: v};
      expect(byId['broccoli']!.selectable, isFalse);
      c.cancelRepick();
      expect(c.picking, isFalse);
    });

    test('current_invalid면 다시 고르기에서 지금 채소는 고를 수 없게 표시한다', () async {
      final api = apiWith(MockClient((req) async => _json(_overview(
            current: {'vegetable': '브로콜리', 'start_date': '2026-11-30', 'previous_vegetables': <String>[], 'version': 3},
            version: 3,
            status: 'current_invalid',
            statusVeg: '브로콜리',
          ))));
      final c = ChallengeStore(demo: false, api: api, hid: 'hid');
      await c.load();
      expect(c.canRepick, isTrue);
      c.beginRepick();
      expect(c.picking, isTrue);
      expect(c.active, isFalse);
      final byId = {for (final v in c.liveVeggies) v.id: v};
      expect(byId['broccoli']!.selectable, isFalse);
      expect(byId['broccoli']!.reason, 'current');
      expect(byId['carrot']!.selectable, isTrue);
      expect(byId['pumpkin']!.reason, 'menu_pending');
    });

    test('저장 성공 뒤 서버 상태를 다시 받아 도전 중으로 바뀐다', () async {
      var saved = false;
      final api = apiWith(MockClient((req) async {
        if (req.method == 'PUT') {
          saved = true;
          return _json({'vegetable': '당근', 'start_date': '2026-12-04', 'previous_vegetables': <String>[], 'version': 1});
        }
        return _json(saved
            ? _overview(
                current: {'vegetable': '당근', 'start_date': '2026-12-04', 'previous_vegetables': <String>[], 'version': 1},
                version: 1,
                status: 'keep',
                statusVeg: '당근')
            : _overview());
      }));
      final c = ChallengeStore(demo: false, api: api, hid: 'hid');
      await c.load();
      expect(c.active, isFalse);
      c.pick('carrot');
      final msg = await c.save(c.serverNameOf('carrot'));
      expect(msg, isNull);
      expect(c.vegId, 'carrot');
      expect(c.version, 1);
      expect(c.challengeStatus, 'keep');
      expect(c.draft, isEmpty);
      expect(c.saving, isFalse);
    });

    test('CHALLENGE_UNAVAILABLE이면 저장하지 않고 안내한 뒤 목록을 새로 받는다', () async {
      var gets = 0;
      final api = apiWith(MockClient((req) async {
        if (req.method == 'PUT') {
          return _json({
            'error': {'code': 'CHALLENGE_UNAVAILABLE', 'message': '지금은 이 채소를 도전으로 선택할 수 없습니다.'}
          }, 422);
        }
        gets++;
        return _json(_overview());
      }));
      final c = ChallengeStore(demo: false, api: api, hid: 'hid');
      await c.load();
      final msg = await c.save('당근');
      expect(msg, contains('고를 수 없어요'));
      expect(c.vegId, isNull);
      expect(gets, 2);
    });

    test('검색어가 바뀐 뒤 늦게 온 이전 응답은 화면에 반영하지 않는다', () async {
      final pending = <String, http.Response>{};
      final api = apiWith(MockClient((req) async {
        final q = req.url.queryParameters['query'] ?? '';
        if (q == '브') await Future<void>.delayed(const Duration(milliseconds: 50));
        return pending[q] ??
            _json(_overview(items: [
              {'ingredient_id': 'ing_$q', 'vegetable': q.isEmpty ? '전체' : '$q-결과', 'menu_ids': ['C001'], 'selectable': true, 'reason': null}
            ]));
      }));
      final c = ChallengeStore(demo: false, api: api, hid: 'hid');
      c.query = '브';
      final slow = c.load();
      c.query = '당';
      await c.load();
      await slow;
      expect(c.options.single.vegetable, '당-결과');
    });

    test('검색어를 바꾼 직후 더보기는 이전 목록의 offset을 새 검색어에 붙이지 않는다(PR 267 리뷰)', () async {
      final seen = <Map<String, String>>[];
      final api = apiWith(MockClient((req) async {
        seen.add(req.url.queryParameters);
        final q = req.url.queryParameters['query'];
        return _json(_overview(nextOffset: q == null ? 20 : null));
      }));
      final c = ChallengeStore(demo: false, api: api, hid: 'hid');
      await c.load(); // 전체 목록 1쪽: 다음 offset 20
      expect(c.nextOffset, 20);
      c.setQuery('당');
      expect(c.nextOffset, isNull, reason: '새 1쪽이 올 때까지 더보기를 숨긴다');
      await c.load(more: true); // 300ms 안에 더보기
      expect(seen.where((q) => q['query'] == '당' && q['offset'] == '20'), isEmpty);
      await Future<void>.delayed(const Duration(milliseconds: 350)); // 디바운스 뒤 새 1쪽
      expect(seen.last, {'query': '당', 'offset': '0', 'limit': '20'});
      c.dispose();
    });

    test('더보기 응답이 오기 전에 검색어가 바뀌면 이전 쪽을 새 목록에 붙이지 않는다', () async {
      final api = apiWith(MockClient((req) async {
        final offset = req.url.queryParameters['offset'];
        if (offset == '20') {
          await Future<void>.delayed(const Duration(milliseconds: 30));
          return _json(_overview(items: [
            {'ingredient_id': 'ing_old', 'vegetable': '이전-2쪽', 'menu_ids': ['C001'], 'selectable': true, 'reason': null}
          ]));
        }
        return _json(_overview(nextOffset: 20));
      }));
      final c = ChallengeStore(demo: false, api: api, hid: 'hid');
      await c.load();
      final more = c.load(more: true);
      c.setQuery('당');
      await more;
      expect(c.options.any((o) => o.vegetable == '이전-2쪽'), isFalse);
      expect(c.loadingMore, isFalse);
      c.dispose();
    });

    test('구성원(부모 아님)은 도전 설정을 조회하지 않는다', () async {
      var calls = 0;
      final api = apiWith(MockClient((req) async {
        calls++;
        return _json(_overview());
      }));
      final c = ChallengeStore(demo: false, api: api, hid: 'hid', isParent: false);
      await c.load();
      expect(calls, 0);
      expect(c.loaded, isFalse);
    });
  });

  group('오늘은 도전 쉬기', () {
    test('쉬기를 고르면 쉬기 시작 경로로 시작하고, 초기화하면 선택이 풀린다', () async {
      final b = _SkipBackend();
      final f = DinnerFlow(backend: b, prefs: prefs, scope: 'hid', mealDate: '2026-12-04');
      f.toggleSkipChallenge();
      await f.start(skipChallenge: f.skipChallenge);
      expect(b.calls, ['skip']);
      await f.reset();
      expect(f.skipChallenge, isFalse);
      await f.start();
      expect(b.calls, ['skip', 'normal']);
      f.dispose();
    });

    // PR 265·268 병합 후 충돌 정리: 시연 식후 기록은 서버(graph_b)와 같은 결과 필드(meal_status)로 끝나고,
    // 도전을 쉰 저녁은 맛봄 질문 없이 끝난다(R2 #235, PR 267 리뷰).
    Future<JobSnapshot> settle(DemoJobBackend b, String jobId) async {
      for (var i = 0; i < 40; i++) {
        final s = await b.job(jobId);
        if (s.status != 'queued' && s.status != 'running') return s;
        await Future<void>.delayed(const Duration(milliseconds: 100));
      }
      fail('시연 식후 기록이 끝나지 않았어요');
    }

    Future<JobSnapshot> afterPlate(DemoJobBackend b, {required bool skip}) async {
      final plan = await b.plan(b.seedApprovedPlan('2026-12-01', skipChallenge: skip));
      final jobId = plan.mealRecordJobs.first.$2;
      var s = await settle(b, jobId);
      expect(s.pendingType, 'confirm_meal');
      await b.respond(s, 'confirm_meal', {'ate': true});
      s = await settle(b, jobId);
      expect(s.pendingType, 'submit_plate_image');
      await b.respond(s, 'submit_plate_image', {'image_id': null});
      return settle(b, jobId);
    }

    test('시연: 도전을 쉰 저녁은 맛봄을 묻지 않고 먹음(confirmed)으로 끝난다', () async {
      final s = await afterPlate(DemoJobBackend(), skip: true);
      expect(s.status, 'completed');
      expect(s.result!['meal_status'], 'confirmed');
      expect(s.result!['tasted_knowingly'], isNull);
      expect(s.result!.containsKey('ate'), isFalse, reason: '서버 결과 필드(meal_status)만 쓴다');
    });

    test('시연: 평소 저녁은 사진 뒤 맛봄을 묻는다', () async {
      final s = await afterPlate(DemoJobBackend(), skip: false);
      expect(s.pendingType, 'confirm_taste');
      expect(s.pending!['vegetable'], isNotNull);
    });
  });
}

class _SkipBackend implements JobBackend, ChallengeSkipStart {
  final calls = <String>[];
  @override
  bool get isMock => false;
  @override
  Future<String> startDinner(String mealDate) async {
    calls.add('normal');
    return 'j-normal';
  }

  @override
  Future<String> startDinnerSkippingChallenge(String mealDate) async {
    calls.add('skip');
    return 'j-skip';
  }

  @override
  Future<JobSnapshot> job(String jobId) async =>
      JobSnapshot(jobId: jobId, graph: 'dinner_plan', status: 'running', version: 1, pending: null, resultStatus: null, result: null);
  @override
  Future<JobSnapshot> respond(JobSnapshot job, String type, Json data) async => job;
  @override
  Future<DinnerPlanDetail> plan(String planId) => throw UnimplementedError();
  @override
  Future<List<DinnerPlanItem>> plansBetween(String start, String end) async => const [];
  @override
  Future<(List<DinnerPlanItem>, String?)> planPage({String? cursor, int limit = 20}) async => (const <DinnerPlanItem>[], null);
  @override
  Future<String> uploadImage(String imageType, File? file, String action) => throw UnimplementedError();
}
