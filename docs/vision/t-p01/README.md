# T-P01

T-P01은 냉장고 T-F01, 식단표 T-M02와 분리해 집계하는 접시 고정 시험 1건이다. [R5 범위 결정](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/119#issuecomment-7501845446)

사진 출처는 Tarasna0922의 [Carrot on a plate](https://commons.wikimedia.org/wiki/File:Carrot_on_a_plate.jpg)이며 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)을 적용한다. 원본 사진을 그대로 사용한다. 실제 식후 촬영 여부와 최초 제공량은 기록되지 않았다.

실행 시 `input/`의 사진과 요청 JSON만 모델 입력으로 사용하고 제공량은 전달하지 않는다. `gold/annotations.csv`는 실행 후 채점에만 사용한다. 판단 보류 일치 여부, 자르기 유무와 좌표 IoU를 보고한다. 자르기 응답이 null이면 유무 불일치, IoU 미산출이다. 네 가지 상태 분류 정확도는 미측정으로 둔다. 개발·프롬프트 수정에는 사용하지 않는다.

SHA-256 (T-P01.jpg): 288242d57c7c08c2a64cd9b7bc5ad9a54deadcd06d55c61fe2369e197b1ae9f5
