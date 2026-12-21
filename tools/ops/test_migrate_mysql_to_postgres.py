"""MySQL -> PostgreSQL copy on disposable databases (prd/postgresql-switch.md P3).

Source: a scratch MySQL database on the ops socket, filled through the application's own code. Target: a scratch
schema in the PostgreSQL test database. Skipped when either server is unavailable.
한글: 일회용 MySQL DB(앱 코드로 채움) → PostgreSQL 시험 DB의 일회용 스키마로 복사·대조를 시험한다.
"""
from pathlib import Path
import sys
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).parent / 'backend'))
from sqlalchemy import create_engine, text  # noqa: E402

try:
    import psycopg
    import pymysql
    import init_db
    import ops_store
    from migrate_mysql_to_postgres import MYSQL_SOCKET, PG_SOCKET_DIR, migrate
    from mission_mysql import MySQLMissionManager
    PG_DB = 'jetinspect_pgtest'
    psycopg.connect(dbname=PG_DB, host=PG_SOCKET_DIR, connect_timeout=2).close()
    pymysql.connect(user='root', unix_socket=str(MYSQL_SOCKET), connect_timeout=2).close()
    SKIP = None
except Exception as exc:  # noqa: BLE001
    SKIP = f'MySQL or PostgreSQL not available: {exc}'


@unittest.skipIf(SKIP, SKIP or '')
class MigrateTests(unittest.TestCase):
    def setUp(self):
        self.mysql_db = 'jetinspect_migtest_' + uuid4().hex[:10]
        self.schema = 'migtest_' + uuid4().hex[:10]
        self.admin = pymysql.connect(user='root', unix_socket=str(MYSQL_SOCKET), autocommit=True)
        with self.admin.cursor() as cur:
            cur.execute(f'CREATE DATABASE `{self.mysql_db}` CHARACTER SET utf8mb4')
        self.pg = psycopg.connect(dbname=PG_DB, host=PG_SOCKET_DIR, autocommit=True)
        self.pg.execute(f'CREATE SCHEMA {self.schema}')
        self.source_url = f'mysql+pymysql://root@localhost/{self.mysql_db}?unix_socket={MYSQL_SOCKET}'
        self.target_url = f'postgresql+psycopg:///{PG_DB}?host={PG_SOCKET_DIR}'
        self.args = {'options': f'-c search_path={self.schema}'}
        # Fill the source through the application code. / 앱 코드로 원본을 채운다
        manager = MySQLMissionManager(MYSQL_SOCKET, self.mysql_db)
        row, _ = manager.create({'request_id': str(uuid4()), 'mode': 'gazebo', 'kind': 'inspect_aisle',
                                 'parameters': {'scenario': 'abnormal'}})
        row = manager.start(row['id'])
        row = manager.begin_gazebo(row['id'], row['version'])
        manager.finish_gazebo(row['id'], 'succeeded', 'inspection_observed', inspection={
            'station': 'aisle_a', 'type': 'aisle', 'state': 'abnormal', 'frames': 8, 'read_frames': 8,
            'aisle': 'blocked', 'coverage': 0.95,
            'objects': [{'x': 0.72, 'y': 1.36, 'size_x': 0.15, 'size_y': 0.15, 'height': 0.05}]})
        manager.close()
        source = create_engine(self.source_url)
        ops_store.ensure_schema(source)
        init_db.ensure_tables(source)
        ops_store.apply_transitions(source, [('jetinspect/lidar', 'ERROR', 'no /scan for 5 s')])
        ops_store.record_detections(source, [{'source': 'yolo', 'label': 'person', 'count': 2, 'max_score': 0.91,
                                              'mission_id': None}])
        with source.begin() as conn:
            conn.execute(text('INSERT INTO system_metrics (cpu_percent, memory_percent, disk_percent, temperature_c) '
                              'VALUES (12.5, 40.25, 70.0, NULL), (13.0, 41.0, 70.0, 48.5)'))
            conn.execute(text("INSERT INTO robot_events (severity, source, message) VALUES ('info', 'dashboard', '한글 메시지')"))
        source.dispose()

    def tearDown(self):
        with self.admin.cursor() as cur:
            cur.execute(f'DROP DATABASE `{self.mysql_db}`')
        self.admin.close()
        self.pg.execute(f'DROP SCHEMA {self.schema} CASCADE')
        self.pg.close()

    def test_copy_verify_refuse_and_sequences(self):
        result = migrate(self.source_url, self.target_url, self.args)
        self.assertTrue(all(match for _, match in result.values()), result)
        self.assertEqual(result['missions'][0], 1)
        self.assertEqual(result['system_metrics'][0], 2)
        self.assertGreaterEqual(result['robot_memory'][0], 1)
        # The copy keeps ids, and new rows continue after them. / id 유지, 새 행은 그 뒤로
        target = create_engine(self.target_url, connect_args=self.args)
        with target.begin() as conn:
            top = conn.execute(text('SELECT max(id) FROM robot_events')).scalar()
            new = conn.execute(text("INSERT INTO robot_events (severity, source, message) VALUES ('info', 't', 'm') "
                                    'RETURNING id')).scalar()
            self.assertEqual(new, top + 1)
            self.assertEqual(conn.execute(text('SELECT message FROM robot_events WHERE id = :i'), {'i': top}).scalar(),
                             '한글 메시지')
        target.dispose()
        # A second run refuses a non-empty target. / 대상에 행이 있으면 거부
        with self.assertRaises(SystemExit):
            migrate(self.source_url, self.target_url, self.args)
        # The PostgreSQL mission manager opens the copied data. / 복사된 데이터를 PostgreSQL 관리자가 연다
        from mission_postgres import PostgresMissionManager
        manager = PostgresMissionManager(PG_DB, schema=self.schema)
        try:
            self.assertEqual(manager.list_recent()[0]['state'], 'succeeded')
            self.assertEqual(manager.memory('aisle_a', 'inspection')[0]['state'], 'abnormal')
        finally:
            manager.close()


if __name__ == '__main__':
    unittest.main()
