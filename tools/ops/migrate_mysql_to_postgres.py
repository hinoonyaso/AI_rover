"""Copy the operations database from MySQL to PostgreSQL and verify it (prd/postgresql-switch.md P3).

Usage (dashboard stopped, so nothing writes meanwhile):
  ~/.local/share/jetinspect-ops/venv/bin/python migrate_mysql_to_postgres.py [--source jetinspect] [--target jetinspect]
  [--verify-only]
Steps: create every target table with the application's own DDL (mission manager, ops_store, init_db) -> refuse
if any target table already has rows -> copy each source table in one transaction keeping ids -> move the id
sequences past the copied ids -> compare row count and a content fingerprint per table. The source is only read.
Prints MIGRATE_TABLE <name> <rows> <match> per table and MIGRATE_OK / MIGRATE_FAILED.
한글: 운영 DB를 MySQL에서 PostgreSQL로 복사하고 검증한다(대시보드를 멈춘 상태에서). 앱의 DDL로 표를 만들고,
      대상 표에 행이 있으면 거부, id를 유지해 한 트랜잭션으로 복사, 시퀀스를 맞춘 뒤 표마다 행 수·내용 지문을 대조한다.
      원본은 읽기만 한다.
"""
import argparse
from datetime import datetime
from decimal import Decimal
import hashlib
from pathlib import Path
import sys

from sqlalchemy import create_engine, inspect, text

sys.path.insert(0, str(Path(__file__).resolve().parent / 'backend'))
import init_db  # noqa: E402
import ops_store  # noqa: E402

MYSQL_SOCKET = Path.home() / '.local/share/jetinspect-ops/mysql-run/mysql.sock'
PG_SOCKET_DIR = '/var/run/postgresql'
# Parents before children (foreign keys). / 외래 키 순서
ORDER = ('missions', 'mission_events', 'mission_execution_slot', 'mission_migrations', 'mission_recordings',
         'robot_memory', 'alerts', 'locations', 'detections', 'system_metrics', 'robot_events')
SEEDED = {'mission_execution_slot'}   # the manager seeds row id=1; replaced by the source row / 관리자가 넣는 기본 행


def normalise(value):
    """Driver-independent text for the fingerprint. / 드라이버와 무관한 지문용 문자열."""
    if value is None:
        return '\x00'
    if isinstance(value, float):
        return f'{value:.9g}'
    if isinstance(value, Decimal):
        return f'{float(value):.9g}'
    if isinstance(value, datetime):
        return value.isoformat(timespec='milliseconds')
    return str(value)


def fingerprint(conn, table, columns):
    """(rows, sha256) over the sorted normalised rows. / 정렬한 행의 지문."""
    names = ', '.join(columns)
    rows = sorted('\x1f'.join(normalise(v) for v in row) for row in conn.execute(text(f'SELECT {names} FROM {table}')))
    digest = hashlib.sha256('\x1e'.join(rows).encode()).hexdigest()
    return len(rows), digest


def create_target_schema(target_url, connect_args):
    """Create every table with the application's DDL. / 앱의 DDL로 모든 표를 만든다."""
    from mission_postgres import PostgresMissionManager
    engine = create_engine(target_url, connect_args=connect_args)
    options = connect_args.get('options', '')
    schema = options.split('search_path=')[1] if 'search_path=' in options else None
    database = target_url.split(':///')[1].split('?')[0]
    PostgresMissionManager(database, schema=schema).close()
    ops_store.ensure_schema(engine)
    init_db.ensure_tables(engine)
    return engine


def migrate(source_url, target_url, target_connect_args=None, verify_only=False):
    """Copy and verify; returns {table: (rows, match)}. / 복사·검증 결과."""
    target_connect_args = target_connect_args or {}
    source = create_engine(source_url)
    target = create_target_schema(target_url, target_connect_args)
    tables = [t for t in inspect(source).get_table_names()]
    unknown = sorted(set(tables) - set(ORDER))
    if unknown:
        raise SystemExit(f'MIGRATE_FAILED unknown source tables {unknown}')
    tables = [t for t in ORDER if t in tables]
    target_tables = set(inspect(target).get_table_names())
    missing = [t for t in tables if t not in target_tables]
    if missing:
        raise SystemExit(f'MIGRATE_FAILED target tables missing {missing}')
    columns = {t: [c['name'] for c in inspect(source).get_columns(t)] for t in tables}
    if not verify_only:
        with source.connect() as src, target.begin() as dst:
            for table in tables:
                count = dst.execute(text(f'SELECT count(*) FROM {table}')).scalar()
                if count and not (table in SEEDED and count == 1):
                    raise SystemExit(f'MIGRATE_FAILED target table {table} already has {count} rows')
            for table in tables:
                cols = columns[table]
                rows = [dict(zip(cols, row)) for row in src.execute(text(f'SELECT {", ".join(cols)} FROM {table}'))]
                if table in SEEDED:
                    dst.execute(text(f'DELETE FROM {table}'))
                if rows:
                    dst.execute(text(f'INSERT INTO {table} ({", ".join(cols)}) VALUES ({", ".join(":" + c for c in cols)})'),
                                rows)
                if 'id' in cols:
                    sequence = dst.execute(text(f"SELECT pg_get_serial_sequence('{table}', 'id')")).scalar()
                    if sequence:   # BIGSERIAL tables only / BIGSERIAL 표만
                        dst.execute(text(f"SELECT setval('{sequence}', COALESCE((SELECT max(id) FROM {table}), 0) + 1, false)"))
    result = {}
    with source.connect() as src, target.connect() as dst:
        for table in tables:
            a = fingerprint(src, table, columns[table])
            b = fingerprint(dst, table, columns[table])
            result[table] = (a[0], a == b)
            print(f'MIGRATE_TABLE {table} {a[0]} {"match" if a == b else f"MISMATCH target {b[0]} rows"}', flush=True)
    source.dispose()
    target.dispose()
    print('MIGRATE_OK' if all(m for _, m in result.values()) else 'MIGRATE_FAILED fingerprint mismatch', flush=True)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', default='jetinspect', help='MySQL database / 원본 MySQL DB')
    parser.add_argument('--target', default='jetinspect', help='PostgreSQL database / 대상 PostgreSQL DB')
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    result = migrate(f'mysql+pymysql://root@localhost/{args.source}?unix_socket={MYSQL_SOCKET}',
                     f'postgresql+psycopg:///{args.target}?host={PG_SOCKET_DIR}', verify_only=args.verify_only)
    sys.exit(0 if all(m for _, m in result.values()) else 1)


if __name__ == '__main__':
    main()
