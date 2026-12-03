import 'package:flutter/widgets.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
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
  Session._(this.prefs) {
    keys = IdempotencyKeys(prefs);
    api = OneEatApi(
        ApiClient(baseUrl: AppConfig.apiBase, token: () async => _token, onUnauthorized: _onUnauthorized), keys);
  }

  static Future<Session> create() async {
    final s = Session._(await SharedPreferences.getInstance());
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
  String role = 'parent';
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

  void enterDemo() {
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
    final nonce = await api.kakaoChallenge();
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
    final (token, expiresIn) = await api.kakaoLogin(idToken, nonce);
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
    me = await api.me();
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
    consents = await api.consents(hid);
    if (isParent) {
      profile = await api.profile(hid);
      onboarding = profile!.members.isEmpty || !consents!.serviceUse;
    }
    notifyListeners();
  }

  void finishOnboarding() {
    onboarding = false;
    notifyListeners();
  }

  /// 인증이 필요한 API의 401: 토큰을 지우고 다시 로그인하게 한다.
  void _onUnauthorized() {
    if (_token == null) return;
    _token = null;
    _secure.delete(key: _tokenKey);
    sessionExpired = true;
    mode = AppMode.none;
    prefs.remove('mode');
    notifyListeners();
  }

  Future<void> signOut() async {
    _token = null;
    await _secure.delete(key: _tokenKey);
    await _secure.delete(key: _tokenExpKey);
    me = null;
    householdId = null;
    profile = null;
    consents = null;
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
