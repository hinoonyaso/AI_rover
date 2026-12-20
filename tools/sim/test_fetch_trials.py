"""Unit tests of fetch_trials pure helpers. Run: python3 tools/sim/test_fetch_trials.py"""
import math
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_trials as F  # noqa: E402
import yaml  # noqa: E402


class FetchTrialTests(unittest.TestCase):
    def test_drop_target_ahead_of_user(self):
        x, y = F.drop_target((0.4, 0.6, math.pi), 0.22)
        self.assertAlmostEqual(x, 0.18)
        self.assertAlmostEqual(y, 0.6)

    def test_cube_spot_in_front_of_desk_stop(self):
        x, y, yaw = F.cube_spot((0.5, 1.30, math.pi / 2), 0.24, 0.0, random.Random(1))
        self.assertAlmostEqual(x, 0.5)
        self.assertAlmostEqual(y, 1.54)
        self.assertLessEqual(abs(math.degrees(yaw)), 30)

    def test_parse_runner_lines(self):
        self.assertEqual(F.parse_runner_line('MISSION_STAGE fetch_pick red\n'), ('stage', 'fetch_pick red'))
        kind, value = F.parse_runner_line('MISSION_RESULT {"state": "succeeded", "steps": []}\n')
        self.assertEqual((kind, value['state']), ('result', 'succeeded'))
        self.assertIsNone(F.parse_runner_line('[INFO] something'))
        self.assertIsNone(F.parse_runner_line('MISSION_RESULT {broken'))

    def test_layout_is_consistent(self):
        layout = yaml.safe_load(open(F.LAYOUT))
        tag = layout['fetch']['tag']
        place = layout['places']['fetch_desk']
        # desk stop pose = tag + standoff along the face normal / 정차점 = 태그 + 법선 방향 standoff
        sx = tag['x'] + place['standoff_m'] * math.cos(tag['yaw'])
        sy = tag['y'] + place['standoff_m'] * math.sin(tag['yaw'])
        self.assertAlmostEqual(sx, 0.7, places=3)
        self.assertAlmostEqual(sy, 1.20, places=3)
        desk = layout['fetch']['stations']['desk']
        self.assertEqual((desk['x'], desk['y']), (place['approach']['x'], place['approach']['y']))


if __name__ == '__main__':
    unittest.main()
