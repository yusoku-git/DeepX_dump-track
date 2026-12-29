"""판정 규칙 시험: python3 -m unittest test_rule"""
import os
import unittest

from dump_rule import DumpWatcher, load_config

CFG = load_config(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"))
FPS = 15


def bag(x, y=500):
    return {"box": [x, y, x + 80, y + 100], "label": "backpack", "score": 0.8}


def person(x):
    return [x, 200, x + 150, 620]


class Scene:
    def __init__(self):
        self.w, self.t, self.alerts = DumpWatcher(CFG), 0.0, []

    def run(self, seconds, items=lambda u: [], people=lambda u: []):
        """u는 이 구간에서 0부터 1까지 가는 진행도."""
        n = round(seconds * FPS)
        for k in range(n):
            self.t += 1 / FPS
            self.alerts += self.w.update(items(k / n), people(k / n), self.t)
        return self

    def carry_in(self):
        self.run(3)
        return self.run(2, lambda u: [bag(400 * u)], lambda u: [person(400 * u)])


class RuleTest(unittest.TestCase):
    def test_leave_item_alerts_once(self):
        s = Scene().carry_in()
        s.run(2, lambda u: [bag(400)], lambda u: [person(400 + 700 * u)])
        s.run(3, lambda u: [bag(400)])
        self.assertEqual(len(s.alerts), 0)
        s.run(20, lambda u: [bag(400)])
        self.assertEqual(len(s.alerts), 1)

    def test_owner_stays(self):
        s = Scene().carry_in().run(20, lambda u: [bag(400)], lambda u: [person(420)])
        self.assertEqual(s.alerts, [])

    def test_pass_by_with_bag(self):
        s = Scene().run(3).run(4, lambda u: [bag(1100 * u)], lambda u: [person(1100 * u)]).run(15)
        self.assertEqual(s.alerts, [])

    def test_take_back(self):
        s = Scene().carry_in()
        s.run(2, lambda u: [bag(400)], lambda u: [person(400 + 600 * u)])
        s.run(2, lambda u: [bag(400)])
        s.run(1, lambda u: [bag(400)], lambda u: [person(1000 - 600 * u)])
        s.run(2, lambda u: [bag(400 + 700 * u)], lambda u: [person(400 + 700 * u)]).run(15)
        self.assertEqual(s.alerts, [])

    def test_background_item_with_passer_by(self):
        """원래 있던 물건 앞을 사람이 가리며 지나가도 울리지 않는다."""
        s = Scene().run(5, lambda u: [bag(600)])
        s.run(4, lambda u: [] if 0.35 < u < 0.7 else [bag(600)], lambda u: [person(1100 * u)])
        s.run(15, lambda u: [bag(600)])
        self.assertEqual(s.alerts, [])

    def pass_in_front(self, own, carried):
        """원래 있던 물건(own) 앞을 다른 물건(carried)을 든 사람이 지나간다. 가려진 동안 own은 안 보인다."""
        s = Scene().run(5, lambda u: [own(300)])
        hidden = lambda u: 1130 * (1 - u) < 340 < 1130 * (1 - u) + 150
        s.run(4, lambda u: [carried(1160 * (1 - u) + 30)] + ([] if hidden(u) else [own(300)]), lambda u: [person(1130 * (1 - u))])
        return s.run(15, lambda u: [own(300)])

    def test_background_bottle_with_bag_carrier(self):
        bottle = lambda x: {"box": [x, 560, x + 36, 650], "label": "bottle", "score": 0.8}
        self.assertEqual(self.pass_in_front(bottle, bag).alerts, [])

    def test_background_bag_with_bag_carrier(self):
        self.assertEqual(self.pass_in_front(bag, bag).alerts, [])

    def test_label_flicker_still_alerts(self):
        s = Scene().carry_in().run(1, lambda u: [bag(400)], lambda u: [person(400 + 800 * u)])
        s.run(8, lambda u: [dict(bag(400), label="handbag" if int(u * 120) % 2 else "backpack")])
        self.assertEqual(len(s.alerts), 1)

    @staticmethod
    def seated(u, k=[0]):
        """뒤에 앉은 두 사람. 상자가 조금씩 흔들리고 가끔 한 명을 놓친다."""
        k[0] += 1
        j = (k[0] * 7 % 11) - 5
        two = [[380 + j, 150, 560 + j, 520 + j], [600, 180 + j, 760 + j, 480]]
        return two if k[0] % 9 else two[:1]

    def test_dump_in_front_of_seated_people(self):
        s = Scene().run(3, people=self.seated)
        near = lambda x: [x, 100, x + 400, 720]
        s.run(2, lambda u: [bag(1100 - 600 * u)], lambda u: self.seated(u) + [near(1100 - 600 * u)])
        s.run(1, lambda u: [bag(500)], lambda u: self.seated(u) + [near(500 + 700 * u)])
        s.run(8, lambda u: [bag(500)], self.seated)
        self.assertEqual(len(s.alerts), 1)

    def test_item_beside_seated_people_appearing_late(self):
        """뒤 책상의 물건이 뒤늦게 잡혀도, 앉아 있던 사람만 곁에 있으면 울리지 않는다."""
        s = Scene().run(5, people=self.seated).run(15, lambda u: [bag(500, 400)], self.seated)
        self.assertEqual(s.alerts, [])

    def test_operator_in_front_is_not_ignored(self):
        """처음부터 카메라 바로 앞에 있던 사람(화면 아래에 닿음)이 두고 떠나면 울린다."""
        near = lambda x: [x, 100, x + 400, 718]
        s = Scene().run(3, people=lambda u: [near(400)])
        s.run(3, lambda u: [bag(450)], lambda u: [near(400)])
        self.assertEqual(s.alerts, [])
        s.run(1, lambda u: [bag(450)], lambda u: [near(400 + 900 * u)]).run(8, lambda u: [bag(450)])
        self.assertEqual(len(s.alerts), 1)

    def test_bystander_stops_behind_item(self):
        """주인이 떠난 뒤, 더 먼 뒤쪽에서 돌아다니던 사람이 물건 뒤에 멈춰 서도 울린다."""
        owner = lambda x: [x, 60, x + 400, 718]
        behind = lambda x: [x, 200, x + 150, 470]
        s = Scene().run(3)
        s.run(2, lambda u: [bag(1100 - 600 * u)], lambda u: [owner(1100 - 600 * u), behind(480 * u)])
        s.run(1, lambda u: [bag(500)], lambda u: [owner(500 + 800 * u), behind(480)])
        s.run(8, lambda u: [bag(500)], lambda u: [behind(480)])
        self.assertEqual(len(s.alerts), 1)

    def test_cup_and_its_sleeve_alert_once(self):
        """컵 하나가 컵 전체와 종이 띠, 두 상자로 잡혀도 한 번만 울린다. 가끔 한쪽만 잡힌다."""
        def cup(x, u):
            whole = {"box": [x, 370, x + 210, 720], "label": "cup", "score": 0.5}
            sleeve = {"box": [x + 10, 480, x + 190, 715], "label": "cup", "score": 0.7}
            return [[whole, sleeve], [whole, sleeve], [sleeve], [whole]][int(u * 100) % 4]
        s = Scene().run(3).run(2, lambda u: cup(900 - 400 * u, u), lambda u: [person(900 - 400 * u)])
        s.run(1, lambda u: cup(500, u), lambda u: [person(500 + 800 * u)]).run(10, lambda u: cup(500, u))
        self.assertEqual(len(s.alerts), 1)

    def test_background_item_moved_and_left(self):
        s = Scene().run(5, lambda u: [bag(200)])
        s.run(2, lambda u: [bag(200 + 400 * u)], lambda u: [person(200 + 400 * u)])
        s.run(1, lambda u: [bag(600)], lambda u: [person(600 + 600 * u)]).run(8, lambda u: [bag(600)])
        self.assertEqual(len(s.alerts), 1)

    def test_thrown_item(self):
        """몸에 가려 안 보이다가 조금 떨어진 곳에 나타난 물건."""
        s = Scene().run(3).run(2, people=lambda u: [person(300 * u)])
        s.run(1, lambda u: [bag(700)], lambda u: [person(300 - 300 * u)]).run(8, lambda u: [bag(700)])
        self.assertEqual(len(s.alerts), 1)

    def test_flicker_still_alerts(self):
        s = Scene().carry_in().run(1, lambda u: [bag(400)], lambda u: [person(400 + 800 * u)])
        s.run(12, lambda u: [bag(400)] if int(u * 180) % 3 else [])
        self.assertEqual(len(s.alerts), 1)

    def test_same_spot_after_removal_alerts_again(self):
        s = Scene().run(5, lambda u: [bag(400)])
        s.run(2, people=lambda u: [person(400 + 700 * u)]).run(6)
        s.run(1, people=lambda u: [person(1100 - 700 * u)])
        s.run(2, lambda u: [bag(400)], lambda u: [person(400 + 700 * u)]).run(8, lambda u: [bag(400)])
        self.assertEqual(len(s.alerts), 1)


if __name__ == "__main__":
    unittest.main()
