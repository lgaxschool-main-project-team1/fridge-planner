# [R4 요청] 레시피 단계 음성(Gemini TTS) 서버 API 검토

받는 사람: R6 김현진(API·서버) · 참고: R5 최지훈(범위 결정), R2 박서현(#398)
관련: #398, PR #409, 브랜치 `feat/r4-recipe-voice`

## 한 줄 요약

R4가 이 브랜치에 서버 API와 앱 연결을 **시범 구현**했습니다. 배포 서버에는 아직 켜지지 않습니다(키를 넘기는 설정 없음). **R6 검토와 R5·R6 승인 후에만 켭니다.**

## 왜 필요한가

- **확정:** 요리 화면 음성 모드(`docs/recipe-voice/RECIPE_VOICE_SPEC.md`)는 지금 기기에 설치된 한국어 음성으로 읽습니다. 기기에 한국어 음성이 없으면 읽지 못합니다(예: 팀 Android 에뮬레이터).
- **원칙:** API 키는 서버에서만 읽어야 하므로, 앱이 Gemini를 직접 부르지 않고 서버 API를 거칩니다.

## 구현한 것 (이 브랜치, push 전)

| 항목 | 내용 |
| --- | --- |
| API | `GET /v1/households/{hid}/menus/{menu_id}/steps/{step}/voice?version=` (`backend/app/api/recipe_voice.py`) |
| 응답 | `200 audio/wav`, `ETag`, `Cache-Control: private, no-cache`. `If-None-Match`가 같으면 `304` |
| 권한 | 메뉴 상세 API와 같은 검사(`menus._access_error`, 부모만) |
| 읽을 문장 | **서버가 직접 만듭니다.** 검수된 단계로 `{n}단계. {문장}`을 만들고 숫자는 한자어(1→일, 11→십일). 앱은 단계 번호만 보내므로 임의 문장을 Gemini에 보낼 수 없습니다. |
| 단계 순서 | 앱 `RecipeGuide.fromJson`과 같게: `common` → `split.instruction`('아이 몫 나누기.') → `adult`('어른 몫.') → `child`('아이 몫.') |
| Gemini 호출 | `backend/app/tools/recipe_tts.py`. 표준 라이브러리 HTTP, 30초 제한. 키는 `x-goog-api-key` 헤더로만 보내고 로그에 남기지 않습니다(오류는 HTTP 상태 코드만 기록). |
| 서버 저장 | 파일 이름 = `sha256(모델 + 목소리 + 문장)`. 같은 문장은 한 번만 만듭니다. 위치 `ONEEAT_RECIPE_TTS_CACHE_DIR`(기본: 컨테이너 임시 폴더, 재시작하면 다시 만듦) |
| 실패 | 키 없음·꺼짐·Gemini 오류 → `503 RECIPE_VOICE_UNAVAILABLE`. 단계 없음 → `404 RECIPE_STEP_NOT_FOUND`. 메뉴 버전 다름 → `409` |
| 환경변수 | `ONEEAT_RECIPE_TTS=on`과 키 파일(`ONEEAT_RECIPE_TTS_KEY_FILE`, Docker secret `gemini_api_key`)이 모두 있어야 켜짐(`ONEEAT_STOCK_SCAN`과 같은 규칙). 키 파일은 Worker 영상 판독과 같은 Gemini 키이고, 비었거나 `sk-`로 시작하면 꺼진 것과 같음. `ONEEAT_RECIPE_TTS_MODEL`(기본 `gemini-3.8-flash-lite-tts`), `ONEEAT_RECIPE_TTS_VOICE`(기본 `Jori`) |
| 배포 설정 | `infra/compose.backend.yaml`에 두 값을 넘기는 줄 추가(기본 `off`·빈 값). 배포 안내는 `docs/06_배포설계.md` '레시피 단계 음성 (#398)' |

**앱(R4)**
- 서버 메뉴 단계를 읽을 때 위 API로 wav를 받아 앱 캐시 폴더에 `메뉴_v버전_단계.wav`로 저장하고, 다음부터는 저장본을 재생합니다(`frontend/lib/features/menu_more/recipe_voice_audio.dart`).
- 실패하면(오프라인·시간 초과·4xx·5xx·재생 오류) 기기 한국어 음성으로 읽습니다. 503이나 API가 없는 서버(404)면 그 메뉴에서는 다시 묻지 않습니다.
- 시연 메뉴와 짧은 안내("3단계까지 있어요" 등)는 계속 기기 음성입니다.
- 추가 패키지: `audioplayers`(재생), `path_provider`(앱 캐시 폴더).

## 검증

- 서버 새 테스트 14개 통과(`tests/tools/test_recipe_tts.py`, `tests/api/test_recipe_voice.py`). 전체 2828개 통과, 1개 실패는 이번 변경과 무관(`test_purge_households`가 Windows에서 마이그레이션 파일 인코딩을 못 읽음).
- 실제 Gemini 호출: 감자미역국(F3065) 1단계 "일단계. 미역을 물에 불리고 건져내 물기를 제거한다." → wav 24kHz 3.8초, 두 번째 요청은 저장본 사용(R4 PC, 12/15).
- 앱 새 테스트 8개 포함 전체 316개 통과, `flutter analyze` 문제 없음, Android 디버그 빌드 성공.
- **미검증:** 로그인한 실제 서버 메뉴로 앱에서 끝까지 재생(로컬에 MySQL·로그인 환경이 없음), 실기기 소리.

## R6에게 부탁드릴 것

1. **코드 검토:** `recipe_voice.py`, `recipe_tts.py`, `main.py` 라우터 등록 1줄.
2. **켜기:** 승인 후 API 서버에 Gemini 키 파일을 두고(R6) `/opt/fridge-planner/infra/.env`에 `GEMINI_API_KEY_HOST_FILE=<키 파일 경로>`와 `ONEEAT_RECIPE_TTS=on`을 넣은 뒤 API를 다시 올리면 됩니다. 키는 `.env`에 글자로 적지 않고 Docker secret으로만 들어갑니다(Worker 영상 판독과 같은 방식).
3. **생성 위치:** 지금은 API 요청 안에서 바로 만듭니다(첫 요청 2~5초). Celery로 미리 만들지, 저장 위치를 S3로 옮길지 정해 주세요.
4. **개인정보·비용:** 보내는 내용은 검수된 레시피 문장뿐이고 아이·가족 정보는 보내지 않습니다. 개인정보 안내에 '외부 음성 서비스(Google) 사용' 항목이 필요한지 확인해 주세요.

## R5에게 확인할 것

- #398 1단계는 "기기 음성만 쓰므로 서버·개인정보 영향 없음"으로 합의했습니다. 이 기능은 **외부(Google) 호출**이 생기므로 범위에 넣을지 결정이 필요합니다.
