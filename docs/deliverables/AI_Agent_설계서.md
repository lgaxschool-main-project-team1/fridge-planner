# 원잇 AI Agent 설계서

> LG AX School 실전프로젝트 1팀 1호선 · 작성 R2 박서현 · 2026년 12월 14일 제출본
> 2026년 12월 14일 develop 브랜치 코드를 기준으로 작성했고, R1·R5·R6 검토 의견을 반영했습니다. 근거 링크는 부록에 모았습니다.

## 1. 한눈에 보기

**원잇은 냉장고부터 식탁까지, 가족의 저녁을 돕는 Vision AI 서비스입니다.** 만 4~8세 아이를 둔 부모에게 급식과 가족 조건을 반영한 저녁 메뉴를 추천하고, 필요한 재료를 냉장고 사진으로 확인한 뒤 레시피와 아이 몫 조리 팁을 안내합니다. 식후에는 주간 식품군 균형을 돌아보고, 아이가 스스로 맛본 채소를 도전 달력에 남깁니다.

| 설계 원칙 | 구현 방식 |
| --- | --- |
| 안전 판단은 AI에 맡기지 않는다 | 알레르기·분량·급식 겹침은 규칙 Tool이 계산하고, 최종 승인은 부모가 한다 |
| 안 보인다고 없다고 하지 않는다 | 사진에서 확인되지 않은 재료는 다시 찍거나 부모에게 묻는다 |
| 기다리는 동안 서버를 붙잡지 않는다 | 상태를 MySQL에 저장하고 Worker 작업을 끝낸 뒤, 답이 오면 이어 간다 |
| 같은 일을 두 번 하지 않는다 | 작업 버전과 요청 키로 중복 응답·중복 기록을 막는다 |

**12/14 제출 시연**

제출 시연에서는 감독 AI 중 A6만 켜고, A3·A7 AI와 A0 사진 재고 등록은 끕니다. 12/14 첫 운영 앱 확인 때 저녁 후보 0개로 보류됐습니다. 이후 운영 API·Worker의 검수 메뉴 스위치를 켰고, 운영 API에 연결한 팀 시험 앱에서 후보 3개를 확인했습니다. 격리 앱에서는 합성 냉장고 사진으로 AI 재촬영 2회와 마지막 묶음 질문을 확인했습니다(9절). 운영 앱의 A5→A6와 실제 제품 표시를 사용하는 최종 승인 흐름은 추가 검증 대상입니다.

**서비스 실행 경로**

Flutter에서 FastAPI로 사진과 요청을 보냅니다. API는 인증·가구 권한을 확인하고 작업 정보를 MySQL에 저장합니다. Redis가 전달한 작업을 Celery Worker가 받아 LangGraph를 실행합니다. 사진 원본은 비공개 AWS S3에 두고, 앱은 인증된 API에서 진행 상태와 결과를 조회합니다. 부모 입력이 필요하면 Worker 실행을 끝내고, 응답이 수락되면 저장 지점에서 재개합니다.

**네 개의 핵심 그래프**

| 그래프 | 고객이 맡기는 일 | 사진 | 부모 확인 | 현재 상태 |
| --- | --- | --- | --- | --- |
| A 저녁 계획 | 오늘 저녁 메뉴 정하기 | 냉장고 재료 | 메뉴 선택, 재료 확인, 승인 | 앱 + AWS 격리 서버 검증 |
| B 식후 기록 | 먹었는지, 맛봤는지 남기기 | 접시(선택) | 맛봄 확인(식사 여부는 가족 구성원도 응답) | 앱 + AWS 격리 서버 검증 |
| C 급식 등록 | 급식표 옮겨 적기 | 식단표 | 읽은 칸 확인 | 앱에서 사진 등록·부모 확인·월별 조회 검증 |
| D 월간 리포트 | 한 달 돌아보기 | 없음 | 생성·조회는 부모, 실행 중 확인 대기 없음 | 가상 30일 리포트 API 격리 검증, Flutter 생성·목록·상세 화면 구현 |

'AWS 격리 서버 검증'은 운영과 분리한 서버에서 시험 데이터로 확인했다는 뜻입니다. A·B와 C의 식단표 사진 경로는 앱에서 격리 서버까지 연결해 확인했습니다. D는 격리 서버 API에서 리포트 생성·저장·조회를 확인했습니다(9절).

## 2. 에이전트 구성

업무 A~D를 각각 LangGraph 상태 그래프로 구현하고, 노드별로 감독·인식·계획·검증 역할을 나눴습니다(기획서 12·20쪽). 안전 판정과 계산은 규칙 Tool이 맡고, 감독·계획 에이전트의 AI는 **코드가 허용한 선택지 안에서** 다음 행동이나 순서만 고릅니다. 이 AI 판단은 모두 스위치로 켜고 끄며 기본값은 꺼짐입니다. 끄면 규칙 분기와 R3 순서 그대로 동작합니다.

| 역할 | 하는 일 | 구현 | 하지 않는 일 | 담당 |
| --- | --- | --- | --- | --- |
| 감독 | 다음 단계, 부모에게 물을 시점, 중단·재개·종료 결정. AI를 켜면 A6 다음 행동 선택, A3 계획안 검토, A7 의견 통합 | LangGraph 조건 분기 + 감독 AI(A6·A3·A7, 기본값 끔) | 조리법 생성, 수치 계산, 선택지 추가·삭제 | R2 |
| 인식 | 사진 품질, 재료 존재, 식단표 칸 읽기 | OpenCV, YuNet 얼굴 검사, Vision LLM | 신선도·섭취량·맛봄 판정 | R1·R6 |
| 계획 | 메뉴 후보 최대 3개, 대체 메뉴. AI를 켜면 Tool이 통과시킨 후보의 순서(A3)와 대체 메뉴 1개(A7)를 고름 | 규칙 Tool + 계획 AI(A3·A7, 기본값 끔) | 후보 추가·제외, 검수되지 않은 조리법 생성 | R3·R2 |
| 검증 | 알레르기·원재료·분량·급식 겹침 재검사 | 규칙 Tool | 조건 자동 완화 | R3·R2·R6 |

**A7에서 계획을 돕는 장보기 의견(PM 결정).** 별도 역할이 아니라 계획 역할의 보조 의견입니다. Tool이 계산한 구매안(품목·단위·필요량)을 보고 "사는 편이 나음" 또는 "사지 않는 편이 나음"을 이유 한 줄과 함께 냅니다. 품목과 분량은 Tool이 계산하고, 장보기 의견은 선택지를 더하거나 빼지 않으며, 표시 순서는 감독이 정합니다. 기본은 대체 메뉴를 먼저 보여 줍니다(4절).

**LLM이 해석하는 곳과 규칙이 판단하는 곳을 나눴습니다.** Vision LLM은 정답이 정해져 있지 않은 사진 해석을 맡습니다. 감독은 그 결과(확실·불확실·안 보임·사용 불가)를 보고 진행, 재촬영, 부모 질문 중에서 고릅니다. 알레르기처럼 틀리면 안 되는 판단은 같은 입력에 항상 같은 결과가 나오는 규칙 Tool이 맡습니다. 그래야 결과를 재현하고 시험할 수 있습니다.

**LLM을 어디까지 쓸지 비교했습니다(기획서 20쪽).**

| 방식 | 판단 |
| --- | --- |
| 사진만 LLM, 나머지는 규칙 | **기본 동작(스위치 끔).** 같은 조건을 반복해 안전 규칙을 시험할 수 있다 |
| 후보 순서·대안 조율도 LLM | **구현, 기본값 끔(A3·A7).** Tool이 거른 선택지 안에서 순서만 바꾸고, 실패하면 R3 순서. 켤지는 12/19 리허설에서 PM이 정한다(예정) |
| 다음 단계도 LLM이 결정 | **A6에서만, 기본값 끔.** 코드가 나열한 재촬영·질문 중 하나를 고른다. 횟수 상한·알레르기·승인 분기는 코드 그대로 |
| 흐름 전체를 LLM이 결정 | 범위 밖. 흐름을 재현하기 어려워진다 |

어느 방식이든 안전 판정은 규칙 Tool이 맡습니다.

**감독·계획 AI 호출 기준**

- 호출마다 최대 8초, A3·A7은 단계 합계 20초입니다. 형식 오류·목록 밖 답·시간 초과면 규칙 결과(R3 순서)를 씁니다.
- 중단이 없는 노드에서만 호출해, 부모 응답 뒤 재개할 때 AI를 다시 부르지 않습니다.
- 주간 최다 식품군, 오늘 점심 겹침, 확인 질문 수 차이 같은 비교값은 코드가 계산해 넘깁니다. LLM은 숫자를 다시 세지 않습니다.
- 감독·계획 AI에는 단계별 판단에 필요한 메뉴·재료 정보, 식품군, 코드가 계산한 비교값과 허용된 선택지를 전달합니다. A6 감독 AI는 Vision 판독 결과와 재촬영 위치 힌트, 남은 재촬영·질문 횟수도 참고합니다. 감독·계획 AI에는 사진, 가구 ID, 사용자 ID, 알레르기 원문을 보내지 않습니다.
- 단계마다 실행 기록(`agent_messages`)과 Worker 로그를 남깁니다. 이유 문구는 화면에 내보내지 않습니다.

**역할이 서로 주고받는 예**

| 상황 | 흐름 |
| --- | --- |
| 두부가 가려져 확실하지 않다 | 인식 '불확실' → 감독이 그 칸만 다시 찍도록 요청 |
| 부모가 브로콜리가 없다고 답했다 | 감독 → 계획이 대체 메뉴나 장보기 제안. AI를 켜면 계획이 대체 메뉴 1개, 장보기 의견이 구매안을 평가하고 감독이 순서를 정함(기본 대체 메뉴 먼저) |
| 간장 성분을 확인하지 못했다 | 검증 '확인 필요' → 감독이 승인을 막고 성분표 확인 요청 |
| 사진 인식 서비스가 멈췄다 | 인식 '사용 불가' → 감독이 재촬영 없이 부모에게 한 번에 질문 |

## 3. 사진 처리

다음은 외부 Vision 판독이 필요한 사진의 기본 처리 순서입니다. 품질·얼굴 검사에서 중단되면 사진 종류에 따라 재촬영 또는 수동 확인으로 이어집니다.

```text
품질 검사(OpenCV) → 얼굴 검사(YuNet) → Vision LLM → JSON 형식 검증 → 부모 확인
```

| 사진 | 읽는 것 | 확실하지 않을 때 | 다시 찍기 |
| --- | --- | --- | --- |
| 냉장고 | 고른 메뉴의 재료 최대 6개가 보이는지 | 해당 칸 재촬영 또는 있어요/없어요 질문 | 재촬영·질문 합산 2회, 이후 묶음 질문 1회 |
| 접시 | 달력에 넣을 접시 위치 | 추가로 묻지 않고 맛봄 확인으로 진행 | 최대 3장, 이후 사진 없이 진행 |
| 식단표 | 날짜·끼니·메뉴 | 부모가 칸별로 확인·수정 | 최대 3장, 이후 저장하지 않고 종료 |

- 얼굴이 감지되면 Vision으로 보내지 않습니다.
- Vision 응답의 형식이 틀리면 한 번만 다시 호출합니다.
- 냉장고 사진에서 '불확실'하거나 '안 보임'인 재료는 부모가 답할 때까지 미확인으로 둡니다.
- 냉장고 사진의 Vision이 멈추면 재촬영을 요청하지 않고 마지막 묶음 질문으로 넘어갑니다.
- 접시의 남은 양은 네 단계로 설계했지만, 비교할 처음 제공량이 없어 현재는 항상 '판단 불가'입니다. 이때도 대상 접시가 분명하면 달력용으로 자를 위치는 얻을 수 있습니다.

## 4. 그래프 A — 저녁 계획

**그림 보는 법.** 초록 칸은 에이전트가 자동으로 처리하는 단계, 👤 주황 칸은 부모 응답을 기다리는 단계입니다. 마름모는 분기, 회색 칸은 보류·종료, 진한 초록 칸은 완료입니다. 점선 칸은 다른 그림으로 이어지거나(▶) 앞 단계로 돌아가는(↩) 곳입니다. 보류는 갈래마다 따로 그렸지만 모두 같은 보류 종료입니다. 그래프 B·C도 같은 규칙입니다.

**A-1. 메뉴 선택까지**

```mermaid
%%{init: {"theme": "base", "flowchart": {"curve": "linear", "nodeSpacing": 36, "rankSpacing": 42, "padding": 14}, "themeVariables": {"fontFamily": "Malgun Gothic, Noto Sans KR, sans-serif", "fontSize": "15px", "lineColor": "#7A948D", "primaryColor": "#EAF4EF", "primaryBorderColor": "#5B9A86", "primaryTextColor": "#1F3B35", "edgeLabelBackground": "#FFFFFF"}}}%%
flowchart TD
  A1("A1 가족 조건·급식 조회") --> A2("A2~A3 저녁 후보 계산")
  A2 -->|후보 1~3개| A4["👤 A4 메뉴 선택"]
  A2 -->|후보 0개| H1(["보류"])
  A4 -->|직접 조리| A5(["A5 재료 확인 ▶ A-2"])
  A4 -->|요리 못 해요| S("A4a 대체 상품 찾기")
  S -->|있음| SA["👤 상품 선택·승인"]
  S -->|없음| H2(["보류"])
  SA -->|재검사 통과| OK(["승인 완료 ▶ 그래프 B"])
  SA -->|재검사 실패| H3(["보류"])
  class A1,A2,S ai
  class A4,SA wait
  class H1,H2,H3 stop
  class OK done
  class A5 link
  classDef ai fill:#EAF4EF,stroke:#5B9A86,stroke-width:1.5px,color:#1F3B35
  classDef wait fill:#FFF1E3,stroke:#E0883A,stroke-width:1.5px,color:#5A3410
  classDef ask fill:#FFFFFF,stroke:#5B9A86,stroke-width:1.5px,color:#1F3B35
  classDef stop fill:#F2F3F5,stroke:#A7ACB4,stroke-width:1px,color:#555B63
  classDef done fill:#2F7D63,stroke:#2F7D63,color:#FFFFFF
  classDef link fill:#FFFFFF,stroke:#5B9A86,stroke-width:1.5px,stroke-dasharray:5 3,color:#1F3B35
```

**A-2. 재료 확인**

```mermaid
%%{init: {"theme": "base", "flowchart": {"curve": "linear", "nodeSpacing": 36, "rankSpacing": 42, "padding": 14}, "themeVariables": {"fontFamily": "Malgun Gothic, Noto Sans KR, sans-serif", "fontSize": "15px", "lineColor": "#7A948D", "primaryColor": "#EAF4EF", "primaryBorderColor": "#5B9A86", "primaryTextColor": "#1F3B35", "edgeLabelBackground": "#FFFFFF"}}}%%
flowchart TD
  A5["👤 A5 재료 확인"] -->|재고로 확인 끝| R{"재료가<br>다 있나?"}
  A5 -->|사진 있음| A6("A6 사진 검사·인식")
  A5 -->|직접 답할 재료| Q["👤 있어요·없어요"]
  A6 -->|다시 찍기| A5
  A6 -->|모두 확인| R
  A6 -->|확인 필요| Q
  Q --> R
  R -->|있음| N1(["A8 재검사 ▶ A-3"])
  R -->|부족| N2(["A7 대체 메뉴·장보기 ▶ A-3"])
  class A6 ai
  class A5,Q wait
  class R ask
  class N1,N2 link
  classDef ai fill:#EAF4EF,stroke:#5B9A86,stroke-width:1.5px,color:#1F3B35
  classDef wait fill:#FFF1E3,stroke:#E0883A,stroke-width:1.5px,color:#5A3410
  classDef ask fill:#FFFFFF,stroke:#5B9A86,stroke-width:1.5px,color:#1F3B35
  classDef stop fill:#F2F3F5,stroke:#A7ACB4,stroke-width:1px,color:#555B63
  classDef done fill:#2F7D63,stroke:#2F7D63,color:#FFFFFF
  classDef link fill:#FFFFFF,stroke:#5B9A86,stroke-width:1.5px,stroke-dasharray:5 3,color:#1F3B35
```

**A-3. 재검사와 최종 승인**

```mermaid
%%{init: {"theme": "base", "flowchart": {"curve": "linear", "nodeSpacing": 36, "rankSpacing": 42, "padding": 14}, "themeVariables": {"fontFamily": "Malgun Gothic, Noto Sans KR, sans-serif", "fontSize": "15px", "lineColor": "#7A948D", "primaryColor": "#EAF4EF", "primaryBorderColor": "#5B9A86", "primaryTextColor": "#1F3B35", "edgeLabelBackground": "#FFFFFF"}}}%%
flowchart TD
  R(["A-2에서 이어짐"]) -->|재료 다 있음| A8("A8 알레르기·분량 재검사")
  R -->|재료 부족| A7["👤 A7 대체 메뉴·장보기"]
  A7 -->|장보기| A8
  A7 -->|대체 메뉴| B1(["↩ 재료 확인 다시 (A-2)"])
  A7 -->|거절·대안 없음| H1(["보류"])
  A8 -->|통과| A9["👤 A9 최종 승인"]
  A8 -->|성분 미확인| L["👤 성분표 확인 1회"]
  A8 -->|이 메뉴만 문제| B2(["↩ A7 다시"])
  A8 -->|가족 조건 문제| H2(["보류"])
  L -->|확인| B3(["↩ A8 다시 검사"])
  L -->|모름| H3(["보류"])
  A9 -->|최종 검사 통과| OK(["승인 완료 ▶ 그래프 B"])
  A9 -->|최종 검사 위반| H4(["보류"])
  A9 -->|거절| X(["거절 종료"])
  class A8 ai
  class A7,A9,L wait
  class R,B1,B2,B3 link
  class H1,H2,H3,H4,X stop
  class OK done
  classDef ai fill:#EAF4EF,stroke:#5B9A86,stroke-width:1.5px,color:#1F3B35
  classDef wait fill:#FFF1E3,stroke:#E0883A,stroke-width:1.5px,color:#5A3410
  classDef ask fill:#FFFFFF,stroke:#5B9A86,stroke-width:1.5px,color:#1F3B35
  classDef stop fill:#F2F3F5,stroke:#A7ACB4,stroke-width:1px,color:#555B63
  classDef done fill:#2F7D63,stroke:#2F7D63,color:#FFFFFF
  classDef link fill:#FFFFFF,stroke:#5B9A86,stroke-width:1.5px,stroke-dasharray:5 3,color:#1F3B35
```

A9에서 인원을 바꾸면 같은 단계에서 분량을 다시 확인합니다.

| 단계 | 노드 | 입력 → 출력 | 분기·종료 | 담당 |
| --- | --- | --- | --- | --- |
| A1 | `load_menu_context` | 가구·날짜 → 알레르기, 인원, 확인된 급식, 단골, 도전 채소, 최근 먹은 저녁 메뉴·식품군, 가족 메뉴 확인 기록 | 급식 조회에 실패하면 '급식 정보 없음'으로 계속 | R6·R3 |
| A2~A3 | `propose_candidates` | 조건 → 안전 필터를 통과한 후보 최대 3개 | 0개면 보류. 같은 조건으로 다시 계산하지 않음. AI를 켜면 같은 후보의 순서만 조정 | R3·R2 |
| A4 ⏸ | `choose_menu` | 후보 → 선택한 메뉴 | 직접 조리 / 요리 못 해요 | R2·R4 |
| A4a ⏸ | `cannot_cook`, `choose_substitute`, `recheck_substitute`, `approve_substitute` | 상품 후보 → 검사를 통과한 1개 | 선택·승인 뒤 최신 성분표와 동의를 다시 확인. 없으면 보류 | R2·R3 |
| A5 ⏸ | `prepare_fridge_check`, `fridge_start`, `request_fridge_photo` | 선택 메뉴 → 재고 확인·한 탭 또는 사진 | 최근 24시간 내 부모가 있다고 확인한 재료는 질문 생략. 사진 대상과 수동 확인 대상을 구분 | R2·R4 |
| A6 ⏸ | `inspect_fridge_photo`, `decide_fridge`, `confirm_ingredients` | 사진 → 재료별 있음·없음·미확인 | 재촬영 / 질문 / 다음 단계. AI를 켜면 코드가 나열한 행동 중 감독이 선택 | R1·R6·R2 |
| A7 ⏸ | `route_after_fridge`, `suggest_alternatives`, `coordinate_alternatives`(AI를 켤 때만), `choose_alternative` | 없는 재료 → 대체 메뉴 또는 장보기 | 거절하거나 대안이 없으면 보류. AI를 켜면 선택지 순서만 조정 | R3·R2 |
| A8 ⏸ | `recheck`, `resolve_ingredients` | 최신 조건·제품 → 안전 판정 | 성분표 확인은 1회. 모름이 남으면 보류 | R3·R2 |
| A9 ⏸ | `approve_plan` | 계획 → 승인 | 부모 승인 응답 뒤 최신 조건을 최종 검사. 통과해야 확정 | R2·R6 |
| 종료 | `hold` | 보류 이유 → 안내 | 조건을 바꾼 뒤 새 작업으로 시작 | R2 |

⏸ 부모 응답을 기다리는 단계입니다. 기획서의 A10(장보기 연결·오븐)은 별도 API에서 처리하도록 설계했습니다.

**승인 뒤 선택:** 직접 조리 승인과 같은 트랜잭션에서 `to_buy`와 Tool이 계산한 분량을 장보기 목록에 한 번 저장합니다. 부모가 구매 상태를 바꾸고, 동의 후 제휴 시연 링크를 요청할 수 있습니다. 오븐은 부모가 같은 가구의 직접 조리 승인 계획에서 예열을 요청하면 `team_mock`으로 모의 결과를 반환합니다.

장보기와 오븐은 **서버 API 구현 완료, 앱 연결 전**입니다. 앱은 '준비 중'으로 안내하며, 앱 연결은 제출 이후를 기본으로 합니다(PM 결정).

**A4·A7 후보 구분.** 서버는 `choose_menu`와 `choose_alternative`의 메뉴 후보마다 `family_confirmed`를 전달합니다. 현재 메뉴·가족 프로필 버전과 확인 기록이 일치하고 오늘 남은 확인 항목이 없을 때만 일반 추천입니다. `false`와 이전 작업의 누락값은 ‘확인 필요 후보’로 처리합니다. A8에서 필요한 부모 확인과 재검사를 거치고 A9에서 최종 승인합니다. 서버의 검수 메뉴 시험에서는 일반 추천과 A7 대체 메뉴가 각각 0개였습니다. 이후 검수 메뉴 스위치를 켠 운영 환경에 연결한 팀 시험 앱에서 저녁 후보 3개를 확인했습니다. 앱의 ‘확인 필요 후보’ 표시와 다른 메뉴 고르기는 12/14 운영에 배포했습니다(#399, #402).

**A4a 대체 상품.** 격리 시연 Worker가 제휴 표시 동의를 확인한 가구에 가상 상품을 제공합니다. 부모는 앱의 ‘내 가족’에서 제휴 상품 표시 동의 여부를 설정할 수 있습니다. 상품 선택·승인 카드에 ‘시연용 제휴 상품(Mock)’을 표시하고, 가족 알레르기와 상품 성분을 확인합니다. 최종 승인 시 아이별 식후 작업을 시작합니다.

**저녁 이력 반영:** 추천일 직전 7일간 등록된 아이 중 한 명이라도 먹었다고 확인한 메뉴를 최근 이력에 넣습니다. 아이 여럿이 같은 날 같은 승인 계획을 확인해도 한 번만 반영합니다. 저녁 식품군 집계에는 등록 순서상 첫 아이의 확인 기록을 사용합니다. 안전 검사를 통과한 후보 중 최근에 먹지 않은 메뉴를 우선 보여 주고, 후보가 부족하면 최근 메뉴로 자리를 채웁니다. 각 묶음 안에서는 가족 확인을 마친 메뉴를 먼저 둡니다.

**AI 조율과 시연 설정**

12/14 제출 시연은 A6 감독 AI만 켜도록 정했습니다. A3·A7의 활성화 여부는 12/18 격리 비교 결과를 바탕으로 12/19 리허설에서 결정할 예정입니다.

| 지점 | 흐름 | 바뀌는 것 | 그대로인 것 |
| --- | --- | --- | --- |
| A3 후보 순서 | 계획이 부모가 고르기 쉬운 순서로 정렬 → 감독이 오늘 점심·주간 식품군·도전 채소로 맨 앞 메뉴 점검 → 돌려보내면 계획이 1회 다시 정렬 | 후보 3개의 순서 | 후보 목록, `rank_menus` 1회, 0개 보류 |
| A6 다음 행동 | 코드가 허용한 재촬영(위치 힌트·사진 이슈)·질문을 나열 → 감독이 하나 선택 | 재촬영할 칸 또는 질문 | 합산 2회 상한, 최종 묶음 질문, Vision 중단 분기 |
| A7 대안 조율 | 감독이 의견 받을 에이전트 선택 → 계획이 대체 메뉴 1개, 장보기 의견이 구매안 평가(동시) → 감독이 식품군·도전 채소로 검토해 1회 다시 고르게 할 수 있음 → 감독이 추천·대안을 정함 | 선택지 순서 | 선택지 목록, 부모 선택 → A8 재검사 → A9 승인 |

A7은 대체 메뉴가 있으면 대체 메뉴를 먼저 보여 줍니다. 감독이 장보기를 추천해도 코드가 자리를 바꾸고 실행 기록에 남깁니다(PM 결정). 부모가 원래 메뉴를 유지하겠다고 밝힌 경우 장보기를 먼저 보이는 예외는 제출 이후 R4 화면 입력과 함께 설계합니다(PM).

**무한 반복을 막는 장치:** 사진·질문 횟수 상한, 이미 고른 메뉴 재제안 금지, 성분표 확인 1회, 승인 전 자동 재추천 없음.

**오늘은 도전 쉬기:** 부모가 쉬기를 고르면 그날만 도전 채소 없이 후보를 만들고, 식후 맛봄 질문도 하지 않습니다. 2주 도전 설정은 그대로 남습니다.

## 5. 그래프 B — 식후 기록

```mermaid
%%{init: {"theme": "base", "flowchart": {"curve": "linear", "nodeSpacing": 36, "rankSpacing": 42, "padding": 14}, "themeVariables": {"fontFamily": "Malgun Gothic, Noto Sans KR, sans-serif", "fontSize": "15px", "lineColor": "#7A948D", "primaryColor": "#EAF4EF", "primaryBorderColor": "#5B9A86", "primaryTextColor": "#1F3B35", "edgeLabelBackground": "#FFFFFF"}}}%%
flowchart TD
  S(["승인된 저녁 · 아이별 시작"]) --> B1["👤 B1 먹었나요?"]
  B1 -->|안 먹음| B6("B6 기록 저장")
  B1 -->|먹음| B2["👤 B2 접시 사진(선택)"]
  B2 -->|건너뛰기| C{"도전<br>채소?"}
  B2 -->|사진 있음| B3("B3~B4 품질·얼굴 검사, 인식")
  B3 -->|다시 찍기| B2
  B3 -->|통과·3장 사용| C
  C -->|없음·쉬기| B6
  C -->|있음| B5["👤 B5 스스로 맛봤나요?"]
  B5 --> B6
  B6 --> B7(["B7 주간 균형 갱신"])
  class B3,B6 ai
  class B1,B2,B5 wait
  class C ask
  class S stop
  class B7 done
  classDef ai fill:#EAF4EF,stroke:#5B9A86,stroke-width:1.5px,color:#1F3B35
  classDef wait fill:#FFF1E3,stroke:#E0883A,stroke-width:1.5px,color:#5A3410
  classDef ask fill:#FFFFFF,stroke:#5B9A86,stroke-width:1.5px,color:#1F3B35
  classDef stop fill:#F2F3F5,stroke:#A7ACB4,stroke-width:1px,color:#555B63
  classDef done fill:#2F7D63,stroke:#2F7D63,color:#FFFFFF
  classDef link fill:#FFFFFF,stroke:#5B9A86,stroke-width:1.5px,stroke-dasharray:5 3,color:#1F3B35
```

| 단계 | 노드 | 입력 → 출력 | 분기·종료 | 담당 |
| --- | --- | --- | --- | --- |
| 시작·B1 ⏸ | `start`, `confirm_meal` | 승인된 계획 → 먹음 / 안 먹음 | 안 먹었으면 바로 기록 | R2·R4 |
| B2 ⏸ | `request_plate_photo` | 사진 또는 건너뛰기 | 사진은 선택 | R2·R4 |
| B3~B4 | `inspect_plate_photo` | 사진 → 품질·얼굴·접시 위치 | 문제가 있으면 재촬영, 3장 뒤에는 사진 없이 진행 | R1·R6 |
| B5 ⏸ | `confirm_taste` | 부모 답 → 맛봄 여부 | 부모만 답할 수 있음 | R2·R4 |
| B6 | `save_record` | 응답 → 아이·날짜별 기록 | 같은 작업은 한 번만 반영 | R3·R6 |
| B7 | `refresh` | 기록 → 주간 균형 | 종료 | R3·R6 |

**답이 없을 때:** 식사 확인 기한이 지나면 기존 기록이 없는 끼니를 '미확인'으로 남기고 집계에서 뺍니다. 먹었다고 답한 뒤 멈췄으면 식사는 기록하고 맛봄은 미확인으로 둡니다. 부모는 나중에 정정할 수 있습니다. 앱의 만료 카드는 달력 재조회에 성공한 뒤 끼니 상태를 표시합니다. 재조회 중이거나 실패하면 작업 기한만 안내합니다.

**기록 보기:** 앱은 아이별 접시 달력과 주간 균형을 서버에서 읽습니다. 홈 도장 수는 현재 2주 도전에서 맛봄이 확인된 날을 셉니다. 주간 균형은 급식 점심과 먹었다고 확인된 저녁을 나눠 보여 줍니다.

## 6. 그래프 C — 급식 등록

```mermaid
%%{init: {"theme": "base", "flowchart": {"curve": "linear", "nodeSpacing": 36, "rankSpacing": 42, "padding": 14}, "themeVariables": {"fontFamily": "Malgun Gothic, Noto Sans KR, sans-serif", "fontSize": "15px", "lineColor": "#7A948D", "primaryColor": "#EAF4EF", "primaryBorderColor": "#5B9A86", "primaryTextColor": "#1F3B35", "edgeLabelBackground": "#FFFFFF"}}}%%
flowchart TD
  S(["급식 등록 시작"]) -->|NEIS| L("C2 급식 조회")
  S -->|식단표 사진| P["👤 C3 식단표 사진"]
  L -->|없음·조회 실패| E(["급식 상태만 안내"])
  L -->|급식 있음| C["👤 C6 칸별 확인"]
  P -->|사진 받음| I("C4~C5 품질 검사·표 인식")
  I -->|다시 찍기| P
  I -->|읽음| C
  I -->|3장 실패| U(["보류 · 사진 삭제"])
  C -->|모두 확인| V(["C7 저장 완료"])
  C -->|덜 확인| N(["보류 · 저장 안 함"])
  class L,I ai
  class P,C wait
  class S,E,U,N stop
  class V done
  classDef ai fill:#EAF4EF,stroke:#5B9A86,stroke-width:1.5px,color:#1F3B35
  classDef wait fill:#FFF1E3,stroke:#E0883A,stroke-width:1.5px,color:#5A3410
  classDef ask fill:#FFFFFF,stroke:#5B9A86,stroke-width:1.5px,color:#1F3B35
  classDef stop fill:#F2F3F5,stroke:#A7ACB4,stroke-width:1px,color:#555B63
  classDef done fill:#2F7D63,stroke:#2F7D63,color:#FFFFFF
  classDef link fill:#FFFFFF,stroke:#5B9A86,stroke-width:1.5px,stroke-dasharray:5 3,color:#1F3B35
```

| 단계 | 노드 | 입력 → 출력 | 분기·종료 | 담당 |
| --- | --- | --- | --- | --- |
| 시작·C2 | `start`, `lookup` | 학교·기간 → 급식 | 조회에 실패하면 부모가 이미 확인한 같은 학교·날짜·끼니만 사용 | R6 |
| C3 ⏸ | `request_photo` | 식단표 사진 | 첫 사진이 있으면 바로 검사 | R4·R6 |
| C4~C5 | `inspect_photo`, `unreadable` | 사진 → 칸별 초안 | 3장까지 읽지 못하면 보류 | R1·R6 |
| C6 ⏸ | `confirm` | 초안 → 부모가 확인한 급식 | 확인하지 않은 칸이나 잘린 부분이 있으면 저장하지 않음 | R2·R4 |
| C7 | `save` | 확인된 급식 → 저장 | 사진 경로는 저장 성공 뒤 원본 삭제를 시도하고, 실패한 사진 ID는 결과에 남김 | R6 |

알레르기 번호가 없는 메뉴와 부모가 수정하거나 새로 추가한 메뉴의 알레르기 값은 '미확인'으로 저장합니다.

홈 급식 카드는 저녁 승인 전후 모두 한국 날짜 기준 오늘 점심을 보여 줍니다. 카드를 누르면 선택한 아이의 같은 날짜 급식 탭이 열립니다. 이 변경을 반영한 빌드의 격리 앱 확인은 후속 항목입니다.

**Flutter 연동:** 부모는 급식 출처를 설정하고, NEIS 조회 또는 식단표 사진으로 등록을 시작해 칸과 잘린 범위를 확인합니다. 월 달력은 부모 확인을 거쳐 저장된 급식을 보여 줍니다. 시연 모드의 등록 체험은 팀 Mock이며 예시 식단표를 사용합니다.

**중복 등록 방지:** 새 요청 키로 보내도 같은 가구·출처에 동일 사진 또는 동일 NEIS 조회 기간의 진행 중 작업이 있으면 기존 작업 ID를 반환합니다. 현재 상태와 대기 질문은 해당 ID로 조회합니다.

## 7. 그래프 D — 월간 리포트

`aggregate` → `plan` → `verify` → `build_screen` 순서로, 부모를 기다리지 않고 끝까지 실행합니다.

| 단계 | 노드 | 입력 → 출력 | 담당 |
| --- | --- | --- | --- |
| D1 | `aggregate` | 한 달 기록 → 식품군·맛봄 집계(미확인 끼니 제외) | R3·R6 |
| D2 | `plan` | 집계 → 다음 달 메뉴 | R3 |
| D3 | `verify` | 메뉴 → 형식과 알레르기 상태 확인. 알레르기를 모르면 메뉴를 비우고 이유 표시 | R2·R3 |
| D4 | `build_screen` | '기록된 끼니 기준' 화면 데이터 | R2 |

부모가 아이와 월을 지정하면 Worker가 **가상 30일 데이터**로 리포트를 만들고, 생성된 결과는 목록과 상세 API에서 조회합니다. 결과에 `data_source: mock`과 집계 마지막 날을 담습니다. 완료 리포트는 다시 요청해도 집계 기준일을 유지하므로 시연에는 종료된 달을 사용합니다. 12/8 AWS 격리에서는 2026년 11월을 검증했습니다. Flutter에서 부모가 월간 리포트 생성을 요청하고 목록·상세를 조회하는 화면을 구현했습니다. 위 격리 실행은 API 검증이며, 앱 화면의 격리 실연동 확인은 별도입니다. 자동 발송과 결제는 후속 범위입니다.

## 8. 중단과 재개

```text
queued → running → waiting → resuming → running → done 또는 failed
                      └→ expired 또는 done(기한 경과 시 부분 기록 저장)
```

1. 부모 확인이 필요하면 질문과 상태를 저장하고 Worker 작업을 끝냅니다.
2. 서버는 요청자가 해당 가구에 속하는지 확인하고, 같은 요청을 이미 처리했으면 저장된 응답을 반환합니다. 새 응답은 작업 상태, 기한, 버전 순으로 확인한 뒤 응답 권한과 형식을 검사합니다.
3. 같은 대기 버전에서는 먼저 수락된 응답 하나로 Redis를 통해 Worker를 깨웁니다.
4. LangGraph가 저장된 지점부터 이어 갑니다.

앱은 작업 상태를 주기적으로 조회해 화면을 갱신합니다.

| 문제 상황 | 처리 |
| --- | --- |
| 수락된 요청과 같은 `Idempotency-Key`로 같은 입력을 다시 보냄 | 기한이 지났거나 작업이 끝났어도 처음 저장한 응답을 반환 |
| 같은 `Idempotency-Key`로 다른 입력을 보냄 | `409 IDEMPOTENCY_CONFLICT` |
| 새 응답을 보냈는데 작업이 `expired`이거나, `waiting` 상태에서 기한이 지남 | `409 DEADLINE_PASSED` |
| 완료(`done`)·실패(`failed`) 등 이미 대기를 벗어난 작업에 새 응답을 보냄(`expired` 제외) | `409 VERSION_CONFLICT`, 최신 작업 상태 조회 |
| 대기 중이고 기한이 남았지만 `expected_version`이 다름 | `409 VERSION_CONFLICT`, 최신 작업 상태 조회 |
| 구성원이 부모 확인에 답함 | 거절 |
| 큐 알림이 사라짐 | `queued`·`resuming` 작업을 다시 알리고 반복 재발행 시 경고를 기록 |
| 실행 중 Worker가 멈춤 | 종료를 확인한 뒤 저장 지점과 질문이 같을 때만 재개. 다르면 운영자가 확인 |

마지막 규칙은 실험으로 정했습니다. 저장 지점이 다음 질문으로 넘어간 상태에서 이전 응답을 다시 보내자, **옛 답이 새 질문의 답으로 들어갔습니다.** 그대로 두면 부모가 누르지 않은 승인이 처리될 수 있습니다.

운영자는 중단된 사진 저장·삭제를 미리 보고 대상 사진을 수동 회수할 수 있습니다. 식단표 삭제 실패를 자동으로 처리하는 경로는 구현 전입니다.

## 9. 검증 결과

모두 개발·시험 환경의 결과이며, 실제 가정에서 측정한 값이 아닙니다.

### 자동 검증

| 검증 | 결과 | 범위 |
| --- | --- | --- |
| 최신 회귀 검사 | 백엔드 2,797개 통과·2개 건너뜀(`9336831` CI 기록). R3 안전 평가 956건 위반 0건(작성자 로컬 보고) | 아래 12/10 결과와 시험 시점·평가셋이 다름 |
| 백엔드 전체 테스트 | 2,680개 통과, 2개 건너뜀 | 2026-12-10 로컬 실행 |
| 그래프·재개 테스트 분류별 집계 | 485개 통과 | 로컬 기록. A 175 · B 77 · C 25 · D 39 · 공통 169 |
| 알레르기·미확인 성분 승인 위반 | 0/765건 | 합성 메뉴, 개발 396건 · 시험 369건 |
| 정상 응답 재개 | 4/4건 | 임시 MySQL |
| Worker 재개 후 완료 | 4/4건 | 임시 MySQL, 테스트 프로세스 안의 Worker |
| 잘못된 응답·재전송 처리 | 4/4건 | 임시 MySQL |
| 재전송으로 생긴 중복 기록 | 0/3건 | 임시 MySQL |

월간 리포트 상태 계약 변경의 백엔드 검사와 Docker 스모크가 통과했습니다. 앞서 확인한 가구 저녁 이력, 급식 등록 재전송과 저장 조회, 장보기와 제휴 동의, 가상 월간 리포트 저장은 12/7 CI에 기록돼 있습니다. 발표용 내보내기는 미측정 항목과 실패 사례 단위를 표시합니다.

### AWS 격리 서버 (2026-12-07)

| 경로 | 후보 계산 | 승인 → 아이별 B | 맛봄 |
| --- | --- | --- | --- |
| 일반 도전 | 1회 | 2건, 따로 저장 | 응답 저장 |
| 오늘은 도전 쉬기 | 1회 | 2건, 따로 저장 | 질문 생략 |

합성 메뉴 1개와 가상 성분표를 썼고 사진 인식은 껐습니다. R6가 실행하고 R2가 결과를 대조했습니다.

### 앱 연결 (2026-12-07)

Android 에뮬레이터의 앱에서 AWS 격리 서버의 API와 Worker까지, 저녁 계획(A)부터 식후 기록(B)까지 두 경로를 실행했습니다.

| 경로 | 확인한 결과 | 확인 방법 |
| --- | --- | --- |
| 일반 도전 | 아이 두 명의 식사와 맛봄(예·아니요)을 따로 저장 | 격리 DB 조회 |
| 오늘은 도전 쉬기 | 아이별 식사 기록, 맛봄 질문 생략, 도전 채소 설정 유지 | 앱 화면 |

이 실행도 합성 메뉴와 가상 성분표를 썼고 사진 인식은 껐습니다.

### 추가 통합 검증 (2026-12-08)

| 경로 | 실행 환경 | 결과 |
| --- | --- | --- |
| A4a 대체 상품 → B | Flutter → AWS 격리 | Mock 상품을 승인한 뒤 아이별 식후 작업 2건 완료, 장보기 0건. 선택·승인 카드의 Mock 배지 문구는 Flutter 테스트 4개로 확인했습니다. |
| B 미응답 종료·기록 조회 | Flutter → AWS 격리 | B1 미확인과 기존 기록 보존, B2·B5 식사 확인 유지와 맛봄 미확인을 확인했습니다. 늦은 B2 응답의 `409 DEADLINE_PASSED` 뒤 자동 재조회, 아이별 달력과 주간 균형을 확인했습니다. B5 카드는 앱을 다시 열어 확인했습니다. |
| C 식단표 사진 등록 | Flutter → AWS 격리, T-M02 | 사진 등록과 부모 확인 뒤 2026년 8월 급식을 다시 조회했습니다. `saved_count`, `applied_count`, 조회 행이 모두 78이고 원본 정리 대기는 0이었습니다. 이 경로를 추가 시연에 포함할 수 있습니다. |
| D 가상 월간 리포트 | AWS 격리 API·Worker | 부모가 2026년 11월 리포트 생성 요청(`202`), Worker 완료 후 목록·상세 조회(`200`). `data_source: mock`, 월 마감 집계와 자동 발송 없음 확인. 이 실행의 검증 범위는 API입니다. Flutter 화면은 이후 구현했습니다. |

### 12/11 격리 앱 확인

| 경로 | 관찰 결과 | 제출·후속 범위 |
| --- | --- | --- |
| A7 대안 선택 | 합성 검수 가구에서 대체 메뉴가 장보기보다 먼저 표시됐습니다. 대체 메뉴 선택 → 새 재료 4개 확인 → A8 재검사 → A9 승인까지 통과했습니다. | 장보기만 남는 경우와 베타 카탈로그는 별도 조건입니다. |
| A4a 대체 상품 | 서버에서 제휴 표시 동의를 켠 가구로 Mock 도시락 1개 선택 → 성분 재확인 → 부모 승인 → 아이별 B1 카드 2개를 확인했습니다. 장보기 대상은 0건입니다. | Mock 배지는 선택 화면에서 확인했습니다. 이후 앱의 동의 설정 화면이 병합됐으며, 해당 화면을 거치는 실연동은 검증 중입니다. |
| B5 맛봄 미응답 | 식사 확인 뒤 맛봄 질문이 만료되자 원장에 `done/approved`, `meal_status=confirmed`, `tasted_knowingly=null`이 남았습니다. 도장판은 0/8이었습니다. 늦은 응답 뒤 앱이 최신 카드를 표시했고, R6가 종료 작업의 응답 계약을 `409 VERSION_CONFLICT`로 확인했습니다. | 부모는 같은 계획·아이·날짜의 새 정정 작업으로 답할 수 있습니다. |
| A0 사진 재고 | 우유·버터를 인식했지만 사진 경로의 시드 사전에 없어 재고로 연결되지 않았습니다. 직접 검색한 우유는 저장·재조회됐습니다. | 12/14 제출 시연에서 사진 재고 등록과 재고 기반 추천 정렬은 끕니다. 사진 후보 선택 → 부모 저장 → 목록 재조회는 베타 활성화 전 확인합니다. |

### 12/14 격리 앱 A6 확인

당시 운영과 같은 이미지(`b603614`)를 쓰는 AWS 격리 서버에서 A6 감독 AI만 켜고(A3·A7 끔), Android 에뮬레이터 앱으로 냉장고 사진을 올렸습니다. 사진은 직접 만든 합성 이미지이고, 새 저녁 작업마다 기기 날짜를 옮겼습니다.

| 시각 | 사진 조건 | A6 결정 | 결정 주체 |
| --- | --- | --- | --- |
| 16:10 | 필요한 재료를 그리지 않음(위치 힌트 없음, 추정) | 부모에게 질문 | 규칙(선택지 1개) |
| 16:19 | 생크림이 반쯤 가려짐 | 가운데 칸 다시 찍기 | 감독 AI(gpt-6.2-sol 2.5초, 규칙 판단과 같음) |
| 16:26 | 야채칸 시금치가 흐림 | 야채칸 다시 찍기 | 감독 AI(1.9초, 규칙 판단과 같음) |
| 16:34 | 시금치를 또렷하게 다시 찍음 | 마지막 묶음 질문(칵테일새우만 남음) | 규칙(합산 2회를 다 써 선택지 없음) |

- 경고와 오류는 없었고, 규칙으로 되돌아간 경우(`rule_fallback`)도 없었습니다. Vision 판독(`gpt-6-luna`) 4건은 순서대로 6.5초, 9.7초, 5.5초, 3.3초가 걸렸습니다.
- 한계: 4건뿐이고, 감독 AI가 규칙과 다르게 판단한 사례는 아직 없습니다. 실제 냉장고 사진과 모델 비교는 측정하지 않았습니다.

### 멀티 에이전트 실제 호출 비교 (로컬, 2026-12-10)

**아래는 R2 로컬 실행 결과이며, 격리 서버·앱 검증 결과가 아닙니다.** 로컬에서 실제 모델(`gpt-6.2-sol`, `gpt-6-luna`)을 불러 같은 사례를 모델별 3회씩 돌렸습니다. 고정 시험셋은 저장소의 R3 Tool 출력으로 만들었고, 시드 메뉴 10개를 **시험용으로만** `verified`로 올렸습니다(실제 검수 아님). 프롬프트는 시험셋을 보고 고치지 않았습니다. 격리 서버·앱에서의 비교는 12/18에 합니다(예정).

| 지점 · 시험셋 | gpt-6.2-sol | gpt-6-luna |
| --- | --- | --- |
| A3 고정 시험셋 15건 × 3회 | 맨 앞 변경 2/2/2, 감독이 다시 정렬 0, 3회 결과 동일 | 맨 앞 변경 3/2/2, 감독이 다시 정렬 4회(T11 2회는 주간 횟수 오판, 2회는 맨 앞이 이미 덜 먹은 식품군인데 요청) |
| 같은 시험셋, 비교값을 코드가 계산하도록 개선한 뒤 | 변화 없음 | 다시 정렬 0회, 목표 사례 T11 오판 2/3 → 0/3 |
| A7 고정 시험셋 14건 × 3회 | 맨 앞 변경 8/8/8, 장보기 맨 앞 0, 3회 중 다른 사례 1 | 맨 앞 변경 11/8/9, 장보기 맨 앞 3/1/1, 3회 중 다른 사례 6 |

- 세 비교 모두 규칙 위반 0건, 호출 1회 최대 7초 이내, A3 부모 대기 전체 최대 8.1초(예산 20초)입니다.
- 한계: 실제 R3 후보는 거의 단백질이고, 실제 급식 점심은 세 식품군을 모두 포함하는 날이 많아 식품군 점검이 순서를 가를 사례가 적습니다. 그래서 감독 판단의 차이는 합성 개발 사례로 따로 확인했습니다.
- 제안: 켠다면 모델은 `gpt-6.2-sol`(3회 결과 일관, 사실 오판 없음). A6 감독 AI는 12/14 격리 앱에서 실제 Vision 판독 결과로 2회 판단했습니다(9절 12/14 격리 앱 A6 확인). 모델 간 비교는 아직 측정 전입니다.

### 사진 인식 (R1·R6)

| 대상 | 결과 | 해석 |
| --- | --- | --- |
| 냉장고 사진 1장, 요청 2건 | 재료 9건 중 잘못 확정 0건 | 개발용 점검이며 성능 수치로 쓰지 않음 |
| 식단표 1종(고정 시험 T-M02), 78칸 · 밝기 0.9배 | 날짜·끼니 78/78, 메뉴명·순서 53/78 | 메뉴명은 부모 확인이 꼭 필요함 |
| 같은 식단표 · 밝기 조정 없음 | 날짜·끼니 78/78, 메뉴명·순서 52/78 | 첫 호출은 형식 검증 실패, 다시 호출한 응답의 점수 |
| 접시 | AWS 격리 서버에서 '판단 불가' 반환 확인 | 남은 양의 분류 정확도는 미측정 |

조건마다 성공한 응답이 1건이라 밝기의 효과는 판단하지 않습니다.

Vision 모델 호출의 사용 토큰·경과 시간·실패 종류를 기록하도록 계측을 추가했습니다. 아래 사진 인식 정확도 지표는 고정 시험셋 결과로 따로 확인합니다.

### 시나리오별 확인 (기획서 14쪽 표 5)

모든 항목을 자동 테스트로 확인했고, 실제 서버에서도 확인한 것은 따로 표시했습니다.

| 구분 | 상황 | 확인한 결과 | 대표 테스트 |
| --- | --- | --- | --- |
| 정상 | 통과한 후보가 있음 | 통과한 후보만 보여 줌 · **AWS 격리** | `test_ranking_is_called_once_and_one_candidate_is_offered` |
| 정상 | 없는 재료를 사기로 함 | '없음'을 유지한 채 재검사 | `test_shopping_goes_to_recheck_with_missing_ingredient_false` |
| 정상 | 아이가 알고 맛봄 | 부모 확인 뒤 기록 · **AWS 격리** | `test_full_path_with_photo_and_taste` |
| 경계 | 후보 0개 | 기다리지 않고 보류 | `test_no_candidate_holds_without_waiting` |
| 경계 | 사진 확인 대상 | 순위가 정한 대상(최대 6개)만 사진으로 요청 | `test_chosen_menu_asks_for_photo_of_ranked_targets_only` |
| 경계 | 양념 재료 | 사진 횟수를 쓰지 않고 질문 | `test_seasonings_are_asked_after_photo_without_using_the_budget` |
| 경계 | 양념과 6개를 넘는 일반 재료 | 양념만 묶음 대상으로 표시하고 일반 재료는 개별 확인 대상으로 구분(Tool·질문 데이터까지, 화면 동작은 별도) | `test_a2_manual_ingredients_mark_pantry_apart_from_photo_overflow`, `test_pantry_flag_reaches_the_question_screen` |
| 경계 | 재촬영 2회 사용 | 마지막 묶음 질문 1회 | `test_hint_retake_then_final_batch_question` |
| 경계 | 이 재료 없이 추천 | 없다고 단정하지 않고 대안 검색 | `test_without_keeps_presence_unknown_and_is_handed_to_r3` |
| 경계 | 대체 메뉴 선택 | 새로 필요한 재료만 질문 | `test_replacement_menu_asks_only_its_new_ingredient_without_photo` |
| 경계 | 안전한 대안 없음 | 보류 | `test_no_safe_menu_holds_without_waiting` |
| 경계 | 같은 승인을 다시 보냄 | 결과가 바뀌지 않음 | `test_resent_approval_after_done_changes_nothing` |
| 경계 | 식후 미확인 끼니 | 주간 균형 집계에서 제외 | `test_weekly_balance_uses_confirmed_lunch_and_confirmed_dinner` |
| 실패 | 성분을 모름 | 승인하지 않고 보류 | `test_unresolved_answer_holds_and_records_confirmer` |
| 실패 | 승인 직전 알레르기 추가 | 승인을 막고 식후 기록도 시작하지 않음 | `test_allergy_added_while_waiting_holds_the_plan_and_blocks_graph_b` |
| 실패 | 사진에 얼굴 | 저장·외부 전송 차단 | `test_face_rejection_never_reserves_or_uploads` |
| 실패 | 사진 인식 중단 | 재촬영 없이 바로 질문 | `test_vision_failure_after_retry_asks_the_parent_without_a_retake` |
| 실패 | NEIS 조회 실패 | 새로 저장하지 않고 종료 | `test_neis_fallback_does_not_write` |
| 실패 | 구성원이 승인 시도 | 거절, 부모는 그대로 승인 가능 | `test_member_cannot_approve_and_the_parent_still_can_at_the_same_version` |
| 실패 | 실행 중 Worker 중단 | 이전 답을 새 질문에 쓰지 않음 · **AWS 격리** | `test_checkpoint_past_the_answered_question_is_not_replayed` |

표 5의 승인 뒤 장보기·오븐 연결은 구현 범위 표(10절)를 참고합니다. 냉장고 상단 영상은 별도 개발 실험입니다(10절 후속 실험).

### 아직 측정하지 않은 지표

9절은 기술 지표를 다룹니다. 기획서 16쪽의 지표 가운데 남은 것은 다음과 같습니다.

| 지표 | 담당 | 현재 상태 |
| --- | --- | --- |
| 냉장고 재료 존재 F1, 재촬영 정밀도·재현율 | R1·R6·R5 | 고정 시험 사진 T-F01 선정. 고정 정답과 실행 조건을 맞춘 뒤 측정 |
| 사진 질문·수동 확인·최종 질문 횟수 | R1·R6·R5 | 측정 전 |
| 얼굴 차단 재현율 | R1·R6·R5 | 측정 전 |
| 식단표 칸·날짜 정확도 | R1·R6·R5 | 1종(T-M02) 채점 완료, 5~10종 확대 평가 전 |
| 접시 자르기 위치 | R1·R6 | T-P01 고정 시험 1건 포함 확정. 판단 보류 일치와 달력용 자르기 유무·IoU 평가 대상. 네 상태 분류 정확도는 미측정 |
| 단골 설정 30초, 7일 기록률, 메뉴 확정 시간 비교, 사업성 관찰 | R5 | 사용성·고객 관찰로 별도 관리 |
| 영상과 사진 비교 | R1·R6 | 반입 장면 개발 영상 9개로 프레임·영상 방식 비교. 반출과 고정 시험셋 정확도는 미측정 |

개발에 쓴 사진은 시험에서 빼고, 개선 전후를 같은 시험셋으로 비교합니다. 측정한 결과는 최종 발표자료에 싣습니다. 접시의 남은 양은 3절의 이유로 정확도를 재지 않았습니다.

### 문제 발견과 개선

| 발견한 문제 | 개선 전 | 개선 후 | 확인 |
| --- | --- | --- | --- |
| 사진 인식이 멈춰도 재촬영 요청 | 사진 3장을 낸 뒤 질문 | 사진 1장 뒤 바로 질문 | 로컬 격리 실행 |
| 실행 중 Worker가 멈추면 작업도 멈춤 | 회수 방법 없음 | 안전한 지점에서만 재개 | AWS 격리 |
| 식사를 답하고 나가면 기록이 사라짐 | 기한 뒤 만료 | 식사는 기록, 맛봄은 미확인 | 자동 테스트 |
| 기한이 지나면 고칠 수 없음 | 정정 불가 | 부모가 다시 기록 | 임시 MySQL |
| 감독 AI가 주간 식품군 횟수를 잘못 읽음 | A3 T11에서 `luna` 다시 정렬 2/3 | 비교값을 코드가 계산해 넘김, 0/3 | 로컬 실제 호출 |
| 감독 AI가 장보기를 맨 앞에 추천 | A7 개발 사례 E01에서 장보기 맨 앞(`sol` 3/3) | 대체 메뉴 먼저(PM 결정), 장보기는 맨 앞 0건(장보기만 남는 사례 제외) | 로컬 실제 호출 |

## 10. 구현 범위

| 구분 | 내용 |
| --- | --- |
| **구현·검증** | 앱의 A→B 일반 도전·쉬기, A4a 승인과 아이별 식후 기록, 접시 달력·주간 균형·미응답 종료, C 식단표 사진 등록·조회. D 가상 리포트 API 및 Flutter 화면 구현(앱 격리 검증 별도), 사진 인식 3종, 중단·재개와 중복 방지, 작업 회수, 저녁 이력 반영, 도전 채소 카카오톡 공유 카드 앱 연동 |
| **구현, 기본값 끔** | 감독 AI A6, A3 계획 정렬 → 감독 검토 → 1회 다시 정렬, A7 감독·계획·장보기 의견 조율. 12/14 제출 시연의 흐름은 A6까지입니다. **A6 감독 AI는 기본값을 끄고 12/14 제출 시연(운영 서버)에서만 켭니다. A3·A7은 제출 시연에서 끕니다**(PM 결정). 운영 재배포 및 A6 감독 AI 활성화 완료. 서버에서 합성 입력으로 실제 모델 호출, 격리 앱에서 A6 재촬영·질문 흐름 확인(9절). 운영 API에 연결한 팀 시험 앱에서 후보 3개 표시 확인. 운영 앱 A5→A6 추가 검증 예정. A3·A7은 12/18 격리 비교와 안전 검증 결과를 본 뒤 12/19 리허설에서 켤지 정합니다(예정) |
| **격리 앱 추가 검증** | 월간 리포트 Flutter 화면의 격리 실연동, 홈 급식 카드 변경을 반영한 빌드의 급식 탭 이동, Vision을 켠 A→B 통합 시연 |
| **서버 API 구현 완료·앱 연결 전** | 가상 오븐 팀 Mock API, 장보기 목록·구매 상태·제휴 시연 링크, 도전 채소 자유 입력 접수 및 검수 결과 API |
| **서버·베타 운영 보완** | 가구·초대 API 응답 계약, 재고 스캔 시작 시 서비스 동의 확인, 베타 참가 가구 삭제 도구. Flutter 정적 분석과 테스트를 CI에 추가 |
| **구현 전** | 실제 제휴 상품·장보기 연동, 실제 오븐 예열, 식단표 사진 삭제 실패의 자동 재시도 |
| **시연용 대역** | 합성 메뉴 C001, 가상 성분표, 가상 대체 상품, 가상 30일 기록, 오븐·장보기 제휴 Mock |
| **목표 정책** | 그래프 A의 점수 정렬 적용·부모 새로고침(33~34쪽), 승인 대기 중 조건이 바뀌면 알리고 다시 확인받기(32쪽). 점수 계산 Tool은 추가했으며 그래프 적용은 제출 이후 예정 |
| **냉장고 영상 실험** | 촬영한 영상에서 재료와 반입·반출 방향을 판독해 재고 변경안을 만드는 로컬 도구를 구현했습니다. 반입 개발 영상 9개로 확인했으며 반출 정확도와 앱·재고 연동은 후속 검증 범위입니다. |
| **운영 최종 승인 준비** | 부모가 실제 제품을 특정하고 원재료·알레르기 표시를 확인한 뒤 기존 규칙으로 재검사하는 방식으로 결정했습니다. 제품을 특정하거나 표시를 확인할 수 없으면 대안을 안내하고, 대안이 없으면 보류합니다. 제품 표시 확인 경로의 구현과 운영 앱 검증이 남아 있습니다. |

## 부록. 근거 자료

코드와 검증 기록은 팀 저장소에 있습니다. 이 문서는 2026년 12월 14일 main 브랜치(`c466015`, #402 병합) 기준입니다. 각 검증 결과는 해당 실행 당시의 환경과 빌드를 기준으로 기록했습니다. 저장소: https://github.com/lgaxschool-main-project-team1/fridge-planner

| 항목 | 근거 (PR·이슈) |
| --- | --- |
| 감독·계획 AI 스위치와 제출 시연 범위 | [#328](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/328) · [#338](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/338) · [#365](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/365) |
| A6 감독 AI와 요청 구성 | [#334](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/334) · [fridge_supervisor.py](https://github.com/lgaxschool-main-project-team1/fridge-planner/blob/9336831/backend/app/graphs/fridge_supervisor.py#L152-L180) |
| A3 후보 순서, 비교값 코드 계산 | [#356](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/356) · [#358](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/358) · [#359](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/359) |
| A7 대안 조율, 대체 메뉴 먼저 | [#343](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/343) · [#361](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/361) · [#363](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/363) |
| 시스템 아키텍처 | [구성도 추가 #397](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/397) |
| 제휴 상품 표시 동의·베타 운영 준비 | [#387](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/387) · [#390](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/390) |
| 12/14 운영·격리 앱 확인 및 제품 표시 승인 기준 | [#395 PM 확인](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/395#issuecomment-7692343804) · [#118 A6 로그](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/118#issuecomment-7691216087) · [#399](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/399) · [#400](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/400) |
| 추천 후보 구분과 시험 조건 | [#392](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/392) · [#385](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/385) |
| 장보기·오븐, 앱 연결 시점 | [#297](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/297) · [#294](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/294) · [#124](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/124) |
| 저녁 이력 반영 | [#287](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/287) |
| 식후 기록·만료 카드·도전 채소 공유 | [#303](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/303) · [#319](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/319) |
| 급식 등록, 홈 급식 카드, 중복 방지 | [#269](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/269) · [#384](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/384) · [#298](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/298) |
| 월간 리포트 | [#311](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/311) · [#317](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/317) · [#103](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/103) |
| 작업 재발행·사진 회수 | [#299](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/299) |
| 격리 서버·앱 검증 기록 | [#119](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/119) · [#124](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/124) · [#125](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/125) · [#116](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/116) |
| 사진 인식 채점·호출 계측 | [#97](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/97) · [#302](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/302) |
| 냉장고 영상 실험 | [프레임 실험 #291](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/291) · [영상 판독 #337](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/337) |
