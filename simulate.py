"""키트 없이 노트북에서 규칙·화면·기록을 확인하는 가상 장면. YOLO와 NPU는 쓰지 않는다.

python simulate.py  ->  http://localhost:8080/
36초마다 되풀이: 버리고 가기 -> 가방을 멘 채 지나가기 -> 두었다가 다시 가져가기.
왼쪽의 병은 처음부터 있던 물건이다. 기록은 results_sim/에 따로 남긴다.
"""
import os
import sys
import threading
import time

import cv2
import numpy as np

import app

LOOP = 36.0


def scene(t):
    """시각 t(초)의 (사람 상자 목록, 물건 목록)."""
    items, people = [("bottle", 250, 560, 36, 90)], []

    def person(x):
        people.append([x, 230, x + 150, 650])

    def bag(x):
        items.append(("backpack", x, 540, 90, 110))

    def slide(a, b, t0, t1):
        return a + (b - a) * min(max((t - t0) / (t1 - t0), 0), 1)

    if 3 <= t < 5:                       # 1. 가방을 들고 와서
        person(slide(1130, 600, 3, 5)); bag(slide(1100, 570, 3, 5))
    elif 5 <= t < 7:                     # 두고 떠난다
        person(slide(600, 1280, 5, 7)); bag(570)
    elif 7 <= t < 15:                    # 물건만 남음 -> 경고
        bag(570)
    elif 20 <= t < 24:                   # 2. 가방을 멘 채 병 앞을 지나간다
        person(slide(1130, 0, 20, 24)); bag(slide(1160, 30, 20, 24))
    elif 25 <= t < 27:                   # 3. 두었다가
        person(slide(1130, 700, 25, 27)); bag(slide(1100, 670, 25, 27))
    elif 27 <= t < 29:
        person(slide(700, 1130, 27, 29)); bag(670)
    elif 29 <= t < 31:                   # 5초 안에 돌아와
        person(slide(1130, 700, 29, 31)); bag(670)
    elif 31 <= t < 33:                   # 다시 가져간다
        person(slide(700, 1130, 31, 33)); bag(slide(670, 1100, 31, 33))
    return people, items


class FakeCamera:
    is_file = False

    def __init__(self, source):
        self.t0 = time.monotonic()
        self.number = 0

    def start(self):
        pass

    def next(self, last, timeout=2.0):
        time.sleep(1 / 15)
        self.number += 1
        t = (time.monotonic() - self.t0) % LOOP
        img = np.full((720, 1280, 3), (92, 98, 100), np.uint8)
        cv2.rectangle(img, (0, 640), (1280, 720), (70, 74, 76), -1)
        cv2.putText(img, f"SIMULATION {t:4.1f}s", (930, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (220, 220, 220), 2)
        people, items = scene(t)
        for x1, y1, x2, y2 in people:
            x1, y1, x2, y2 = map(int, (x1, y1, x2, y2))
            cv2.circle(img, ((x1 + x2) // 2, y1 + 45), 42, (150, 175, 205), -1)
            cv2.rectangle(img, (x1 + 15, y1 + 92), (x2 - 15, y2), (120, 80, 50), -1)
        for label, x, y, w, h in items:
            cv2.rectangle(img, (int(x), y), (int(x) + w, y + h), (60, 60, 150) if label == "backpack" else (90, 150, 90), -1)
        FakeDetector.now = (people, items)
        return img, self.number


class FakeDetector:
    now = ([], [])

    def __init__(self, path, config):
        pass

    def preprocess(self, frame):
        return None, None

    def submit(self, tensor):
        return self.now

    def wait(self, job):
        return job

    run = submit

    def decode(self, outputs, transform, shape):
        """실제 YOLO처럼 사람에게 가려진 물건은 놓치고, 상자는 조금씩 흔들린다."""
        people, items = outputs
        dets = []
        for label, x, y, w, h in items:
            hidden = label == "bottle" and any(p[0] < x + w / 2 < p[2] for p in people)
            if not hidden and np.random.random() > 0.05:
                j = np.random.uniform(-3, 3, 4)
                dets.append({"box": [x + j[0], y + j[1], x + w + j[2], y + h + j[3]], "label": label, "score": 0.8})
        return [[max(0, p[0]), p[1], min(1280, p[2]), p[3]] for p in people if p[0] < 1280], dets


if __name__ == "__main__":
    app.Camera, app.Detector = FakeCamera, FakeDetector
    app.RESULTS = os.path.join(app.HERE, "results_sim")
    app.EVENTS = os.path.join(app.RESULTS, "events")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    app.main()
