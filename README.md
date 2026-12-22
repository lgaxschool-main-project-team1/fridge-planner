# <img src="frontend/assets/brand/oneeat_logo.png" width="44" align="top" /> 원잇 OneEat

> 냉장고·접시·식단표 사진과 LangGraph 멀티 에이전트로, 만 4~8세 아이의 **저녁 메뉴 결정**과 **채소 한 입 경험**을 돕는 Flutter 모바일 서비스

LG전자 AX School 실전프로젝트 1팀 **1호선**

## 🌐 서비스

- API 서버: https://oneeat.duckdns.org/api ([상태 확인](https://oneeat.duckdns.org/api/health))
- 앱: Flutter(Android·iOS). 첫 화면의 **시연 모드로 둘러보기**로 서버 없이 모든 화면을 볼 수 있습니다.

## 📚 API 문서

- [API 명세](docs/08_API명세.md) · [작업 상태 계약](docs/contracts/state.md)
- 실행 중인 서버의 요청·응답 형식은 FastAPI OpenAPI 문서(로컬 `http://localhost:8000/docs`)

---

## 🧑‍🤝‍🧑 팀원 소개

| R1 최예서 | R2 박서현 | R3 나홍주 | R4 손동현 | R5 최지훈 | R6 김현진 |
|---|---|---|---|---|---|
| <a href="https://github.com/yc999lab"><img src="https://github.com/yc999lab.png" width="110px" /><br/><div align="center"><sub><b>최예서</b></sub></div></a> | <a href="https://github.com/parksh4622-cell"><img src="https://github.com/parksh4622-cell.png" width="110px" /><br/><div align="center"><sub><b>박서현</b></sub></div></a> | <a href="https://github.com/nahongju1"><img src="https://github.com/nahongju1.png" width="110px" /><br/><div align="center"><sub><b>나홍주</b></sub></div></a> | <a href="https://github.com/swhy4322"><img src="https://github.com/swhy4322.png" width="110px" /><br/><div align="center"><sub><b>손동현</b></sub></div></a> | <a href="https://github.com/ChoiJiHun39"><img src="https://github.com/ChoiJiHun39.png" width="110px" /><br/><div align="center"><sub><b>최지훈</b></sub></div></a> | <a href="https://github.com/HJin-00"><img src="https://github.com/HJin-00.png" width="110px" /><br/><div align="center"><sub><b>김현진</b></sub></div></a> |

---

## 🍽️ 해결하는 문제

맞벌이·육아 가정의 부모는 매일 저녁 이런 문제를 겪습니다.

- **오늘 급식과 겹치지 않는 저녁**을 정하려면 급식표를 찾아보고 냉장고를 열어 재료를 일일이 확인해야 합니다.
- **알레르기**가 있는 아이라면 양념 원재료(간장 → 대두·밀)까지 따져야 합니다.
- 채소를 싫어하는 아이에게 **억지로 먹이지 않고** 한 입 경험을 쌓아 주고 싶지만, 기록과 격려가 이어지지 않습니다.

원잇은 사진 몇 장과 한 탭 확인만으로 **검증을 통과한 메뉴 후보**를 주고, 아이가 **알고 자발적으로** 맛본 채소만 달력에 남깁니다.

## ✨ 주요 기능

| 기능 | 하는 일 |
| --- | --- |
| **급식 연계 저녁 추천** | NEIS 조회 또는 식단표 사진 → 부모 확인·저장 → 단골 메뉴 → 사전 검증을 통과한 후보 최대 3개 → 냉장고 사진 최대 6장과 양념 한 탭 확인 → 성분 재검사 → **부모 승인** |
| **주간 식품군 균형** | 급식과 확인된 저녁을 구분해 식품군 균형을 한 줄로 안내(칼로리·섭취량은 다루지 않음). 월간 리포트는 그래프 D |
| **채소 한 입·접시 달력** | 식후 한 탭 확인 → 선택 접시 사진 → 부모 맛봄 확인 → 멱등성 키로 한 번만 기록 → 달력·균형 갱신 |
| 보조 | 장보기 목록, 부모 중심 가족 공간, 도전 채소·카카오톡 공유, 냉장고 재고(사진·영상), 레시피 음성 모드, 오븐 예열(**LG ThinQ 형식 팀 Mock**) |

> **구현 / Mock / 미구현**
> - 구현: 그래프 A~D, 재고 사진·영상 그래프, 인증·가구·동의·사진·급식·장보기·월간 리포트 API, Flutter 앱
> - 팀 Mock: ThinQ 오븐(실제 LG 기기를 호출하지 않음), 월간 리포트용 가상 30일 데이터
> - 기본 꺼짐: A3·A6·A7 AI 에이전트(규칙 경로가 기본), Gemini TTS
> - 미구현(확장안): 통합 준비표, 포인트·꾸미기·커뮤니티, 월간 리포트 자동 발송·결제

---

## 🛠️ System Architecture

![원잇 시스템 아키텍처](docs/diagrams/원잇%20시스템%20아키텍처.png)

- 앱이 HTTPS로 요청을 보내면 Front 서버의 Nginx가 받아 API 서버(FastAPI)로 전달합니다. API는 원잇 액세스 토큰과 가구 멤버십으로 권한을 확인한 뒤, 사진은 비공개 S3에 저장하고 오래 걸리는 일은 작업 원장(MySQL)에 기록해 Redis 큐로 보냅니다.
- Agent 서버의 Celery Worker가 작업을 받아 LangGraph 그래프를 실행합니다. Vision·LLM 호출, NEIS 조회, 사진 검사(OpenCV·얼굴 감지)는 Worker에서 합니다.
- 부모 응답이 필요하면 그래프 상태를 MySQL에 저장하고 Worker 태스크를 끝냅니다. 앱은 작업 상태(`GET .../jobs/{job_id}`)를 조회해 질문 화면을 그리고, 응답(`POST .../jobs/{job_id}/responses`)이 오면 저장된 체크포인트에서 다시 시작합니다. **승인·결과·재개의 원장은 MySQL**이고 Redis는 Broker입니다.
- 레시피 음성(Gemini TTS)과 ThinQ 팀 Mock은 API 서버에서, 작업 재발행·식후 만료·사진 정리는 systemd 타이머로 실행합니다. 서버 구성: [배포 설계 §1](docs/06_배포설계.md)

---

## 🤖 멀티 에이전트

| 구성 | 역할 | 코드 |
| --- | --- | --- |
| **감독 에이전트** | 다음 노드 선택, 대기(중단)·재개, 재촬영·질문 횟수 관리. A6에서는 규칙이 허용한 행동 중에서만 고릅니다. | `graphs/graph_a.py`, `graphs/fridge_supervisor.py` |
| **인식 에이전트** | 사진 품질, 재료 존재 여부, 접시 남은 상태(참고용), 식단표 표 인식 | `tools/fridge_vision.py`, `tools/plate_vision.py`, `tools/schedule_vision.py` |
| **계획 에이전트** | 검증을 통과한 후보 안에서 순서·설명, 대체 메뉴, 식품군 균형 | `planning/planner.py`, `graphs/menu_planner.py`, `graphs/alternative_coordinator.py` |
| **검증 에이전트** | 알레르기·양념 원재료·분량·급식 겹침 재검사, 미확인 성분은 부모 확인 | `planning/rules.py`, `planning/allergens.py` |
| **Tool** | 계산·조회·기록: 단골·부족량·알레르기·급식 겹침·맛봄·집계, 사진 검사(OpenCV·YuNet 얼굴 감지), 저장 | `planning/`, `tools/`, `db/` |

LLM은 **검수된 메뉴와 규칙 안에서 선택과 설명**만 맡습니다. 분량·부족량·균형·집계는 Tool이 계산하고, AI가 후보를 추가하거나 규칙을 완화할 수 없습니다. A3(후보 순서)·A6(냉장고 확인 감독)·A7(대체안 조정) AI 에이전트는 실패하면 즉시 규칙 결과를 씁니다.

LLM은 **검수된 메뉴와 규칙 안에서 선택과 설명**만 맡습니다. 분량·부족량·균형·집계는 Tool이 계산하고, AI가 후보를 추가하거나 규칙을 완화할 수 없습니다. A3(후보 순서)·A6(냉장고 확인 감독)·A7(대체안 조정) AI 에이전트는 실패하면 즉시 규칙 결과를 씁니다.

### 그래프

Worker는 작업 원장의 `graph` 이름으로 그래프를 고릅니다(`backend/app/graphs/registry.py`).

| 그래프 | 이름 | 흐름 | 부모 대기 지점 |
| --- | --- | --- | --- |
| **A 저녁 계획** | `dinner_plan` | 조회 → 후보·사전 검증(Tool 1회, 0개면 보류) → 메뉴 선택 → 반찬 → 냉장고 사진·한 탭 확인(재촬영·질문 합산 최대 2회 후 묶음 질문 1회) → 없는 재료면 A7 대체 메뉴/구매 → A8 분량·성분 재검사 → A9 부모 승인. "요리 못 해요"는 대체 상품 선택·재검사·승인 | 메뉴 선택, 사진·재료 확인, 대체안 선택, 성분 확인, 승인 |
| **B 식후 기록** | `meal_record` | 한 탭 확인 → 선택 접시 사진 → 품질·얼굴 검사 → 남은 상태 참고 → 부모 맛봄 확인 → 중복 방지 기록 → 균형 갱신 | 먹었는지, 접시 사진, 맛봄 확인 |
| **C 급식 등록** | `school_meal` | NEIS 조회 또는 식단표 사진 품질 검사·표 인식 → 부모 확인 → 저장 → 사진 경로는 저장 후 원본 삭제 | 사진 제출, 부모 확인 |
| **D 월간 리포트** | `monthly_report` | 집계 → 다음 달 메뉴 계획 → 검증 → 화면 생성("기록된 끼니 기준") | 없음 |
| 재고 사진 | `stock_scan` | 냉장고 사진 → 재료 제안 | 없음 |
| 재고 영상 | `stock_video` | 냉장고 영상 → 넣고 뺀 재료 제안 | 없음 |

#### 그래프 A 저녁 계획 흐름

```mermaid
flowchart TD
    A1["조회 · 후보 사전 검증"] --> A4{"부모 메뉴 선택"}
    A4 -->|직접 조리| A5["냉장고 사진 · 한 탭 확인<br/>최대 2회 + 묶음 질문 1회"]
    A4 -->|요리 못 해요| S1["대체 상품 선택 · 재검사"]
    A5 -->|모두 있음| A8["A8 분량 · 성분 재검사"]
    A5 -->|없음 · 미확인| A7{"A7 대체 메뉴 / 구매"}
    A7 --> A8
    A8 -->|성분 미확인| R1{"부모 성분 확인"}
    R1 --> A8
    A8 -->|통과| A9{"A9 부모 승인"}
    S1 --> A9
    A9 --> DONE["승인 저장 · 장보기 목록"]
    A1 -->|후보 0개| HOLD["보류"]
```

---

## 🗂️ ERD

MySQL 8, `backend/migrations/`의 번호순 SQL(001~037)로 스키마를 만듭니다. LangGraph 체크포인트 테이블은 마이그레이션이 아니라 `PyMySQLSaver.setup()`(`backend/app/db/checkpointer.py`)이 만듭니다.

- 실선은 DB에 선언된 외래 키, **점선은 코드에서만 연결하는 논리 관계**입니다.
- **아이는 별도 테이블이 없습니다.** `child_id`는 `household_profile.profile` JSON의 `members[]` 항목을 가리킵니다(아이 이름은 별칭).

### 가구·인증·동의

```mermaid
erDiagram
    app_user ||--o{ auth_identity : "카카오 로그인"
    app_user ||--o| email_credential : ""
    app_user ||--o| username_credential : ""
    app_user ||--o{ auth_refresh_session : ""
    auth_refresh_session ||--o{ auth_refresh_token : ""
    household ||--o{ household_membership : ""
    app_user ||--o{ household_membership : ""
    household ||--o{ household_invitation : ""
    household ||--o{ household_consent_history : "버전별 동의"
    household ||--o| household_profile : "가족 조건 · 알레르기"
    household ||--o| household_meal_source : ""
    household ||--o{ child_meal_source : "아이별 급식 출처"

    app_user {
        char id PK
    }
    household {
        char id PK
        varchar display_name
    }
    household_membership {
        char household_id PK
        char user_id PK
        varchar role "parent 또는 member"
        datetime revoked_at
    }
    household_consent_history {
        char household_id PK
        bigint version PK
        bool service_use
        bool allergy_sensitive_data "민감정보 별도 동의"
        varchar policy_version
    }
    household_profile {
        char household_id PK
        bigint version
        json profile "members 목록"
        json allergies
    }
    child_meal_source {
        char household_id PK
        char child_id PK
        varchar kind
        varchar source_id
    }
```

### 작업·저녁 계획·기록

```mermaid
erDiagram
    household ||..o{ agent_job : "household_id (논리)"
    agent_job ||--o{ dinner_plan_child_job : ""
    agent_job ||..o| dinner_plan : "source_job_id (논리)"
    dinner_plan ||--o{ dinner_plan_child_job : "아이별 식후 기록 작업"
    dinner_plan ||--o{ shopping_item : ""
    shopping_item ||--o{ shopping_partner_request : ""
    dinner_plan ||--o| household_recipe_stock_use : ""
    agent_job ||--o{ dinner_label_declaration : "성분 확인 기록"
    household ||--o{ dinner_label_declaration : ""
    household ||..o{ meal_record : "household_id · child_id (논리)"
    household ||..o{ school_meal : "household_id (논리)"
    household ||--o{ monthly_report_job : ""
    agent_job ||--o{ monthly_report_job : ""

    agent_job {
        char id PK
        varchar household_id
        varchar graph "dinner_plan 등"
        varchar status "queued … done"
        varchar pending_type "대기 종류"
        json pending_payload
        json result
    }
    dinner_plan {
        char id PK
        char source_job_id UK
        char household_id
        date meal_date
        char approved_by
        json result
    }
    meal_record {
        char household_id PK
        char child_id PK
        date meal_date PK
        int revision
        json record
    }
    school_meal {
        varchar household_id PK
        varchar source_id PK
        date meal_date PK
        varchar meal PK
        json items
    }
    shopping_item {
        char id PK
        char plan_id FK
        varchar ingredient_id
        bool purchased
    }
    dinner_label_declaration {
        char job_id PK
        varchar ingredient_id PK
        int profile_version PK
        char confirmed_by
    }
```

### 사진·재고·메뉴 설정

```mermaid
erDiagram
    household ||--o{ household_image : ""
    app_user ||--o{ household_image : "업로드"
    household_image ||..o{ meal_photo_cleanup : "image_id (논리)"
    household ||--o{ household_ingredient_stock : ""
    household_ingredient_stock ||--o{ household_stock_package : ""
    household ||--o{ household_menu_confirmation : ""
    household ||--o| household_favorite_menus : "단골 메뉴"
    household ||--o| household_challenge : "도전 채소"
    household ||--o{ challenge_vegetable_request : ""

    household_image {
        char id PK
        varchar image_type "fridge, plate_after, meal_schedule"
        varchar status
        varchar original_object_key "S3 비공개 키"
        varchar finalized_object_key
    }
    household_ingredient_stock {
        char household_id PK
        varchar ingredient_id PK
        bool present
        decimal quantity_value
    }
    household_stock_package {
        char household_id PK
        varchar ingredient_id PK
        char package_id PK
        varchar barcode
    }
    household_challenge {
        char household_id PK
        varchar vegetable
        date start_date
    }
```

### 운영용 테이블

| 테이블 | 용도 |
| --- | --- |
| `idempotency_record` | `Idempotency-Key` 요청 결과 재사용 |
| `kakao_login_nonce` | 카카오 로그인 nonce(재사용 방지) |
| `school_meal_save`, `meal_record_write` | 같은 작업의 저장을 한 번만 반영 |
| `meal_photo_cleanup` | 접시·식단표 사진 만료 삭제 대기열 |
| LangGraph 체크포인트 테이블 | 대기 중인 그래프 상태(`PyMySQLSaver.setup()`) |

---

## 🚀 CI/CD

```mermaid
flowchart LR
    F["작업 브랜치"] -->|PR · Squash| D["develop"]
    D -->|배포 PR · Merge commit| M["main"]
    F -. PR마다 .-> C1["Backend checks<br/>ruff · pytest"]
    F -. PR마다 .-> C2["Docker build<br/>· smoke test"]
    M -->|검사 통과| E["ECR 이미지 발행<br/>(GitHub OIDC)"]
    E --> A1["API"] --> A2["Agent(Worker)"] --> A3["Front Nginx"]
```

- `main`·`develop`·작업 브랜치의 GitFlow 방식입니다. PR에서는 인증정보 없이 코드 검사·테스트·Docker 실행을 확인하고, 두 검사가 통과하고 팀원 1명이 승인하면 병합합니다.
- `main`에 병합되면 이미지를 ECR에 올리고 검증된 digest로 **API → Agent(Worker) → 변경된 Front Nginx** 순서로 자동 배포합니다. Worker 교체 시 종료 유예 60초를 둡니다.
- 리뷰어 자동 지정(`assign-reviewers.yml`)과 CodeRabbit AI 리뷰를 씁니다. 자세한 규칙: [GitHub 협업 가이드](docs/07_GitHub협업가이드.md)

---

## ✅ 측정 결과

| 구분 | 지표 | 결과 |
| --- | --- | --- |
| 사진 인식 | 재료 존재 인식(고정 시험 사진 15장) | **14/14개** |
| 사진 안전 | 얼굴 포함 사진 차단 | **5/5장** |
| 식단표 인식 | 날짜·끼니 / 메뉴·순서 | **78/78** / **52/78** |
| 영상 재고 | 처리 시간 · AI 호출 | 26.2초 → **15.0초** · 41회 → **9회** |
| 영상 재고 | 품목 판정(영상 9개) | 5/9 → **9/9 정상 처리**(비식품 1건 제외 포함) |
| 안전 시험 | 알레르기·미확인 승인(합성 765건) | **0건** |
| 안전 시험 | 중단 후 재개 · 중복 기록 | **4/4** · **0/3** |
| 베타 | 메뉴 확정 시간 · 재사용 의향 | **82.9% 단축** · **15/19명** |

측정 조건과 아직 측정하지 않은 항목은 [평가기준 §0](docs/05_평가기준.md)에 있습니다.

---

## 💼 담당 업무

### R1 Vision · 최예서
- 냉장고·접시·식단표 Vision 판정 기준과 프롬프트
- 평가셋 구성과 오류 분석

### R2 감독 에이전트 · 그래프 · 박서현
- 감독 에이전트, 그래프 A~D 설계·구현
- Celery 작업 로직·진행 이벤트, 통합 테스트

### R3 계획 · 검증 규칙 · 나홍주
- 계획·검증 규칙과 Tool(단골·부족량·알레르기·급식 겹침·맛봄·집계)
- 검수된 메뉴·레시피 데이터

### R4 Flutter · 손동현
- Flutter 앱 화면

### R5 기획 · PM · 최지훈
- 기획·인터뷰·베타 테스트
- 평가셋 관리·독립 채점·발표 취합

### R6 백엔드 · 인프라 · 김현진
- API·DB·인증(카카오·아이디/비밀번호·갱신 토큰)
- 사진 저장(비공개 S3)·OpenCV 품질·얼굴 감지·Vision 호출
- Celery·Redis·AWS 배포·CI/CD, NEIS·ThinQ 오븐 Mock, 평가 자동화

---

## 🛡️ 안전 원칙

- **알레르기**: 있음/없음/**모름**을 구분합니다. 등록 재료와 양념 원재료(간장 → 대두·밀)는 계획에서 제외하고, 모름·성분 미확인은 승인 전에 부모 확인을 받습니다. 알레르기 원문 번호와 알려진 플래그의 합집합으로 제외하며, 불일치·미매핑은 보류합니다. 성분 확인 기록은 제품 ID와 라벨이 모두 같을 때만 재사용합니다.
- **얼굴 사진 거부**: 사진 처리 순서는 OpenCV 품질 → **얼굴 검사(YuNet)** → Vision LLM → JSON 검증 → 부모 확인입니다. 얼굴이 감지된 사진은 저장·외부 호출 전에 거부합니다.
- **사진 비공개 저장**: 사진은 비공개 S3 버킷에만 두고 영구 공개 URL을 만들지 않습니다(짧은 서명 URL). 식단표 사진은 저장 성공 후 원본을 삭제하고, 접시 사진은 만료 정리 대기열로 지웁니다.
- **판정하지 않는 것**: 재료는 존재 여부만 확인합니다. 신선도·소비기한·섭취 안전, 칼로리·실제 섭취량은 판정하지 않습니다.
- **권한·데이터**: 승인과 알레르기 수정은 부모만 합니다. 부모 동의와 알레르기 민감정보 별도 동의를 받고, 아이는 별칭을 씁니다. 아동 데이터는 판매·타깃팅에 쓰지 않습니다. 키·토큰은 서버에만 두고 로그·프롬프트·저장소에 남기지 않습니다.
- **기록**: 미확인 끼니는 집계에서 빼고 "기록된 끼니 기준"을 표시합니다. 같은 기록은 멱등성 키로 한 번만 반영합니다.
- **표현**: 벌점·강요 대신 격려를 쓰고, 칼로리 대신 식품군 균형으로 말합니다.

---

# 🛠️ Tech Stack

| 카테고리 | 기술 스택 |
| --- | --- |
| 📱 App | ![Flutter](https://img.shields.io/badge/Flutter-02569B?style=for-the-badge&logo=flutter&logoColor=white) ![Dart](https://img.shields.io/badge/Dart-0175C2?style=for-the-badge&logo=dart&logoColor=white) ![Kakao SDK](https://img.shields.io/badge/Kakao_SDK-FFCD00?style=for-the-badge&logo=kakaotalk&logoColor=black) |
| 💻 Backend | ![Python](https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white) ![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white) ![Celery](https://img.shields.io/badge/Celery-37814A?style=for-the-badge&logo=celery&logoColor=white) |
| 🤖 AI · Agent | ![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C?style=for-the-badge&logo=langchain&logoColor=white) ![OpenAI](https://img.shields.io/badge/OpenAI-412991?style=for-the-badge&logo=openai&logoColor=white) ![Gemini](https://img.shields.io/badge/Gemini-8E75B2?style=for-the-badge&logo=googlegemini&logoColor=white) ![OpenCV](https://img.shields.io/badge/OpenCV-5C3EE8?style=for-the-badge&logo=opencv&logoColor=white) |
| 🛢️ Data | ![MySQL](https://img.shields.io/badge/MySQL-4479A1?style=for-the-badge&logo=mysql&logoColor=white) ![Redis](https://img.shields.io/badge/Redis-DC382D?style=for-the-badge&logo=redis&logoColor=white) ![Amazon S3](https://img.shields.io/badge/Amazon_S3-569A31?style=for-the-badge&logo=amazons3&logoColor=white) |
| 🔗 External API | ![NEIS](https://img.shields.io/badge/NEIS-0B5ED7?style=for-the-badge&logo=googleclassroom&logoColor=white) ![LG ThinQ Mock](https://img.shields.io/badge/LG_ThinQ_Mock-A50034?style=for-the-badge&logo=lg&logoColor=white) ![식품안전나라](https://img.shields.io/badge/%EC%8B%9D%ED%92%88%EC%95%88%EC%A0%84%EB%82%98%EB%9D%BC-2E7D32?style=for-the-badge) |
| 🚀 Infra · CI/CD | ![AWS EC2](https://img.shields.io/badge/AWS_EC2-FF9900?style=for-the-badge&logo=amazonec2&logoColor=white) ![Amazon ECR](https://img.shields.io/badge/Amazon_ECR-FF9900?style=for-the-badge&logo=amazonaws&logoColor=white) ![Docker](https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white) ![Nginx](https://img.shields.io/badge/Nginx-009639?style=for-the-badge&logo=nginx&logoColor=white) ![GitHub Actions](https://img.shields.io/badge/GitHub_Actions-2088FF?style=for-the-badge&logo=githubactions&logoColor=white) |

---

<details>
<summary><b>📁 폴더 구조 · 문서 위치</b></summary>

```text
.
├── backend/
│   ├── app/
│   │   ├── api/         FastAPI 라우터(인증·가구·작업·저녁 계획·급식·장보기·리포트·레시피 음성·ThinQ Mock)
│   │   ├── auth/        카카오 ID 토큰 검증, 원잇 액세스·갱신 토큰
│   │   ├── db/          MySQL 연결, LangGraph 체크포인트, 멱등성, 저장소
│   │   ├── jobs/        작업 원장: 생성·발행·선점·재개·만료·사진 회수
│   │   ├── worker/      Celery 앱·태스크·Tool 팩토리
│   │   ├── graphs/      그래프 A~D, 재고 사진·영상, 감독·계획 에이전트
│   │   ├── planning/    계획·검증 규칙과 Tool, 검수된 메뉴 데이터
│   │   └── tools/       Vision·NEIS·TTS·오븐·사진 검사(OpenCV·얼굴) Tool
│   ├── migrations/      번호순 MySQL 마이그레이션
│   └── tests/
├── frontend/            Flutter 앱(lib/core · data · app · features)
├── infra/               서버별 Compose, Nginx, 백업, Worker 타이머, 저장소 안내
├── docs/                기획서·설계·API·상태 계약·협업 가이드
└── tools/github-helper/ 브랜치·커밋·PR 도우미
```


### 백엔드 폴더 구조

| 경로 | 맡는 일 | 담당 |
| --- | --- | --- |
| `backend/app/api/` | FastAPI 앱 조립(`main.py`), 인증(`auth.py`), 작업 조회·재개(`jobs.py`·`job_responses.py`), 저녁 계획·식후 기록·급식·장보기·월간 리포트·메뉴·레시피 음성 라우터, 공통 오류(`errors.py`), 요청 ID(`request_context.py`), ThinQ 팀 Mock(`thinq_mock.py`) | R6 |
| `backend/app/api/households/` | 가구·구성원 철회, 동의, 가족 조건 프로필, 초대, 사진, 급식 출처, 단골 메뉴, 도전 채소, 재고 라우터 | R6 |
| `backend/app/auth/` | 카카오 ID 토큰 검증, 원잇 액세스·갱신 토큰, 로그인 nonce·가구 멤버십 조회 | R6 |
| `backend/app/db/` | MySQL 연결(TLS), LangGraph 체크포인트, `Idempotency-Key` 기록(`idempotency.py`), 업무 저장소 | R6 |
| `backend/app/db/households/` | 가구·동의·프로필·초대·사진·재고·메뉴 확인 저장소 | R6 |
| `backend/app/jobs/` | 작업 원장: 생성·멱등성, 발행, Worker 선점·실행·결과 저장, 재개 접수, 만료, 사진 회수 | R6 |
| `backend/app/worker/` | Celery 앱·설정·작업 태스크, Tool 팩토리, Worker 점검 명령 | R6 |
| `backend/app/graphs/` | 그래프 A~D, 재고 그래프, 감독·계획 에이전트, 실행기 | R2 |
| `backend/app/planning/` | 계획·검증 규칙과 Tool(메뉴·알레르기·급식·식후 기록 집계) | R3 |
| `backend/app/tools/` | Vision·NEIS·TTS·오븐 Tool과 공통 오류(`errors.py`) | R1·R2·R6 |
| `backend/app/tools/images/` | 사진 Tool: 업로드 검사(OpenCV·얼굴), 접시 달력용 자르기, 식단표 원본 삭제 | R6 |
| `backend/migrations/` | 번호순으로 적용하는 MySQL 마이그레이션 | R6 |

테스트는 `backend/tests/`에서 앱과 같은 이름의 폴더 아래에 기능별로 묶습니다. 여러 테스트가 함께 쓰는 보조 파일은 `graphs/support/`·`planning/support/`, 공용 픽스처는 `tests/conftest.py`와 `tests/fixtures/`에 있습니다. 실제 MySQL로 확인하는 CI 스모크는 `infra/tests/mysql_smoke/`에 있습니다.

### 문서 위치

| 문서 | 내용 |
| --- | --- |
| [팀 기획서](docs/planning-review/프로젝트_기획서_1호선_원잇.pdf) | 서비스 범위·기능·그래프·평가 |
| [프로젝트 현황](docs/03_프로젝트현황.md) | 팀 결정·범위·역할·일정 |
| [도메인 규칙](docs/02_도메인규칙.md) | 식품·알레르기·외부 데이터·ThinQ 규칙 |
| [서비스 설계](docs/04_서비스설계.md) | 서비스 흐름·Agent 설계·사진 처리 |
| [평가기준](docs/05_평가기준.md) | 검증 가설·시험셋·판정 기준 |
| [배포 설계](docs/06_배포설계.md) | 서버 구성·배포·운영 상태·배포 이력 |
| [GitHub 협업 가이드](docs/07_GitHub협업가이드.md) | 브랜치·PR·도우미 사용법 |
| [API 명세](docs/08_API명세.md) | Flutter·백엔드 기능과 공통 작업 계약 |
| [작업 상태 계약](docs/contracts/state.md) | 작업 원장·확인 종류·재개·멱등성 |
| `AGENTS.md` | AI 협업 지침 |
| `docs/references/` | 공식 안내·선택 과제 원문 |

</details>

<details>
<summary><b>▶️ 실행 방법</b></summary>

### 로컬 API

Docker와 Docker Compose가 설치된 환경에서 저장소 루트에서 실행합니다.

```sh
docker compose up --build --wait
```

- 상태 확인: http://localhost:8000/health
- API 문서: http://localhost:8000/docs
- 종료: `docker compose down`

로컬 Compose는 API만 실행합니다. `/health`는 API 프로세스의 생존 여부만 확인합니다. MySQL·Redis·Worker까지 포함한 구성은 [배포 설계](docs/06_배포설계.md)와 `infra/`를 참고하세요.

#### 로컬 API 요청 로그

가상 환경을 활성화하고 `backend/`에서 실행하면 4xx 추적 로그와 요청 ID를 확인할 수 있습니다.

```bash
python -m uvicorn app.api.main:app --log-config logging.json
```

### Flutter 앱

```sh
cd frontend
flutter pub get
dart analyze
flutter test
flutter run -d <device-id>
```

첫 화면의 **시연 모드로 둘러보기**는 서버 없이 예시 데이터로 모든 화면을 보여 줍니다. 카카오 로그인 실연동, 레시피 음성 옵션은 [Flutter README](frontend/README.md)를 참고하세요.

### 백엔드 검사

Python 3.12 기준입니다.

```sh
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
ruff check .
ruff format --check .
python -m pytest -q
```

</details>
