"""무단투기 의심 상황을 카메라로 찾아 경고하고 증거 사진을 남기는 앱. 화면은 웹 브라우저로 본다."""
import argparse
import csv
import hashlib
import json
import os
import queue
import re
import threading
import time
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np

from detector import Detector
from dump_rule import DumpWatcher, load_config

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(HERE, "results")
EVENTS = os.path.join(RESULTS, "events")
DEFAULT_MODEL = os.path.expanduser("~/Workspace/dx-all-suite/workspace/res/models/yolo26s.dxnn")
WARMUP, MEASURE = 30, 300
TRIAL_READY, TRIAL_WINDOW = 3.0, 20.0
TRIALS = {"dump": "버리고 가기", "pass": "그냥 지나가기", "retake": "다시 가져가기"}
COLORS = {"BACKGROUND": (150, 150, 150), "HELD": (60, 200, 60), "LEFT": (0, 160, 255), "ALERT": (40, 40, 255)}


class Camera:
    """항상 최신 프레임만 남긴다. 영상 파일을 주면 원래 속도로 한 번 재생한다."""

    def __init__(self, source):
        self.is_file = os.path.isfile(source)
        if self.is_file:
            self.cap = cv2.VideoCapture(source)
        else:
            for _ in range(10):             # 방금 다른 프로그램이 쓰던 카메라는 바로 안 열릴 때가 있다
                self.cap = cv2.VideoCapture(source, cv2.CAP_V4L2)
                if self.cap.isOpened():
                    break
                time.sleep(0.5)
            self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
            self.cap.set(cv2.CAP_PROP_FPS, 30)
        if not self.cap.isOpened():
            raise SystemExit(f"카메라를 열 수 없음: {source} (다른 프로그램이 쓰는지 확인: fuser -v {source})")
        self.cond = threading.Condition()
        self.frame, self.number = None, 0
        self.stopped = False

    def stop(self):
        self.stopped = True

    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        step = 1 / (self.cap.get(cv2.CAP_PROP_FPS) or 30)
        due = time.monotonic()
        while not self.stopped:
            ok, frame = self.cap.read()
            if not ok:
                if self.is_file:
                    print("[video] 끝", flush=True)
                    return
                time.sleep(0.05)
                continue
            if self.is_file:
                due += step
                time.sleep(max(0, due - time.monotonic()))
            with self.cond:
                self.frame, self.number = frame, self.number + 1
                self.cond.notify_all()

    def next(self, last, timeout=2.0):
        with self.cond:
            self.cond.wait_for(lambda: self.number > last, timeout)
            return self.frame, self.number


class App:
    def __init__(self, args):
        self.config = load_config(os.path.join(HERE, "config.json"))
        self.config_id = hashlib.md5(json.dumps(self.config, sort_keys=True).encode()).hexdigest()[:8]
        self.detector = Detector(args.model, self.config)
        self.camera = Camera(args.camera)
        self.watcher = DumpWatcher(self.config)
        self.lock = threading.RLock()
        self.trial, self.trial_message = None, ""
        self.events, self.alert_id = deque(maxlen=6), 0
        self.view = {"people": 0, "seated": 0, "items": []}
        self.jpeg, self.jpeg_id = None, 0
        self.jpeg_cond = threading.Condition()
        self.frame_times = deque(maxlen=60)
        self.timings = [] if args.measure else None
        self.in_flight = args.in_flight
        self.jobs = queue.Queue(maxsize=max(1, args.in_flight - 1))

    # ---------- 시험 ----------
    def start_trial(self, kind):
        with self.lock:
            if kind in TRIALS and self.trial is None:
                self.watcher.reset_background()
                self.trial = {"kind": kind, "start": time.monotonic() + TRIAL_READY}
                self.trial_message = ""

    def _update_trial(self, fired, now):
        elapsed = now - self.trial["start"]
        if not fired and elapsed < TRIAL_WINDOW:
            return
        kind, expected = self.trial["kind"], self.trial["kind"] == "dump"
        path = os.path.join(RESULTS, "trials.csv")
        new = not os.path.exists(path)
        with open(path, "a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            if new:
                writer.writerow(["time", "kind", "expected_alert", "alerted", "seconds", "correct", "config_id"])
            writer.writerow([datetime.now().isoformat(timespec="seconds"), kind, int(expected), int(fired),
                             f"{elapsed:.1f}" if fired else "", int(fired == expected), self.config_id])
        self.trial_message = f"{TRIALS[kind]}: {'성공' if fired == expected else '실패'}"
        self.trial = None

    def _trial_counts(self):
        try:
            with open(os.path.join(RESULTS, "trials.csv"), encoding="utf-8") as f:
                rows = [r for r in csv.DictReader(f) if r["config_id"] == self.config_id]
        except FileNotFoundError:
            rows = []
        return {k: [sum(int(r["correct"]) for r in rows if r["kind"] == k), sum(r["kind"] == k for r in rows)] for k in TRIALS}

    def reset(self):
        with self.lock:
            if self.trial is None:
                self.watcher.reset_background()

    # ---------- 프레임 처리 ----------
    def loop(self):
        """카메라 화면을 전처리해 NPU에 넣는다. 결과 처리는 다른 스레드(_finish_loop)가 순서대로 한다."""
        self.camera.start()
        if self.in_flight > 1:
            threading.Thread(target=self._finish_loop, daemon=True).start()
        last = 0
        while True:
            frame, number = self.camera.next(last)
            if number == last:
                if self.camera.is_file:
                    return
                print("[camera] 2초 동안 새 화면이 없습니다.", flush=True)
                continue
            last = number
            t0 = time.perf_counter()
            tensor, transform = self.detector.preprocess(frame)
            t1 = time.perf_counter()
            if self.in_flight > 1:          # tensor는 추론이 끝날 때까지 지워지면 안 되므로 함께 넘긴다
                self.jobs.put((frame, transform, self.detector.submit(tensor), tensor, t0, t1))
            else:
                self.finish(frame, transform, self.detector.run(tensor), t0, t1)

    def _finish_loop(self):
        while True:
            frame, transform, job, _tensor, t0, t1 = self.jobs.get()
            self.finish(frame, transform, self.detector.wait(job), t0, t1)

    def finish(self, frame, transform, outputs, t0, t1):
        t2 = time.perf_counter()
        self.frame_times.append(time.monotonic())
        people, dets = self.detector.decode(outputs, transform, frame.shape)
        now = time.monotonic()
        with self.lock:
            alerts = self.watcher.update(dets, people, now, frame.shape[0])
            items, ignored = list(self.watcher.items), list(self.watcher.ignored)
            for it in items:
                if not it.fixed and (it.attended or it.evidence is None):
                    it.evidence = (frame, it.box, datetime.now())
            if self.trial is not None:
                self._update_trial(bool(alerts), now)
            self.view = {"people": len(people) - len(ignored), "seated": len(ignored), "items": [
                {"id": it.id, "label": it.label, "state": it.state, "alone": round(it.alone, 1)} for it in items if it.visible]}
        t3 = time.perf_counter()

        shown = self._draw(frame, people, ignored, items)
        ok, jpg = cv2.imencode(".jpg", shown, [cv2.IMWRITE_JPEG_QUALITY, 75])
        if ok:
            with self.jpeg_cond:
                self.jpeg, self.jpeg_id = jpg.tobytes(), self.jpeg_id + 1
                self.jpeg_cond.notify_all()
        t4 = time.perf_counter()
        for it in alerts:
            self._save_event(it, frame)
        if self.timings is not None:
            self._record_time((t1 - t0, t2 - t1, t3 - t2, t4 - t3, t4 - t0, time.perf_counter()))

    def _draw(self, frame, people, ignored, items):
        img = frame.copy()
        for b in people:
            x1, y1, x2, y2 = map(int, b)
            if b in ignored:
                cv2.rectangle(img, (x1, y1), (x2, y2), COLORS["BACKGROUND"], 1)
                continue
            cv2.rectangle(img, (x1, y1), (x2, y2), (230, 180, 60), 2)
            cv2.putText(img, "person", (x1 + 4, y1 + 22), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (230, 180, 60), 2)
        for it in items:
            if not it.visible:
                continue
            x1, y1, x2, y2 = map(int, it.box)
            color = COLORS[it.state]
            text = f"{it.label} {it.state}" + (f" {it.alone:.1f}s" if it.state == "LEFT" else "")
            cv2.rectangle(img, (x1, y1), (x2, y2), color, 5 if it.alerted else 3)
            cv2.putText(img, text, (x1, max(20, y1 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)
        return img

    def _save_event(self, it, frame):
        """왼쪽은 사람이 곁에 있던 마지막 화면, 오른쪽은 물건만 남은 지금 화면."""
        before, box, left_at = it.evidence or (frame, it.box, datetime.now())
        pair = []
        for img, b in ((before, box), (frame, it.box)):
            img = img.copy()
            cv2.rectangle(img, (int(b[0]), int(b[1])), (int(b[2]), int(b[3])), COLORS["ALERT"], 5)
            pair.append(cv2.resize(img, (800, round(800 * img.shape[0] / img.shape[1]))))
        when = datetime.now()
        name = when.strftime("event_%Y%m%d_%H%M%S_") + f"{it.id}.jpg"
        cv2.imwrite(os.path.join(EVENTS, name), np.hstack(pair))
        event = {"time": when.isoformat(timespec="seconds"), "left_at": left_at.isoformat(timespec="seconds"),
                 "item": it.label, "alone_seconds": round(it.alone, 1), "image": name}
        with open(os.path.join(EVENTS, "events.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(event) + "\n")
        print("[alert]", json.dumps(event), flush=True)
        with self.lock:
            self.events.appendleft(event)
            self.alert_id += 1

    def _record_time(self, row):
        self.timings.append(row)
        if len(self.timings) < WARMUP + MEASURE:
            return
        ms = np.array(self.timings[WARMUP:]) * 1000
        fps = (MEASURE - 1) / (self.timings[-1][-1] - self.timings[WARMUP][-1])
        names = ["preprocess", "inference", "rule", "draw_encode", "total"]
        out = {"frames": MEASURE, "warmup_skipped": WARMUP, "unit": "ms", "in_flight": self.in_flight, "app_fps": round(fps, 2),
               "stages": {n: {"mean": round(float(ms[:, i].mean()), 2), "p95": round(float(np.percentile(ms[:, i], 95)), 2)}
                          for i, n in enumerate(names)}}
        with open(os.path.join(RESULTS, "timing_async.json" if self.in_flight > 1 else "timing_sync.json"), "w", encoding="utf-8") as f:
            json.dump(out, f, indent=2)
        print("[measure]", json.dumps(out), flush=True)
        self.timings = None

    def fps(self):
        t = list(self.frame_times)
        return (len(t) - 1) / (t[-1] - t[0]) if len(t) > 1 and t[-1] > t[0] else 0.0

    def status(self):
        with self.lock:
            trial = None
            if self.trial is not None:
                wait = self.trial["start"] - time.monotonic()
                trial = {"name": TRIALS[self.trial["kind"]], "ready": wait > 0, "left": round(wait if wait > 0 else wait + TRIAL_WINDOW, 1)}
            return dict(self.view, fps=round(self.fps(), 1), alone_seconds=self.config["alone_seconds"], events=list(self.events),
                        alert_id=self.alert_id, trial=trial, trial_message=self.trial_message, counts=self._trial_counts())


def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, body, kind, code=200):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _file(self, path, kind):
            try:
                with open(path, "rb") as f:
                    self._send(f.read(), kind)
            except FileNotFoundError:
                self._send(b"not found", "text/plain", 404)

        def do_GET(self):
            path = self.path.split("?")[0]
            event = re.fullmatch(r"/event/(event_[0-9_]+\.jpg)", path)
            try:
                if path == "/":
                    self._file(os.path.join(HERE, "index.html"), "text/html; charset=utf-8")
                elif path == "/state":
                    self._send(json.dumps(app.status()).encode(), "application/json")
                elif path == "/stream":
                    self._stream()
                elif event:
                    self._file(os.path.join(EVENTS, event[1]), "image/jpeg")
                else:
                    self._send(b"not found", "text/plain", 404)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_POST(self):
            action, _, value = self.path.strip("/").partition("/")
            if action == "trial":
                app.start_trial(value)
            elif action == "reset":
                app.reset()
            elif action != "quit":
                self._send(b"{}", "application/json", 404)
                return
            self._send(b"{}", "application/json")
            if action == "quit":
                threading.Thread(target=self.server.shutdown, daemon=True).start()

        def _stream(self):
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.end_headers()
            last = 0
            while True:
                with app.jpeg_cond:
                    app.jpeg_cond.wait_for(lambda: app.jpeg_id != last, 5)
                    jpg, last = app.jpeg, app.jpeg_id
                if jpg:
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(jpg) + jpg + b"\r\n")

    return Handler


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--camera", default="/dev/video0", help="카메라 장치 또는 시험용 영상 파일")
    p.add_argument("--host", default="127.0.0.1", help="0.0.0.0이면 같은 네트워크의 누구나 화면을 볼 수 있음")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--measure", action="store_true", help="단계별 시간을 results/timing_(a)sync.json에 저장")
    p.add_argument("--in-flight", type=int, default=3, help="NPU에 미리 넣어 둘 화면 수. 1이면 동기 방식")
    args = p.parse_args()

    os.makedirs(EVENTS, exist_ok=True)
    app = App(args)
    ThreadingHTTPServer.daemon_threads = True
    server = ThreadingHTTPServer((args.host, args.port), make_handler(app))
    threading.Thread(target=app.loop, daemon=True).start()
    print(f"[ready] http://localhost:{args.port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    print("[exit] 종료합니다.", flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
