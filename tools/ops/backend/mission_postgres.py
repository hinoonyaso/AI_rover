"""Persist missions in PostgreSQL with one fenced database session (prd/postgresql-switch.md P1).

Same behaviour as MySQLMissionManager: one owner holds a session-level advisory lock (pg_try_advisory_lock instead
of GET_LOCK), the session never reconnects (a new session would silently lose the lock), and every mission change
is one transaction. Connects over the local Unix socket with peer authentication.
한글: PostgreSQL 임무 저장소. MySQL 판과 같은 동작 — 세션 advisory lock으로 소유자 하나만 허용하고, 잠금을 잃지 않도록
      재연결하지 않으며, 임무 변경은 한 트랜잭션이다. 로컬 유닉스 소켓 peer 인증으로 접속한다.
"""
from contextlib import contextmanager
import threading

import psycopg
from psycopg.rows import dict_row

from mission_contract import ContractError
from mission_mysql import MySQLMissionManager

PG_SOCKET_DIR = '/var/run/postgresql'

SCHEMA = (
    '''CREATE TABLE IF NOT EXISTS missions (
    id VARCHAR(36) PRIMARY KEY, request_id VARCHAR(36) NOT NULL UNIQUE,
    mode VARCHAR(32) NOT NULL, kind VARCHAR(64) NOT NULL, parameters TEXT NOT NULL,
    state VARCHAR(32) NOT NULL, stage VARCHAR(64), version INT NOT NULL,
    created_at VARCHAR(40) NOT NULL, started_at VARCHAR(40), finished_at VARCHAR(40),
    result TEXT, reason VARCHAR(128))''',
    'CREATE INDEX IF NOT EXISTS mission_created ON missions (created_at, id)',
    '''CREATE TABLE IF NOT EXISTS mission_events (
    mission_id VARCHAR(36) NOT NULL REFERENCES missions(id), version INT NOT NULL, previous_state VARCHAR(32),
    state VARCHAR(32) NOT NULL, stage VARCHAR(64), recorded_at VARCHAR(40) NOT NULL,
    source VARCHAR(32) NOT NULL, reason VARCHAR(128), details TEXT, PRIMARY KEY (mission_id, version))''',
    '''CREATE TABLE IF NOT EXISTS mission_execution_slot (
    id INT PRIMARY KEY, mission_id VARCHAR(36) REFERENCES missions(id))''',
    # Robot memory (prd/semantic-map-memory.md M1). / 로봇 기억
    '''CREATE TABLE IF NOT EXISTS robot_memory (
    id BIGSERIAL PRIMARY KEY, recorded_at VARCHAR(40) NOT NULL, mission_id VARCHAR(36),
    source VARCHAR(32) NOT NULL, kind VARCHAR(32) NOT NULL, subject VARCHAR(64) NOT NULL,
    state VARCHAR(32) NOT NULL, summary VARCHAR(300) NOT NULL, details TEXT, x DOUBLE PRECISION, y DOUBLE PRECISION)''',
    'CREATE INDEX IF NOT EXISTS memory_subject ON robot_memory (subject, kind, id)',
    # Mission rosbag paths only (prd/mission-rosbag.md R1). / 임무 rosbag 경로만.
    '''CREATE TABLE IF NOT EXISTS mission_recordings (
    id BIGSERIAL PRIMARY KEY, mission_id VARCHAR(36), kind VARCHAR(16) NOT NULL,
    location VARCHAR(512) NOT NULL, recorded_at VARCHAR(40) NOT NULL)''',
    'CREATE INDEX IF NOT EXISTS recording_mission ON mission_recordings (mission_id, id)',
    '''CREATE TABLE IF NOT EXISTS mission_migrations (
    name VARCHAR(100) PRIMARY KEY, completed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''',
    'INSERT INTO mission_execution_slot (id, mission_id) VALUES (1, NULL) ON CONFLICT (id) DO NOTHING',
)


class _Connection:
    def __init__(self, connection):
        self.connection = connection

    def execute(self, query, args=()):
        cursor = self.connection.cursor(row_factory=dict_row)
        cursor.execute(query.replace('?', '%s'), args)
        return cursor


class PostgresMissionManager(MySQLMissionManager):
    """Own the advisory lock and serialize mission transactions on its session.

    `schema` (tests only) puts the tables in a disposable schema of the database.
    한글: advisory lock을 소유하고 한 세션에서 임무 트랜잭션을 직렬화한다. schema는 시험용 일회용 스키마.
    """

    def __init__(self, database='jetinspect', legacy_path=None, schema=None):  # noqa: D107 - parent not called
        self._mutex = threading.RLock()
        self._closed = False
        self._connection = psycopg.connect(dbname=database, host=PG_SOCKET_DIR, connect_timeout=3, autocommit=False,
                                           options=f'-c search_path={schema}' if schema else None)
        self._lock_name = 'jetinspect.mission.manager.' + database + ('.' + schema if schema else '')
        try:
            with self._connection.cursor() as cur:
                cur.execute('SELECT pg_try_advisory_lock(hashtext(%s)) AS acquired', (self._lock_name,))
                if cur.fetchone()[0] is not True:
                    raise ContractError('manager_unavailable')
                for query in SCHEMA:
                    cur.execute(query)
            self._connection.commit()
            if legacy_path and legacy_path.is_file():
                self._import_legacy(legacy_path)
            with self._transaction() as conn:
                for row in conn.execute("SELECT * FROM missions WHERE state IN ('queued','running','cancel_requested')").fetchall():
                    self._transition(conn, row, 'interrupted', reason='manager_restarted', source='recovery')
                conn.execute('UPDATE mission_execution_slot SET mission_id = NULL WHERE id = 1')
        except Exception:
            self.close()
            raise

    @contextmanager
    def _transaction(self):
        with self._mutex:
            if self._closed:
                raise ContractError('manager_unavailable')
            if self._connection.closed:
                # Never reconnect: the advisory lock belongs to the lost session. / 잠금이 사라지므로 재연결 금지
                raise psycopg.OperationalError('mission session closed')
            try:
                yield _Connection(self._connection)
                self._connection.commit()
            except Exception:
                try:
                    self._connection.rollback()
                except psycopg.Error:
                    pass
                raise

    def close(self):
        """Release the database session and lock. / DB 세션과 소유권 잠금을 반환한다."""
        with self._mutex:
            if not self._closed:
                self._closed = True
                try:
                    self._connection.close()
                except psycopg.Error:
                    pass
