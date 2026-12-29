# 무단투기 감시

7조 김유석, 권희준

사람이 물건을 두고 떠나 5초가 지나면 경고하고 증거 사진을 저장하는 On-Device AI 앱입니다.

## 실행 환경

- 교육키트, DX-All-Suite v2.3.0, USB 웹캠
- 사용 모델: `yolo26s.dxnn` (`~/Workspace/dx-all-suite/workspace/res/models/yolo26s.dxnn`)
- 가상환경: 사용하지 않음 (키트 기본 Python `/usr/bin/python3`)

## 실행 방법

```bash
cd ~/Workspace/dump-watch
bash run.sh
```

- 입력 데이터: USB 웹캠 실시간 영상 (1280x720, 별도 파일 없음)
- 화면: 키트 모니터에서 실행하면 Chromium이 전체 화면으로 열림 (닫기: `Alt+F4`). 안 열리면 `http://localhost:8080/` 접속
- 조작: `b` 지금 보이는 물건을 배경으로 다시 지정, `q` 앱 종료

### 실행 옵션

`bash run.sh` 뒤에 붙여서 사용합니다.

| 옵션 | 기본값 | 설명 |
|---|---|---|
| `--model` | 위의 `yolo26s.dxnn` | 사용할 모델 파일 |
| `--camera` | 연결된 USB 웹캠 | 카메라 장치 또는 시험용 영상 파일 |
| `--host` | `127.0.0.1` | `0.0.0.0`이면 같은 네트워크의 누구나 화면을 볼 수 있음 |
| `--port` | `8080` | 접속 포트 (자동 브라우저 실행은 8080만 지원) |
| `--in-flight` | `3` | NPU에 미리 넣어 둘 화면 수. `1`이면 동기 방식 |
| `--measure` | 꺼짐 | 처음 30장을 제외한 300장의 단계별 처리 시간을 `results/`에 저장 |

## 기대 결과

- 앱을 켠 뒤 배낭, 손가방, 여행 가방, 병, 컵 중 하나를 들고 와서 놓고 떠나면, 약 5초 뒤 "무단투기 의심" 경고와 경고음이 남
- 증거 사진(왼쪽: 사람이 곁에 있던 마지막 화면, 오른쪽: 현재 화면)이 `results/events/`에 저장되고, 기록은 `events.jsonl`에 추가됨
- 출력 로그 예시

```
[ready] http://localhost:8080/
[alert] {"time": "2026-12-29T14:57:22", "left_at": "2026-12-29T14:57:16", "item": "cup", "alone_seconds": 5.1, "image": "event_20261229_145722_5.jpg"}
```

## 판정 방식

1. YOLO26으로 사람과 물건을 찾습니다.
2. 앱을 켤 때부터 있던 물건은 배경으로 기억합니다.
3. 사람이 가져온 물건이 혼자 남은 시간이 5초가 되면 경고합니다. 사람이 다시 곁에 있는 동안은 시간이 늘지 않으며, 경고 전에 가져가면 울리지 않습니다.
4. 처음부터 뒤쪽에 앉아 있던 사람과, 물건을 가져온 사람보다 훨씬 멀리 있는 사람은 곁에 있는 사람으로 치지 않습니다.
5. 한 번 경고한 물건은 그 자리에 있는 동안 다시 경고하지 않습니다.

기준값은 `config.json`에서 바꿀 수 있습니다. (예: `alone_seconds`, `person_score`, `item_score`)

## 화면의 시험 기능

화면 오른쪽 버튼으로 "버리고 가기", "그냥 지나가기", "다시 가져가기"를 시험합니다. 버튼을 누르고 3초 뒤 시작하며, 20초 안에 경고가 났는지로 성공 여부를 판정해 `results/trials.csv`에 기록합니다. 버튼을 누르면 배경을 다시 지정하므로, 시험할 물건은 시작한 뒤에 가져옵니다.

## 성능

| 항목 | 동기 (`--in-flight 1`) | 비동기 (`--in-flight 3`) |
|---|---|---|
| 앱 전체 FPS | 14.67 | 30.09 |
| 추론만 (카메라 화면 150장, 3회 중앙값) FPS | 17.7 | 60.2 |

- 앱의 카메라 입력은 30 FPS로 설정되어 있습니다.
- 추론만 측정한 값은 `--in-flight` 6에서 110.4 FPS이며, 결과는 동기 방식과 같았습니다.
- 원본 기록: `results/timing_sync.json`, `results/timing_async.json`, `results/benchmark.json`

## 파일 구성

| 파일 | 역할 |
|---|---|
| `run.sh` | 실행 스크립트 |
| `app.py` | 카메라 입력, 웹 화면, 증거 저장 |
| `detector.py` | NPU 추론과 전처리/후처리 |
| `dump_rule.py` | 무단투기 판정 규칙 |
| `config.json` | 판정 기준값 |
| `index.html` | 웹 화면 |
| `test_rule.py` | 판정 규칙 시험 |
| `simulate.py` | 키트 없이 가상 장면으로 확인 |
| `benchmark.py` | 동기/비동기 추론 속도 비교 |
| `compare_dxapp.py` | DX-APP 예제 코드와 검출 상자 비교 |
| `results/` | 측정 결과 |

## 키트 없이 확인하기

NPU와 웹캠 없이 Python, OpenCV, NumPy만 있으면 됩니다.

```bash
python3 -m unittest test_rule   # 판정 규칙 시험
python3 simulate.py             # http://localhost:8080/ 접속, 기록은 results_sim/
```
