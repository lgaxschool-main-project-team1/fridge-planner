# F02-A

USDA / Lance Cheung의 [공개 냉장고 사진](https://commons.wikimedia.org/wiki/File:Food_Safety_-_Cut_Waste_in_Refrigerators_(20200608-FSIS-LSC-0230).jpg)을 사용했다. 퍼블릭 도메인 원본의 축소본을 자르고 포장 라벨 영역만 흐리게 했다.

모델 실행에는 input/의 사진과 request.json만 사용한다. gold/annotations.csv는 채점용이다.

SHA-256 (F02-A.jpg): 3242b771668255eb6f2b8aa77656c009c05b903aa324beac9dace4f9c38fdfb4

**실행 범위: 모델 단독 개발 실습.** 이 파생본은 475×205px로, 서버의 짧은 변 최소 480px 기준에서 `IMAGE_TOO_SMALL`로 거절된다. 현재 사진과 정답은 모델 단독 호출의 대조에 사용한다. 서버 경로용은 원본에서 다시 확보한 뒤 사진 해시, 품질·얼굴 검사, 정답 근거를 다시 확인한다. [R6 input review](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/271#pullrequestreview-6198844511)

서버 후보 `server-input/F02-A-server.png` (480×480)는 USDA 960×640 공개 축소본에서 (480, 0, 480, 480)을 추출했다. 후보의 (60, 128, 210, 67) 라벨 영역만 흐리게 했다. `server-input/request.json`을 함께 전달하며 `server-gold/annotations.csv`는 채점용이다. Codex가 새 프레임과 기존 판정을 항목별로 교차 대조했다. 초록색 포장 안의 연노란 직사각형 식품 라벨은 흐리다. 새로 보이는 흰 둥근 물체와 부분 포장에서는 두부·양파·달걀을 식별할 표시나 외형이 확인되지 않았다.

SHA-256 (F02-A-server.png): cc50f893b1f79c08876c22b1277195357b40fa8437b03f3d3c1e59f2c0c1b9d9

Local OpenCV + YuNet: PASS. R6 upload-path verification: pending.
