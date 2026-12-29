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

- 입력 데이터: USB 웹캠 실시간 영상 (별도 파일 없음)
- 화면: 브라우저가 자동으로 열림. 안 열리면 `http://localhost:8080/` 접속
- 종료: 화면에서 `q`

## 기대 결과

- 컵이나 병을 놓고 화면 밖으로 나가면 약 5초 뒤 화면에 "무단투기 의심" 경고가 표시됨
- 증거 사진이 `results/events/`에 저장됨
- 출력 로그 예시

```
[ready] http://localhost:8080/
[alert] {"time": "2026-12-29T14:57:22", "left_at": "2026-12-29T14:57:16", "item": "cup", "alone_seconds": 5.1, "image": "event_20261229_145722_5.jpg"}
```
