"""Unit tests for backend/ops_store.py and knowledge_meta.py (prd/ops-data-completion.md P1-P5, plan F).

The same tests run on three databases (plan F: "the same test passes on MySQL, SQLite and PostgreSQL"):
  OPS_TEST_DB=sqlite (default)  in-memory
  OPS_TEST_DB=mysql             a scratch database on the ops MySQL socket, dropped afterwards
  OPS_TEST_DB=postgresql        OPS_TEST_PG_URL (a disposable database; its tables are dropped and recreated)
한글: 경보·이벤트 검색·장소·검출 저장소와 지식 메타 표 시험. 같은 시험을 SQLite·MySQL·PostgreSQL에서 돌린다.
"""
import os
import sys
from pathlib import Path
import unittest
from uuid import uuid4

from sqlalchemy import create_engine, text

sys.path.insert(0, str(Path(__file__).resolve().parent / 'backend'))
from diagnostics_events import DiagnosticsTracker  # noqa: E402
import knowledge_meta as K  # noqa: E402
import ops_store as S  # noqa: E402

BACKEND = os.environ.get('OPS_TEST_DB', 'sqlite')
SOCKET = Path.home() / '.local/share/jetinspect-ops/mysql-run/mysql.sock'
SCRATCH = {}
TABLES = ('alerts', 'locations', 'detections', 'robot_events', 'document_chunks', 'documents')
EVENTS_DDL = {
    'sqlite': 'id INTEGER PRIMARY KEY AUTOINCREMENT, recorded_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP',
    'mysql': 'id BIGINT AUTO_INCREMENT PRIMARY KEY, recorded_at TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)',
    'postgresql': 'id BIGSERIAL PRIMARY KEY, recorded_at TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)'}


def setUpModule():
    if BACKEND == 'mysql':
        import pymysql
        SCRATCH['db'] = 'jetinspect_test_' + uuid4().hex[:12]
        SCRATCH['admin'] = pymysql.connect(user='root', unix_socket=str(SOCKET), autocommit=True)
        with SCRATCH['admin'].cursor() as cur:
            cur.execute(f"CREATE DATABASE `{SCRATCH['db']}` CHARACTER SET utf8mb4")
        SCRATCH['url'] = f"mysql+pymysql://root@localhost/{SCRATCH['db']}?unix_socket={SOCKET}"
    elif BACKEND == 'postgresql':
        SCRATCH['url'] = os.environ['OPS_TEST_PG_URL']


def tearDownModule():
    if BACKEND == 'mysql':
        with SCRATCH['admin'].cursor() as cur:
            cur.execute(f"DROP DATABASE `{SCRATCH['db']}`")
        SCRATCH['admin'].close()


def engine():
    if BACKEND == 'sqlite':
        e = create_engine('sqlite:///:memory:')
    else:
        e = SCRATCH.get('engine') or create_engine(SCRATCH['url'])
        SCRATCH['engine'] = e
        with e.begin() as c:   # fresh tables per test / 시험마다 새 표
            for table in TABLES:
                c.execute(text(f'DROP TABLE IF EXISTS {table}'))
    S.ensure_schema(e)
    K.ensure_schema(e)
    with e.begin() as c:
        c.execute(text(f'CREATE TABLE robot_events ({EVENTS_DDL[e.dialect.name]}, '
                       'severity VARCHAR(16), source VARCHAR(64), message TEXT)'))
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



def point(pid, source, offset, body, doc_sha='d' * 64):
    return (pid, {'source': source, 'classification': '기록', 'modified': 1.5, 'offset': offset, 'text': body,
                  'sha256': doc_sha})


class KnowledgeMeta(unittest.TestCase):
    def setUp(self):
        self.e = engine()
        self.points = [point('p1', 'a.md', 0, 'alpha'), point('p2', 'a.md', 320, 'beta'), point('p3', 'b.md', 0, 'gamma')]

    def test_sync_then_check_matches(self):
        self.assertEqual(K.sync(self.e, 'knowledge_g1', self.points), {'documents': 2, 'chunks': 3})
        result = K.check(self.e, 'knowledge_g1', self.points)
        self.assertTrue(result['ok'], result)
        with self.e.connect() as c:
            docs = {r[0]: r[1] for r in c.execute(text('SELECT source, chunk_count FROM documents'))}
        self.assertEqual(docs, {'a.md': 2, 'b.md': 1})

    def test_check_finds_each_difference(self):
        K.sync(self.e, 'knowledge_g1', self.points)
        changed = [point('p1', 'a.md', 0, 'ALPHA'), self.points[1], point('p4', 'c.md', 0, 'delta')]
        result = K.check(self.e, 'knowledge_g1', changed)
        self.assertFalse(result['ok'])
        self.assertEqual((result['missing_in_db'], result['missing_in_index'], result['changed']), (1, 1, 1))
        self.assertEqual(result['examples']['changed'], ['p1'])
        self.assertEqual(sorted(result['examples']['documents']), ['b.md', 'c.md'])   # a.md: same hash and count
        # A new generation in the index with the same chunks is still a mismatch. / 세대가 다르면 불일치
        self.assertFalse(K.check(self.e, 'knowledge_g2', self.points)['ok'])

    def test_resync_replaces_rows(self):
        K.sync(self.e, 'knowledge_g1', self.points)
        K.sync(self.e, 'knowledge_g2', self.points[:1])
        self.assertTrue(K.check(self.e, 'knowledge_g2', self.points[:1])['ok'])
        with self.e.connect() as c:
            self.assertEqual(c.execute(text('SELECT COUNT(*) FROM document_chunks')).scalar(), 1)

if __name__ == '__main__':
    unittest.main()
