"""Isolated browser test server; never runs a real ROS adapter.

한글: 격리된 브라우저 시험 서버이며 실제 ROS 어댑터를 실행하지 않는다.
"""
import asyncio
from contextlib import asynccontextmanager
import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from mission_routes import router
from mission_simulator import SimulationManager
from gazebo_worker import GazeboWorker
from inspection_video_routes import router as inspection_video_router
from voice_routes import router as voice_router
from ops_routes import router as ops_router


class TestGazeboWorker(GazeboWorker):
    """Save child logs only for disposable integration tests. / 격리 통합 시험에서만 하위 실행 로그를 저장한다."""

    def tick(self):
        """Capture completed child output before the parent closes it. / 하위 실행 종료 시 로그를 닫기 전에 저장한다."""
        directory = os.environ.get('MISSION_TEST_CHILD_LOG_DIR')
        if directory and self.process is not None and self.process.poll() is not None and self.output is not None:
            path = Path(directory).resolve()
            if path.is_relative_to(Path('/tmp')):
                path.mkdir(parents=True, exist_ok=True)
                data = os.pread(self.output.fileno(), 2_000_000, 0)
                (path / f'{self.mission_id}.log').write_bytes(data)
        return super().tick()


@asynccontextmanager
async def lifespan(app):
    """Own an isolated mock database for the server lifetime. / 서버 생명주기 동안 격리 모의 DB를 소유한다."""
    app.state.mission_manager = SimulationManager(Path(os.environ['MISSION_BROWSER_TEST_DB']))
    app.state.mission_allowed_port = 18765
    # Ops data on a disposable SQLite file (test_ops_browser.py). / 운영 데이터는 임시 SQLite 파일로.
    app.state.ops_engine = None
    if os.environ.get('OPS_BROWSER_TEST_DB'):
        from sqlalchemy import create_engine
        from sqlalchemy.pool import NullPool
        import ops_store
        # NullPool: an outage (unreadable file) shows on the next request. / 장애가 다음 요청에 바로 보이게
        app.state.ops_engine = create_engine('sqlite:///' + os.environ['OPS_BROWSER_TEST_DB'], poolclass=NullPool)
        ops_store.ensure_schema(app.state.ops_engine)
    gazebo = TestGazeboWorker(app.state.mission_manager, auto_start=os.environ.get('MISSION_TEST_AUTO_GAZEBO') == '1')
    async def advance():
        while True:
            await asyncio.sleep(2)
            await asyncio.to_thread(app.state.mission_manager.advance_active)
            await asyncio.to_thread(gazebo.tick)
    task = asyncio.create_task(advance())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        await asyncio.to_thread(gazebo.close)
        app.state.mission_manager.close()


app = FastAPI(lifespan=lifespan)
@app.get('/api/session')
def test_session():
    """Provide a disposable operator session. / 격리 시험용 운영자 세션을 제공한다."""
    return {'role': 'operator'}

@app.get('/api/status')
def test_status():
    """Provide synthetic robot observations for browser tests. / 브라우저 시험용 가상 센서 상태를 제공한다."""
    return {'host': None, 'database': 'connected', 'robot': {'status': 'monitoring', 'battery_voltage': 12.3,
        'streams': {name: {'age_seconds': 0.5} for name in ('imu', 'scan', 'camera')},
        'detection_boxes': {'received_at': 0, 'width': 640, 'height': 480, 'boxes': [
            {'label': 'person', 'score': 0.91, 'x': 100, 'y': 80, 'w': 120, 'h': 300},
            {'label': 'cup', 'score': 0.55, 'x': 400, 'y': 300, 'w': 60, 'h': 50}]} if LIVE else None}}


LIVE = os.environ.get('BROWSER_TEST_LIVE') == '1'   # test_live_view_browser.py / 실시간 보기 시험에서만


if LIVE:
    import time

    @app.get('/api/gazebo/pose')
    def test_pose():
        """Synthetic Gazebo pose. / 가상 Gazebo 위치."""
        return {'timestamp': time.time(), 'source': 'gazebo', 'frame': 'map', 'x': 0.5, 'y': 0.4, 'yaw': 1.57}

    @app.get('/api/gazebo/live')
    def test_live():
        """Synthetic global path and BT node. / 가상 전역 경로·BT 노드."""
        return {'mission_id': 'browser-test', 'path': [[0.5, 0.4], [0.6, 0.9], [0.7, 1.2]], 'path_at': time.time(),
                'bt_node': 'PickObject', 'bt_node_at': time.time()}

    @app.get('/api/places')
    def test_places():
        return {'places': []}

    @app.get('/api/camera/preview')
    def test_preview():
        """A 640x480 grey image (SVG; the venv has no OpenCV). / 640×480 회색 영상(SVG)."""
        from fastapi import Response
        svg = '<svg xmlns="http://www.w3.org/2000/svg" width="640" height="480"><rect width="640" height="480" fill="#5a5a5a"/></svg>'
        return Response(svg, media_type='image/svg+xml', headers={'Cache-Control': 'no-store'})


if os.environ.get('BROWSER_TEST_HMI_FILE'):
    import json as _json

    @app.get('/api/hmi')
    def test_hmi():
        """HMI body from a file the test rewrites; missing file = outage. / 시험이 바꾸는 파일, 없으면 장애."""
        from fastapi import HTTPException
        try:
            return _json.loads(Path(os.environ['BROWSER_TEST_HMI_FILE']).read_text())
        except (OSError, ValueError):
            raise HTTPException(status_code=503) from None


if os.environ.get('KNOWLEDGE_TEST_STORE'):
    # The real knowledge API on a COPY of the vector store: the running dashboard holds the Qdrant local-store
    # lock (prd/offline-remaining-plan-20261222.md V). 한글: 실제 지식 API를 벡터 저장소 복사본으로 — 운영
    # 대시보드가 Qdrant 로컬 저장소 잠금을 잡고 있어 원본은 열 수 없다.
    import knowledge_routes
    from knowledge import Knowledge
    knowledge_routes._instance = Knowledge(store=Path(os.environ['KNOWLEDGE_TEST_STORE']))
    app.include_router(knowledge_routes.router)
else:
    @app.get('/api/knowledge/answer')
    def test_knowledge_answer(q: str):
        """Provide synthetic document evidence for browser tests. / 브라우저 시험용 가상 문서 근거를 제공한다."""
        return {'answer': '시험 문서 원문입니다.', 'results': [{'source': 'test/sensor.md', 'text': '시험 문서 원문입니다.'}]}


app.include_router(router)
app.include_router(inspection_video_router)
app.include_router(voice_router)
app.include_router(ops_router)
# BROWSER_TEST_DIST: a scratch build, so tests never touch the deployed frontend/dist. / 배포 dist를 건드리지 않는 시험 빌드
app.mount('/', StaticFiles(directory=os.environ.get('BROWSER_TEST_DIST') or Path(__file__).parent / 'frontend/dist', html=True),
          name='dashboard')
