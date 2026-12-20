"""Unit tests for backend/ops_store.py on SQLite (prd/ops-data-completion.md P1-P5).

한글: 경보·이벤트 검색·장소·검출 저장소 시험(SQLite).
"""
import sys
from pathlib import Path
import unittest

from sqlalchemy import create_engine, text

sys.path.insert(0, str(Path(__file__).resolve().parent / 'backend'))
from diagnostics_events import DiagnosticsTracker  # noqa: E402
import ops_store as S  # noqa: E402


def engine():
    e = create_engine('sqlite:///:memory:')
    S.ensure_schema(e)
    with e.begin() as c:
        c.execute(text('CREATE TABLE robot_events (id INTEGER PRIMARY KEY AUTOINCREMENT, '
                       'recorded_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP, severity TEXT, source TEXT, message TEXT)'))
    return e


class Alerts(unittest.TestCase):
    def test_open_escalate_clear_and_reopen(self):
        e = engine()
        S.apply_transitions(e, [('jetrover/sensor/lidar', 'WARN', '5 Hz')])
        S.apply_transitions(e, [('jetrover/sensor/lidar', 'ERROR', 'never received')])
        rows, _ = S.list_alerts(e, open_only=True)
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]['severity'], rows[0]['message']), ('error', 'never received'))
        # 내려가도 심각도는 유지, 문구는 최신 / severity stays, message follows
        S.apply_transitions(e, [('jetrover/sensor/lidar', 'WARN', '9 Hz')])
        self.assertEqual(S.list_alerts(e, open_only=True)[0][0]['severity'], 'error')
        S.apply_transitions(e, [('jetrover/sensor/lidar', 'OK', '14 Hz')])
        self.assertEqual(S.list_alerts(e, open_only=True)[0], [])
        S.apply_transitions(e, [('jetrover/sensor/lidar', 'ERROR', 'again')])
        all_rows, _ = S.list_alerts(e)
        self.assertEqual(len(all_rows), 2)
        self.assertIsNotNone(all_rows[1]['cleared_at'])

    def test_ok_without_open_alert_is_quiet_and_stale_clears(self):
        e = engine()
        self.assertEqual(S.apply_transitions(e, [('a', 'OK', '')]), [])
        S.apply_transitions(e, [('b', 'ERROR', 'x')])
        S.apply_transitions(e, [('b', 'STALE', 'not running')])
        self.assertEqual(S.list_alerts(e, open_only=True)[0], [])

    def test_ack_once_and_cursor(self):
        e = engine()
        for i in range(5):
            S.apply_transitions(e, [(f'n{i}', 'ERROR', 'x')])
        rows, nxt = S.list_alerts(e, limit=2)
        self.assertEqual([r['name'] for r in rows], ['n4', 'n3'])
        rows2, _ = S.list_alerts(e, limit=2, before_id=nxt)
        self.assertEqual([r['name'] for r in rows2], ['n2', 'n1'])
        self.assertTrue(S.acknowledge(e, rows[0]['id'], 'operator'))
        self.assertFalse(S.acknowledge(e, rows[0]['id'], 'operator'))
        self.assertFalse(S.acknowledge(e, 999, 'operator'))

    def test_tracker_transitions_feed_alerts(self):
        e = engine()
        t = DiagnosticsTracker()
        t.update({'items': [{'name': 'jetrover/sensor/imu', 'level': 'ERROR', 'message': 'never'}]})
        S.apply_transitions(e, t.transitions)
        t.update(None)  # node silent / 진단 노드 끊김
        S.apply_transitions(e, t.transitions)
        names = sorted(r['name'] for r in S.list_alerts(e, open_only=True)[0])
        self.assertEqual(names, ['diagnostics/node', 'jetrover/sensor/imu'])


class Events(unittest.TestCase):
    def setUp(self):
        self.e = engine()
        with self.e.begin() as c:
            for sev, src, msg, ts in (('error', 'diagnostics', 'jetrover/sensor/lidar ERROR: never received', '2026-12-19 10:00:00'),
                                      ('info', 'diagnostics', 'jetrover/sensor/lidar recovered (ERROR -> OK)', '2026-12-19 10:05:00'),
                                      ('error', 'diagnostics', 'jetrover/sensor/camera_color ERROR: never received', '2026-12-20 09:00:00'),
                                      ('info', 'dashboard', 'dashboard started', '2026-12-20 09:01:00')):
                c.execute(text('INSERT INTO robot_events (recorded_at, severity, source, message) VALUES (:t, :s, :o, :m)'),
                          {'t': ts, 's': sev, 'o': src, 'm': msg})

    def test_keywords_strip_particles_and_stopwords(self):
        self.assertEqual(S.keywords('라이다 오류 언제 났어?'), ['라이다'])
        self.assertEqual(S.keywords('라이다 고장났어'), ['라이다'])   # symptom words dropped / 증상 낱말 제외
        self.assertEqual(S.expand(S.keywords('카메라가 멈췄던 기록')), ['camera', '멈췄던'])

    def test_search_by_word_severity_and_time(self):
        rows, _ = S.search_events(self.e, q='라이다 오류')
        self.assertEqual(len(rows), 2)
        rows, _ = S.search_events(self.e, q='라이다', severity='error')
        self.assertEqual(len(rows), 1)
        rows, _ = S.search_events(self.e, severity='error', since='2026-12-20')
        self.assertEqual([r['message'][:30] for r in rows], ['jetrover/sensor/camera_color E'])
        rows, nxt = S.search_events(self.e, limit=3)
        self.assertEqual(len(rows), 3)
        self.assertEqual(len(S.search_events(self.e, before_id=nxt)[0]), 1)


class Locations(unittest.TestCase):
    def test_sync_only_when_changed_and_removes_old(self):
        e = engine()
        places = [{'name': 'desk', 'x': 1, 'y': 2, 'yaw': 0, 'type': 'desk', 'description': 'd'},
                  {'name': 'door', 'x': 0, 'y': 0, 'yaw': 1.5, 'type': 'door', 'description': ''}]
        self.assertTrue(S.sync_locations(e, places))
        self.assertFalse(S.sync_locations(e, places))
        self.assertTrue(S.sync_locations(e, places[:1]))
        self.assertEqual([r['name'] for r in S.list_locations(e)], ['desk'])


class Detections(unittest.TestCase):
    def test_recorder_throttles_per_label(self):
        rec = S.DetectionRecorder(period_s=5.0)
        s = {'yolo': {'person': (2, 0.9)}}
        self.assertEqual(len(rec.rows(s, 0.0, 'm1')), 1)
        self.assertEqual(rec.rows(s, 3.0), [])            # within period / 주기 안
        self.assertEqual(rec.rows({'yolo': {'person': (3, 0.8)}}, 6.0)[0]['count'], 3)   # changed / 바뀜
        self.assertEqual(rec.rows({'yolo': {'person': (3, 0.8)}}, 20.0), [])             # same, < 60 s
        self.assertEqual(len(rec.rows({'yolo': {'person': (3, 0.8)}}, 70.0)), 1)         # heartbeat / 1분마다

    def test_store_and_list(self):
        e = engine()
        S.record_detections(e, [{'source': 'yolo', 'label': 'bottle', 'count': 1, 'max_score': 0.7, 'mission_id': None},
                                {'source': 'apriltag', 'label': '0', 'count': 1, 'max_score': 0.95, 'mission_id': 'm'}])
        rows, _ = S.list_detections(e)
        self.assertEqual([r['label'] for r in rows], ['0', 'bottle'])
        self.assertEqual(len(S.list_detections(e, label='bottle')[0]), 1)


if __name__ == '__main__':
    unittest.main()
