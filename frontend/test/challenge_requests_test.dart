// 목록에 없는 채소 검수 요청(#213, R6 challenge/requests): 접수·거절 사유·요청 목록.
import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/data/oneeat_api.dart';
import 'package:mobile/features/challenge/challenge_store.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response _json(Object body, [int status = 200]) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json'});

Map<String, Object?> _review(String name, String status) => {
      'vegetable': name,
      'status': status,
      'ingredient_id': status == 'linked' ? 'ing_beet' : null,
      'rejection_reason': null,
      'submitted_at': '2026-12-09T03:00:00Z',
    };

http.Response _rejected(String type) => _json({
      'error': {
        'code': 'CHALLENGE_REQUEST_UNAVAILABLE',
        'message': '이 이름으로 검수를 요청할 수 없습니다.',
        'request_id': 'r',
        'fields': [
          {
            'loc': ['body', 'name'],
            'type': type
          }
        ],
      }
    }, 422);

void main() {
  late SharedPreferences prefs;
  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    prefs = await SharedPreferences.getInstance();
  });

  OneEatApi apiWith(MockClient client) => OneEatApi(
      ApiClient(baseUrl: 'https://example.test/api', token: () async => 'tkn', onUnauthorized: (_) {}, client: client),
      IdempotencyKeys(prefs));

  test('목록에 없는 채소를 요청하면 이름만 보내고 검수 대기로 목록 맨 앞에 둔다', () async {
    final sent = <Object?>[];
    final api = apiWith(MockClient((req) async {
      expect(req.url.path, '/api/v1/households/hid/challenge/requests');
      if (req.method == 'GET') return _json([_review('콜라비', 'linked')]);
      sent.add(jsonDecode(req.body));
      return _json(_review('비트', 'pending_review'), 202);
    }));
    final c = ChallengeStore(demo: false, api: api, hid: 'hid');
    addTearDown(c.dispose);

    await c.loadRequests();
    expect([for (final r in c.requests) (r.vegetable, r.statusText)], [('콜라비', '목록에 추가됨')]);

    expect(await c.requestVegetable('  비트 '), isNull);
    expect(sent, [
      {'name': '비트'}
    ]);
    expect([for (final r in c.requests) r.vegetable], ['비트', '콜라비']);
    expect(c.requests.first.statusText, '검수 대기 · 확인 후 추가돼요');
    expect(c.requesting, isFalse);
  });

  test('거절되면 error.fields의 사유를 부모가 알아듣는 문구로 바꾼다', () async {
    var type = 'blocked';
    final api = apiWith(MockClient((req) async => _rejected(type)));
    final c = ChallengeStore(demo: false, api: api, hid: 'hid');
    addTearDown(c.dispose);

    expect(await c.requestVegetable('땅콩'), '가족 알레르기·제외 재료에 해당해서 요청할 수 없어요.');
    type = 'ok';
    expect(await c.requestVegetable('당근'), '이미 목록에 있는 채소예요. 목록에서 찾아 골라 주세요.');
    type = 'invalid_name';
    expect(await c.requestVegetable('123'), contains('채소 이름만 적어 주세요'));
    type = 'something_new';
    expect(await c.requestVegetable('무엇'), '이 이름으로는 검수를 요청할 수 없어요.');
    expect(c.requests, isEmpty); // 거절된 이름은 요청 목록에 넣지 않는다
  });

  test('빈 이름은 보내지 않고, 구성원은 요청 목록을 조회하지 않는다', () async {
    var calls = 0;
    final api = apiWith(MockClient((req) async {
      calls++;
      return _json(<Object>[]);
    }));
    final parent = ChallengeStore(demo: false, api: api, hid: 'hid');
    addTearDown(parent.dispose);
    expect(await parent.requestVegetable('   '), '채소 이름을 적어 주세요.');
    expect(calls, 0);

    final member = ChallengeStore(demo: false, api: api, hid: 'hid', isParent: false);
    addTearDown(member.dispose);
    await member.loadRequests();
    expect(calls, 0);
  });

  test('접수 전에 시작한 목록 조회가 늦게 와도 방금 접수한 채소를 지우지 않는다(PR 333 리뷰)', () async {
    final gets = <Completer<http.Response>>[];
    final api = apiWith(MockClient((req) async {
      if (req.method == 'GET') {
        final c = Completer<http.Response>();
        gets.add(c);
        return c.future;
      }
      return _json(_review('비트', 'pending_review'), 202);
    }));
    final c = ChallengeStore(demo: false, api: api, hid: 'hid');
    addTearDown(c.dispose);

    // 목록 조회가 먼저 시작되고, 접수가 먼저 끝난 뒤 접수 전 목록(빈 목록)이 늦게 도착한다
    final stale = c.loadRequests();
    await Future<void>.delayed(Duration.zero);
    expect(await c.requestVegetable('비트'), isNull);
    gets.single.complete(_json(<Object>[]));
    await stale;
    expect([for (final r in c.requests) (r.vegetable, r.statusText)], [('비트', '검수 대기 · 확인 후 추가돼요')]);

    // 접수 뒤에 시작한 조회는 그대로 반영한다(검수 결과가 바뀌면 보인다)
    final fresh = c.loadRequests();
    await Future<void>.delayed(Duration.zero);
    gets.last.complete(_json([_review('비트', 'linked')]));
    await fresh;
    expect([for (final r in c.requests) (r.vegetable, r.statusText)], [('비트', '목록에 추가됨')]);
  });
}
