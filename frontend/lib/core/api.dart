import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:http_parser/http_parser.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// 서버 오류(`{"error":{"code","message","request_id","fields"?}}`, docs/08_API명세.md 공통 규칙).
/// 프록시가 직접 돌려준 오류(예: Nginx 429)는 본문이 JSON이 아닐 수 있어 HTTP 상태를 먼저 본다.
/// 로그인·갱신 응답에 액세스 토큰이 없을 때의 오류 코드. 갱신에서는 서버 일시 오류처럼 세션을 유지한다.
const invalidTokenResponseCode = 'INVALID_TOKEN_RESPONSE';

/// 요청이 토큰 갱신을 기다리는 사이 로그아웃·다른 계정 로그인이 일어나 보내지 않은 경우.
ApiException sessionChangedError() =>
    ApiException(0, code: 'SESSION_CHANGED', message: '로그인이 바뀌어 요청을 보내지 않았어요. 다시 시도해 주세요.');

class ApiException implements Exception {
  ApiException(this.status, {this.code, this.message, this.requestId, this.fields = const [], this.network = false});
  final int status;
  final String? code;
  final String? message;
  final String? requestId;
  final List<ErrorField> fields;
  final bool network;

  bool get isTimeoutOrNetwork => network;
  bool get unauthorized => status == 401;

  /// 같은 요청 키로 다시 보내도 되는 오류인지(서버 일시 장애·처리 중·네트워크).
  /// 게이트웨이 502·504는 서버가 요청을 이미 처리했는지 알 수 없으므로, 새 키가 아니라 같은 키로 다시 보내야
  /// 처음 결과를 돌려받는다(중복 작업 방지, PR 269 리뷰).
  bool get retryable =>
      network ||
      status == 429 ||
      status == 502 ||
      status == 503 ||
      status == 504 ||
      code == 'IMAGE_UPLOAD_PENDING' ||
      code == 'IMAGE_PROCESSING';

  /// 화면에 보여 줄 문구. 서버 메시지가 있으면 그대로 쓰고, 없으면 상태별 기본 문구.
  String get userMessage {
    if (network) return '연결이 원활하지 않아요. 같은 요청으로 다시 시도해 주세요.';
    switch (code) {
      case 'VERSION_CONFLICT':
        return '다른 곳에서 먼저 바뀌었어요. 최신 상태를 불러왔어요.';
      case 'DEADLINE_PASSED':
        // 모든 대기 작업의 공통 문구. '미확인'은 B1 만료가 확인된 결과 화면에서만 말한다(이슈 210, PR 284)
        return '응답 기한이 지났어요.';
      case 'IDEMPOTENCY_CONFLICT':
        return '같은 요청이 이미 다른 내용으로 처리됐어요. 화면을 새로 불러올게요.';
      case 'SERVICE_CONSENT_REQUIRED':
        if (status == 403) return '저녁 계획을 이용하려면 서비스 이용에 동의해 주세요.';
        return '서비스 이용 동의가 있어야 다른 항목에 동의할 수 있어요.';
      case 'ALLERGY_CONSENT_REQUIRED':
        return '민감정보(알레르기) 동의가 있어야 알레르기를 저장할 수 있어요.';
      case 'JOB_STORE_UNAVAILABLE':
      case 'AUTH_UNAVAILABLE':
        return '잠시 후 다시 시도해 주세요.';
    }
    if (status == 429) return '요청이 많아요. 잠시 뒤 다시 시도해 주세요.';
    if (status == 403) return message ?? '이 작업은 부모만 할 수 있어요.';
    if (status >= 500) return message ?? '서버가 잠시 응답하지 않아요. 잠시 후 다시 시도해 주세요.';
    return message ?? '요청을 처리하지 못했어요.';
  }

  @override
  String toString() => 'ApiException($status, $code, request_id=$requestId)';
}

class ErrorField {
  ErrorField(this.loc, this.type);
  final List<Object> loc;
  final String type;
}

String newUuidV4() {
  final r = Random.secure();
  final b = List<int>.generate(16, (_) => r.nextInt(256));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  String h(int i) => b[i].toRadixString(16).padLeft(2, '0');
  final s = List.generate(16, h).join();
  return '${s.substring(0, 8)}-${s.substring(8, 12)}-${s.substring(12, 16)}-${s.substring(16, 20)}-${s.substring(20)}';
}

/// 버튼 동작마다 한 번 만든 `Idempotency-Key`를 성공·확정 실패 전까지 보관해, 재시도·재실행에도 같은 키를 쓴다.
class IdempotencyKeys {
  IdempotencyKeys(this._prefs);
  final SharedPreferences _prefs;
  static const _p = 'idem:';

  String keyFor(String action) {
    final existing = _prefs.getString('$_p$action');
    if (existing != null) return existing;
    final k = newUuidV4();
    _prefs.setString('$_p$action', k);
    return k;
  }

  /// 결과가 확정되면(성공 또는 재시도해도 같은 결과인 4xx) 지운다.
  void done(String action) => _prefs.remove('$_p$action');
}

typedef TokenGetter = Future<String?> Function();

/// 401을 받은 요청이 실제로 쓴 토큰. 로그아웃 전에 보낸 요청의 401이 새 세션을 끊지 않게 비교한다(PR #232 리뷰).
typedef UnauthorizedHandler = void Function(String? tokenUsed);

/// 만료된 [staleToken] 대신 쓸 새 액세스 토큰을 돌려준다. 갱신이 거부되면 null(다시 로그인),
/// 네트워크·서버 일시 오류면 [ApiException]을 던진다(세션은 유지).
typedef TokenRefresher = Future<String?> Function(String staleToken);

class ApiClient {
  ApiClient(
      {required this.baseUrl, required this.token, required this.onUnauthorized, this.refresher, http.Client? client})
      : _http = client ?? http.Client();

  final String baseUrl; // 예: https://oneeat.duckdns.org/api
  final TokenGetter token;
  final UnauthorizedHandler onUnauthorized;
  final TokenRefresher? refresher;
  final http.Client _http;

  static const defaultTimeout = Duration(seconds: 15);

  /// Redis 장애 때 재개 202가 5~10초 늦을 수 있다(#175 리뷰 측정). 재개·시작은 넉넉히 기다린다.
  static const slowTimeout = Duration(seconds: 25);

  Uri _u(String path, [Map<String, String?>? q]) {
    final query = <String, String>{
      for (final e in (q ?? {}).entries)
        if (e.value != null) e.key: e.value!,
    };
    return Uri.parse('$baseUrl$path').replace(queryParameters: query.isEmpty ? null : query);
  }

  /// 헤더를 만들고, 이번 요청이 쓴 토큰을 함께 돌려준다(401 비교용).
  Future<(Map<String, String>, String?)> _headers({String? idem, bool json = true, bool auth = true}) async {
    final h = <String, String>{'Accept': 'application/json'};
    if (json) h['Content-Type'] = 'application/json';
    String? used;
    if (auth) {
      used = await token();
      if (used != null) h['Authorization'] = 'Bearer $used';
    }
    if (idem != null) h['Idempotency-Key'] = idem;
    return (h, used);
  }

  Future<dynamic> get(String path, {Map<String, String?>? query, bool auth = true}) =>
      _send((h) => _http.get(_u(path, query), headers: h), defaultTimeout, json: false, auth: auth);

  Future<dynamic> post(String path, {Object? body, String? idem, bool auth = true, Duration? timeout}) => _send(
      (h) => _http.post(_u(path), headers: h, body: body == null ? null : jsonEncode(body)), timeout ?? defaultTimeout,
      idem: idem, auth: auth);

  Future<dynamic> put(String path, {Object? body, String? idem}) =>
      _send((h) => _http.put(_u(path), headers: h, body: jsonEncode(body)), defaultTimeout, idem: idem);

  Future<dynamic> patch(String path, {Object? body}) =>
      _send((h) => _http.patch(_u(path), headers: h, body: jsonEncode(body)), defaultTimeout);

  Future<dynamic> delete(String path) => _send((h) => _http.delete(_u(path), headers: h), defaultTimeout, json: false);

  /// multipart 사진 업로드(`image_type`, `file`). 파일 경로만 받고 내용은 로그에 남기지 않는다.
  Future<dynamic> upload(String path,
          {required Map<String, String> fields,
          required File file,
          required String idem,
          required String contentType,
          Duration timeout = const Duration(seconds: 60)}) =>
      _send((h) async {
        final req = http.MultipartRequest('POST', _u(path))
          ..headers.addAll(h)
          ..fields.addAll(fields)
          ..files.add(await http.MultipartFile.fromPath('file', file.path, contentType: _mediaType(contentType)));
        return http.Response.fromStream(await _http.send(req));
      }, timeout, idem: idem, json: false);

  /// 사진 콘텐츠: 307 Location(60초 서명 URL)을 직접 읽는다.
  /// 리다이렉트를 따라가지 않아 원잇 Bearer 토큰이 S3로 전달되지 않는다(#209, #150). URL은 저장·로그하지 않는다.
  Future<String> signedImageUrl(String path, {bool retried = false}) async {
    try {
      final (h, used) = await _headers(json: false);
      final req = http.Request('GET', _u(path))
        ..followRedirects = false
        ..headers.addAll(h);
      final res = await http.Response.fromStream(await _http.send(req).timeout(defaultTimeout));
      if (res.statusCode == 307 || res.statusCode == 302) {
        final loc = res.headers['location'];
        if (loc != null) return loc;
      }
      final err = _error(res);
      // 사진 조회도 다른 API처럼 401이면 토큰을 갱신해 한 번 다시 보내고, 갱신이 거부되면 다시 로그인하게 한다.
      if (err.unauthorized && !retried && await _refreshed(used)) return await signedImageUrl(path, retried: true);
      if (err.unauthorized) onUnauthorized(used);
      throw err;
    } on ApiException {
      rethrow;
    } on Exception {
      throw ApiException(0, network: true);
    }
  }

  /// 401을 받은 요청의 토큰을 갱신할 수 있으면 true. 토큰 없이 보낸 요청(로그인·갱신 등)은 갱신하지 않는다.
  Future<bool> _refreshed(String? used) async {
    final r = refresher;
    if (r == null || used == null) return false;
    return await r(used) != null;
  }

  Future<dynamic> _send(Future<http.Response> Function(Map<String, String> headers) call, Duration timeout,
      {String? idem, bool json = true, bool auth = true, bool retried = false}) async {
    final (h, used) = await _headers(idem: idem, json: json, auth: auth);
    http.Response res;
    try {
      res = await call(h).timeout(timeout);
    } on TimeoutException {
      throw ApiException(0, network: true);
    } on SocketException {
      throw ApiException(0, network: true);
    } on http.ClientException {
      throw ApiException(0, network: true);
    }
    if (res.statusCode >= 200 && res.statusCode < 300) {
      if (res.bodyBytes.isEmpty) return null;
      return jsonDecode(utf8.decode(res.bodyBytes));
    }
    final err = _error(res);
    // 액세스 토큰(15분)이 만료됐으면 기기의 갱신 토큰으로 새 토큰을 받아 같은 요청(같은 요청 키)을 한 번 다시 보낸다.
    // 401은 인증 단계에서 거절된 것이라 서버가 처리하지 않았으므로 다시 보내도 중복되지 않는다.
    if (err.unauthorized && auth && !retried && await _refreshed(used)) {
      return _send(call, timeout, idem: idem, json: json, auth: auth, retried: true);
    }
    if (err.unauthorized) onUnauthorized(used);
    // 요청 ID만 개발 로그에 남긴다(토큰·본문·URL 서명은 남기지 않음).
    if (kDebugMode) debugPrint('API ${res.statusCode} ${err.code} request_id=${err.requestId}');
    throw err;
  }

  ApiException _error(http.Response res) {
    try {
      final j = jsonDecode(utf8.decode(res.bodyBytes));
      final e = (j is Map ? j['error'] : null) as Map?;
      if (e == null) return ApiException(res.statusCode);
      final fields = <ErrorField>[
        for (final f in (e['fields'] as List? ?? const []))
          if (f is Map && f['loc'] is List) ErrorField([for (final x in f['loc'] as List) x as Object], '${f['type']}'),
      ];
      return ApiException(res.statusCode,
          code: e['code'] as String?, message: e['message'] as String?, requestId: e['request_id'] as String?, fields: fields);
    } catch (_) {
      return ApiException(res.statusCode);
    }
  }
}

MediaType _mediaType(String ct) {
  final parts = ct.split('/');
  return MediaType(parts[0], parts[1]);
}
