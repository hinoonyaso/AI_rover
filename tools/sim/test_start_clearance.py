"""Unit tests for start_clearance (run: python3 tools/sim/test_start_clearance.py)."""
import math
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from start_clearance import footprint_clear, occupied_points, read_pgm  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


class StartClearanceTests(unittest.TestCase):
    def test_run_c_trial10_start_is_blocked(self):
        # Wall corner (0.77, 0.14) inside the rotated footprint (run C trial 10). / run C 10회 출발점
        self.assertFalse(footprint_clear(0.925, 0.299, math.radians(73.9), [(0.77, 0.14)], margin=0.0))

    def test_succeeded_start_is_clear(self):
        self.assertTrue(footprint_clear(0.992, 0.366, math.radians(85.0), [(0.77, 0.14)], margin=0.03))

    def test_margin_grows_footprint(self):
        point = [(0.0, 0.17)]  # 2 cm beyond the half width / 반 폭보다 2 cm 밖
        self.assertTrue(footprint_clear(0, 0, 0, point, margin=0.0))
        self.assertFalse(footprint_clear(0, 0, 0, point, margin=0.03))

    def test_pgm_with_comment(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'm.pgm'
            path.write_bytes(b'P5\n# c\n2 1\n255\n' + bytes([0, 254]))
            self.assertEqual(read_pgm(path).tolist(), [[0, 254]])

    def test_real_map_flags_trial10_only(self):
        points = occupied_points(ROOT / 'maps/lap2_20261005.yaml')
        self.assertFalse(footprint_clear(0.925, 0.299, math.radians(73.9), points))
        for start in [(0.992, 0.366, 85.0), (1.049, 0.46, 77.6), (1.078, 0.375, 74.1)]:
            self.assertTrue(footprint_clear(start[0], start[1], math.radians(start[2]), points))


if __name__ == '__main__':
    unittest.main()
