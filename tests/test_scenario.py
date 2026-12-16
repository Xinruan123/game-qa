import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from qa import scenario
from qa.link import LinkError
from qa.scenario import BLOCKED, FAIL, PASS, Runner, lint


class FakeLink:
    """假插件：按 E 会把 chest 从 Unlocked 变成 Open；鼠标每像素转 0.2 度；按住 W 朝视线走。"""
    def __init__(self, **state):
        self.s = {"chest": "Unlocked", "bag": 1, "player": {"pos": {"x": 0, "y": 0, "z": 0}},
                  "camera": {"pos": {"x": 0, "y": 1, "z": 0}, "yaw": 0, "pitch": 0}, "spot": {"x": 5, "y": 1, "z": 5}, **state}
        self.scale, self.scales, self.broken, self.gm = 1, [], False, []

    def call(self, target, function, **p):
        if self.broken:
            raise LinkError("断了")
        if function == "State":
            return json.dumps(self.s)
        self.gm.append(p["line"])

    def press(self, key):
        if key == "E" and self.s["chest"] == "Unlocked":
            self.s["chest"], self.s["bag"] = "Open", self.s["bag"] + 1
        if key == "断线":
            self.broken = True
            raise LinkError("断了")

    def hold(self, key, seconds):
        import math
        a = math.radians(self.s["camera"]["yaw"])
        for who in ("player", "camera"):
            self.s[who]["pos"]["x"] += math.sin(a) * seconds * 6
            self.s[who]["pos"]["z"] += math.cos(a) * seconds * 6

    def mouse_move(self, dx, dy):
        self.s["camera"]["yaw"] += dx * 0.2
        self.s["camera"]["pitch"] -= dy * 0.2

    def time_scale(self, v):
        self.scales.append(v)

    def record(self, cb):
        pass

    def stop_record(self):
        pass


def play(link, steps, setup=()):
    with tempfile.TemporaryDirectory() as out, mock.patch.object(scenario.time, "sleep"):
        r = Runner(link, {"name": "x", "goal": "x", "setup": list(setup), "steps": steps}, {}, out)
        return r.run()


class Lint(unittest.TestCase):
    def ok(self, **kw):
        return lint({"name": "n", "goal": "g", "steps": [{"press": "E"}], **kw})

    def test_good(self):
        self.assertEqual(self.ok(setup=[{"gm": "a"}]), [])

    def test_gm_only_in_setup(self):
        self.assertTrue(self.ok(steps=[{"gm": "a"}]))
        self.assertTrue(self.ok(steps=[{"clip": "a", "seconds": 1, "during": [{"gm": "a"}]}]))

    def test_bad(self):
        for step in ({"waitUntil": {"a": 1}}, {"飞": 1}, {"press": "E", "多余": 1}, {"check": {"a": {"大于": 1}}}, {"hold": "W"}):
            self.assertTrue(self.ok(steps=[step]), step)
        self.assertTrue(self.ok(look=[{"at": "没有", "ask": "?"}]))


class Verdicts(unittest.TestCase):
    OPEN = [{"remember": "bag", "as": "before"}, {"press": "E"}, {"waitUntil": {"chest": "Open"}, "timeout": 0.1},
            {"check": {"bag": {"moreThan": "{before}"}}}]

    def test_pass(self):
        self.assertEqual(play(FakeLink(), self.OPEN), (PASS, ""))

    def test_locked_chest_fails(self):
        verdict, why = play(FakeLink(chest="Locked"), self.OPEN)
        self.assertEqual(verdict, FAIL)
        self.assertIn("Locked", why)

    def test_setup_not_reached_is_blocked(self):
        verdict, _ = play(FakeLink(chest="Locked"), self.OPEN, [{"waitUntil": {"chest": "Unlocked"}, "timeout": 0.1}])
        self.assertEqual(verdict, BLOCKED)

    def test_disconnect_is_blocked(self):
        self.assertEqual(play(FakeLink(), [{"press": "断线"}])[0], BLOCKED)

    def test_missing_state_in_check_fails_and_in_remember_blocks(self):
        self.assertEqual(play(FakeLink(), [{"check": {"无": 1}}])[0], FAIL)
        self.assertEqual(play(FakeLink(), [{"remember": "无", "as": "a"}])[0], BLOCKED)

    def test_fill_keeps_text(self):
        link = FakeLink()
        play(link, [{"wait": 0}], [{"gm": "tp {spot.x} {spot.z}"}])
        self.assertEqual(link.gm, ["tp 5 5"])


class Moving(unittest.TestCase):
    def test_look_and_walk(self):
        link = FakeLink()
        self.assertEqual(play(link, [{"goTo": "spot", "within": 1.5, "timeout": 5}, {"lookAt": "spot"}])[0], PASS)

    def test_time_scale_restored_when_clip_breaks(self):
        link = FakeLink()
        verdict, _ = play(link, [{"clip": "a", "slow": 0.2, "seconds": 0, "during": [{"press": "断线"}]}])
        self.assertEqual((verdict, link.scales), (BLOCKED, [0.2, 1]))


if __name__ == "__main__":
    unittest.main()
