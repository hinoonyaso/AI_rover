"""Local read-only operations dashboard and bounded metrics recording.

한글: 로컬 읽기 전용 관제 화면과 시스템 지표 기록을 제공한다.
"""
import asyncio
import json
import math
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import os
import stat
import subprocess

import db_config
from db_config import DB_ERRORS
from mission_contract import ContractError
from gazebo_worker import GazeboWorker
from mission_routes import router as mission_router
from calibration_routes import router as calibration_router
from sensor_services import router as sensor_services_router
from knowledge_routes import router as knowledge_router
from inspection_video_routes import router as inspection_video_router
from voice_routes import router as voice_router, shutdown_robot
from places_routes import router as places_router
from memory_routes import router as memory_router
from ops_routes import router as ops_router
import ops_store
from page_cursor import decode_cursor, encode_cursor
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from fastapi.responses import JSONResponse
from access_control import access_guard, login, logout, change_password, session_role
import psutil
from sqlalchemy import create_engine, text

ROOT = Path.home() / '.local/share/jetinspect-ops'
DIST = Path(__file__).resolve().parents[1] / 'frontend/dist'
# The server has no network listener; a local Unix socket controls DB access. JETINSPECT_DB picks MySQL or
# PostgreSQL (prd/postgresql-switch.md). 한글: DB 네트워크 포트는 열지 않고 로컬 유닉스 소켓으로만 접근한다.
# JETINSPECT_DB로 MySQL/PostgreSQL을 고른다.
DB_URL = db_config.engine_url()
engine = create_engine(DB_URL, pool_pre_ping=True, pool_recycle=300)


def metrics():
    """Read host resource usage; unavailable values remain null. / 호스트 자원을 읽고 미확인 값은 null로 둔다."""
    memory = psutil.virtual_memory()
    disk = psutil.disk_usage(str(Path.home()))
    temperatures = []
    try:
        temperatures = [x.current for entries in psutil.sensors_temperatures().values() for x in entries if x.current is not None]
    except (AttributeError, OSError):
        pass
    return {'timestamp': datetime.now(timezone.utc).isoformat(), 'cpu_percent': psutil.cpu_percent(interval=0.1),
            'memory_percent': memory.percent, 'memory_used_gb': round(memory.used / 1024**3, 2),
            'memory_total_gb': round(memory.total / 1024**3, 2), 'disk_percent': disk.percent,
            'disk_free_gb': round(disk.free / 1024**3, 1),
            'temperature_c': max(temperatures) if temperatures else None}


def db_status():
    """Check the database without exposing connection details. / 연결 정보를 노출하지 않고 DB 상태를 확인한다."""
    try:
        with engine.connect() as connection:
            connection.execute(text('SELECT 1'))
        return 'connected'
    except Exception:
        return 'unavailable'


def record_sample():
    """Persist one resource sample, returning false when DB is unavailable.

    한글: 자원 지표 한 건을 저장하고 DB 오류 시 false를 반환한다.
    """
    data = metrics()
    try:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM system_metrics WHERE recorded_at < NOW() - INTERVAL '7 days'" if engine.dialect.name == 'postgresql'
                              else 'DELETE FROM system_metrics WHERE recorded_at < NOW() - INTERVAL 7 DAY'))
            conn.execute(text('INSERT INTO system_metrics (cpu_percent, memory_percent, disk_percent, temperature_c) VALUES (:cpu_percent, :memory_percent, :disk_percent, :temperature_c)'), data)
        return True
    except Exception:
        return False


def record_start():
    """Record a dashboard start event when the database is ready.

    한글: DB가 준비된 경우 관제 서버 시작 이벤트를 저장한다.
    """
    try:
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO robot_events (severity, source, message) VALUES ('info', 'dashboard', 'dashboard started')"))
    except Exception:
        pass


def location_rows(data):
    """semantic_map.load() -> rows for ops_store.sync_locations. / 의미 지도 장소를 locations 행으로."""
    return [{'name': p['id'], 'x': p['pose']['x'], 'y': p['pose']['y'], 'yaw': p['pose']['yaw'], 'type': p.get('type', ''),
             'description': ' — '.join(x for x in (p.get('name'), p.get('description')) if x)} for p in data['places']]


def ops_tick(state, transitions, detections, now):
    """Store alert transitions and detection summaries; sync locations every 60 s. Errors are dropped.

    state = {'schema': bool, 'recorder': DetectionRecorder, 'synced': float}.
    한글: 경보 전이·검출 요약을 저장하고 60초마다 장소를 맞춘다. DB 오류는 지표 기록기처럼 무시한다.
    """
    try:
        if not state['schema']:
            ops_store.ensure_schema(engine)
            state['schema'] = True
        if transitions:
            ops_store.apply_transitions(engine, transitions)
        ops_store.record_detections(engine, state['recorder'].rows(detections, now))
        if now - state['synced'] >= 60:
            state['synced'] = now
            import semantic_map
            ops_store.sync_locations(engine, location_rows(semantic_map.load()))
    except Exception:  # noqa: BLE001 - storage outage must not stop monitoring / 저장 장애로 감시를 멈추지 않는다
        return False
    return True


def record_events(events):
    """Store (severity, source, message) rows; DB errors are dropped like the metrics recorder.

    한글: 이벤트를 저장한다. DB 오류는 지표 기록기처럼 무시한다.
    """
    try:
        with engine.begin() as conn:
            for severity, source, message in events:
                conn.execute(text('INSERT INTO robot_events (severity, source, message) VALUES (:s, :o, :m)'),
                             {'s': severity, 'o': source, 'm': message})
        return True
    except Exception:
        return False


@asynccontextmanager
async def lifespan(app):
    """Run the low-rate recorder with the application lifecycle. / 앱 실행 중 저빈도 기록기를 유지한다."""
    async def loop():
        while True:
            await asyncio.to_thread(record_sample)
            await asyncio.sleep(60)
    await asyncio.to_thread(record_start)
    app.state.mission_manager = None
    directory = Path('/tmp') / f'jetinspect-mission-{os.getuid()}'
    try:
        directory.mkdir(mode=0o700, exist_ok=True)
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise OSError('invalid simulation directory')
        app.state.mission_manager = await asyncio.to_thread(db_config.mission_manager, directory / 'missions.sqlite3')
    except (OSError, ValueError, ContractError, *DB_ERRORS):
        pass

    gazebo = GazeboWorker(app.state.mission_manager) if app.state.mission_manager is not None else None
    app.state.gazebo_worker = gazebo

    async def simulate():
        nonlocal gazebo
        while True:
            await asyncio.sleep(3)
            if app.state.mission_manager is None:
                try:
                    app.state.mission_manager = await asyncio.to_thread(db_config.mission_manager, directory / 'missions.sqlite3')
                    gazebo = GazeboWorker(app.state.mission_manager)
                    app.state.gazebo_worker = gazebo
                except (OSError, ValueError, ContractError, *DB_ERRORS):
                    continue
            if app.state.mission_manager is not None:
                try:
                    await asyncio.to_thread(app.state.mission_manager.advance_active)
                    await asyncio.to_thread(gazebo.tick)
                except (*DB_ERRORS, ContractError):
                    # An active simulation must not continue unobserved when storage fails.
                    # 한글: 저장소 장애로 상태를 확인할 수 없으면 진행 중인 시뮬레이션에 취소를 요청한다.
                    await asyncio.to_thread(gazebo.close)
                    await asyncio.to_thread(app.state.mission_manager.close)
                    app.state.mission_manager = None
                    gazebo = None
                    app.state.gazebo_worker = None

    async def diagnostics_events():
        # Level changes of /diagnostics -> robot_events (prd/diagnostics.md D4); the tracker lives only in memory.
        # 한글: 진단 상태 변화를 2초마다 확인해 robot_events에 남긴다.
        tracker = DiagnosticsTracker()
        ops_state = {'schema': False, 'recorder': ops_store.DetectionRecorder(), 'synced': -1e9}
        # Error snapshot rosbag (prd/mission-rosbag.md R2); JETINSPECT_SNAPSHOT_BAG=0 disables it.
        # 한글: 진단 ERROR 진입 30초 뒤 오류 전후 rosbag을 남긴다.
        snapshot = (snapshot_recorder.SnapshotRecorder(ROOT / 'bags', domain=int(os.environ.get('ROS_DOMAIN_ID', '25')))
                    if snapshot_recorder.enabled() else None)
        app.state.snapshot_recorder = snapshot
        while True:
            await asyncio.sleep(2)
            status = await asyncio.to_thread(ros_status)
            events = tracker.update(status.get('diagnostics') if status['status'] == 'monitoring' else None)
            await asyncio.to_thread(ops_tick, ops_state, list(tracker.transitions),
                                    status.get('detections') if status['status'] == 'monitoring' else None,
                                    time.monotonic())
            if snapshot is not None:
                try:
                    await asyncio.to_thread(snapshot.ensure_running)
                    if any(severity == 'error' for severity, _, _ in events):
                        snapshot.trigger()
                    location = await asyncio.to_thread(snapshot.tick)
                except (OSError, subprocess.SubprocessError):
                    location = None
                if location:
                    events.append(('info', 'rosbag', f'error snapshot saved: {location}'))
                    if app.state.mission_manager is not None:
                        try:
                            await asyncio.to_thread(app.state.mission_manager.add_recording, None, 'snapshot',
                                                    f'local:{location}')
                        except (ContractError, *DB_ERRORS):
                            pass
            if events:
                await asyncio.to_thread(record_events, events)

    app.state.robot_status = ros_status
    app.state.ops_engine = engine
    task = asyncio.create_task(loop())
    diagnostics_task = asyncio.create_task(diagnostics_events())
    simulation_task = asyncio.create_task(simulate())
    yield
    await asyncio.to_thread(shutdown_robot)
    simulation_task.cancel()
    try:
        await simulation_task
    except asyncio.CancelledError:
        pass
    if gazebo is not None:
        await asyncio.to_thread(gazebo.close)
    if app.state.mission_manager is not None:
        await asyncio.to_thread(app.state.mission_manager.close)
    if getattr(app.state, 'snapshot_recorder', None) is not None:
        await asyncio.to_thread(app.state.snapshot_recorder.stop)
    for pending in (task, diagnostics_task):
        pending.cancel()
        try:
            await pending
        except asyncio.CancelledError:
            pass
    engine.dispose()


app = FastAPI(title='JetInspect-M Operations', lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.middleware('http')(access_guard)


@app.get('/api/session')
def current_session(request: Request):
    """Report the current session role. / 현재 세션 권한을 반환한다."""
    role = session_role(request)
    return JSONResponse({'role': role}, status_code=200 if role else 401)


app.add_api_route('/api/session/login', login, methods=['POST'])
app.add_api_route('/api/session/logout', logout, methods=['POST'])
app.add_api_route('/api/session/password', change_password, methods=['POST'])
app.include_router(mission_router)
app.include_router(calibration_router)
app.include_router(sensor_services_router)
app.include_router(knowledge_router)
app.include_router(inspection_video_router)
app.include_router(voice_router)
app.include_router(places_router)
app.include_router(ops_router)
app.include_router(memory_router)


import battery_settings
from diagnostics_events import DiagnosticsTracker, fresh_diagnostics
import snapshot_recorder
import detection_summary


def ros_status():
    """Read fresh snapshots and validate each observation. / 최신 스냅샷과 개별 측정의 유효 시간을 확인한다."""
    try:
        data = json.loads((ROOT / 'run/ros-status.json').read_text())
        now = time.time()
        snapshot_at = data['timestamp']
        if not isinstance(snapshot_at, (int, float)) or not math.isfinite(snapshot_at) or not 0 <= now - snapshot_at < 8:
            raise ValueError('stale')

        def observation_age(stamp):
            # Recheck at API time: a fresh snapshot may contain an expired reading.
            # 한글: 최신 스냅샷에도 만료된 측정이 있을 수 있어 API 조회 시 재검사한다.
            if isinstance(stamp, (int, float)) and math.isfinite(stamp) and 0 <= now - stamp < 10 and stamp <= snapshot_at:
                return round(now - stamp, 1)
            return None

        battery_at = data.get('battery_received_at')
        battery_age = observation_age(battery_at)
        voltage = data.get('battery_voltage')
        if not isinstance(voltage, (int, float)) or not math.isfinite(voltage) or voltage <= 0:
            battery_age = None
        streams = {}
        for name in ('imu', 'scan', 'camera', 'depth_obstacles'):
            sample = data.get('streams', {}).get(name, {})
            stamp = sample.get('received_at')
            age = observation_age(stamp)
            hz = sample.get('hz')
            streams[name] = {'hz': hz if age is not None and isinstance(hz, (int, float)) and math.isfinite(hz) and hz >= 0 else None,
                             'age_seconds': age, 'received_at': stamp if age is not None else None}
        return {'status': 'monitoring', 'snapshot_at': snapshot_at, 'snapshot_age_seconds': now - snapshot_at,
                'battery_voltage': voltage if battery_age is not None else None,
                'battery_display_calibrated_v': battery_settings.corrected(ROOT / 'calibration/battery-active.json', voltage) if battery_age is not None else None,
                'battery_received_at': battery_at if battery_age is not None else None,
                'battery_age_seconds': battery_age, 'streams': streams, 'mission': None,
                'diagnostics': fresh_diagnostics(data, now, snapshot_at),
                'detections': detection_summary.validated(data.get('detections')),
                'detection_boxes': detection_summary.validated_boxes(data.get('detection_boxes'), now)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {'status': 'monitor_unavailable', 'snapshot_at': None, 'snapshot_age_seconds': None, 'battery_voltage': None,
                'battery_received_at': None, 'battery_age_seconds': None, 'streams': {}, 'mission': None,
                'diagnostics': None}


@app.get('/api/hmi')
def hmi(request: Request):
    """Read-only robot screen summary (checklist 20, prd/robot-screen-hmi.md). / 본체 화면 요약(읽기 전용)."""
    import hmi_summary
    import voice_routes
    manager = getattr(request.app.state, 'mission_manager', None)
    try:
        rows = [dict(r) for r in manager.list_recent(limit=5)] if manager is not None else None
    except Exception:
        rows = None   # mission store down -> "unknown" on screen / 임무 저장소 장애 → 미확인
    try:
        voice = voice_routes.robot(request).snapshot()
    except Exception:
        voice = None
    return hmi_summary.summary(ros_status(), rows, voice, time.time())


@app.get('/api/status')
def status():
    """Report measured host status and explicitly unknown robot data. / 측정값과 미연결 로봇 상태를 표시한다."""
    return {'host': metrics(), 'database': db_status(), 'robot': ros_status(),
            'capabilities': {'robot_control': False, 'ros_bridge': 'read_only'}}


@app.get('/api/camera/preview')
def camera_preview():
    """Return only a recent local preview. / 최신 로컬 카메라 미리보기만 반환한다."""
    path = ROOT / 'run/camera-preview.jpg'
    try:
        modified_age = time.time() - path.stat().st_mtime
        if not 0 <= modified_age < 5 or ros_status()['status'] != 'monitoring':
            raise ValueError('stale preview')
        return FileResponse(path, media_type='image/jpeg', headers={'Cache-Control': 'no-store'})
    except (OSError, ValueError):
        raise HTTPException(status_code=503, detail='Camera preview unavailable') from None


@app.get('/api/gazebo/pose')
def gazebo_pose():
    """Return only a fresh isolated simulation pose. / 최신 격리 시뮬레이션 위치만 반환한다."""
    try:
        data = json.loads((ROOT / 'run/gazebo-pose.json').read_text())
        if (data['source'] != 'gazebo' or data['frame'] != 'map' or
                not 0 <= time.time() - data['timestamp'] < 5 or
                not all(isinstance(data[k], (int, float)) and math.isfinite(data[k]) for k in ('x', 'y', 'yaw'))):
            raise ValueError('invalid pose')
        return data
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(status_code=503, detail='Gazebo pose unavailable') from None


@app.get('/api/gazebo/live')
def gazebo_live():
    """Global path and running BT node of the active Gazebo mission (checklist 19). / 실행 중 Gazebo 임무의 경로·BT 노드."""
    try:
        data = json.loads((ROOT / 'run/gazebo-live.json').read_text())
        points = data.get('path')
        if points is not None and not (isinstance(points, list) and len(points) <= 200 and all(
                isinstance(p, list) and len(p) == 2 and all(isinstance(v, (int, float)) and math.isfinite(v) for v in p)
                for p in points)):
            raise ValueError('invalid path')
        node = data.get('bt_node')
        if node is not None and not (isinstance(node, str) and len(node) <= 64):
            raise ValueError('invalid node')
        return {'mission_id': str(data['mission_id']), 'path': points, 'path_at': data.get('path_at'),
                'bt_node': node, 'bt_node_at': data.get('bt_node_at')}
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(status_code=503, detail='Gazebo live view unavailable') from None


@app.get('/api/metrics')
def history():
    """Return the newest 120 samples or an explicit unavailable status. / 최근 120개 지표나 DB 오류를 반환한다."""
    try:
        with engine.connect() as conn:
            rows = conn.execute(text('SELECT recorded_at, cpu_percent, memory_percent, disk_percent, temperature_c FROM system_metrics ORDER BY id DESC LIMIT 120')).mappings().all()
        return {'database': 'connected', 'samples': [dict(row) for row in rows]}
    except Exception:
        return {'database': 'unavailable', 'samples': []}


@app.get('/api/events')
def events():
    """Return recent operational events. / 최근 운영 이벤트를 반환한다."""
    try:
        with engine.connect() as conn:
            rows = conn.execute(text('SELECT recorded_at, severity, source, message FROM robot_events ORDER BY id DESC LIMIT 50')).mappings().all()
        return {'database': 'connected', 'events': [dict(row) for row in rows]}
    except Exception:
        return {'database': 'unavailable', 'events': []}


# Only reviewed table names become SQL identifiers; no user input is interpolated.
# 한글: 검토한 테이블 이름만 SQL 식별자로 사용하며 사용자 입력을 직접 삽입하지 않는다.
DATABASE_TABLES = {
    'system_metrics': ('id', 'recorded_at', 'cpu_percent', 'memory_percent', 'disk_percent', 'temperature_c'),
    'robot_events': ('id', 'recorded_at', 'severity', 'source', 'message'),
    'missions': ('id', 'mode', 'kind', 'state', 'stage', 'created_at', 'finished_at', 'result', 'reason'),
    'mission_events': ('mission_id', 'version', 'previous_state', 'state', 'stage', 'recorded_at', 'source', 'reason'),
    # ops_store tables (prd/ops-data-completion.md); locations has no id and is served by /api/locations.
    # 한글: 운영 데이터 테이블. locations는 id가 없어 /api/locations로만 본다.
    'alerts': ('id', 'raised_at', 'updated_at', 'cleared_at', 'name', 'severity', 'message', 'acknowledged_by',
               'acknowledged_at'),
    'detections': ('id', 'recorded_at', 'source', 'label', 'count', 'max_score', 'mission_id'),
}


@app.get('/api/database/tables')
def database_tables():
    """List the explicitly supported read-only tables. / 조회를 허용한 읽기 전용 테이블을 나열한다."""
    return {'database': 'jetinspect', 'tables': [{'name': name, 'columns': columns} for name, columns in DATABASE_TABLES.items()]}


@app.get('/api/database/tables/{table_name}/rows')
def database_rows(table_name: str, before: int | None = Query(default=None, ge=1), limit: int = Query(default=50, ge=1, le=100),
                  offset: int = Query(default=0, ge=0, le=100000), cursor: str | None = Query(default=None, max_length=256)):
    """Read a bounded page ordered by ID. / ID 역순으로 제한된 페이지를 조회한다."""
    if table_name not in DATABASE_TABLES:
        raise HTTPException(status_code=404, detail='Unknown table')
    columns = DATABASE_TABLES[table_name]
    # Identifiers are taken exclusively from the fixed allowlist above.
    # 한글: 식별자는 위 고정 허용 목록에서만 가져온다.
    query = f"SELECT {', '.join(columns)} FROM {table_name}"
    mission_table = table_name in ('missions', 'mission_events')
    # Direct unit calls may omit FastAPI's injected query default.
    # 한글: 단위 시험에서 직접 호출하면 FastAPI의 기본값 주입이 생략된다.
    if not isinstance(cursor, str):
        cursor = None
    try:
        key = decode_cursor(cursor, event=table_name == 'mission_events') if cursor else None
    except ValueError:
        raise HTTPException(status_code=400, detail='Invalid cursor') from None
    if key and not mission_table:
        raise HTTPException(status_code=400, detail='Unsupported cursor')
    if before is not None and mission_table:
        raise HTTPException(status_code=400, detail='Unsupported cursor')
    if before is not None:
        query += ' WHERE id < :before'
    if mission_table:
        if key and table_name == 'missions':
            query += ' WHERE (created_at < :stamp OR (created_at = :stamp AND id < :key_id))'
        elif key:
            query += ' WHERE (recorded_at < :stamp OR (recorded_at = :stamp AND (mission_id < :key_id OR (mission_id = :key_id AND version < :version))))'
        query += (' ORDER BY created_at DESC, id DESC' if table_name == 'missions'
                  else ' ORDER BY recorded_at DESC, mission_id DESC, version DESC')
        query += ' LIMIT :limit' + ('' if key else ' OFFSET :offset')
    else:
        query += ' ORDER BY id DESC LIMIT :limit'
    try:
        with engine.connect() as conn:
            rows = conn.execute(text(query), {'before': before, 'offset': offset, 'limit': limit + 1,
                                             'stamp': key[0] if key else None, 'key_id': key[1] if key else None,
                                             'version': key[2] if key and len(key) == 3 else None}).mappings().all()
        has_more = len(rows) > limit
        rows = [dict(row) for row in rows[:limit]]
        next_cursor = None
        if mission_table and has_more and rows:
            last = rows[-1]
            next_cursor = encode_cursor([last['created_at'], last['id']] if table_name == 'missions' else
                                        [last['recorded_at'], last['mission_id'], last['version']])
        return {'table': table_name, 'columns': columns, 'rows': rows, 'next_cursor': next_cursor,
                'next_before': rows[-1]['id'] if has_more and rows and not mission_table else None,
                'next_offset': offset + limit if mission_table and has_more else None}
    except Exception:
        raise HTTPException(status_code=503, detail='Database unavailable') from None


if DIST.is_dir():
    app.mount('/', StaticFiles(directory=DIST, html=True), name='dashboard')
