"""Create the local database and non-destructive initial tables.

JETINSPECT_DB=mysql (default until the switch) creates the MySQL database too; on PostgreSQL the database itself is
made once by the user (sudo -u postgres createdb -O sang jetinspect) and only the tables are created here
(prd/postgresql-switch.md P2).
한글: 로컬 DB 및 비파괴 방식의 초기 테이블을 생성한다. PostgreSQL은 DB 자체를 사용자가 한 번 만들고 여기서는 표만 만든다.
"""
import sys

from sqlalchemy import create_engine, text

import db_config

# id / recorded_at columns differ by dialect. / 방언별 id·시각 열
COLUMNS = {
    'mysql': 'id BIGINT AUTO_INCREMENT PRIMARY KEY, recorded_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP',
    'postgresql': 'id BIGSERIAL PRIMARY KEY, recorded_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP',
}


def ensure_tables(engine):
    """Create system_metrics and robot_events if missing. / 없으면 지표·이벤트 표를 만든다."""
    head = COLUMNS[engine.dialect.name]
    real = 'DOUBLE PRECISION' if engine.dialect.name == 'postgresql' else 'FLOAT'
    with engine.begin() as conn:
        conn.execute(text(f'''CREATE TABLE IF NOT EXISTS system_metrics ({head},
            cpu_percent {real} NOT NULL, memory_percent {real} NOT NULL,
            disk_percent {real} NOT NULL, temperature_c {real} NULL)'''))
        conn.execute(text(f'''CREATE TABLE IF NOT EXISTS robot_events ({head},
            severity VARCHAR(16) NOT NULL, source VARCHAR(64) NOT NULL, message TEXT NOT NULL)'''))


def main():
    """Initialize only missing schema objects. / 존재하지 않는 스키마만 초기화한다."""
    database = sys.argv[1] if len(sys.argv) > 1 else db_config.DATABASE
    if db_config.BACKEND == 'mysql':
        import pymysql
        con = pymysql.connect(user='root', unix_socket=str(db_config.MYSQL_SOCKET), autocommit=True, connect_timeout=5)
        with con:
            with con.cursor() as cur:
                cur.execute(f'CREATE DATABASE IF NOT EXISTS `{database}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci')
    engine = create_engine(db_config.engine_url(database))
    ensure_tables(engine)
    engine.dispose()
    print(f'{db_config.BACKEND} schema ready ({database})')


if __name__ == '__main__':
    main()
