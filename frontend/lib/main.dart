import 'package:flutter/material.dart';
import 'package:kakao_flutter_sdk_user/kakao_flutter_sdk_user.dart';

import 'app/app.dart';
import 'app/launch.dart';
import 'app/session.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  // 세션을 준비하는 동안 원잇 로딩 화면을 보여 준다. 화면이 실제로 그려진 뒤부터 최소 1.8초 보여 준다.
  runApp(const SplashApp());
  await WidgetsBinding.instance.endOfFrame;
  final shown = Future<void>.delayed(const Duration(milliseconds: 1800));
  // 카카오 네이티브 앱 키는 --dart-define=KAKAO_NATIVE_APP_KEY=... 로만 넣는다(저장소에 커밋하지 않음).
  if (AppConfig.kakaoReady) {
    await KakaoSdk.init(nativeAppKey: AppConfig.kakaoNativeAppKey);
  }
  final session = await Session.create();
  await shown;
  runApp(OneEatApp(session: session));
}
