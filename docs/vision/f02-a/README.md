# F02-A

USDA / Lance Cheung의 [공개 냉장고 사진](https://commons.wikimedia.org/wiki/File:Food_Safety_-_Cut_Waste_in_Refrigerators_(20200608-FSIS-LSC-0230).jpg)을 사용했다. 퍼블릭 도메인 원본의 축소본을 자르고 포장 라벨 영역만 흐리게 했다.

모델 실행에는 input/의 사진과 request.json만 사용한다. gold/annotations.csv는 채점용이다.

SHA-256 (F02-A.jpg): 3242b771668255eb6f2b8aa77656c009c05b903aa324beac9dace4f9c38fdfb4

**실행 범위: 모델 단독 개발 실습.** 이 파생본은 475×205px로, 서버의 짧은 변 최소 480px 기준에서 `IMAGE_TOO_SMALL`로 거절된다. 현재 사진과 정답은 모델 단독 호출의 대조에 사용한다. 서버 경로용은 원본에서 다시 확보한 뒤 사진 해시, 품질·얼굴 검사, 정답 근거를 다시 확인한다. [R6 input review](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/271#pullrequestreview-6198844511)
