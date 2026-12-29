"""YOLO26을 NPU에서 실행해 사람과 물건 상자를 원본 화면 좌표로 돌려준다."""
import cv2
import numpy as np

SIZE = 640


class Detector:
    def __init__(self, path, config):
        from dx_engine import InferenceEngine   # 키트에만 있는 라이브러리
        self.engine = InferenceEngine(path)
        self.cfg = config
        self.classes = {int(k): v for k, v in config["item_classes"].items()}

    @staticmethod
    def preprocess(frame):
        """비율을 지켜 640x640에 맞추고 남는 곳은 회색(114)으로 채운다. BGR -> RGB."""
        h, w = frame.shape[:2]
        scale = min(SIZE / w, SIZE / h)
        nw, nh = round(w * scale), round(h * scale)
        x0, y0 = (SIZE - nw) // 2, (SIZE - nh) // 2
        canvas = np.full((SIZE, SIZE, 3), 114, np.uint8)
        canvas[y0:y0 + nh, x0:x0 + nw] = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_LINEAR)
        return cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB), (scale, x0, y0)

    def run(self, tensor):
        return self.engine.run([tensor])

    def submit(self, tensor):
        """결과를 기다리지 않고 NPU에 넣는다. wait()에 넘길 번호를 돌려준다."""
        return self.engine.run_async([tensor])

    def wait(self, job):
        return self.engine.wait(job)

    def decode(self, outputs, transform, shape):
        """출력 (1, 300, 6) = x1, y1, x2, y2, 점수, 종류. YOLO26은 NMS가 필요 없다."""
        scale, x0, y0 = transform
        h, w = shape[:2]
        people, items = [], []
        for x1, y1, x2, y2, score, cls in np.asarray(outputs[0]).reshape(-1, 6).tolist():
            cls = int(cls)
            person = cls == 0 and score >= self.cfg["person_score"]
            if not person and not (cls in self.classes and score >= self.cfg["item_score"]):
                continue
            box = [min(max((x1 - x0) / scale, 0), w), min(max((y1 - y0) / scale, 0), h),
                   min(max((x2 - x0) / scale, 0), w), min(max((y2 - y0) / scale, 0), h)]
            if box[2] - box[0] < 4 or box[3] - box[1] < 4:
                continue
            if person:
                people.append(box)
            else:
                items.append({"box": box, "label": self.classes[cls], "score": score})
        return people, items
