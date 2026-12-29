"""같은 카메라 화면 150장으로 동기/비동기 추론 속도를 비교한다. 앱을 끈 상태에서 실행한다.

python3 benchmark.py  ->  results/benchmark.json   (전처리는 미리 끝내고 추론 구간만 잰다)
"""
import glob
import json
import os
import statistics
import time

import numpy as np

from app import DEFAULT_MODEL, HERE, Camera
from detector import Detector
from dump_rule import load_config

FRAMES, REPEATS, IN_FLIGHT = 150, 3, (2, 3, 4, 6)


def pipelined(det, tensors, in_flight):
    """in_flight장까지 먼저 넣고, 넣은 순서대로 결과를 기다린다."""
    results, jobs = [], []
    for t in tensors:
        jobs.append(det.submit(t))
        if len(jobs) >= in_flight:
            results.append(np.array(det.wait(jobs.pop(0))[0]))
    return results + [np.array(det.wait(j)[0]) for j in jobs]


def main():
    camera = Camera((glob.glob("/dev/v4l/by-id/*-video-index0") or ["/dev/video0"])[0])
    det = Detector(DEFAULT_MODEL, load_config(os.path.join(HERE, "config.json")))
    camera.start()
    tensors, last = [], 0
    while len(tensors) < FRAMES:
        frame, last = camera.next(last)
        tensors.append(det.preprocess(frame)[0])
    camera.stop()

    modes = {"sync": lambda: [np.array(det.run(t)[0]) for t in tensors]}
    for n in IN_FLIGHT:
        modes[f"async_{n}"] = lambda n=n: pipelined(det, tensors, n)
    reference = modes["sync"]()
    out = {"frames": FRAMES, "repeats": REPEATS, "measured": "inference only, preprocessing excluded", "fps": {}}
    for name, run in modes.items():
        runs = []
        for _ in range(REPEATS):
            start = time.perf_counter()
            got = run()
            runs.append(round(FRAMES / (time.perf_counter() - start), 1))
        same = all(np.array_equal(a, b) for a, b in zip(reference, got))
        out["fps"][name] = {"median": statistics.median(runs), "runs": runs, "same_output_as_sync": same}
        print(name, out["fps"][name], flush=True)
    with open(os.path.join(HERE, "results", "benchmark.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
    os._exit(0)


if __name__ == "__main__":
    main()
