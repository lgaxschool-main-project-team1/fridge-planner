# P01-C04

Piccoli 외의 [FLIC 논문](https://www.mdpi.com/2076-3417/16/11/5465) 그림 4에서 식후 잎채소 접시 영역을 잘라 사용했다. [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)을 적용한다. 대상 채소는 잎채소 샐러드다. 그래프 B 실습에서는 제공량을 전달하지 않는다.

모델 실행에는 input/의 사진과 request.json만 사용한다. gold/annotations.csv는 채점용이다.

SHA-256 (P01-C04.png): cdc01f0f834622007289cf20b4d37291b3bfbf0a11e919155ce9ba5fd4897d3d

**실행 범위: 모델 단독 개발 실습.** 이 파생본은 356×371px로, 서버의 짧은 변 최소 480px 기준에서 `IMAGE_TOO_SMALL`로 거절된다. 현재 사진과 정답은 모델 단독 호출의 대조에 사용한다. 서버 경로용은 원본에서 다시 확보한 뒤 사진 해시, 품질·얼굴 검사, 상태 및 자르기 정답 근거를 다시 확인한다. [R6 input review](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/271#pullrequestreview-6198844511)

서버 후보 `server-input/P01-C04-server.png` (510×510)는 FLIC 그림 4 원본에서 (1125, 75, 510, 510)을 추출했다. `server-input/request.json`의 대상은 잎채소 샐러드이며, 제공량은 전달하지 않는다. 투명 포장과 식기가 오른쪽 흰 접시를 가려 `indeterminate / occluded`를 유지한다. 접시가 오른쪽 프레임 경계에 닿으며, 새 프레임 기준 정규화 자르기 좌표는 `{x: 0.35, y: 0.28, width: 0.65, height: 0.64}`다. `server-gold/annotations.csv`는 채점용이다.

SHA-256 (P01-C04-server.png): 5c8728152d377e04730da7c791319161ab974c5dd1a399ff4ccf931eb02bdd9e

Local OpenCV + YuNet: PASS. R6 upload-path verification: pending.
