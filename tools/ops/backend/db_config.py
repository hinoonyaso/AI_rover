"""Choose the operations database: MySQL (private socket) or PostgreSQL (system service, peer auth).

JETINSPECT_DB=mysql|postgresql selects the SQLAlchemy URL, the mission manager and the driver error types
(prd/postgresql-switch.md P1). Only local Unix sockets are used; there is no password or network listener.
한글: 운영 DB를 고른다. JETINSPECT_DB=mysql|postgresql로 SQLAlchemy URL, 임무 관리자, 드라이버 예외 종류를 정한다.
      로컬 유닉스 소켓만 쓰며 비밀번호·네트워크 접속은 없다.
"""
import os
from pathlib import Path
import sqlite3

import pymysql

ROOT = Path.home() / '.local/share/jetinspect-ops'
MYSQL_SOCKET = ROOT / 'mysql-run/mysql.sock'
PG_SOCKET_DIR = '/var/run/postgresql'
DATABASE = 'jetinspect'
BACKEND = os.environ.get('JETINSPECT_DB', 'mysql')
if BACKEND not in ('mysql', 'postgresql'):
    raise ValueError('JETINSPECT_DB must be mysql or postgresql')

try:
    import psycopg
    _PG_ERRORS = (psycopg.Error,)
except ImportError:   # MySQL-only installs / MySQL만 쓰는 설치
    psycopg = None
    _PG_ERRORS = ()

# Driver errors the routes turn into "database unavailable". / 라우트가 DB 오류로 처리하는 예외
DB_ERRORS = (sqlite3.Error, pymysql.Error, *_PG_ERRORS)


def engine_url(database=DATABASE):
    """SQLAlchemy URL for the selected backend. / 선택한 DB의 SQLAlchemy URL."""
    if BACKEND == 'postgresql':
        return f'postgresql+psycopg:///{database}?host={PG_SOCKET_DIR}&connect_timeout=2'
    return f'mysql+pymysql://root@localhost/{database}?unix_socket={MYSQL_SOCKET}&connect_timeout=2'


def mission_manager(legacy_path=None, database=DATABASE):
    """Mission manager for the selected backend. / 선택한 DB의 임무 관리자."""
    if BACKEND == 'postgresql':
        from mission_postgres import PostgresMissionManager
        return PostgresMissionManager(database, legacy_path=legacy_path)
    from mission_mysql import MySQLMissionManager
    return MySQLMissionManager(MYSQL_SOCKET, database, legacy_path)
