# 유치원·어린이집 식단표 Vision 프롬프트·출력 계약 초안

2단계 팀 검토용. 정상·경계·실패 예시는 합성 정답이다.

## 입력과 프롬프트

입력은 R6 품질 검사를 통과한 기관 식단표 사진 한 장이다. 촬영 시점은 표의 연·월을 채우는 근거로 사용하지 않는다.

> 표에 보이는 연·월과 날짜 × 끼니 × 메뉴를 전사해 출력 계약의 `period`, `cells`, `image_issues`를 담은 JSON 객체 하나로 반환한다. 날짜는 원래 연결된 행·열을 기준으로 읽고, 오전간식·오후간식 같은 끼니 라벨을 유지한다. 읽을 수 없는 값은 추측하지 말고 `null`과 사유를 남긴다. 메뉴가 명시적으로 비어 있는 칸은 판독 불가와 구분한다. 각 메뉴를 `{name, allergy_marking_raw}`로 반환한다. 연결이 명확한 알레르기 표기만 해당 메뉴에 원문으로 기록하고, 누락·판독 불가·연결 불명은 `null`로 둔다. 병합 칸은 범위와 날짜·끼니 관계가 명확할 때만 해당 조합에 연결한다. 연결이 모호하면 `needs_review`와 해당 사유를 남긴다. 메뉴명에서 재료·알레르기·섭취 여부를 추론하지 않는다. 식단표가 아닌 입력은 `not_target`으로 반환한다.

## 출력 계약

| 필드 | 규칙 |
|---|---|
| `period` | `{year,month}`. 명확한 단일 적용 연·월만 정수로 반환한다. 불명확하거나 여러 달에 걸쳐 단일 월을 지정할 수 없으면 해당 값을 `null`로 두고 `period_unknown`을 반환한다. 다월 표의 날짜 확정은 부모 확인으로 넘긴다. |
| `cells[]` | 판독 위치마다 `cell_id`, `region`, `day`, `meal_label`, `menus`, `status`, `reason_codes`. `region`은 위치 설명, `day`는 보이는 일자 1~31 또는 `null`, `meal_label`은 원문 또는 `null`. `menus`는 메뉴별 `{name, allergy_marking_raw}` 객체 배열이다. 알레르기 원문 미확인은 각 메뉴의 `null`로 둔다. 명시적 공란은 `[]`, 메뉴 전체를 읽을 수 없으면 `null`. 일부만 읽힌 경우 읽힌 항목을 보존하고 `needs_review`로 둔다. |
| 셀 `status` | `read`는 일자·끼니·메뉴가 판독되었거나 명시적 공란이며 `reason_codes: []`. `needs_review`는 누락 또는 일부 판독으로 사유가 필요하다. 셀 사유는 `small_text`, `cropped`, `blur`, `glare`, `date_unclear`, `meal_unclear`, `cell_unreadable`. 알레르기 표시 원문 미확인은 `null`이며 안전 확인과 별도로 처리한다. |
| `image_issues[]` | `{reason_code,region}`. 허용 코드는 `period_unknown`, `cropped`, `small_text`, `blur`, `glare`, `not_target`. `not_target`은 단독 이슈, 연·월 `null`, 빈 셀 배열로 반환한다. 잘려서 날짜나 셀의 위치를 확인할 수 없으면 해당 셀은 생성하지 않고 사진 수준 `cropped` 이슈에 잘린 영역을 남긴다. 이 영역은 부모 확인이 필요한 미확인 범위다. |

## JSON 정답 예시

정상 M01 · 기간과 날짜·끼니·메뉴가 읽힌다.

```json
{"period":{"year":2026,"month":11},"cells":[{"cell_id":"c1","region":"18일 점심 칸","day":18,"meal_label":"점심","menus":[{"name":"쌀밥","allergy_marking_raw":null},{"name":"두부조림","allergy_marking_raw":"⑤⑥"}],"status":"read","reason_codes":[]}],"image_issues":[]}
```

경계 M02 · 기간은 명확하고 한 셀의 메뉴 글자만 작다.

```json
{"period":{"year":2026,"month":11},"cells":[{"cell_id":"c1","region":"18일 오후간식 칸","day":18,"meal_label":"오후간식","menus":null,"status":"needs_review","reason_codes":["small_text"]}],"image_issues":[]}
```

경계 M03 · 연·월이 보이지 않지만 날짜와 메뉴는 읽힌다.

```json
{"period":{"year":null,"month":null},"cells":[{"cell_id":"c1","region":"18일 점심 칸","day":18,"meal_label":"점심","menus":[{"name":"쌀밥","allergy_marking_raw":null}],"status":"read","reason_codes":[]}],"image_issues":[{"reason_code":"period_unknown","region":null}]}
```

실패 M04 · 식단표가 없는 일반 공지 사진이다.

```json
{"period":{"year":null,"month":null},"cells":[],"image_issues":[{"reason_code":"not_target","region":null}]}
```

경계 M05 · 표 아래쪽이 잘려 일부 날짜와 메뉴를 확인할 수 없다. 보이는 셀을 반환하고, 아래쪽 범위는 R2에서 보완을 요청한다.

```json
{"period":{"year":2026,"month":11},"cells":[{"cell_id":"c1","region":"18일 점심 칸","day":18,"meal_label":"점심","menus":[{"name":"쌀밥","allergy_marking_raw":null}],"status":"read","reason_codes":[]}],"image_issues":[{"reason_code":"cropped","region":"표 하단"}]}
```


## 연동과 평가

- **R2** · 읽은 값을 먼저 보여주고, 기간이나 확인 필요한 셀을 지정해 수정받는다. 글자가 작을 때 해당 영역 재촬영을 요청할 수 있다. 사진 수준 `cropped`로 날짜·끼니·메뉴 범위가 누락되면, 해당 영역을 다시 촬영하거나 부모가 날짜·끼니·메뉴를 직접 입력해 보완한다. 보완한 내용을 부모가 확인할 때까지 해당 범위는 미확인으로 유지하고 식단표 확인을 완료하지 않는다. 메뉴가 없다고 부모가 명시적으로 확인한 칸은 빈 배열로 저장할 수 있다. 재촬영 결과와 기존 셀을 합칠 때 부모 확인값을 보존한다.
- **R2 연동 제안** · 부모가 확정한 연·월·일과 끼니 라벨을 [작업 상태 계약](../contracts/state.md)의 날짜·끼니 값으로 변환한다(예: 점심 → lunch). 메뉴별 원문 번호는 숫자 목록으로 변환하고, 번호가 없거나 파싱이 불명확하면 allergy_numbers: null로 전달한다. 구체적인 변환 담당은 R1·R2·R3 합의가 필요하다.
- **R6** · 고유 셀 ID, 기간·일자 범위, 셀 상태와 사유, 대상 외 응답의 빈 배열을 검증한다. 잘려서 누락된 범위를 포함한 부모 확인·수정이 완료되면 확정 데이터를 저장하고, 원본 삭제 결과를 기록한다. 초등 급식 NEIS는 별도 경로다.
- **R5** · 기관 양식 5~10종을 확보하고 연·월, 날짜–끼니 연결, 메뉴 원문, 공란·판독 불가, 오류 위치를 라벨링한다. 날짜 정확도와 셀 정확도는 부모 수정 전 모델 출력으로 측정한다.
