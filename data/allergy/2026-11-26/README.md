# 알레르기 수집 자료 — 검토 상태와 사용 제한

2026-11-26 PR #52의 R3·R6·CodeRabbit 리뷰 반영. 자료 수집·정규화와 서비스 구현·사용 승인은 다릅니다.

## 확정: 이번 데이터 수정

- SFIC 원본 `sfic_raw.json` 2,682행은 그대로 보존했습니다. 정규화 JSON에서 헤더 2행(1366, 25)과 테스트 6행(1454, 1420, 1370, 113, 79, 29)을 제외하여 **2,674행**입니다. 헤더만 제외한 2,680행과 구분합니다. 상품명이 null인 정상 식품은 유지합니다. 폴더 이름의 2682는 원본 수집 건수입니다.
- `source_flagged_allergens`는 원본 cdNNYn 양성 플래그만 반영합니다. 원문 번호와 불일치하는 36행을 이 배열로 덮어쓰지 않았습니다. **이 필드만으로 판정하면 안 됩니다.**
- `allergy_numbers`는 원문 괄호 앞 번호의 파싱 결과입니다. 빈 원문·번호를 파싱하지 못한 원문은 `null`입니다. `null`·빈 배열·빈 문자열은 알레르기 없음의 근거가 아닙니다. 원문 `allergy_text`는 보존합니다.
- `unknown_components`는 의미 미확인 양성 코드를 `sfic:cd20`처럼 출처와 함께 보존합니다. cd20·cd22·cd24의 의미를 추측하지 않습니다.
- `ingredient_allergen_evidence`는 원재료에서 **직접 확인한 리뷰 사례 4행만** 기록합니다. 2075·734의 `호두`→`walnut`, 2366·1025의 `젤라틴(돼지)`→`pork`. 출처 필드·원문 발췌를 함께 두며 원본 플래그는 변경하지 않습니다. 나머지 원재료를 전수 판정한 결과가 아닙니다. 빈 근거 배열은 안전을 뜻하지 않습니다.
- 원본 번호·플래그의 합집합뿐 아니라 **원재료 근거의 등록 알레르기 일치도 제외 판정에 전달**해야 합니다. 알레르기 원문이 null이어도 확인된 원재료 일치를 누락하면 안 됩니다. 원재료 미확인·불명확은 부모 확인 대상입니다.
- `product_id`는 `sfic:{source_record_id}`입니다. `label_hash`는 원문 알레르기·원재료·양성 원본 플래그의 정렬 JSON에 대한 SHA-256입니다(생성 스크립트 참조). 데이터 스냅샷 필드이며 운영 R6 해시 계약·확인 기록 연동 완료를 뜻하지 않습니다.
- 01의 출처·검증 메타데이터에서 푸드QR **미수집** 표현을 **이 HTML에 미수록·02에 별도 수집**으로 고쳤습니다. `handling_rules.json`도 확정 안전 원칙과 설계 제안을 구분했습니다.

재생성: 저장소 루트에서 `python tools/allergy-data/rebuild_review_data.py`.
검증: `python -m unittest discover -s tools/allergy-data -p "test_*.py"`.

## 사용 제한·알려진 문제

- **SFIC 이용 허락 미확인:** 서비스 적용·발표 제품표·추가 재배포를 보류합니다. HTML의 제품 검색표도 제거했습니다. 기존 Git 이력에 이미 들어간 원본·정규화 자료는 검토용 보관 상태이며, 보관 자체의 허용 여부도 확인 필요합니다. 이 README는 허락을 대신하지 않습니다. 이력 정리·보관처 변경은 팀 결정 후 진행합니다.
- 출처 ID가 다른 내용 중복 행은 삭제하지 않았습니다. 평가셋은 내용 군집 단위로 분리하고, 행 수를 고유 제품 수로 보고하지 않습니다.
- 실제 포장지·최신 법령 별표·부칙 대조, 원재료 전수 구조화, 혼입 정보 구조화는 미완료입니다. 제품명만으로 성분을 추론하지 않습니다.
- 푸드QR은 `02_식약처_푸드QR/`의 엑셀·ZIP에 별도 보존합니다. 제품 2,737행·7종 API 64,955레코드이며, 알레르기 미연결 521행은 **미확인**입니다. 이번 변경에서 엑셀·ZIP은 수정하지 않았습니다.

## PM 결정: 2026-11-26

사용자 최지훈 결정: **A8에서 필요할 때 제품을 선택**, **등록 알레르기와 겹치는 혼입 우려는 부모 확인**.

1. 가구의 해당 재료 제품이 지정되지 않으면 A8에서 제품 선택·실제 표시 확인을 요청합니다. 미선택은 `label_unchecked`로 보류하고 자동 승인하지 않습니다. 단골 설정에 제품 등록을 필수로 추가하지 않습니다.
2. 혼입 우려는 실제 함유와 별도 표시합니다. 해당 알레르기의 혼입 우려를 부모에게 명시하고 확인 근거를 기록한 뒤 재검사합니다. 미확인·무응답은 보류하며 자동 통과하지 않습니다. **확인된 실제 함유(`allergen_hit`)는 부모 확인으로 해제할 수 없습니다.** 혼입 확인 UI·응답 필드는 R2·R3·R6 계약 합의 전이며 구현 완료가 아닙니다.

## R3·R6 협의 기록: 구현 계약 확인 필요

근거: [R3 질문](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/52#issuecomment-7184198443), [R6 답변](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/52#issuecomment-7184276794).

- R6는 원문·파싱 값·출처를 전달하고 R3는 원문 번호·플래그·원재료 근거를 대조해 `issues`와 `needs_confirmation`을 분류합니다. 현재 앱 구현을 바꾸지는 않았습니다.
- R6 제안 필드: `ingredient_id`, `product_id`, `label_version`, `label_hash`, `source_id`, `source_record_id`, `retrieved_on`, `allergy_numbers`, `allergy_text`, `flagged_allergens`, `unknown_components`, `ingredients_text`, `cross_contact_status`. 원재료 근거도 전달 대상에 포함해야 합니다.
- SFIC `label_version=null`; 푸드QR `product_id=foodqr:{ELB_MNG_NO}`, `label_version=VER_NO` 및 유효기간. 부모 확인을 `product_id + label_hash`에 묶는 안은 운영 해시 직렬화·증빙 검증까지 R6와 합의해야 합니다. 제품·성분 변경 시 이전 확인을 재사용하지 않습니다.
- SFIC 이용 허락과 계약 합의 전에는 `load_label_context`를 Mock으로 연결합니다. 본 JSON은 운영 안전 판정기로 연결되지 않았습니다.
