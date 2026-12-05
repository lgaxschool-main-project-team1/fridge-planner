import 'package:flutter/widgets.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;
import 'package:kakao_flutter_sdk_user/kakao_flutter_sdk_user.dart' show OAuthToken;

import 'kakao_login.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../core/api.dart';
import '../data/models.dart';
import '../data/oneeat_api.dart';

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
        ApiClient(baseUrl: AppConfig.apiBase, token: () async => _token, onUnauthorized: _onUnauthorized, client: client),
        keys);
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
      if (t != null && exp != null && DateTime.now().millisecondsSinceEpoch < exp) {
        _token = t;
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
    } catch (_) {
      throw ApiException(0, message: '카카오 로그인을 마치지 못했어요. 다시 시도해 주세요.');
    }
    final idToken = kakao.idToken;
    if (idToken == null) {
      throw ApiException(0, message: '카카오 ID 토큰을 받지 못했어요(OpenID Connect 설정 확인 필요).');
    }
    stillWanted();
    final (token, expiresIn) = await api.kakaoLogin(idToken, nonce);
    stillWanted();
    _token = token;
    await _secure.write(key: _tokenKey, value: token);
    await _secure.write(
        key: _tokenExpKey, value: '${DateTime.now().add(Duration(seconds: expiresIn - 30)).millisecondsSinceEpoch}');
    mode = AppMode.live;
    sessionExpired = false;
    await prefs.setString('mode', 'live');
    await loadHousehold();
    notifyListeners();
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

  /// 인증이 필요한 API의 401: 토큰을 지우고 다시 로그인하게 한다.
  void _onUnauthorized(String? tokenUsed) {
    // 다른(이전) 토큰으로 보낸 요청의 401은 현재 세션을 끊지 않는다.
    if (_token == null || tokenUsed != _token) return;
    _token = null;
    _secure.delete(key: _tokenKey);
    // 다른 가구 계정으로 다시 로그인해도 이전 가구 정보가 남지 않게 비운다.
    _clearHousehold();
    sessionExpired = true;
    mode = AppMode.none;
    prefs.remove('mode');
    notifyListeners();
  }

  void _clearHousehold() {
    _loginGen++;
    me = null;
    householdId = null;
    role = null;
    profile = null;
    consents = null;
    onboarding = false;
  }

  Future<void> signOut() async {
    _token = null;
    await _secure.delete(key: _tokenKey);
    await _secure.delete(key: _tokenExpKey);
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
