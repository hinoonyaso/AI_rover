"""PostgreSQL mission storage, same scenarios as test_mission_mysql.py (prd/postgresql-switch.md P1).

Each test uses a disposable schema in the test database OPS_TEST_PG_DB (default jetinspect_pgtest; the user sang
cannot create databases). Skipped when PostgreSQL or psycopg is unavailable.
한글: PostgreSQL 임무 저장소 시험(MySQL 시험과 같은 시나리오). 시험 DB 안의 일회용 스키마를 쓴다.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).parent / 'backend'))
from mission_contract import ContractError  # noqa: E402
from mission_simulator import SimulationManager  # noqa: E402

try:
    import psycopg
    from mission_postgres import PG_SOCKET_DIR, PostgresMissionManager
    DB = os.environ.get('OPS_TEST_PG_DB', 'jetinspect_pgtest')
    psycopg.connect(dbname=DB, host=PG_SOCKET_DIR, connect_timeout=2).close()
    SKIP = None
except Exception as exc:  # noqa: BLE001 - any setup failure means "not available here"
    SKIP = f'PostgreSQL not available: {exc}'


@unittest.skipIf(SKIP, SKIP or '')
class PostgresMissionTests(unittest.TestCase):
    def setUp(self):
        self.schema = 'mission_test_' + uuid4().hex[:12]
        self.admin = psycopg.connect(dbname=DB, host=PG_SOCKET_DIR, autocommit=True)
        self.admin.execute(f'CREATE SCHEMA {self.schema}')
        self.manager = None

    def tearDown(self):
        if self.manager:
            self.manager.close()
        self.admin.execute(f'DROP SCHEMA {self.schema} CASCADE')
        self.admin.close()

    def open(self, legacy=None):
        return PostgresMissionManager(DB, legacy, schema=self.schema)

    def test_robot_memory_in_postgres(self):
        self.manager = self.open()
        row, _ = self.manager.create({'request_id': str(uuid4()), 'mode': 'gazebo', 'kind': 'inspect_aisle',
                                      'parameters': {'scenario': 'abnormal'}})
        row = self.manager.start(row['id'])
        row = self.manager.begin_gazebo(row['id'], row['version'])
        inspection = {'station': 'aisle_a', 'type': 'aisle', 'state': 'abnormal', 'frames': 8, 'read_frames': 8,
                      'aisle': 'blocked', 'coverage': 0.95,
                      'objects': [{'x': 0.72, 'y': 1.36, 'size_x': 0.15, 'size_y': 0.15, 'height': 0.05}]}
        self.manager.finish_gazebo(row['id'], 'succeeded', 'inspection_observed', inspection=inspection)
        objects = self.manager.memory('aisle_a', 'object')
        self.assertEqual(len(objects), 1)
        self.assertAlmostEqual(objects[0]['x'], 0.72)
        self.assertEqual(self.manager.memory('aisle_a', 'inspection')[0]['state'], 'abnormal')

    def test_migration_owner_and_restart(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as folder:
            legacy = Path(folder) / 'old.sqlite3'
            old = SimulationManager(legacy)
            payload = {'request_id': str(uuid4()), 'mode': 'simulation', 'kind': 'inspection_demo', 'parameters': {}}
            row, _ = old.create(payload)
            old.start(row['id'])
            old.close()
            self.manager = self.open(legacy)
            self.assertEqual(self.manager.get(row['id'])['state'], 'interrupted')
            self.assertEqual(self.manager.events(row['id'])[-1]['reason'], 'manager_restarted')
            self.assertEqual(self.manager.create(payload)[0]['id'], row['id'])
            # A second owner is refused while the first holds the lock. / 두 번째 소유자는 거부
            with self.assertRaises(ContractError):
                self.open()
            self.manager.close()
            self.manager = self.open(legacy)
            self.assertEqual(len(self.manager.list_recent()), 1)
            self.assertTrue(legacy.exists())

    def test_failed_inspection_diagnostics_round_trip(self):
        self.manager = self.open()
        row, _ = self.manager.create({'request_id': str(uuid4()), 'mode': 'gazebo',
                                      'kind': 'inspect_stack_light', 'parameters': {}})
        queued = self.manager.start(row['id'])
        self.manager.begin_gazebo(row['id'], queued['version'])
        diagnostic = {'received': 4, 'invalid_time': 1, 'gap_resets': 0, 'invalid_format': 0, 'window_frames': 3,
                      'color_reasons': {'red': 'fixture_not_found'}}
        self.manager.finish_gazebo(row['id'], 'failed', 'inspection_unconfirmed', diagnostics=diagnostic)
        self.assertEqual(self.manager.get(row['id'])['state'], 'failed')
        self.manager.close()
        self.manager = self.open()
        self.assertEqual(json.loads(self.manager.get(row['id'])['result'])['diagnostics'], diagnostic)

    def test_atomic_rollback_and_page(self):
        self.manager = self.open()
        items = [self.manager.create({'request_id': str(uuid4()), 'mode': 'simulation', 'kind': 'inspection_demo',
                                      'parameters': {}})[0] for _ in range(3)]
        self.assertEqual(len(self.manager.list_recent(limit=2)), 2)
        self.assertEqual(len(self.manager.list_recent(limit=2, offset=2)), 1)
        self.admin.execute(f"CREATE FUNCTION {self.schema}.fail_event() RETURNS trigger LANGUAGE plpgsql AS "
                           "$$BEGIN RAISE EXCEPTION 'test failure'; END$$")
        self.admin.execute(f'CREATE TRIGGER fail_mission_event BEFORE INSERT ON {self.schema}.mission_events '
                           f'FOR EACH ROW EXECUTE FUNCTION {self.schema}.fail_event()')
        with self.assertRaises(psycopg.Error):
            self.manager.start(items[0]['id'])
        self.assertEqual(self.manager.get(items[0]['id'])['state'], 'created')

    def test_lost_lock_session_does_not_reconnect(self):
        self.manager = self.open()
        self.manager._connection.close()
        with self.assertRaises(psycopg.Error):
            self.manager.list_recent()
        replacement = self.open()   # the lock went with the closed session / 닫힌 세션과 함께 잠금도 풀림
        replacement.close()

    def test_success_and_events_persist_across_restart(self):
        self.manager = self.open()
        row, _ = self.manager.create({'request_id': str(uuid4()), 'mode': 'simulation',
                                      'kind': 'inspection_demo', 'parameters': {}})
        queued = self.manager.start(row['id'])
        running = self.manager.step(row['id'], queued['version'])
        self.manager.step(row['id'], running['version'])
        self.manager.close()
        self.manager = self.open()
        self.assertEqual(self.manager.get(row['id'])['state'], 'succeeded')
        self.assertEqual([event['state'] for event in self.manager.events(row['id'])],
                         ['created', 'queued', 'running', 'succeeded'])

    def test_cursor_ignores_newer_insertions(self):
        self.manager = self.open()
        for _ in range(4):
            self.manager.create({'request_id': str(uuid4()), 'mode': 'simulation', 'kind': 'inspection_demo',
                                 'parameters': {}})
        first = self.manager.list_recent(limit=2)
        self.manager.create({'request_id': str(uuid4()), 'mode': 'simulation', 'kind': 'inspection_demo',
                             'parameters': {}})
        second = self.manager.list_recent(limit=2, before=[first[-1]['created_at'], first[-1]['id']])
        self.assertEqual(len(second), 2)
        self.assertTrue({row['id'] for row in first}.isdisjoint(row['id'] for row in second))


if __name__ == '__main__':
    unittest.main()
