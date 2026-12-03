# T-M02 식단표 Vision 시험 입력

`images/T-M02.png`는 R1과 R6가 동일한 이미지로 판독을 재현하기 위한 입력이다.

- 출처는 동대문구 건강관리과의 [2026년 8월 영양톡톡 건강식단](https://www.ddm.go.kr/www/selectBbsNttView.do?bbsNo=38&key=496&nttNo=191117)이다. [공공누리 제1유형](https://www.kogl.or.kr/info/licenseType1.do)의 출처 표시 조건을 따른다.
- 첨부 PDF 2쪽의 일반식(6~11세 / 12~18세)을 사용했다. 페이지에 발행처 영양기획팀, 식생활안전관리원과 동대문구 어린이급식관리지원센터가 표시돼 있다.
- Windows PDF 렌더러(Windows.Data.Pdf)로 페이지 전체를 렌더링해 3200×4528 PNG로 저장했다.
- SHA-256은 `1ceb27da1a2bf834f82e28f3e0d69226b07321cde4ac7a2b5a05b9abf495c4a0`이다.

실행 결과는 [이슈 #97](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/97)에 모델 ID, 프롬프트 버전, 파싱된 `tm02_response.json`, 원본 응답 위치와 함께 남긴다.

### 로컬 실행

저장소 루트에서 백엔드 가상환경을 사용한다.

```bash
PYTHONPATH=backend backend/.venv/bin/python infra/scripts/run_tm02_vision.py --check-inputs
PYTHONPATH=backend backend/.venv/bin/python infra/scripts/run_tm02_vision.py
PYTHONPATH=backend backend/.venv/bin/python infra/scripts/run_tm02_vision.py --image-format jpeg
PYTHONPATH=backend backend/.venv/bin/python infra/scripts/run_tm02_vision.py --image-format upload-jpeg
```

첫 명령은 사진·프롬프트 해시와 OpenCV·YuNet 검사만 실행한다. 기존 PNG·JPEG 실습은 비교 재현을 위해 밝기를 0.9배로 조정한다. 모든 입력은 3200×4528 크기와 표 레이아웃을 유지하며 원본과 전송본의 SHA-256을 각각 기록한다.

둘째 명령은 `gpt-6-luna`로 한 번 호출한다. 로컬 `OPENAI_API_KEY`가 비어 있으면 터미널에서 키를 숨김 입력으로 받는다. `Results:`에 표시된 임시 폴더에 실제 프롬프트, 모델·해시·검증 상태를 기록한 `run.json`, 검증 전 `tm02_raw_response.json`, 계약을 통과한 `tm02_response.json`을 저장한다. 필요하면 `--model`로 비교 모델을 지정할 수 있다.

셋째 명령은 같은 밝기 조정본을 JPEG(품질 90)로 보낸다. 넷째 명령의 `upload-jpeg`는 밝기를 조정하지 않은 공개 원본을 운영 식단표 업로드와 같은 검사·인코더에 넣고, 결과 JPEG를 C5와 같은 프롬프트와 요청 설정으로 보낸다. 세 모드는 `run.json`의 `input_mode`·`brightness_factor`·`sent_image_sha256`으로 구분한다. 타임아웃이나 연결 오류가 나면 `run.json`의 `failure`에 사유를 저장한다.

계약 통과는 형식과 상태의 일관성 확인이다. 날짜·끼니·메뉴 원문의 정확도는 R1의 정답 78칸과 대조한다. `menus: null`은 판독 불가이며, `menus: []`는 명시적 공란이다. 실습 출력은 부모 확인이나 운영 급식 저장에 사용하지 않는다.

무조정 JPEG 실측의 재호출 성공 응답을 `T-M02-test-v1`로 채점한 결과는 날짜·끼니 78/78, 메뉴명·순서 52/78(66.67%)이다. 첫 호출은 출력 계약을 통과하지 못했다. PDF 예비 대조는 별도 기준이다. [R1 확정 채점 #97](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/97#issuecomment-7372538612)
