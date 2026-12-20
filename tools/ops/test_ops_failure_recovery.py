"""Service failure and recovery on the real app module (prd/ops-data-completion.md P11).

Never touches the live MySQL or runtime files: app.engine is swapped for a disposable SQLite file (NullPool, so an
outage is seen on the next connection) and app.ROOT for a temporary directory; the lifespan (recorders, rosbag,
missions) is not started. Outages: DB file made unreadable, ROS status snapshot left to go stale.
한글: 운영 DB·상태 파일을 건드리지 않고 실제 app 모듈로 DB 중단·상태 파일 정지와 복구를 확인한다.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import httpx
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

sys.path.insert(0, str(Path(__file__).parent / 'backend'))
import access_control as auth  # noqa: E402
import app as dashboard  # noqa: E402
import ops_store  # noqa: E402

ORIGIN = 'http://127.0.0.1:8765'


class FailureRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir='/tmp')
        root = Path(self.tmp.name)
        self.db = root / 'ops.db'
        self.engine = create_engine('sqlite:///' + str(self.db), poolclass=NullPool)
        with self.engine.begin() as c:
            c.execute(text('CREATE TABLE robot_events (id INTEGER PRIMARY KEY AUTOINCREMENT, '
                           'recorded_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP, severity TEXT, source TEXT, message TEXT)'))
        (root / 'run').mkdir()
        self.status_file = root / 'run/ros-status.json'
        self.patches = [patch.object(dashboard, 'engine', self.engine), patch.object(dashboard, 'ROOT', root),
                        patch.dict(os.environ, {'JETINSPECT_LAN_IP': '', 'JETINSPECT_LAN_CIDR': ''})]
        for p in self.patches:
            p.start()
        dashboard.app.state.ops_engine = self.engine
        with auth.lock:
            auth.sessions['recovery-viewer'] = ('viewer', time.monotonic() + 120, 'lee')
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=dashboard.app, client=('127.0.0.1', 12345)),
                                        base_url=ORIGIN, headers={'Cookie': 'jetinspect_session=recovery-viewer'})

    async def asyncTearDown(self):
        await self.client.aclose()
        with auth.lock:
            auth.sessions.pop('recovery-viewer', None)
        os.chmod(self.db, 0o600)
        for p in reversed(self.patches):
            p.stop()
        dashboard.app.state.ops_engine = None
        self.engine.dispose()
        self.tmp.cleanup()

    def outage(self, down):
        # Unreadable file = the database is gone for new connections. / 읽을 수 없는 파일 = DB 중단
        os.chmod(self.db, 0 if down else 0o600)

    def snapshot(self, age_s, diagnostics_level='OK'):
        now = time.time() - age_s
        self.status_file.write_text(json.dumps({
            'timestamp': now, 'streams': {'scan': {'hz': 9.8, 'received_at': now}},
            'diagnostics': {'received_at': now, 'items': [{'name': 'jetinspect/lidar', 'level': diagnostics_level,
                                                           'message': 'x', 'values': {}}]},
            'detections': {'yolo': {'person': [1, 0.8]}}}))

    async def test_database_outage_and_recovery(self):
        ops_state = {'schema': False, 'recorder': ops_store.DetectionRecorder(period_s=0), 'synced': 1e18}
        self.assertTrue(dashboard.ops_tick(ops_state, [('jetinspect/lidar', 'ERROR', 'no /scan')], None, 0.0))
        self.assertEqual((await self.client.get('/api/status')).json()['database'], 'connected')
        self.assertEqual(len((await self.client.get('/api/alerts')).json()['alerts']), 1)

        self.outage(True)
        self.assertEqual((await self.client.get('/api/status')).json()['database'], 'unavailable')
        self.assertEqual((await self.client.get('/api/events')).json()['database'], 'unavailable')
        for path in ('/api/alerts', '/api/memory/events', '/api/detections', '/api/locations'):
            self.assertEqual((await self.client.get(path)).status_code, 503, path)
        # The loop keeps going during the outage: no exception, write reported as failed.
        # 한글: 장애 중에도 기록 루프는 예외 없이 계속되고 실패만 보고한다.
        self.assertFalse(dashboard.ops_tick(ops_state, [('jetinspect/camera', 'WARN', 'slow')], None, 1.0))
        self.assertFalse(dashboard.record_events([('error', 'diagnostics', 'during outage')]))

        self.outage(False)
        self.assertEqual((await self.client.get('/api/status')).json()['database'], 'connected')
        self.assertTrue(dashboard.ops_tick(ops_state, [('jetinspect/camera', 'WARN', 'slow again')], None, 2.0))
        names = [a['name'] for a in (await self.client.get('/api/alerts')).json()['alerts']]
        self.assertEqual(names, ['jetinspect/camera', 'jetinspect/lidar'])   # earlier alert kept / 이전 경보 보존

    async def test_schema_created_after_late_database(self):
        # DB down at startup: schema is retried on the next tick. / 시작 시 DB가 없으면 다음 주기에 스키마 재시도
        ops_state = {'schema': False, 'recorder': ops_store.DetectionRecorder(), 'synced': 1e18}
        self.outage(True)
        self.assertFalse(dashboard.ops_tick(ops_state, [], None, 0.0))
        self.assertFalse(ops_state['schema'])
        self.outage(False)
        self.assertTrue(dashboard.ops_tick(ops_state, [], None, 1.0))
        self.assertTrue(ops_state['schema'])

    async def test_ros_snapshot_stale_and_recovery(self):
        self.snapshot(age_s=0.5)
        robot = (await self.client.get('/api/status')).json()['robot']
        self.assertEqual(robot['status'], 'monitoring')
        self.assertEqual(robot['detections'], {'yolo': {'person': [1, 0.8]}})
        self.snapshot(age_s=30)      # ros_monitor stopped writing / 모니터가 멈춤
        robot = (await self.client.get('/api/status')).json()['robot']
        self.assertEqual(robot['status'], 'monitor_unavailable')
        self.assertIsNone(robot['diagnostics'])
        self.status_file.write_text('{broken')
        self.assertEqual((await self.client.get('/api/status')).json()['robot']['status'], 'monitor_unavailable')
        self.snapshot(age_s=0.2)     # monitor back / 복구
        self.assertEqual((await self.client.get('/api/status')).json()['robot']['status'], 'monitoring')


if __name__ == '__main__':
    unittest.main()
