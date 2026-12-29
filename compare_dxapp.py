"""같은 사진을 DX-APP의 yolo26s 예제 코드와 우리 코드로 처리해 상자를 비교한다. 결과: results/compare_dxapp.json"""
import glob
import json
import os
import sys

import cv2

from app import DEFAULT_MODEL, HERE
from detector import Detector
from dump_rule import iou, load_config

DX_APP = os.path.expanduser("~/Workspace/dx-all-suite/dx-runtime/dx_app")
EXAMPLES = os.path.join(DX_APP, "src/python_example")
sys.path[:0] = [EXAMPLES, os.path.join(EXAMPLES, "object_detection/yolo26s")]
from common.runner import SyncRunner            # noqa: E402
from factory import Yolo26sFactory              # noqa: E402


def main():
    cfg = load_config(os.path.join(HERE, "config.json"))
    names = {0: "person", **{int(k): v for k, v in cfg["item_classes"].items()}}
    ours = Detector(DEFAULT_MODEL, cfg)
    theirs = SyncRunner(Yolo26sFactory())
    theirs._init_engine(DEFAULT_MODEL)
    rows = []
    paths = sorted(glob.glob(os.path.join(DX_APP, "sample/img/*.jpg"))) + glob.glob(os.path.join(HERE, "results/trace_input.png"))
    for path in paths:
        img = cv2.imread(path)
        tensor, transform = ours.preprocess(img)
        people, items = ours.decode(ours.run(tensor), transform, img.shape)
        a = [("person", b) for b in people] + [(i["label"], i["box"]) for i in items]
        t, ctx = theirs.preprocess(img)
        b = [(names[r.class_id], list(map(float, r.box))) for r in theirs.postprocess(theirs.infer(t), ctx)
             if r.class_id in names and r.confidence >= (cfg["person_score"] if r.class_id == 0 else cfg["item_score"])]
        best = [max([iou(box, other) for lab, other in b if lab == label], default=0) for label, box in a]
        rows.append({"image": os.path.basename(path), "ours": len(a), "dx_app": len(b),
                     "matched_iou_0.9": sum(x >= 0.9 for x in best), "min_iou": round(min(best), 3) if best else None})
        print(rows[-1], flush=True)
    total = {k: sum(r[k] for r in rows) for k in ("ours", "dx_app", "matched_iou_0.9")}
    print("total", total)
    with open(os.path.join(HERE, "results", "compare_dxapp.json"), "w", encoding="utf-8") as f:
        json.dump({"total": total, "images": rows}, f, indent=2)


if __name__ == "__main__":
    main()
