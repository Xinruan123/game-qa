import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from qa import motion


def swing(windup_el, end_az, end_el, windup=0.15, strike=0.1, rate=200):
    """刃从正前方先抬到 windup_el（蓄力），再快速挥到 (end_az, end_el)。"""
    trace, t = [], 0.0
    def put(az, el):
        a, e = math.radians(az), math.radians(el)
        tip = {"x": math.sin(a) * math.cos(e), "y": math.sin(e), "z": math.cos(a) * math.cos(e)}
        trace.append({"t": t, "state": {"p": {"hilt": {"x": 0, "y": 0, "z": 0}, "tip": tip}}})
    for i in range(10):
        put(0, 0); t += 1 / rate
    n = int(windup * rate)
    for i in range(n):
        put(0, windup_el * (i + 1) / n); t += 1 / rate
    n = int(strike * rate)
    for i in range(n):
        u = (i + 1) / n
        put(end_az * u, windup_el + (end_el - windup_el) * u); t += 1 / rate
    for i in range(20):
        put(end_az, end_el); t += 1 / rate
    return trace


class Motion(unittest.TestCase):
    def test_same_swing_passes(self):
        a = motion.measure(swing(60, -70, -30), "p")
        b = motion.measure(swing(60, -70, -30), "p")
        self.assertEqual(motion.compare(a, b, None), [])
        self.assertAlmostEqual(a["windupAngle"], 60, delta=3)

    def test_flat_swing_without_windup_fails(self):
        a = motion.measure(swing(8, -80, 8, windup=0.03), "p")   # 第一人称：几乎不蓄力、平着扫
        b = motion.measure(swing(60, -70, -30), "p")             # 第三人称：举高再斜劈
        self.assertEqual(motion.compare(a, b, None), [], "默认不按指向判定")
        wrong = motion.compare(a, b, {"meanGap": 25})
        self.assertTrue(any("指向" in w for w in wrong))

    def test_visible_ratio(self):
        trace = [{"state": {"s": {"x": x, "y": 0.5, "front": True}}} for x in (0.5, 0.5, 1.2, 0.5)]
        self.assertEqual(motion.visible(trace, "s"), 0.75)


if __name__ == "__main__":
    unittest.main()
