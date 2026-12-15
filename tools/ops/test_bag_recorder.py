"""Test mission rosbag command, retention and process stop. / 임무 rosbag 명령·보관·종료를 시험한다."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / 'backend'))
import bag_recorder as b  # noqa: E402

GB = 1024 ** 3
DAY = 24 * 3600


class BagRecorderTests(unittest.TestCase):
    def test_record_command(self):
        cmd = b.record_command('/x/bag1', ('/scan', '/tf'))
        self.assertEqual(cmd[:7], ['ros2', 'bag', 'record', '-s', 'mcap', '-o', '/x/bag1'])
        self.assertNotIn('--snapshot-mode', cmd)
        snap = b.record_command('/x/s', ('/scan',), snapshot=True, cache_bytes=1000)
        self.assertEqual(snap[-3:], ['--snapshot-mode', '--max-cache-size', '1000'])

    def test_select_by_age_then_size_oldest_first(self):
        now = 100 * DAY
        entries = [('a', 5 * GB, now - 20 * DAY), ('b', 8 * GB, now - 3 * DAY), ('c', 8 * GB, now - 2 * DAY),
                   ('d', 8 * GB, now - 1 * DAY)]
        chosen = [e[0] for e in b.select_deletions(entries, now, max_bytes=20 * GB, max_age_s=14 * DAY)]
        self.assertEqual(chosen, ['a', 'b'])            # a: age; then 24 GB > 20 -> b / 기간, 이어서 크기
        self.assertEqual(b.select_deletions(entries[1:3], now, max_bytes=20 * GB), [])

    def test_protected_bag_is_never_chosen(self):
        now = 100 * DAY
        entries = [('active', 30 * GB, now - 30 * DAY), ('old', 1 * GB, now - 1 * DAY)]
        chosen = [e[0] for e in b.select_deletions(entries, now, max_bytes=20 * GB, protect=('active',))]
        self.assertEqual(chosen, ['old'])

    def test_prune_only_bag_folders_under_root(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'bags'
            for name, age in (('old', 30), ('new', 1)):
                p = root / name
                p.mkdir(parents=True)
                (p / 'metadata.yaml').write_text('x')
                t = time.time() - age * DAY
                os.utime(p, (t, t))
            (root / 'notes').mkdir()                     # not a bag / bag 아님
            removed = b.prune(root, max_age_s=14 * DAY)
            self.assertEqual([Path(p).name for p, _ in removed], ['old'])
            self.assertEqual(sorted(p.name for p in root.iterdir()), ['new', 'notes'])

    def test_disk_check(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(b.disk_ok(d, min_free=1))
            self.assertFalse(b.disk_ok(d, min_free=10 ** 18))

    def test_stop_sends_sigint_to_group(self):
        script = 'import signal,sys,time\nsignal.signal(signal.SIGINT, lambda *a: sys.exit(7))\ntime.sleep(30)\n'
        p = b.BagProcess([sys.executable, '-c', script])
        time.sleep(0.5)
        self.assertTrue(p.running())
        self.assertEqual(p.stop(timeout=5), 7)          # clean exit code from the SIGINT handler / SIGINT 처리기 종료 코드
        self.assertFalse(p.running())


if __name__ == '__main__':
    unittest.main()
