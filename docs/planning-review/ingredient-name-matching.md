# 냉장고 Vision 재료명 매칭 기준

R3 초안(2026-12-10), 팀 확인 전. 코드·데이터는 아직 바꾸지 않음.

## 1. 지금 상태 (확정)

| 항목 | 확인한 내용 | 근거 |
| --- | --- | --- |
| 시드 사전 | 129개. 공통 필드는 `ingredient_id`, `name`, `allergens`, `processed`, `food_group`, `note`다. 일부에 `challenge`, `label_check_allergens`가 있다. | `backend/app/planning/data/ingredients.json` |
| 가져온 사전 | 1,287개. 모두 `fs_*` ID를 쓰며 `food_group: "미확인"`, `allergens_reviewed: false`다. | `backend/app/planning/data/foodsafety_ingredients.json` |
| 이름·별칭 조회 | `Catalog.id_for_name`은 기존 ID를 받거나 정확한 `name`의 첫 일치 ID를 반환한다. 두 사전에 `aliases` 필드가 없고, 이 함수에는 A0 후보명 정규화·별칭 조회·복수 ID 반환이 없다. | `backend/app/planning/catalog.py`의 `id_for_name`, 두 사전, `docs/planning-review/stock-first-recommendation-proposal.md` 9절 |
| 기존 별칭 | `_ALIASES`는 알레르기 코드 정규화에 쓰인다. `member_alias`는 A8 알레르기 미확인 항목의 구성원 별칭이다. `menu_list`의 텍스트 검색은 메뉴명 부분 일치다. | `backend/app/planning/allergens.py`의 `_ALIASES`·`normalize`, `backend/app/planning/menu_tools.py`의 `recheck_plan`·`menu_list` |
| Vision·추천 계약 | 기존 A5~A6은 요청 재료 ID별 `confirmed / uncertain / not_seen`을 사용한다. A2~A3의 `stock`은 `[{ingredient_id, present}]`이며 `present`는 `true`, `false`, `null`을 받는다. 같은 ID가 두 번 들어가면 오류다. R5 합의에 따라 A0는 기본값을 끄고, 12/14 제출 시연은 A6까지 진행할 예정이다. | `docs/contracts/fridge_vision.md` 1·4절, `docs/contracts/planning_tools.md` A2~A3 행, `docs/planning-review/stock-first-recommendation-proposal.md` 8절 |

## 2. 매칭 단계 (제안)

서버가 검증된 Vision JSON에서 후보명을 받아 아래 순서로 조회한다. 후보명·사전명·검수된 별칭에 같은 정규화를 적용한다. 매칭에는 LLM, 유사도·편집 거리, 부분 일치, 오타 추정을 사용하지 않는다. 서버 대조와 부모 확인의 근거는 `docs/planning-review/stock-first-recommendation-proposal.md` 8·9절이다.

| 순서 | 처리 |
| --- | --- |
| 1. 정규화 | 전각·반각 표기를 통일하고 앞뒤 공백을 제거한다. 연속된 내부 공백은 한 칸으로 줄인다. 단어 사이 공백·괄호·제품 설명은 유지한다. |
| 2. 정식명 | 정규화한 `name` 전체와 일치하는 ID를 찾는다. |
| 3. 별칭 | 정식명 일치가 없으면 검수된 별칭 전체와 일치하는 ID를 찾는다. 정식명 일치가 있어도 동일 키의 별칭이 다른 ID를 가리키면 두 쪽의 ID를 모두 후보에 넣는다. |
| 4. 결과 | ID가 하나면 부모 확인 후보로 표시한다. 여러 ID가 일치하면 자동 선택 없이 정식명과 함께 후보를 보여 주고 부모가 직접 고른다. ID가 없으면 원래 이름과 함께 **사전에 없는 재료**로 표시하고 `stock`에서 뺀다. |
| 5. 병합 | 여러 사진·후보명이 같은 ID로 결정되면 부모 확인 목록과 `stock`에 ID당 한 행만 둔다. 서로 다른 ID는 각각 확인한다. |

## 3. 별칭 데이터 (제안)

- `backend/app/planning/data/reviews/ingredient_aliases.json`에 검수된 별칭과 대상 시드 ID를 둔다. 시드 원본과 별칭 변경 이력을 각각 검토할 수 있다.
- AI는 별칭 후보를 제안할 수 있다. 사람 검수자가 별칭마다 뜻, 대상 ID, 알레르기 집합, 정규화 충돌을 대조하고 승인한 항목만 사용한다. 이름이 가리키는 재료와 대상 ID의 `allergens` 집합이 다르거나 성분 범위가 불명확하면 등록을 보류한다. 제품별 `label_check_allergens` 요건을 유지한다. 근거는 `docs/planning-review/menu-review-policy.md`의 팀 데이터 검수와 `CLAUDE.md`의 알레르기 원칙이다.
- 아래 별칭은 검수 제안이다. 정식명·ID·`allergens` 값은 `backend/app/planning/data/ingredients.json`에서 확인했다.

| 별칭 후보 | 시드 정식명 | 대상 `ingredient_id` | 사전 `allergens` |
| --- | --- | --- | --- |
| 계란 | 달걀 | `egg` | `["알류"]` |
| 양송이 | 양송이버섯 | `button_mushroom` | `[]` |
| 팽이 버섯 | 팽이버섯 | `enoki` | `[]` |
| 샐러리 | 셀러리 | `celery` | `[]` |
| 컬리플라워 | 콜리플라워 | `cauliflower` | `[]` |
| 마늘쫑 | 마늘종 | `garlic_scape` | `[]` |
| 로메인 상추 | 로메인 | `romaine` | `[]` |

## 4. 첫 적용 범위와 포장품 (제안)

- **시드 129개부터 적용한다.** `fs_*`에는 미검수 알레르기와 미확인 식품군이 있다. 3절 별칭 후보 중 `계란`·`양송이`·`샐러리`·`컬리플라워`는 가져온 사전의 정식명과 같아, `fs_*`까지 대조하면 복수 일치가 된다. `fs_*`를 포함하기 전에 재료·알레르기·식품군과 이름 충돌을 검수한다. 근거는 두 재료 사전과 `docs/planning-review/menu-review-policy.md`의 팀 데이터 검수 기준이다.
- 포장·가공품은 식별 가능한 일반 재료 ID에 연결한다. `두부`는 `tofu`에, 일반 재료 `대파`는 `green_onion`에 정확히 일치한다. 일반명 `우유`는 가져온 사전의 `fs_153ff43ea0`에만 있어 시드 기준에서는 **사전에 없는 재료**다. 브랜드명이나 내용물이 보이지 않는 포장만으로 재료명·성분을 추정하지 않는다. 근거는 두 재료 사전과 `docs/planning-review/stock-first-recommendation-proposal.md` 9절이다.
- 사진과 부모 확인으로 재료의 존재 여부만 기록한다. 사진으로 수량·잔량·신선도·소비기한·섭취 안전을 판단하지 않는다. 실제 제품 선택·성분표·혼입 우려 확인은 A8에서 하고 현재 `product_id`와 `label_hash`가 모두 같을 때만 기존 확인을 재사용한다. 근거는 `docs/planning-review/프로젝트_기획서_1호선_원잇.pdf` 10·13·21~22쪽, `docs/contracts/state.md` 11절, `CLAUDE.md`의 사진·알레르기 데이터 원칙이다.

## 5. 부모 확인과 stock 전달 (제안)

| 상황 | 처리 |
| --- | --- |
| ID 확정 후 부모가 ‘있어요’ 확인 | `present: true`를 전달한다. 달걀 확인 예시는 `rank_menus(conditions, stock=[{"ingredient_id": "egg", "present": true}])`다. |
| `uncertain`, 안 보임, 부모 미응답·보류 | 미확인으로 유지한다. ID가 있으면 `present: null`을 쓰거나 행을 생략한다. ID가 없으면 행을 생략한다. Vision `confirmed`도 A0에서는 부모 확인이 있어야 `true`가 된다. |
| 부모가 ‘없어요’ 명시 | `false`는 부모가 부재를 확인한 경우에만 쓸 수 있다. 안 보임·미매칭·미응답은 미확인으로 유지한다. |

재고는 A2~A3 안전 필터를 통과한 메뉴의 추천에만 반영한다. 알레르기 모름·성분 미확인은 승인 전 확인 대상으로 남긴다. 근거는 `docs/planning-review/stock-first-recommendation-proposal.md` 5·8·9절, `docs/contracts/planning_tools.md` A2~A3 행, `CLAUDE.md`의 알레르기 원칙이다.

## 6. 평가 (제안)

- 사람이 후보명 목록에 정답 ID, 복수 후보 ID 집합 또는 미매칭을 표시한다. 정식명, 별칭, 공백·문자 폭 차이, 복수 일치, 시드 외 재료, 포장품을 포함한다. 개발셋에서 규칙·별칭을 조정하고 별도로 고정한 시험셋에서 개선 전후를 비교한다. 근거는 `docs/05_평가기준.md` 1-1·4절이다.
- 부모 확인 전 단일 ID 반환을 채점한다. **정밀도**는 단일 ID 반환 건 중 정답 ID와 일치한 비율이다. **재현율**은 정답 ID가 하나인 전체 건 중 그 ID를 반환한 비율이다. 복수 후보와 미매칭은 분기와 후보 집합이 정답과 일치한 건수를 별도로 센다.
- 정답 ID 또는 잘못 반환한 ID에 사전 알레르기 항목이 있는 **오매칭은 0건**이어야 한다. 제품별 확인 누락, 부모 확인 없는 `true`, 중복 ID, 미확인의 `false` 전환도 점검한다.

## 7. 열린 질문 (확인 필요)

| 담당 | 제안 요청 |
| --- | --- |
| R1 최예서 | A0 Vision 후보명 형식과 포장·복합 재료의 이름을 출력하는 기준을 제안해 주세요. |
| R6 김현진 | 서버에서 사전 조회를 실행할 위치와 시드·별칭 버전을 함께 적용하는 방식을 제안해 주세요. |
| R2 박서현 | 원래 후보명, 후보 ID, Vision 상태, 부모 선택·확인 응답을 담는 중단·재개 페이로드를 제안해 주세요. |
| R4 손동현 | 부모가 복수 후보에서 재료를 고르고 미매칭·미확인 항목을 건너뛸 수 있는 화면과 문구를 제안해 주세요. |

## 8. 받은 제안

### R6 현진님: 조회 위치와 버전 관리 (2026-12-10, #352 리뷰)

- **함수:** `app/planning/catalog.py`에 ID 목록을 돌려주는 `match_ingredient_name(name) -> list[str]`을 새로 둡니다. 기존 `id_for_name`은 첫 일치 하나만 돌려주고 다른 곳에서 이미 쓰므로 동작을 바꾸지 않습니다.
- **Worker:** `OpenCV 품질 → 얼굴 검사 → Vision → JSON 검증` 바로 뒤, 부모 확인 질문을 만들기 전에 Worker Tool(`DinnerPlanTools`)이 호출합니다. 카탈로그는 이미 `load_catalog()`로 읽은 객체를 씁니다.
- **API:** 재고 등록 화면의 재료 검색(#349)은 부분 일치가 필요하므로 정규화 함수만 공유하고, 매칭 함수는 Vision 경로에서만 씁니다.
- **버전:** 시드·별칭 파일은 Docker 이미지에 포함해 API와 Worker가 같은 커밋을 씁니다. `ingredient_aliases.json`에 `version`을 두고, 매칭 결과와 함께 `catalog_version`(시드·별칭 파일 내용 해시 앞 12자)을 체크포인트와 Worker 로그에 남깁니다.
- **재개:** 부모 확인을 기다리는 동안 배포로 버전이 바뀌어도 다시 매칭하지 않고 저장된 후보 ID로 재개합니다. 부모가 고른 ID는 승인 전 A8 재검사에서 현재 사전 기준으로 다시 확인합니다.

**R3 확인:** 3절의 별칭 파일 위치와 맞고, 미확인을 `false`로 바꾸지 않는 5절 규칙과도 맞습니다. 구현을 언제 할지는 A0 기본값이 꺼져 있고 12/14 시연이 A6까지이므로 R5 확인이 필요합니다.
