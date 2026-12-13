"""servo_common unit tests (no ROS). / servo_common 단위 시험(ROS 불필요)."""
import math
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from servo_common import (clamp_task, key_task, pitch_axis, quat_to_matrix, servo_slow_time,  # noqa: E402
                          task_twist, tool_pitch)


def rot_about(axis, angle):
    axis = np.asarray(axis, dtype=float) / np.linalg.norm(axis)
    k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    return np.eye(3) + math.sin(angle) * k + (1 - math.cos(angle)) * k @ k


class ServoCommonTests(unittest.TestCase):
    def test_positive_pitch_tips_the_facing_direction_down(self):
        # 한글: 팔이 어느 쪽을 보든 양의 숙임은 그 방향을 아래로 기울인다.
        for j1 in (0.0, 0.7, -1.2):
            facing = np.array([math.cos(j1), math.sin(j1), 0.0])
            tipped = rot_about(pitch_axis(j1), 0.1) @ facing
            self.assertLess(tipped[2], -0.09)
            self.assertAlmostEqual(float(np.dot(pitch_axis(j1), facing)), 0.0)

    def test_keys_map_to_one_axis(self):
        np.testing.assert_allclose(key_task('w', 0.03, 0.2), [0.03, 0, 0, 0])
        np.testing.assert_allclose(key_task('d', 0.03, 0.2), [0, -0.03, 0, 0])
        np.testing.assert_allclose(key_task('f', 0.03, 0.2), [0, 0, -0.03, 0])
        np.testing.assert_allclose(key_task('q', 0.03, 0.2), [0, 0, 0, 0.2])
        np.testing.assert_allclose(key_task('x', 0.03, 0.2), [0, 0, 0, 0])

    def test_clamp_keeps_direction(self):
        out = clamp_task([0.06, 0.08, 0.0, 0.9], 0.05, 0.3)
        self.assertAlmostEqual(float(np.linalg.norm(out[:3])), 0.05)
        np.testing.assert_allclose(out[:2] / np.linalg.norm(out[:2]), [0.6, 0.8])
        self.assertEqual(out[3], 0.3)
        np.testing.assert_allclose(clamp_task([0.01, 0, 0, -0.1], 0.05, 0.3), [0.01, 0, 0, -0.1])

    def test_task_twist_has_no_roll_about_the_arm_direction(self):
        lin, ang = task_twist([0.01, 0.0, 0.0], 0.2, 0.5)
        np.testing.assert_allclose(lin, [0.01, 0, 0])
        self.assertAlmostEqual(float(np.dot(ang, [math.cos(0.5), math.sin(0.5), 0])), 0.0)
        self.assertAlmostEqual(float(np.linalg.norm(ang)), 0.2)

    def test_tool_pitch(self):
        self.assertAlmostEqual(tool_pitch(np.eye(3)), -math.pi / 2)         # tool z up / 위를 봄
        down = rot_about([0, 1, 0], math.pi)                                # tool z down / 아래를 봄
        self.assertAlmostEqual(tool_pitch(down), math.pi / 2)
        level = rot_about([0, 1, 0], math.pi / 2)                           # tool z along +x / 수평
        self.assertAlmostEqual(tool_pitch(level), 0.0, places=6)
        np.testing.assert_allclose(quat_to_matrix(0, 0, 0, 1), np.eye(3))



class TestServoSlowTime(unittest.TestCase):
    def test_time_to_ten_percent_of_the_level(self):
        samples = [(t / 100, 0.2) for t in range(0, 100)] + [(1.0 + t / 100, 0.2 * (1 - t / 30)) for t in range(40)]
        self.assertAlmostEqual(servo_slow_time(samples, 1.0), 0.275, delta=0.011)   # 10 % at 0.27~0.28

    def test_none_without_motion_or_stop(self):
        self.assertIsNone(servo_slow_time([(0.5, 0.0), (1.2, 0.0)], 1.0))
        self.assertIsNone(servo_slow_time([(t / 10, 0.2) for t in range(20)], 1.0))


if __name__ == '__main__':
    unittest.main()
