"""Pure helpers of servo_timeline.py (no ROS). 한글: 단계별 기록 도구의 순수 함수 시험."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from servo_timeline import active_window, jog_integral, summarise, value_at  # noqa: E402


def ramp(t0, t1, dt, v):
    out, t = [], t0
    while t <= t1 + 1e-9:
        out.append((round(t, 6), {'joint1': 0.0, 'joint2': v, 'joint3': 0.0, 'joint4': 0.0}))
        t += dt
    return out


class Helpers(unittest.TestCase):
    def test_integral_and_window(self):
        jog = [(0.0, {'joint2': 0.0})] + ramp(1.0, 3.0, 0.02, 0.2) + [(3.02, {'joint2': 0.0})]
        self.assertEqual(active_window(jog), (1.0, 3.0))
        self.assertAlmostEqual(jog_integral(ramp(1.0, 3.0, 0.02, 0.2))['joint2'], 0.4, places=6)

    def test_integral_caps_gaps(self):
        jog = [(0.0, {'joint2': 1.0}), (5.0, {'joint2': 1.0})]          # a 5 s hole counts as 0.1 s
        self.assertAlmostEqual(jog_integral(jog)['joint2'], 0.1)

    def test_value_at(self):
        s = [(0.0, {'joint2': 0.0}), (1.0, {'joint2': 0.5}), (2.0, {'joint2': 1.0})]
        self.assertEqual(value_at(s, 1.5, 'joint2'), 0.5)
        self.assertEqual(value_at(s, -1.0, 'joint2'), 0.0)
        self.assertEqual(value_at(s, 9.0, 'joint2'), 1.0)

    def test_summarise(self):
        jog = ramp(1.0, 3.0, 0.02, 0.2)
        servo = [(1.0, {'joint2': 0.0}), (3.0, {'joint2': 0.3}), (4.0, {'joint2': 0.3})]
        states = [(1.0, {'joint2': 0.0}), (4.0, {'joint2': 0.28})]
        wall = [(t, t * 2.0) for t, _ in jog]
        s = summarise(jog, servo, states, wall)
        self.assertEqual(s['joints']['joint2'], {'jog_integral': 0.4, 'servo_delta': 0.3, 'actual_delta': 0.28})
        self.assertEqual(s['window_sim_s'], 2.0)
        self.assertEqual(s['window_wall_s'], 4.0)
        self.assertEqual(s['jog_rate_sim_hz'], 50.0)
        self.assertEqual(summarise([], [], [], [])['error'], 'no non-zero jog commands')


if __name__ == '__main__':
    unittest.main()
