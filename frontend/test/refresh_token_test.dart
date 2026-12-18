// 기기별 로그인 유지: 액세스 토큰이 만료되면 갱신 토큰으로 새 토큰을 받아 요청을 다시 보낸다.
import 'dart:async';
import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/app/session.dart';
import 'package:mobile/core/api.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response _json(Object body, [int status = 200]) => http.Response.bytes(utf8.encode(jsonEncode(body)), status);

http.Response _error(int status, String code) => _json({
  'error': {'code': code, 'message': 'x', 'request_id': 'r'},
}, status);

const _secure = FlutterSecureStorage();

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  late String validAccess;
  late List<String> refreshBodies;
  late List<String> logoutBodies;
  late http.Response Function(String refreshToken) refreshResponse;
  late Completer<void>? refreshGate;
  late Completer<void>? oldGate;
  late int oldRequests;
  late List<String?> meAuth;

  Future<Session> session({required int expMs, String? refresh = 'R1'}) async {
    SharedPreferences.setMockInitialValues({'mode': 'live'});
    FlutterSecureStorage.setMockInitialValues({
      'oneeat_access_token': 'T1',
      'oneeat_access_token_exp': '$expMs',
      'oneeat_refresh_token': ?refresh,
    });
    return Session.create(
      client: MockClient((req) async {
        final path = req.url.path;
        if (path.endsWith('/v1/auth/refresh')) {
          refreshBodies.add(req.body);
          final sent = '${(jsonDecode(req.body) as Map)['refresh_token']}';
          final gate = refreshGate;
          if (gate != null && sent == 'R1') await gate.future; // 첫 계정(R1)의 갱신만 붙잡는다
          return refreshResponse(sent);
        }
        if (path.endsWith('/v1/auth/logout')) {
          logoutBodies.add(req.body);
          return http.Response('', 204);
        }
        if (path.endsWith('/households/old')) {
          oldRequests++;
          final gate = oldGate;
          if (gate != null) await gate.future;
        }
        if (path.endsWith('/v1/me')) meAuth.add(req.headers['Authorization']);
        if (req.headers['Authorization'] != 'Bearer $validAccess') return _error(401, 'UNAUTHENTICATED');
        if (path.endsWith('/v1/me')) return _json({'user_id': 'u', 'households': []});
        return _json({'ok': true});
      }),
    );
  }

  setUp(() {
    validAccess = 'T1';
    refreshBodies = [];
    logoutBodies = [];
    refreshGate = null;
    oldGate = null;
    oldRequests = 0;
    meAuth = [];
    refreshResponse = (_) => _json({'access_token': 'T2', 'expires_in': 900, 'refresh_token': 'R2'});
  });

  int future() => DateTime.now().add(const Duration(minutes: 10)).millisecondsSinceEpoch;
  int past() => DateTime.now().subtract(const Duration(minutes: 1)).millisecondsSinceEpoch;

  for (final signup in [false, true]) {
    test('아이디 인증은 세션을 저장하고 카카오 연동 상태를 읽는다 (가입: $signup)', () async {
      SharedPreferences.setMockInitialValues({});
      FlutterSecureStorage.setMockInitialValues({});
      final route = signup ? '/v1/auth/password/signup' : '/v1/auth/password/login';
      final s = await Session.create(client: MockClient((req) async {
        if (req.url.path.endsWith(route)) {
          expect(req.headers['Authorization'], isNull);
          expect(jsonDecode(req.body), {'username': 'test1', 'password': 'a-long-password'});
          return _json({'access_token': 'access', 'expires_in': 900, 'refresh_token': 'refresh'});
        }
        expect(req.url.path, endsWith('/v1/me'));
        expect(req.headers['Authorization'], 'Bearer access');
        return _json({'user_id': 'u', 'households': [], 'kakao_linked': false});
      }));
      addTearDown(s.dispose);

      await s.loginWithPassword('test1', 'a-long-password', signup: signup);

      expect(s.isLive, isTrue);
      expect(s.me?.kakaoLinked, isFalse);
      expect(await _secure.read(key: 'oneeat_refresh_token'), 'refresh');
    });
  }

  test('만료된 액세스 토큰이어도 갱신 토큰이 있으면 앱을 다시 열 때 로그인이 유지된다', () async {
    validAccess = 'T2';
    final s = await session(expMs: past());

    expect(s.isLive, isTrue);
    expect(s.onboarding, isTrue); // /me 401 → 갱신 → 같은 요청을 다시 보내 성공
    expect(refreshBodies.single, jsonEncode({'refresh_token': 'R1'}));
    expect(await _secure.read(key: 'oneeat_refresh_token'), 'R2');
    expect(await _secure.read(key: 'oneeat_access_token'), 'T2');
  });

  test('갱신 토큰이 없고 액세스 토큰이 만료됐으면 예전처럼 다시 로그인한다', () async {
    final s = await session(expMs: past(), refresh: null);

    expect(s.isLive, isFalse);
    expect(refreshBodies, isEmpty);
  });

  test('여러 요청이 동시에 401을 받아도 갱신은 한 번만 하고 모두 새 토큰으로 다시 보낸다', () async {
    final s = await session(expMs: future());
    validAccess = 'T2'; // 사용 중에 15분이 지나 T1이 만료됐다
    refreshGate = Completer<void>();

    final pending = [for (var i = 0; i < 3; i++) s.api.c.get('/v1/households/h$i')];
    await Future<void>.delayed(const Duration(milliseconds: 10));
    refreshGate!.complete();
    final results = await Future.wait(pending);

    expect(results, everyElement({'ok': true}));
    expect(refreshBodies, hasLength(1));
    expect(s.isLive, isTrue);
  });

  test('서버가 갱신을 거부하면 세션을 끝내고 갱신 토큰도 지운다', () async {
    final s = await session(expMs: future());
    validAccess = 'T2';
    refreshResponse = (_) => _error(401, 'REFRESH_REJECTED');

    await expectLater(s.api.c.get('/v1/households/h'), throwsA(isA<ApiException>()));

    expect(s.mode, AppMode.none);
    expect(s.sessionExpired, isTrue);
    expect(await _secure.read(key: 'oneeat_refresh_token'), isNull);
  });

  test('갱신 요청이 429·네트워크 오류면 로그아웃하지 않고 오류만 알린다', () async {
    final s = await session(expMs: future());
    validAccess = 'T2';
    refreshResponse = (_) => _error(429, 'RATE_LIMITED');

    await expectLater(
      s.api.c.get('/v1/households/h'),
      throwsA(isA<ApiException>().having((e) => e.status, 'status', 429)),
    );

    expect(s.isLive, isTrue);
    expect(await _secure.read(key: 'oneeat_refresh_token'), 'R1');
  });

  test('갱신 중 로그아웃하면 늦게 온 새 토큰을 저장하지 않고 서버 세션도 끝낸다', () async {
    final s = await session(expMs: future());
    validAccess = 'T2';
    refreshGate = Completer<void>();

    final pending = s.api.c.get('/v1/households/h');
    await Future<void>.delayed(const Duration(milliseconds: 10));
    await s.signOut();
    refreshGate!.complete();
    await expectLater(pending, throwsA(isA<ApiException>()));
    await Future<void>.delayed(const Duration(milliseconds: 10));

    expect(s.mode, AppMode.none);
    expect(await _secure.read(key: 'oneeat_access_token'), isNull);
    expect(await _secure.read(key: 'oneeat_refresh_token'), isNull);
    expect(logoutBodies.single, jsonEncode({'refresh_token': 'R1'}));
  });

  test('만료 시각이 지났으면 요청 전에 갱신해 같은 요청을 두 번 보내지 않는다', () async {
    validAccess = 'T2';
    final s = await session(expMs: past());

    expect(s.isLive, isTrue);
    expect(meAuth, ['Bearer T2']); // 만료된 T1으로 먼저 보내지 않는다
    expect(refreshBodies, hasLength(1));
  });

  test('로그아웃 뒤 다른 계정으로 로그인했으면 이전 세션 요청의 401을 새 토큰으로 다시 보내지 않는다', () async {
    final s = await session(expMs: future());
    oldGate = Completer<void>();
    final pending = s.api.c.get('/v1/households/old'); // 이전 세션(T1)에서 보낸 요청
    await Future<void>.delayed(const Duration(milliseconds: 10));
    await s.signOut();
    s.debugStartLiveSession('T5'); // 다른 계정으로 로그인
    validAccess = 'T5';
    oldGate!.complete();

    await expectLater(pending, throwsA(isA<ApiException>()));
    expect(oldRequests, 1);
    expect(refreshBodies, isEmpty);
    expect(s.isLive, isTrue);
  });

  test('만료 전 갱신을 기다리는 사이 다른 계정으로 로그인하면 이전 요청을 보내지 않는다', () async {
    final s = await session(expMs: future());
    s.debugStartLiveSession('T1', expMs: past()); // 사용 중에 만료 시각이 지났다
    validAccess = 'T2';
    refreshGate = Completer<void>();

    final pending = s.api.c.get('/v1/households/old'); // A 계정 요청이 선갱신을 기다린다
    await Future<void>.delayed(const Duration(milliseconds: 10));
    await s.signOut();
    s.debugStartLiveSession('T5'); // B 계정으로 로그인
    validAccess = 'T5';
    refreshGate!.complete();

    await expectLater(pending, throwsA(isA<ApiException>().having((e) => e.code, 'code', 'SESSION_CHANGED')));
    expect(oldRequests, 0, reason: 'B 계정 토큰으로 A의 요청을 보내지 않는다');
    expect(s.isLive, isTrue);
  });

  test('만료 뒤 선갱신이 거부되면 같은 갱신 토큰을 다시 보내지 않고 로그아웃한다', () async {
    validAccess = 'T2'; // 만료된 T1은 서버가 받지 않는다
    refreshResponse = (_) => _error(401, 'REFRESH_REJECTED');
    final s = await session(expMs: past());

    expect(refreshBodies, hasLength(1));
    expect(s.isLive, isFalse);
    expect(await _secure.read(key: 'oneeat_refresh_token'), isNull);
  });

  test('만료 30초 전 선갱신이 거부되면 아직 유효한 액세스 토큰으로 보내지 않고 다시 로그인하게 한다', () async {
    // 서버는 T1을 아직 받지만(저장된 만료 시각이 실제보다 30초 빠름) 갱신 거부는 확정이다(#379 리뷰).
    refreshResponse = (_) => _error(401, 'REFRESH_REJECTED');
    final s = await session(expMs: past());

    expect(refreshBodies, hasLength(1));
    expect(meAuth, isEmpty); // T1으로 업무 요청을 보내지 않는다
    expect(s.isLive, isFalse);
    expect(s.sessionExpired, isTrue);
    expect(await _secure.read(key: 'oneeat_refresh_token'), isNull);
  });

  test('갱신 응답에 액세스 토큰이 없으면 저장하지 않고 세션을 유지한다', () async {
    final s = await session(expMs: future());
    validAccess = 'T2';
    refreshResponse = (_) => _json({'expires_in': 900, 'refresh_token': 'R2'});

    await expectLater(
      s.api.c.get('/v1/households/h'),
      throwsA(isA<ApiException>().having((e) => e.code, 'code', 'INVALID_TOKEN_RESPONSE')),
    );

    expect(s.isLive, isTrue);
    expect(await _secure.read(key: 'oneeat_access_token'), 'T1');
    expect(await _secure.read(key: 'oneeat_refresh_token'), 'R1');
  });

  test('이전 계정의 갱신이 끝나기 전에 새 계정이 401을 받으면 새 계정 토큰으로 따로 갱신한다', () async {
    final s = await session(expMs: future());
    validAccess = 'T2';
    refreshGate = Completer<void>();
    refreshResponse = (sent) => sent == 'R5'
        ? _json({'access_token': 'T6', 'expires_in': 900, 'refresh_token': 'R6'})
        : _json({'access_token': 'T2', 'expires_in': 900, 'refresh_token': 'R2'});

    final oldPending = s.api.c.get('/v1/households/h'); // A 계정: 401 → R1 갱신이 응답을 기다린다
    await Future<void>.delayed(const Duration(milliseconds: 10));
    await s.signOut();
    s.debugStartLiveSession('T5'); // B 계정으로 로그인
    await _secure.write(key: 'oneeat_refresh_token', value: 'R5');
    validAccess = 'T6'; // B의 액세스 토큰도 만료됐다

    final fresh = await s.api.c.get('/v1/households/n');

    expect(fresh, {'ok': true});
    expect(refreshBodies, [jsonEncode({'refresh_token': 'R1'}), jsonEncode({'refresh_token': 'R5'})]);
    expect(s.isLive, isTrue);
    expect(await _secure.read(key: 'oneeat_refresh_token'), 'R6');

    refreshGate!.complete(); // A의 갱신이 늦게 끝나도 B는 그대로다
    await expectLater(oldPending, throwsA(isA<ApiException>()));
    await Future<void>.delayed(const Duration(milliseconds: 10));
    expect(s.isLive, isTrue);
    expect(await _secure.read(key: 'oneeat_refresh_token'), 'R6');
    expect(await _secure.read(key: 'oneeat_access_token'), 'T6');
  });

  test('토큰 없이 보내는 로그인 요청의 401은 갱신하지 않는다', () async {
    final s = await session(expMs: future());

    await expectLater(s.api.c.post('/v1/households/x', auth: false), throwsA(isA<ApiException>()));

    expect(refreshBodies, isEmpty);
    expect(s.isLive, isTrue);
  });
}
