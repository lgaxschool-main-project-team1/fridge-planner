# F02-A

USDA / Lance Cheung의 [공개 냉장고 사진](https://commons.wikimedia.org/wiki/File:Food_Safety_-_Cut_Waste_in_Refrigerators_(20200608-FSIS-LSC-0230).jpg)을 사용했다. 퍼블릭 도메인 원본의 축소본을 자르고 포장 라벨 영역만 흐리게 했다.

모델 실행에는 input/의 사진과 request.json만 사용한다. gold/annotations.csv는 채점용이다.

SHA-256 (F02-A.jpg): 3242b771668255eb6f2b8aa77656c009c05b903aa324beac9dace4f9c38fdfb4

**실행 범위: 모델 단독 개발 실습.** 이 파생본은 475×205px로, 서버의 짧은 변 최소 480px 기준에서 `IMAGE_TOO_SMALL`로 거절된다. 현재 사진과 정답은 모델 단독 호출의 대조에 사용한다. 서버 경로용은 원본에서 다시 확보한 뒤 사진 해시, 품질·얼굴 검사, 정답 근거를 다시 확인한다. [R6 input review](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/271#pullrequestreview-6198844511)

서버 후보 `server-input/F02-A-server.png` (480×480)는 USDA 960×640 공개 축소본에서 (480, 0, 480, 480)을 추출했다. 후보의 (60, 128, 210, 67) 라벨 영역만 흐리게 했다. `server-input/request.json`을 함께 전달하며 `server-gold/annotations.csv`는 채점용이다. Codex가 새 프레임과 기존 판정을 항목별로 교차 대조했다. 초록색 포장 안의 연노란 직사각형 식품 라벨은 흐리다. 새로 보이는 흰 둥근 물체와 부분 포장에서는 두부·양파·달걀을 식별할 표시나 외형이 확인되지 않았다.

SHA-256 (F02-A-server.png): cc50f893b1f79c08876c22b1277195357b40fa8437b03f3d3c1e59f2c0c1b9d9

Local OpenCV + YuNet: PASS. R6 upload-path verification: pending.

## 포장 식품 프롬프트 반복 검증

같은 개발 사진에서 품목에 연결할 시각 단서가 있어야 `uncertain`을 사용한다는 기준을 확인했다. 가림·국소 흐림·라벨 글자 판독 실패는 각각 `partially_occluded`·`region_unclear`·`label_unreadable`로 구분하고, 여러 문제가 겹치면 기존 우선순위를 적용한다.

최신 프롬프트에서 F02-A 치즈는 2회 중 1회 과확정됐다. 앞선 단일 비교에서 과확정이 0건이었던 결과는 해당 실행에 한정한다. F03-A 두부의 `uncertain / ambiguous_item` 및 위치 힌트는 변경 전후 각각 3회 중 2회였고, 위치 힌트가 있으면 그래프에서 재촬영으로 이어질 수 있다. 당근은 6/6 확정, 가려진 달걀은 6/6 `not_seen`이었다. 이 결과는 반복 개발 실측이며 과확정 해결 또는 고정 시험 성능 개선을 입증하지 않는다. [실측 비교 PR #322](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/322)
