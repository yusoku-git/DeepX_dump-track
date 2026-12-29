"""무단투기 판정 규칙. 카메라나 NPU 없이도 시험할 수 있도록 상자 좌표와 시각만 다룬다.

사람이 가져온 물건이 멈춰 있고, 사람이 떠난 뒤 혼자 남은 시간이 기준을 넘으면 투기로 본다.
처음부터 있던 물건은 '자리'로 기억한다. 누가 앞을 지나가도, 같은 종류의 물건을 들고 지나가도
그 자리가 실제로 비는 것을 보기 전에는 배경으로 남는다.
처음부터 뒤쪽에 앉아 있던 사람도 자리로 기억해, 물건 곁에 있는 사람으로 치지 않는다.
돌아다니는 사람이 많아도, 물건을 가져온 사람과 비슷한 거리에 있는 사람만 곁에 있는 것으로 본다.
"""
import json
import math
from collections import deque


def load_config(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def center(b):
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def diag(b):
    return max(1.0, math.hypot(b[2] - b[0], b[3] - b[1]))


def gap(a, b):
    """두 상자 사이의 빈 거리. 겹치면 0."""
    dx = max(a[0] - b[2], b[0] - a[2], 0)
    dy = max(a[1] - b[3], b[1] - a[3], 0)
    return math.hypot(dx, dy)


def iou(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def inside(a, b):
    """상자 a가 b 안에 들어 있는 비율."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return max(w, 0) * max(h, 0) / max(1.0, (a[2] - a[0]) * (a[3] - a[1]))


def distance(a, b):
    (ax, ay), (bx, by) = center(a), center(b)
    return math.hypot(ax - bx, ay - by) / max(diag(a), diag(b))


def same_size(a, b):
    return max(diag(a), diag(b)) <= 2 * min(diag(a), diag(b))


class Item:
    def __init__(self, number, det, fixed):
        self.id = number
        self.box, self.label, self.score = det["box"], det["label"], det["score"]
        self.anchor = self.box      # 멈춰 있는지 비교할 기준 위치
        self.fixed = fixed          # 자리로 기억하는 물건 (배경이거나 이미 경고한 물건)
        self.owner = None           # 가져온 사람의 상자. 카메라와의 거리를 어림하는 데 쓴다
        self.attended = False       # 지금 곁에 사람이 있는가
        self.visible = True
        self.touched = False        # 안 보이는 동안 사람이 곁에 있었는가
        self.lost = 0.0             # 가려지지 않았는데도 안 보인 시간
        self.alone = 0.0            # 사람 없이 혼자 남아 있던 시간
        self.alerted = False
        self.evidence = None        # 사람이 곁에 있던 마지막 화면 (app.py가 채운다)

    @property
    def state(self):
        if self.alerted:
            return "ALERT"
        if self.fixed:
            return "BACKGROUND"
        return "HELD" if self.attended else "LEFT"

    def cost(self, det, fixed_ratio):
        """같은 물건으로 볼 수 있으면 거리(작을수록 가까움), 아니면 None."""
        a, b = self.anchor if self.fixed else self.box, det["box"]
        if not same_size(a, b) or (self.label != det["label"] and iou(a, b) < 0.4):
            return None             # 종류가 다르면 거의 겹칠 때만 같은 물건으로 본다
        limit = fixed_ratio if self.fixed else 1.0 if self.visible else 0.5
        d = distance(a, b)
        return d if d <= limit else None


class DumpWatcher:
    def __init__(self, config):
        self.cfg = config
        self.next_id = 1
        self.last = None
        self.reset_background()

    def reset_background(self):
        """지금 보이는 물건을 모두 '원래 있던 것'으로 다시 배운다."""
        self.items = []
        self.people = deque()       # (시각, 사람 상자 목록)
        self.seated = []            # 처음부터 있던 뒤쪽 사람 [상자, 마지막으로 본 시각]
        self.ignored = []           # 이번 화면에서 무시한 사람 상자
        self.learn_until = None

    def _split_people(self, people, now, frame_height):
        """뒤에 계속 앉아 있던 사람을 빼고 나머지만 돌려준다.

        화면 아래 끝에 닿은 사람은 카메라 바로 앞에 있으므로 절대 무시하지 않는다.
        """
        active, self.ignored = [], []
        for p in people:
            if p[3] >= frame_height * 0.97:
                active.append(p)
                continue
            seat = max(self.seated, key=lambda s: iou(p, s[0]), default=None)
            if seat and iou(p, seat[0]) >= self.cfg["seated_iou"]:
                seat[0] = [0.9 * a + 0.1 * b for a, b in zip(seat[0], p)]      # 자세가 조금씩 바뀌는 것을 따라간다
                seat[1] = now
            elif now < self.learn_until:
                self.seated.append([p, now])
            elif not any(inside(p, s[0]) >= 0.85 for s in self.seated):       # 일부만 보이는 앉은 사람은 무시
                active.append(p)
                continue
            self.ignored.append(p)
        self.seated = [s for s in self.seated if now - s[1] < self.cfg["seated_memory_seconds"]]
        return active

    def _person_near(self, box, ratio, seconds, now):
        return any(gap(box, p) <= ratio * (p[3] - p[1])
                   for t, people in self.people if now - t <= seconds for p in people)

    def _find_owner(self, box, now):
        """물건을 가져온 사람: 곁에 있던 사람 중 카메라에 가장 가까운(상자 아래 끝이 가장 낮은) 사람."""
        c = self.cfg
        for ratio, seconds in ((c["near_ratio"], 1.0), (c["origin_ratio"], c["origin_seconds"])):
            near = [p for t, people in self.people if now - t <= seconds for p in people if gap(box, p) <= ratio * (p[3] - p[1])]
            if near:
                return max(near, key=lambda p: (p[3], p[3] - p[1]))
        return None

    def _is_attended(self, it, now):
        """가져온 사람만큼 카메라에 가까운 사람이 곁에 있는가. 더 멀리(작고 위쪽에) 보이는 사람은 세지 않는다."""
        box = it.anchor if it.fixed else it.box
        if it.owner is None:
            return self._person_near(box, self.cfg["near_ratio"], 1.0, now)
        height = it.owner[3] - it.owner[1]
        return any(p[3] >= it.owner[3] - self.cfg["owner_depth"] * height and p[3] - p[1] >= self.cfg["owner_size"] * height
                   and gap(box, p) <= self.cfg["near_ratio"] * (p[3] - p[1])
                   for t, people in self.people if now - t <= 1.0 for p in people)

    def _dedupe(self, dets):
        kept = []
        for d in sorted(dets, key=lambda d: -d["score"]):
            if all(iou(d["box"], k["box"]) < 0.6 for k in kept):
                kept.append(d)
        # 컵 전체와 컵의 종이 띠처럼, 같은 종류의 상자 안에 들어 있는 작은 상자는 같은 물건으로 본다
        return [d for d in kept if not any(k is not d and k["label"] == d["label"] and diag(k["box"]) > diag(d["box"])
                                           and inside(d["box"], k["box"]) >= 0.85 for k in kept)]

    def _match(self, dets):
        """기억한 자리를 먼저 짝짓고, 움직이는 물건은 그다음에 가까운 순서로 짝짓는다."""
        pairs = [(not it.fixed, cost, i, j) for i, it in enumerate(self.items) for j, d in enumerate(dets)
                 for cost in [it.cost(d, self.cfg["fixed_ratio"])] if cost is not None]
        matched, used = {}, set()
        for _, _, i, j in sorted(pairs):
            if i not in matched and j not in used:
                matched[i] = dets[j]
                used.add(j)
        return matched, [d for j, d in enumerate(dets) if j not in used]

    def update(self, dets, people, now, frame_height=720):
        """dets: [{box, label, score}], people: [box]. 이번에 새로 투기로 확정된 Item 목록을 돌려준다."""
        c = self.cfg
        if self.learn_until is None:
            self.learn_until = now + c["learn_seconds"]
        dt = 0.0 if self.last is None else min(now - self.last, 0.5)
        self.last = now
        self.people.append((now, self._split_people(people, now, frame_height)))
        while now - self.people[0][0] > c["origin_seconds"]:
            self.people.popleft()

        matched, new = self._match(self._dedupe(dets))
        alerts, kept = [], []
        for i, it in enumerate(self.items):
            det = matched.get(i)
            it.visible = det is not None
            it.attended = self._is_attended(it, now)
            if it.visible:
                it.box, it.score, it.lost, it.touched = det["box"], det["score"], 0.0, False
                if not it.fixed:
                    it.label = det["label"]
                    if distance(it.box, it.anchor) > c["move_ratio"]:
                        it.anchor, it.alone = it.box, 0.0
                        it.owner = self._find_owner(it.box, now) or it.owner
                        it.attended = self._is_attended(it, now)
                    if not it.attended:
                        it.alone += dt
                        if it.alone >= c["alone_seconds"]:
                            it.alerted = it.fixed = True      # 경고한 뒤에는 자리로 기억해 다시 울리지 않는다
                            it.anchor = it.box
                            alerts.append(it)
            else:
                it.touched = it.touched or it.attended
                if not self._person_near(it.anchor if it.fixed else it.box, 0.0, 1.0, now):
                    it.lost += dt               # 사람에게 가려진 동안은 사라졌다고 보지 않는다
            if not it.fixed:
                keep = c["lost_seconds"]
            else:                               # 사람이 다녀간 뒤 비었으면 가져간 것, 아니면 잠깐 못 잡은 것
                keep = c["vacated_seconds"] if it.touched else c["background_memory_seconds"]
            if it.lost < keep:
                kept.append(it)
        for d in new:
            brought = now >= self.learn_until and self._person_near(d["box"], c["origin_ratio"], c["origin_seconds"], now)
            it = Item(self.next_id, d, fixed=not brought)
            it.owner = self._find_owner(d["box"], now) if brought else None
            it.attended = self._is_attended(it, now)
            kept.append(it)
            self.next_id += 1
        self.items = kept
        return alerts
