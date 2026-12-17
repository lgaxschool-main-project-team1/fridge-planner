# 원잇 Flutter 앱

원잇의 Android·iOS 앱입니다. Dart 패키지 이름은 `mobile`이며 Android 패키지명과 iOS 번들 ID는 `com.oneeat.mobile`입니다. 화면 디자인과 흐름은 팀 공유 HTML 프로토타입 V30을 기준으로 하고, 서비스 범위·안전 원칙은 기획서를, 서버 연결은 [운영 OpenAPI](https://oneeat.duckdns.org/api/openapi.json)와 [API 명세](../docs/08_API명세.md)·[작업 상태 계약](../docs/contracts/state.md)을 따릅니다. HTML 기능별 대응과 연동 상태는 [HTML V30 대응표](docs/html_v30_mapping.md)에 있습니다.

## 실행

```sh
cd frontend
flutter pub get
dart analyze
flutter test
flutter run -d <device-id>
```

첫 화면에서 **시연 모드로 둘러보기**를 누르면 서버 없이 예시 데이터로 모든 화면을 볼 수 있습니다. 시연 모드는 서버 계약과 같은 대기 종류·필드로 움직이는 시뮬레이터이며, 화면에 `시연용 예시`로 표시하고 아무것도 서버에 저장하지 않습니다. 홈 오른쪽 위 메뉴 아이콘에서 처음 설정 · 저녁 전 · 저녁 후 · 처음 상태로 시나리오를 고를 수 있습니다.

### 실연동(카카오 로그인)

키는 저장소에 커밋하지 않습니다.

1. 카카오 개발자 콘솔에서 서버 `ONEEAT_KAKAO_AUDIENCE`와 같은 앱의 네이티브 앱 키를 확인하고 OpenID Connect를 켭니다.
2. Android: git에서 제외된 `android/local.properties`에 `kakao.nativeAppKey=<네이티브 앱 키>`를 넣고, 콘솔에 패키지명과 키 해시를 등록합니다.
3. iOS: 빌드 설정 `KAKAO_NATIVE_APP_KEY`를 git에서 제외한 xcconfig로 지정하고(`Info.plist`의 URL 스킴 `kakao$(KAKAO_NATIVE_APP_KEY)`), 콘솔에 번들 ID를 등록합니다.
4. 실행: `flutter run --dart-define=KAKAO_NATIVE_APP_KEY=<네이티브 앱 키>`

API 주소 기본값은 `https://oneeat.duckdns.org/api`이며 `--dart-define=ONEEAT_API_BASE=...`로 바꿀 수 있습니다. 원잇 액세스 토큰(15분)은 `flutter_secure_storage`에만 두고, 토큰·ID 토큰·nonce·사진 서명 URL은 로그와 화면에 남기지 않습니다.

### 오늘의 레시피 음성 모드 확인용 빌드

기본 빌드는 예전 레시피 화면을 씁니다. `--dart-define=ONEEAT_RECIPE_READ_ALOUD=true`를 추가하면 음성 모드 화면(요리 전 → 조리 중 → 완료, `docs/recipe-voice/RECIPE_VOICE_SPEC.md`)이 열립니다. 이 옵션을 빼면 예전 화면으로 돌아갑니다. 시연 모드는 예시 레시피를 사용합니다. 로그인한 부모가 검수된 서버 레시피를 확인하려면 `--dart-define=ONEEAT_MENU_MORE_LIVE=true`도 추가해 홈의 ‘추천 메뉴 더 보기’에서 요리 화면을 엽니다.

- 단계를 누르면 그 단계를 읽습니다(현재 단계는 그대로). 음성 모드를 켜면 요리 시작·단계 이동 때 자동으로 읽습니다. 기본 읽어주기는 기기에 설치된 한국어 음성을 씁니다.
- 로그인한 부모의 서버 레시피에서 Gemini 단계 음성을 시험하려면 `--dart-define=ONEEAT_RECIPE_SERVER_VOICE=true`도 추가합니다. 요리 시작 전과 음성 명령 도움말에서 외부 서비스 안내를 보여 줍니다. 서버 음성을 재생할 수 없으면 기기에 설치된 한국어 음성으로 읽습니다. 앱의 서버 음성 옵션과 서버의 `ONEEAT_RECIPE_TTS`는 각각 기본값이 꺼짐입니다.
- Android 디버그 빌드에서 음성 명령을 시험하려면 `--dart-define=ONEEAT_RECIPE_VOICE_COMMANDS=true`도 추가합니다. 음성 모드를 처음 켤 때 마이크 권한을 묻고, 조리 중 화면에서 ‘다음’, ‘이전’, ‘N단계 읽어줘’, ‘다음 단계 읽어줘’, ‘다시’, ‘그만’, ‘완료’를 기기 안 인식으로 듣습니다. 기기에 한국어 인식 언어팩이 없으면 ‘마이크가 꺼져 있어요’로 표시하고 버튼으로 계속합니다. 음성 명령 옵션의 기본값은 꺼짐입니다.

## 구조

| 경로 | 맡는 일 |
| --- | --- |
| `lib/core/` | 디자인 토큰(`theme.dart`), HTML SVG 그림(`art.dart`), 공통 위젯·토스트·시트(`widgets.dart`), API 클라이언트·오류·`Idempotency-Key`(`api.dart`) |
| `lib/data/` | OpenAPI 모델, 엔드포인트(`oneeat_api.dart`), 작업 백엔드(실연동·시연 시뮬레이터) |
| `lib/app/` | 세션(모드·로그인·가구), 화면 상태, 앱 셸·하단 탭 |
| `lib/features/` | 오늘 저녁·재료 확인·성분 확인·승인·식후 기록·냉장고·급식·도전 달력·식단 분석·내 가족·처음 설정 |

## 연동 상태

- **서버 연동:** 카카오 로그인·`/v1/me`, 가구 개설·초대·철회, 동의, 가족 프로필·알레르기, 사진 업로드·삭제, 저녁 계획 작업(후보 선택 → 냉장고 사진 → 한 탭 확인 → 대체 메뉴 → 성분 확인 → 부모 승인), 계획 이력·상세, 식후 기록(B) 응답
- **준비 중(화면만, 표시함):** 급식 조회, 도전 채소 저장, 접시 달력, 식단 분석, 장보기, 단골 메뉴, 회원 탈퇴
- **오븐 예열:** 서버 API 연결. 오븐은 LG ThinQ 형식을 따른 **팀 Mock**이며 실제 LG 기기를 호출하지 않음(화면에 표시). 오늘 승인한 오븐 메뉴에서 부모에게만 보임
- 확인한 검증: `dart analyze`, `flutter test`(23개), Android 에뮬레이터에서 시연 모드의 화면 이동과 저녁 계획·식후 기록 흐름. 실제 카카오 로그인과 운영 서버 작업 연동, iOS 빌드는 키 설정 후 확인이 필요합니다.

한글이 포함된 경로에서 `flutter analyze`가 종료되면 `dart analyze`를 사용하세요. [Flutter 분석 경로 이슈](https://github.com/flutter/flutter/issues/192079)
