"""Unit tests for mission_view_relay (no ROS). / 중계 노드 단위 시험(ROS 없음)."""
import json
import unittest

from mission_view_relay import MAX_POINTS, downsample, path_line


class RelayTest(unittest.TestCase):
    def test_short_path_kept(self):
        self.assertEqual(downsample([(0, 0), (1, 1)]), [(0, 0), (1, 1)])

    def test_long_path_keeps_ends_and_limit(self):
        points = [(i * 0.01, 0.0) for i in range(1000)]
        kept = downsample(points)
        self.assertEqual(len(kept), MAX_POINTS)
        self.assertEqual(kept[0], points[0])
        self.assertEqual(kept[-1], points[-1])

    def test_non_finite_dropped(self):
        self.assertEqual(downsample([(0, 0), (float('nan'), 1), (2, float('inf'))]), [(0, 0)])

    def test_line_fits_pipe_buf(self):
        line = path_line([(-12.3456 + i, -12.3456) for i in range(5000)])
        self.assertLess(len(line.encode()), 4096)
        data = json.loads(line[len('MISSION_PATH '):])
        self.assertEqual(len(data['points']), MAX_POINTS)
        self.assertEqual(data['points'][0], [-12.35, -12.35])


if __name__ == '__main__':
    unittest.main()
