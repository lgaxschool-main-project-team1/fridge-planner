import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kakao_flutter_sdk_user/kakao_flutter_sdk_user.dart' show OAuthToken;
import 'package:mobile/app/kakao_login.dart';

OAuthToken _tok(String id) => OAuthToken('access', DateTime(2030), null, null, const [], idToken: id);

void main() {
  test('카카오톡이 설치돼 있으면 카카오톡으로 로그인하고 같은 nonce를 넘긴다', () async {
    final used = <String>[];
    final t = await kakaoTalkFirst(
      nonce: 'n1',
      talkInstalled: () async => true,
      talk: (n) async {
        used.add('talk:$n');
        return _tok('from-talk');
      },
      account: (n) async => fail('account should not be used'),
    );
    expect(t.idToken, 'from-talk');
    expect(used, ['talk:n1']);
  });

  test('카카오톡이 없으면 카카오계정 로그인으로 간다', () async {
    final t = await kakaoTalkFirst(
      nonce: 'n1',
      talkInstalled: () async => false,
      talk: (n) async => fail('talk should not be used'),
      account: (n) async => _tok('from-account'),
    );
    expect(t.idToken, 'from-account');
  });

  test('카카오톡 로그인이 실패하면(연결 계정 없음 등) 카카오계정으로 다시 시도한다', () async {
    final t = await kakaoTalkFirst(
      nonce: 'n1',
      talkInstalled: () async => true,
      talk: (n) async => throw PlatformException(code: 'NotSupportError'),
      account: (n) async => _tok('from-account'),
    );
    expect(t.idToken, 'from-account');
  });

  test('사용자가 카카오톡에서 취소하면 카카오계정으로 넘어가지 않고 취소로 끝난다', () async {
    var accountCalled = false;
    await expectLater(
      kakaoTalkFirst(
        nonce: 'n1',
        talkInstalled: () async => true,
        talk: (n) async => throw PlatformException(code: 'CANCELED'),
        account: (n) async {
          accountCalled = true;
          return _tok('x');
        },
      ),
      throwsA(isA<KakaoLoginCancelled>()),
    );
    expect(accountCalled, isFalse);
  });
}
