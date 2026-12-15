"""Test /diagnostics snapshot, freshness and events. / 진단 스냅샷·신선도·이벤트를 시험한다."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent / 'backend'))
from diagnostics_events import DiagnosticsTracker, diagnostics_snapshot, fresh_diagnostics  # noqa: E402


def item(name, level, message='m'):
    return {'name': name, 'level': level, 'message': message}


class DiagnosticsEventsTests(unittest.TestCase):
    def test_snapshot_from_messages(self):
        statuses = [SimpleNamespace(name='jetrover/battery', level=b'\x01', message='10.30 V < 10.5 V'),
                    SimpleNamespace(name='jetrover/nav2', level=3, message='Nav2 not running')]
        snap = diagnostics_snapshot(statuses, 100.0)
        self.assertEqual(snap['received_at'], 100.0)
        self.assertEqual([i['level'] for i in snap['items']], ['WARN', 'STALE'])

    def test_freshness(self):
        data = {'diagnostics': {'received_at': 98.0, 'items': [item('a', 'OK'), item('b', 'BOGUS')]}}
        fresh = fresh_diagnostics(data, 100.0, 99.0)
        self.assertEqual(fresh['age_seconds'], 2.0)
        self.assertEqual([i['name'] for i in fresh['items']], ['a'])          # invalid level dropped / 잘못된 값 제외
        self.assertIsNone(fresh_diagnostics(data, 104.0, 99.0))               # 6 s old / 6초 지남
        self.assertIsNone(fresh_diagnostics({'diagnostics': {'received_at': 100.0, 'items': []}}, 100.0, 99.0))
        self.assertIsNone(fresh_diagnostics({}, 100.0, 99.0))

    def test_events_on_enter_and_recovery_only(self):
        t = DiagnosticsTracker()
        ev = t.update({'items': [item('imu', 'OK'), item('nav2', 'STALE'), item('lidar', 'ERROR', 'never received')]})
        self.assertEqual(ev, [('error', 'diagnostics', 'lidar ERROR: never received')])
        self.assertEqual(t.update({'items': [item('imu', 'OK'), item('lidar', 'ERROR')]}), [])   # no repeat / 반복 없음
        ev = t.update({'items': [item('imu', 'WARN', 'slow'), item('lidar', 'OK', '14 Hz')]})
        self.assertEqual(ev, [('warning', 'diagnostics', 'imu WARN: slow'),
                              ('info', 'diagnostics', 'lidar recovered (ERROR -> OK): 14 Hz')])
        self.assertEqual(t.update({'items': [item('nav2', 'OK')]}), [])        # STALE -> OK is quiet / 조용히

    def test_node_silent_is_one_event(self):
        t = DiagnosticsTracker()
        self.assertEqual(t.update(None), [])                                  # never seen / 처음부터 없음
        t.update({'items': [item('imu', 'OK')]})
        self.assertEqual(t.update(None), [('warning', 'diagnostics', 'diagnostics node silent (no /diagnostics for 5 s)')])
        self.assertEqual(t.update(None), [])
        self.assertEqual(t.update({'items': [item('imu', 'OK')]}), [('info', 'diagnostics', 'diagnostics node back')])


if __name__ == '__main__':
    unittest.main()
