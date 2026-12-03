입력은 R6 품질 검사를 통과한 기관 식단표 사진 한 장이다. 촬영 시점은 표의 연·월을 채우는 근거로 사용하지 않는다.

> 표에 보이는 연·월과 날짜 × 끼니 × 메뉴를 전사해 출력 계약의 `period`, `cells`, `image_issues`를 담은 JSON 객체 하나로 반환한다. 날짜는 원래 연결된 행·열을 기준으로 읽고, 오전간식·오후간식 같은 끼니 라벨을 유지한다. 읽을 수 없는 값은 추측하지 말고 `null`과 사유를 남긴다. 메뉴가 명시적으로 비어 있는 칸은 판독 불가와 구분한다. 각 메뉴를 `{name, allergy_marking_raw}`로 반환한다. 연결이 명확한 알레르기 표기만 해당 메뉴에 원문으로 기록하고, 누락·판독 불가·연결 불명은 `null`로 둔다. 병합 칸은 범위와 날짜·끼니 관계가 명확할 때만 해당 조합에 연결한다. 연결이 모호하면 `needs_review`와 해당 사유를 남긴다. 메뉴명에서 재료·알레르기·섭취 여부를 추론하지 않는다. 식단표가 아닌 입력은 `not_target`으로 반환한다.

## 출력 계약

| 필드 | 규칙 |
|---|---|
| `period` | `{year,month}`. 명확한 단일 적용 연·월만 정수로 반환한다. 불명확하거나 여러 달에 걸쳐 단일 월을 지정할 수 없으면 해당 값을 `null`로 두고 `period_unknown`을 반환한다. 다월 표의 날짜 확정은 부모 확인으로 넘긴다. |
| `cells[]` | 판독 위치마다 `cell_id`, `region`, `day`, `meal_label`, `menus`, `status`, `reason_codes`. `region`은 위치 설명, `day`는 보이는 일자 1~31 또는 `null`, `meal_label`은 원문 또는 `null`. `menus`는 메뉴별 `{name, allergy_marking_raw}` 객체 배열이다. 알레르기 원문 미확인은 각 메뉴의 `null`로 둔다. 명시적 공란은 `[]`, 메뉴 전체를 읽을 수 없으면 `null`. 일부만 읽힌 경우 읽힌 항목을 보존하고 `needs_review`로 둔다. |
| 셀 `status` | `read`는 일자·끼니·메뉴가 판독되었거나 명시적 공란이며 `reason_codes: []`. `needs_review`는 누락 또는 일부 판독으로 사유가 필요하다. 셀 사유는 `small_text`, `cropped`, `blur`, `glare`, `date_unclear`, `meal_unclear`, `cell_unreadable`. 알레르기 표시 원문 미확인은 `null`이며 안전 확인과 별도로 처리한다. |
| `image_issues[]` | `{reason_code,region}`. 허용 코드는 `period_unknown`, `cropped`, `small_text`, `blur`, `glare`, `not_target`. `not_target`은 단독 이슈, 연·월 `null`, 빈 셀 배열로 반환한다. 잘려서 날짜나 셀의 위치를 확인할 수 없으면 해당 셀은 생성하지 않고 사진 수준 `cropped` 이슈에 잘린 영역을 남긴다. 이 영역은 부모 확인이 필요한 미확인 범위다. |
