"""Test the error snapshot trigger. / 오류 스냅샷 트리거를 시험한다."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / 'backend'))
import snapshot_recorder as s  # noqa: E402


class FakeProc:
    def __init__(self):
        self.alive = True

    def running(self):
        return self.alive

    def stop(self):
        self.alive = False


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = [1000.0]
        self.calls, self.starts = [], []

        def start(out):
            self.starts.append(out)
            return FakeProc()
        self.rec = s.SnapshotRecorder(Path(self.tmp.name) / 'bags', start=start,
                                      call=lambda: self.calls.append(self.t[0]) or True, clock=lambda: self.t[0])

    def tearDown(self):
        self.tmp.cleanup()

    def test_one_snapshot_30_s_after_the_error(self):
        self.assertTrue(self.rec.ensure_running())
        self.rec.trigger()
        self.t[0] += 10
        self.rec.trigger()                          # a second error joins the pending one / 대기 중에 합쳐짐
        self.assertIsNone(self.rec.tick())
        self.t[0] += 21
        loc = self.rec.tick()
        self.assertEqual(self.calls, [1031.0])
        self.assertTrue(loc.endswith(self.starts[0].name))
        self.t[0] += 60
        self.assertIsNone(self.rec.tick())          # nothing pending / 대기 없음

    def test_no_snapshot_without_recorder(self):
        self.rec.trigger()
        self.t[0] += 31
        self.assertIsNone(self.rec.tick())
        self.assertEqual(self.calls, [])

    def test_restart_is_rate_limited(self):
        self.rec.ensure_running()
        self.rec.process.alive = False
        self.t[0] += 10
        self.assertFalse(self.rec.ensure_running())  # within 60 s / 60초 안
        self.t[0] += 60
        self.assertTrue(self.rec.ensure_running())
        self.assertEqual(len(self.starts), 2)

    def test_ros_shell_sets_domain(self):
        argv = s.ros_shell('ros2 topic list', 25)
        self.assertEqual(argv[:2], ['/bin/bash', '-c'])
        self.assertIn('ROS_DOMAIN_ID=25', argv[2])


if __name__ == '__main__':
    unittest.main()
