"""Pure helpers of cube_repeatability.py (no ROS graph, no Gazebo). 한글: 반복 측정 도구의 순수 함수 시험."""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cube_repeatability import fold_yaw, parse_gz_pose, robot_from_world, summarise, world_from_robot  # noqa: E402

GZ_OUT = """Requesting state for world [jetrover_room]...

Model: [12]
  - Name: object_1
  - Pose [ XYZ (m) ] [ RPY (rad) ]:
              [0.330000 1.020000 0.015000]
              [0.000000 -0.000000 0.523599]
"""


class Helpers(unittest.TestCase):
    def test_parse(self):
        (x, y, z), (r, p, yaw) = parse_gz_pose(GZ_OUT)
        self.assertEqual((x, y, z), (0.33, 1.02, 0.015))
        self.assertAlmostEqual(yaw, math.radians(30), places=5)
        with self.assertRaises(ValueError):
            parse_gz_pose('Model not found')

    def test_fold_yaw(self):
        for deg, want in ((0, 0), (44, 44), (46, -44), (-46, 44), (90, 0), (120, 30), (-100, -10)):
            self.assertAlmostEqual(math.degrees(fold_yaw(math.radians(deg))), want, places=9)

    def test_frames_round_trip(self):
        robot = (0.45, 0.75, math.pi / 2)
        wx, wy = world_from_robot(robot, 0.27, 0.12)
        self.assertAlmostEqual(wx, 0.33)
        self.assertAlmostEqual(wy, 1.02)
        x, y = robot_from_world(robot, wx, wy)
        self.assertAlmostEqual(x, 0.27)
        self.assertAlmostEqual(y, 0.12)

    def test_summarise(self):
        truth = (0.27, 0.12, 0.03, math.radians(10))
        samples = [(0.272, 0.12, 0.03, math.radians(11)), (0.274, 0.12, 0.03, math.radians(9 + 90))]
        s = summarise(samples, truth)
        self.assertEqual(s['n'], 2)
        self.assertEqual(s['bias_mm'], [3.0, 0.0, 0.0])
        self.assertEqual(s['std_mm'][0], 1.0)
        self.assertEqual(s['xy_err_max_mm'], 4.0)
        self.assertEqual(s['yaw_bias_deg'], 0.0)              # +1 and -1 (90 deg apart is the same face)
        self.assertEqual(s['yaw_err_max_deg'], 1.0)


if __name__ == '__main__':
    unittest.main()
