# 원잇 Flutter 앱

원잇의 Android·iOS 기본 프로젝트입니다. Dart 패키지 이름은 `mobile`이며 Android 패키지명과 iOS 번들 ID는 `com.oneeat.mobile`입니다. R4는 이 폴더에서 화면과 모바일 연동을 개발합니다.

## 로컬에서 시작하기

Flutter SDK와 실행할 플랫폼의 개발 도구를 준비하세요. 저장소 루트에서 다음을 실행합니다.

```sh
cd frontend
flutter doctor
flutter pub get
dart analyze
flutter devices
flutter run -d <device-id>
```

`<device-id>`에는 `flutter devices`가 표시한 Android 또는 iOS 기기 ID를 넣으세요. 한글이 포함된 경로에서 `flutter analyze`가 종료되면 `dart analyze`를 사용하세요. [Flutter 분석 경로 이슈](https://github.com/flutter/flutter/issues/192079)

Dart 정적 검사와 iOS 시뮬레이터용 빌드를 확인했습니다. Android 빌드, 기기 실행, 로그인·API 연동은 확인이 필요합니다. [API 명세 초안](../docs/08_API명세.md)
