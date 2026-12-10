import 'package:flutter/services.dart';
import 'package:kakao_flutter_sdk_user/kakao_flutter_sdk_user.dart'
    show AuthErrorCause, ClientErrorCause, KakaoAuthException, KakaoClientException, OAuthToken, UserApi, isKakaoTalkInstalled;

/// 사용자가 카카오 로그인 화면을 닫음(오류 안내 없이 원래 화면으로)
class KakaoLoginCancelled implements Exception {}

bool isKakaoCancel(Object e) =>
    (e is PlatformException && e.code == 'CANCELED') ||
    (e is KakaoClientException && e.reason == ClientErrorCause.cancelled) ||
    (e is KakaoAuthException && e.error == AuthErrorCause.accessDenied);

/// SDK 오류 원문에 포함될 수 있는 키·URL을 노출하지 않고 필요한 조치를 안내한다.
String kakaoLoginFailureMessage(Object error) {
  if (error is KakaoAuthException) {
    return switch (error.error) {
      AuthErrorCause.misconfigured => '카카오 앱의 Android 등록 정보를 확인해야 해요. 앱 관리자에게 이 설치 파일의 패키지명과 키 해시 등록을 요청해 주세요.',
      AuthErrorCause.invalidClient => '카카오 앱 키 설정을 확인해야 해요. 앱 관리자에게 문의해 주세요.',
      AuthErrorCause.invalidScope => '카카오 로그인 동의항목 설정을 확인해야 해요. 앱 관리자에게 문의해 주세요.',
      AuthErrorCause.serverError => '카카오가 잠시 응답하지 않아요. 잠시 뒤 다시 시도해 주세요.',
      _ => '카카오 로그인을 마치지 못했어요. 다시 시도해 주세요.',
    };
  }
  return '카카오 로그인을 마치지 못했어요. 다시 시도해 주세요.';
}

/// 카카오톡으로 로그인을 먼저 시도하고, 설치되지 않았거나 카카오톡 로그인을 쓸 수 없으면
/// 카카오계정(웹) 로그인으로 넘어간다. 사용자가 카카오톡에서 취소하면 넘어가지 않는다(카카오 권장 흐름).
/// 두 경로 모두 같은 nonce를 쓴다. 서버 nonce는 /v1/auth/kakao에서 한 번만 소비된다(#215).
Future<OAuthToken> kakaoTalkFirst({
  required String nonce,
  Future<bool> Function()? talkInstalled,
  Future<OAuthToken> Function(String nonce)? talk,
  Future<OAuthToken> Function(String nonce)? account,
}) async {
  final installed = talkInstalled ?? isKakaoTalkInstalled;
  final viaTalk = talk ?? (n) => UserApi.instance.loginWithKakaoTalk(nonce: n);
  final viaAccount = account ?? (n) => UserApi.instance.loginWithKakaoAccount(nonce: n);
  try {
    if (await installed()) {
      try {
        return await viaTalk(nonce);
      } catch (e) {
        if (isKakaoCancel(e)) rethrow;
        // 카카오톡에 연결된 계정이 없는 경우 등: 카카오계정으로 로그인
      }
    }
    return await viaAccount(nonce);
  } catch (e) {
    if (isKakaoCancel(e)) throw KakaoLoginCancelled();
    rethrow;
  }
}
