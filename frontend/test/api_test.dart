import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/core/api.dart';
import 'package:mobile/data/job_backend.dart';
import 'package:mobile/data/models.dart';
import 'package:mobile/data/oneeat_api.dart';
import 'package:mobile/features/family/allergy_editor.dart';
import 'package:shared_preferences/shared_preferences.dart';

JobSnapshot _job(int version) => JobSnapshot(
    jobId: 'job-1', graph: 'dinner_plan', status: 'needs_input', version: version, pending: {'type': 'approve_plan'}, resultStatus: null, result: null);

void main() {
  late SharedPreferences prefs;
  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    prefs = await SharedPreferences.getInstance();
  });

  OneEatApi apiWith(MockClient client, {void Function()? on401, void Function(String?)? on401Token}) => OneEatApi(
      ApiClient(
          baseUrl: 'https://example.test/api',
          token: () async => 'tkn',
          onUnauthorized: (t) {
            on401?.call();
            on401Token?.call(t);
          },
          client: client),
      IdempotencyKeys(prefs));

  test('같은 확인 응답의 재시도는 같은 Idempotency-Key를 쓴다(네트워크 오류 후)', () async {
    final keys = <String>[];
    var calls = 0;
    final api = apiWith(MockClient((req) async {
      keys.add(req.headers['Idempotency-Key']!);
      calls++;
      if (calls == 1) throw http.ClientException('offline');
      return http.Response(jsonEncode({'job_id': 'job-1', 'graph': 'dinner_plan', 'status': 'running', 'version': 4}), 202);
    }));
    await expectLater(api.respond('hid', _job(3), 'approve_plan', {'approved': true}), throwsA(isA<ApiException>()));
    final snap = await api.respond('hid', _job(3), 'approve_plan', {'approved': true});
    expect(snap.status, 'running');
    expect(keys, hasLength(2));
    expect(keys[0], keys[1]);
    expect(RegExp(r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$').hasMatch(keys[0]), isTrue);
  });

  test('내용이 다른 응답이나 성공 뒤의 새 요청은 새 키를 쓴다', () async {
    final keys = <String>[];
    final api = apiWith(MockClient((req) async {
      keys.add(req.headers['Idempotency-Key']!);
      return http.Response(jsonEncode({'job_id': 'job-1', 'graph': 'dinner_plan', 'status': 'running', 'version': 4}), 202);
    }));
    await api.respond('hid', _job(3), 'approve_plan', {'approved': true});
    await api.respond('hid', _job(3), 'approve_plan', {'approved': false});
    expect(keys[0], isNot(keys[1]));
  });

  test('요청 본문에 expected_version·type·data를 담고 Bearer 토큰을 보낸다', () async {
    late http.Request seen;
    final api = apiWith(MockClient((req) async {
      seen = req;
      return http.Response(jsonEncode({'job_id': 'job-1', 'graph': 'dinner_plan', 'status': 'running', 'version': 4}), 202);
    }));
    await api.respond('hid', _job(3), 'confirm_ingredients', {
      'items': [
        {'ingredient_id': 'radish', 'present': false},
        {'ingredient_id': 'tofu', 'without': true},
      ]
    });
    final body = jsonDecode(seen.body) as Map;
    expect(body['expected_version'], 3);
    expect(body['type'], 'confirm_ingredients');
    expect(seen.headers['Authorization'], 'Bearer tkn');
    expect(seen.url.path, '/api/v1/households/hid/jobs/job-1/responses');
  });

  test('409 VERSION_CONFLICT는 코드·요청 ID를 읽고 재시도 대상이 아니다', () async {
    final api = apiWith(MockClient((req) async => http.Response.bytes(
        utf8.encode(jsonEncode({'error': {'code': 'VERSION_CONFLICT', 'message': '최신 상태를 다시 조회해 주세요.', 'request_id': 'req_1'}})), 409)));
    try {
      await api.respond('hid', _job(3), 'approve_plan', {'approved': true});
      fail('should throw');
    } on ApiException catch (e) {
      expect(e.code, 'VERSION_CONFLICT');
      expect(e.requestId, 'req_1');
      expect(e.retryable, isFalse);
    }
  });

  test('프록시 429처럼 JSON이 아닌 오류도 HTTP 상태로 처리한다', () async {
    final api = apiWith(MockClient((req) async => http.Response('<html>Too Many</html>', 429)));
    try {
      await api.me();
      fail('should throw');
    } on ApiException catch (e) {
      expect(e.status, 429);
      expect(e.retryable, isTrue);
    }
  });

  test('401이면 토큰을 지우는 콜백을 부른다', () async {
    var cleared = false;
    final api = apiWith(
        MockClient((req) async => http.Response(jsonEncode({'error': {'code': 'UNAUTHENTICATED', 'message': 'x', 'request_id': 'r'}}), 401)),
        on401: () => cleared = true);
    await expectLater(api.me(), throwsA(isA<ApiException>()));
    expect(cleared, isTrue);
  });

  test('422 UNKNOWN_ALLERGY_INGREDIENT의 위치를 (구성원, 재료) 인덱스로 바꾼다(#206)', () async {
    final api = apiWith(MockClient((req) async => http.Response(
        jsonEncode({
          'error': {
            'code': 'UNKNOWN_ALLERGY_INGREDIENT',
            'message': 'x',
            'request_id': 'r',
            'fields': [
              {'loc': ['body', 'allergies', 1, 'ingredients', 0], 'type': 'unknown_allergy_ingredient'},
              {'loc': ['body', 'members'], 'type': 'extra_forbidden'},
            ]
          }
        }),
        422)));
    try {
      await api.patchProfile('hid', {'expected_version': 1});
      fail('should throw');
    } on ApiException catch (e) {
      expect(invalidAllergyLocs(e), [(1, 0)]);
    }
  });

  test('사진 콘텐츠는 리다이렉트를 따라가지 않고 Location만 읽는다(토큰이 S3로 가지 않음)', () async {
    final api = apiWith(MockClient((req) async {
      expect(req.url.host, 'example.test'); // 원잇 API에만 요청
      return http.Response('', 307, headers: {'location': 'https://s3.example/signed?x=1'});
    }));
    expect(await api.imageUrl('hid', 'img'), 'https://s3.example/signed?x=1');
  });

  test('프로필: 모름은 빈 재료로 보내고, 모든 구성원이 있음·없음일 때만 known', () {
    final p = Profile.fromJson({
      'household_id': 'h',
      'version': 2,
      'members': [
        {'member_id': 'a', 'kind': 'adult', 'nickname': '엄마'},
        {'member_id': 'c', 'kind': 'child', 'nickname': '콩이', 'age': 5, 'affiliation': 'kindergarten'},
      ],
      'adult_count': 1,
      'child_count': 1,
      'adult_goal': null,
      'allergies': [
        {'member_id': 'a', 'status': 'present', 'ingredients': ['우유']},
        {'member_id': 'c', 'status': 'unknown', 'ingredients': []},
      ],
    });
    expect(p.allergyKnown, isFalse);
    expect(ProfileAllergy('c', 'unknown', ['우유']).toJson()['ingredients'], isEmpty);
  });

  test('계획 재료 수량이 null이면 양 칸을 비우고 이름만 보여 준다(#517)', () {
    expect(PlanIngredient('soy', '간장', '큰술', null, null, true, false).amountText, '');
    expect(PlanIngredient('soy', '간장', '큰술', null, null, true, false).chipText, '간장');
    expect(PlanIngredient('egg', '달걀', '개', 2, 3, true, false).amountText, '2~3개');
    expect(
      PlanIngredient.fromJson({
        'ingredient_id': 'onion',
        'name': '양파',
        'unit': 'g',
        'need_min': 37.5,
        'need_max': 37.5,
        'display_amount': '약 1/4개 (38g)',
        'to_buy': false,
      }).amountText,
      '약 1/4개 (38g)',
    );
    expect(PlanIngredient('onion', '양파', '개', .25, .25, true, false).amountText, '1/4개');
    expect(PlanIngredient('soy', '간장', '큰술', 2.5, 2.5, true, false).amountText, '2큰술 반');
  });

  test('도전 채소 칩은 이름을 두 번 쓰지 않는다(APK 5754)', () {
    const form = '데친 브로콜리 송이 2~3개(한 송이 3cm 안팎)';
    expect(PlanIngredient('b', '브로콜리', 'g', 10, 20, true, false, displayAmount: form).chipText, form);
    expect(PlanIngredient('b', '브로콜리', 'g', 20, 40, true, false, displayAmount: '아이 1명당 $form').chipText, '아이 1명당 $form');
    expect(PlanIngredient('o', '양파', 'g', 120, 120, true, false, displayAmount: '약 3/4개 (120g)').chipText, '양파 약 3/4개 (120g)');
  });

  test('Nginx 413(JSON 없음)도 10MiB 안내로 바꾼다(#209·#226)', () {
    expect(photoRejectMessage(ApiException(413)), '10MiB 이하 사진을 올려 주세요.');
    expect(photoRejectMessage(ApiException(422, code: 'FACE_DETECTED')), contains('얼굴'));
  });

  group('PR #232 리뷰: 요청 키가 남아 막히지 않는다', () {
    http.Response err(int status, String code) => http.Response.bytes(
        utf8.encode(jsonEncode({'error': {'code': code, 'message': 'm', 'request_id': 'r'}})), status);

    test('가구 개설: 503 재시도는 같은 키, 409 뒤에는 키를 지워 다시 만들 수 있다', () async {
      final keys = <String>[];
      final replies = [err(503, 'HOUSEHOLD_STORE_UNAVAILABLE'), err(409, 'IDEMPOTENCY_CONFLICT')];
      final api = apiWith(MockClient((req) async {
        keys.add(req.headers['Idempotency-Key']!);
        if (replies.isNotEmpty) return replies.removeAt(0);
        return http.Response(jsonEncode({'household_id': 'h1', 'display_name': 'home'}), 201);
      }));
      await expectLater(api.createHousehold('우리 가족'), throwsA(isA<ApiException>()));
      await expectLater(api.createHousehold('우리 가족'), throwsA(isA<ApiException>()));
      expect(keys[0], keys[1], reason: '503은 재시도 가능 → 같은 키');
      expect(await api.createHousehold('우리 가족'), 'h1');
      expect(keys[2], isNot(keys[1]), reason: '409 뒤에는 새 키');
    });

    test('표시명을 바꾸면 응답이 끊긴 뒤에도 다른 키를 쓴다', () async {
      final keys = <String>[];
      var first = true;
      final api = apiWith(MockClient((req) async {
        keys.add(req.headers['Idempotency-Key']!);
        if (first) {
          first = false;
          throw http.ClientException('offline');
        }
        return http.Response(jsonEncode({'household_id': 'h1', 'display_name': 'x'}), 201);
      }));
      await expectLater(api.createHousehold('우리 가족'), throwsA(isA<ApiException>()));
      await api.createHousehold('콩이네');
      expect(keys[0], isNot(keys[1]));
    });

    test('초대 수락·업로드도 재시도할 수 없는 오류면 키를 지운다', () async {
      final keys = <String>[];
      final api = apiWith(MockClient((req) async {
        keys.add(req.headers['Idempotency-Key']!);
        return keys.length == 1 ? err(409, 'MEMBERSHIP_REVOKED') : http.Response(jsonEncode({'household_id': 'h1', 'role': 'member'}), 201);
      }));
      await expectLater(api.acceptInvitation('tok'), throwsA(isA<ApiException>()));
      await api.acceptInvitation('tok');
      expect(keys[0], isNot(keys[1]));
      expect(prefs.getKeys().where((k) => k.contains('tok')), isEmpty, reason: '초대 토큰을 키 이름에 저장하지 않음');
    });

    test('사진 조회 401도 재로그인 콜백을 부른다', () async {
      var cleared = false;
      final api = apiWith(MockClient((req) async => err(401, 'UNAUTHENTICATED')), on401: () => cleared = true);
      await expectLater(api.imageUrl('hid', 'img'), throwsA(isA<ApiException>()));
      expect(cleared, isTrue);
    });

    test('stableHash는 실행마다 같은 값이다', () {
      expect(stableHash('우리 가족'), stableHash('우리 가족'));
      expect(stableHash('a'), isNot(stableHash('b')));
    });
  });

  test('401 콜백에는 그 요청이 실제로 쓴 토큰이 전달된다(이전 토큰의 401로 새 세션을 끊지 않기 위함)', () async {
    String? used;
    final api = apiWith(
        MockClient((req) async => http.Response(jsonEncode({'error': {'code': 'UNAUTHENTICATED', 'message': 'x', 'request_id': 'r'}}), 401)),
        on401Token: (t) => used = t);
    await expectLater(api.me(), throwsA(isA<ApiException>()));
    expect(used, 'tkn');
  });
}
