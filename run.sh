#!/bin/bash
# 사용법: ./run.sh [app.py 옵션]   예: ./run.sh --measure
cd "$(dirname "$0")" || exit 1

# 키트 모니터에서 실행했을 때만 브라우저를 전체 화면으로 연다 (닫기: Alt+F4)
if [ -n "$DISPLAY" ] && command -v chromium-browser >/dev/null; then
  (
    for _ in $(seq 40); do
      if curl -s -o /dev/null http://localhost:8080/state; then
        chromium-browser --user-data-dir="$HOME/.cache/dump-watch-browser" --no-first-run --no-default-browser-check --start-fullscreen \
          --autoplay-policy=no-user-gesture-required http://localhost:8080/ >/dev/null 2>&1
        break
      fi
      sleep 0.5
    done
  ) &
fi
# 웹캠을 다시 꽂으면 번호(video0, video1)가 바뀌므로 바뀌지 않는 이름으로 찾는다
cam=$(ls /dev/v4l/by-id/*-video-index0 2>/dev/null | head -1)
exec /usr/bin/python3 app.py --camera "${cam:-/dev/video0}" "$@"
