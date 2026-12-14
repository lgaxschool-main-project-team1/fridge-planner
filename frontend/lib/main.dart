import 'package:flutter/material.dart';
import 'package:kakao_flutter_sdk_user/kakao_flutter_sdk_user.dart';

import 'app/app.dart';
import 'app/session.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  // 카카오 네이티브 앱 키는 --dart-define=KAKAO_NATIVE_APP_KEY=... 로만 넣는다(저장소에 커밋하지 않음).
  if (AppConfig.kakaoReady) {
    await KakaoSdk.init(nativeAppKey: AppConfig.kakaoNativeAppKey);
  }
  final session = await Session.create();
  runApp(OneEatApp(session: session));
}
