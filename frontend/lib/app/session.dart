import 'dart:async';

import 'package:flutter/widgets.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;
import 'package:kakao_flutter_sdk_user/kakao_flutter_sdk_user.dart' show OAuthToken;

import 'kakao_login.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../core/api.dart';
import '../data/models.dart';
import '../data/oneeat_api.dart';
import '../features/family/member_photo.dart' show MemberPhotos;

/// 빌드 설정. 키·주소는 `--dart-define`으로만 넣고 저장소에 커밋하지 않는다.
abstract final class AppConfig {
  static const apiBase = String.fromEnvironment('ONEEAT_API_BASE', defaultValue: 'https://oneeat.duckdns.org/api');
  static const kakaoNativeAppKey = String.fromEnvironment('KAKAO_NATIVE_APP_KEY');
  static bool get kakaoReady => kakaoNativeAppKey.isNotEmpty;
}

enum AppMode { none, demo, live }

/// 앱 전체 상태: 모드(시연/실연동), 로그인, 현재 가구·역할·프로필·동의.
class Session extends ChangeNotifier {
  Session._(this.prefs, {http.Client? client}) {
    keys = IdempotencyKeys(prefs);
    api = OneEatApi(
        ApiClient(
            baseUrl: AppConfig.apiBase,
            token: _currentToken,
            onUnauthorized: _onUnauthorized,
            refresher: _refreshAccess,
            client: client),
        keys, stockPreferences: prefs);
  }

  /// [client]는 테스트에서 응답 순서를 제어할 때만 넣는다.
  static Future<Session> create({@visibleForTesting http.Client? client}) async {
    final s = Session._(await SharedPreferences.getInstance(), client: client);
    await s._restore();
    return s;
  }

  final SharedPreferences prefs;
  late final IdempotencyKeys keys;
  late final OneEatApi api;
  static const _secure = FlutterSecureStorage();
  static const _tokenKey = 'oneeat_access_token';
  static const _tokenExpKey = 'oneeat_access_token_exp';
  /// 이 기기의 로그인을 유지하는 갱신 토큰. 보안 저장소에만 두고 로그·화면에 남기지 않는다.
  static const _refreshKey = 'oneeat_refresh_token';

  AppMode mode = AppMode.none;
  String? _token;
  Me? me;
  String? householdId;
  /// 가구 역할. `/me`로 확인하기 전에는 null이며, 그동안 부모 전용 UI를 보이지 않는다.
  String? role;
  Profile? profile;
  Consents? consents;
  bool sessionExpired = false;
  bool onboarding = false;

  bool get isDemo => mode == AppMode.demo;
  bool get isLive => mode == AppMode.live;
  bool get isParent => role == 'parent';
  bool get loggedIn => _token != null;

  Future<void> _restore() async {
    final saved = prefs.getString('mode');
    if (saved == 'demo') {
      mode = AppMode.demo;
      return;
    }
    if (saved == 'live') {
      final exp = int.tryParse(await _secure.read(key: _tokenExpKey) ?? '');
      final t = await _secure.read(key: _tokenKey);
      final fresh = exp != null && DateTime.now().millisecondsSinceEpoch < exp;
      // 액세스 토큰이 만료돼도 갱신 토큰이 있으면 로그인을 유지한다. 첫 요청의 401에서 새 토큰을 받는다.
      if (t != null && (fresh || await _secure.read(key: _refreshKey) != null)) {
        _token = t;
        _tokenExpMs = exp;
        mode = AppMode.live;
        try {
          await loadHousehold();
        } on ApiException {
          // 오프라인이면 홈에서 다시 불러온다.
        }
      }
    }
  }

  /// 로그인 시도 세대. 시연 진입·로그아웃이 일어나면 늦게 끝난 로그인 결과를 버린다(PR #232 리뷰).
  int _loginGen = 0;

  void enterDemo() {
    _loginGen++;
    mode = AppMode.demo;
    prefs.setString('mode', 'demo');
    notifyListeners();
  }

  /// 카카오 로그인(#215): challenge로 1회용 nonce → 카카오 SDK → /v1/auth/kakao → /v1/me.
  /// nonce는 시도마다 새로 받는다. 토큰·ID 토큰·nonce는 로그·화면에 남기지 않는다.
  Future<void> loginWithKakao() async {
    if (!AppConfig.kakaoReady) {
      throw ApiException(0, message: '카카오 앱 키가 설정되지 않았어요. 빌드 설정을 확인해 주세요.');
    }
    final gen = ++_loginGen;
    void stillWanted() {
      if (gen != _loginGen) throw KakaoLoginCancelled();
    }

    final nonce = await api.kakaoChallenge();
    stillWanted();
    final OAuthToken kakao;
    try {
      kakao = await kakaoTalkFirst(nonce: nonce);
    } on KakaoLoginCancelled {
      rethrow;
    } catch (e) {
      throw ApiException(0, message: kakaoLoginFailureMessage(e));
    }
    final idToken = kakao.idToken;
    if (idToken == null) {
      throw ApiException(0, message: '카카오 ID 토큰을 받지 못했어요(OpenID Connect 설정 확인 필요).');
    }
    stillWanted();
    final tokens = await api.kakaoLogin(idToken, nonce);
    await _finishLogin(tokens, gen);
  }

  Future<void> loginWithPassword(String username, String password, {required bool signup}) async {
    final gen = ++_loginGen;
    final tokens = await api.passwordAuth(username, password, signup: signup);
    await _finishLogin(tokens, gen);
  }

  Future<void> _finishLogin(AuthTokens tokens, int gen) async {
    void stillWanted() {
      if (gen != _loginGen) throw KakaoLoginCancelled();
    }

    stillWanted();
    if (tokens.refreshToken == null) await _secure.delete(key: _refreshKey);
    await _saveTokens(tokens, gen: gen);
    stillWanted();
    mode = AppMode.live;
    sessionExpired = false;
    await prefs.setString('mode', 'live');
    await loadHousehold();
    notifyListeners();
  }

  /// 테스트 전용: 카카오 로그인 없이 새 로그인 세션을 시작한 상태로 만든다.
  @visibleForTesting
  void debugStartLiveSession(String token, {int? expMs}) {
    _loginGen++;
    _replacedByRefresh.clear();
    _token = token;
    _tokenExpMs = expMs;
    mode = AppMode.live;
  }

  Future<void> loadHousehold() async {
    final gen = _loginGen;
    final fetched = await api.me();
    if (gen != _loginGen) return; // 그사이 로그아웃·401·시연 전환: 이전 세션의 응답은 버린다
    me = fetched;
    if (me!.households.isEmpty) {
      householdId = null;
      onboarding = true;
    } else {
      final saved = prefs.getString('hid');
      final h = me!.households.firstWhere((x) => x.householdId == saved, orElse: () => me!.households.first);
      householdId = h.householdId;
      role = h.role;
      await prefs.setString('hid', householdId!);
      await refreshFamily();
    }
    notifyListeners();
  }

  Future<void> refreshFamily() async {
    final hid = householdId;
    if (hid == null) return;
    final gen = _loginGen;
    bool same() => gen == _loginGen && householdId == hid; // 세션·가구가 그대로일 때만 반영
    final c = await api.consents(hid);
    if (!same()) return;
    consents = c;
    if (isParent) {
      final p = await api.profile(hid);
      if (!same()) return;
      profile = p;
      onboarding = profile!.members.isEmpty || !consents!.serviceUse;
    } else {
      // 구성원은 가족 프로필을 볼 수 없고 부모용 설정도 하지 않는다(초대 수락 뒤 홈으로).
      profile = null;
      onboarding = false;
    }
    notifyListeners();
  }

  void finishOnboarding() {
    onboarding = false;
    notifyListeners();
  }

  /// [gen]: 저장을 시작한 로그인 세대. 저장을 기다리는 사이 로그아웃·다른 로그인이 일어나면 메모리 토큰을
  /// 되살리지 않고 남은 저장도 멈춘다(로그아웃이 저장값을 지운다, #379 리뷰).
  Future<void> _saveTokens(AuthTokens tokens, {required int gen}) async {
    bool stale() => gen != _loginGen;
    // 갱신 토큰은 한 번 쓰면 바뀌므로 새 값을 먼저 저장한다.
    final refresh = tokens.refreshToken;
    if (refresh != null) await _secure.write(key: _refreshKey, value: refresh);
    if (stale()) return;
    final previous = _token;
    if (previous != null) _replacedByRefresh.add(previous);
    _token = tokens.accessToken;
    final exp = DateTime.now().add(Duration(seconds: tokens.expiresIn - 30)).millisecondsSinceEpoch;
    _tokenExpMs = exp;
    await _secure.write(key: _tokenKey, value: tokens.accessToken);
    if (stale()) return;
    await _secure.write(key: _tokenExpKey, value: '$exp');
  }

  /// 진행 중인 갱신과 그 갱신을 시작한 로그인 세대. 같은 세대의 요청끼리만 공유한다(#379 R2 리뷰).
  Future<String?>? _refreshing;
  int _refreshingGen = -1;
  int? _tokenExpMs;

  /// 같은 로그인 안에서 갱신으로 바뀐 이전 액세스 토큰. 이 토큰으로 보낸 요청의 401만 새 토큰으로 다시 보낸다.
  /// 로그아웃 뒤 다른 계정으로 로그인했다면 이전 세션 요청을 새 계정 토큰으로 보내지 않는다(PR #232 원칙).
  final Set<String> _replacedByRefresh = {};

  /// 요청에 붙일 토큰. 만료 시각이 지났으면 먼저 갱신해 큰 사진 업로드가 401 뒤 다시 전송되지 않게 한다.
  Future<String?> _currentToken() async {
    final t = _token;
    final exp = _tokenExpMs;
    if (t == null || exp == null || DateTime.now().millisecondsSinceEpoch < exp) return t;
    final gen = _loginGen;
    String? fresh;
    try {
      fresh = await _refreshAccess(t);
    } on ApiException {
      fresh = null; // 일시 오류만 같은 로그인의 기존 토큰으로 보낸다. 확정 거부는 _refreshOnce가 세션을 끝낸다
    }
    // 갱신을 기다리는 사이 로그아웃·다른 계정 로그인이 일어났으면 이전 요청을 새 계정 토큰으로 보내지 않는다(#379 리뷰).
    if (gen != _loginGen) throw sessionChangedError();
    return fresh ?? _token;
  }

  /// 401을 받은 요청을 위해 액세스 토큰을 갱신한다. 동시에 여러 요청이 401을 받아도 갱신은 한 번만 한다.
  /// 거부되면 null(다시 로그인), 네트워크·서버 일시 오류는 예외로 올려 세션을 유지한다.
  Future<String?> _refreshAccess(String staleToken) {
    final current = _token;
    if (current == null) return Future.value(null);
    if (current != staleToken) {
      // 다른 요청이 이미 갱신했으면 새 토큰으로, 다른 로그인 세션의 요청이면 다시 보내지 않는다.
      return Future.value(_replacedByRefresh.contains(staleToken) ? current : null);
    }
    final running = _refreshing;
    if (running != null && _refreshingGen == _loginGen) return running;
    // 이전 로그인의 갱신은 기다리지 않고 이 계정의 갱신 토큰으로 새로 갱신한다.
    // 이전 작업이 늦게 끝나도 지금 진행 중인 새 작업의 참조는 지우지 않는다.
    late final Future<String?> started;
    started = _refreshOnce().whenComplete(() {
      if (identical(_refreshing, started)) _refreshing = null;
    });
    _refreshing = started;
    _refreshingGen = _loginGen;
    return started;
  }

  Future<String?> _refreshOnce() async {
    final gen = _loginGen;
    final refresh = await _secure.read(key: _refreshKey);
    if (refresh == null) return null;
    final AuthTokens tokens;
    try {
      tokens = await api.refreshLogin(refresh);
    } on ApiException catch (e) {
      // 네트워크·요청 한도·서버 일시 오류는 세션을 유지한다. 거부(401)나 갱신을 모르는 이전 서버(404)는 다시 로그인한다.
      if (e.retryable || e.status >= 500 || e.code == invalidTokenResponseCode) rethrow;
      // 확정 거부: 세션을 끝내고 갱신 토큰도 지워 같은 토큰을 다시 보내지 않는다(인증 경로 요청 한도 공유).
      // 선갱신은 만료 30초 전에 하므로 아직 유효한 액세스 토큰으로 계속 보내지 않고 지금 다시 로그인하게 한다
      // (08_API명세 '거부는 401 REFRESH_REJECTED이며 앱은 다시 로그인하게 한다', #379 리뷰).
      if (gen == _loginGen) _onUnauthorized(_token);
      return null;
    }
    // 갱신 중 로그아웃·다른 로그인이 일어났으면 결과를 저장하지 않는다.
    if (gen != _loginGen || _token == null) return null;
    await _saveTokens(tokens, gen: gen);
    return gen == _loginGen ? _token : null;
  }

  /// 인증이 필요한 API의 401: 토큰을 지우고 다시 로그인하게 한다.
  void _onUnauthorized(String? tokenUsed) {
    // 다른(이전) 토큰으로 보낸 요청의 401은 현재 세션을 끊지 않는다.
    if (_token == null || tokenUsed != _token) return;
    _token = null;
    _secure.delete(key: _tokenKey);
    _secure.delete(key: _refreshKey);
    // 다른 가구 계정으로 다시 로그인해도 이전 가구 정보가 남지 않게 비운다.
    _clearHousehold();
    sessionExpired = true;
    mode = AppMode.none;
    prefs.remove('mode');
    notifyListeners();
  }

  void _clearHousehold() {
    // 이 휴대폰에만 둔 가족 얼굴 사진도 지운다(다른 가족 계정에 이전 아이 얼굴이 남지 않게)
    unawaited(MemberPhotos.instance.clearAll());
    _loginGen++;
    _replacedByRefresh.clear();
    _tokenExpMs = null;
    me = null;
    householdId = null;
    role = null;
    profile = null;
    consents = null;
    onboarding = false;
  }

  Future<void> signOut() async {
    // 세대를 먼저 바꿔, 진행 중인 갱신이 늦게 끝나도 토큰을 되살리지 않게 한다(#379 리뷰).
    _loginGen++;
    _token = null;
    final refresh = await _secure.read(key: _refreshKey);
    await _secure.delete(key: _tokenKey);
    await _secure.delete(key: _tokenExpKey);
    await _secure.delete(key: _refreshKey);
    // 서버의 기기 세션 종료는 기다리지 않는다. 실패해도 기기에서는 이미 로그아웃됐다.
    if (refresh != null) unawaited(api.logout(refresh).catchError((Object _) {}));
    _clearHousehold();
    mode = AppMode.none;
    await prefs.remove('mode');
    notifyListeners();
  }
}

/// 위젯 트리에서 세션 찾기
class SessionScope extends InheritedNotifier<Session> {
  const SessionScope({super.key, required Session session, required super.child}) : super(notifier: session);
  static Session of(BuildContext context) => context.dependOnInheritedWidgetOfExactType<SessionScope>()!.notifier!;
  static Session read(BuildContext context) => context.getInheritedWidgetOfExactType<SessionScope>()!.notifier!;
}
