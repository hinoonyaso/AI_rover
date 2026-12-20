"""Operations data API: alerts, ack (operator only), event search, locations, detections (prd/ops-data-completion.md).

한글: 운영 데이터 API — 경보·확인(운영자만)·이벤트 검색·장소·검출을 SQLite로 시험한다.
"""
import os
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch

from fastapi import FastAPI
import httpx
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).parent / 'backend'))
import access_control as auth
import detection_summary as D
import ops_store as S
from ops_routes import router

ORIGIN = 'http://127.0.0.1:8765'


def engine():
    # One shared connection: sync endpoints run in a thread pool. / 스레드풀에서도 같은 메모리 DB.
    e = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
    S.ensure_schema(e)
    with e.begin() as c:
        c.execute(text('CREATE TABLE robot_events (id INTEGER PRIMARY KEY AUTOINCREMENT, '
                       'recorded_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP, severity TEXT, source TEXT, message TEXT)'))
    return e


class OpsRoutesTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = FastAPI()
        self.app.middleware('http')(auth.access_guard)
        self.app.include_router(router)
        self.app.state.ops_engine = engine()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app, client=('127.0.0.1', 12345)),
                                        base_url=ORIGIN)
        self.env = patch.dict(os.environ, {'JETINSPECT_LAN_IP': '', 'JETINSPECT_LAN_CIDR': ''})
        self.env.start()
        with auth.lock:
            auth.sessions['ops-test-operator'] = ('operator', time.monotonic() + 120, 'kim')
            auth.sessions['ops-test-viewer'] = ('viewer', time.monotonic() + 120, 'lee')

    async def asyncTearDown(self):
        await self.client.aclose()
        with auth.lock:
            auth.sessions.pop('ops-test-operator', None)
            auth.sessions.pop('ops-test-viewer', None)
        self.env.stop()

    async def get(self, path, who='ops-test-viewer'):
        return await self.client.get(path, headers={'Cookie': 'jetinspect_session=' + who} if who else {})

    async def post(self, path, who):
        return await self.client.post(path, headers={'Cookie': 'jetinspect_session=' + who, 'Origin': ORIGIN})

    async def test_login_required(self):
        for path in ('/api/alerts', '/api/memory/events', '/api/locations', '/api/detections'):
            self.assertEqual((await self.get(path, None)).status_code, 401, path)

    async def test_alerts_list_and_ack_roles(self):
        e = self.app.state.ops_engine
        S.apply_transitions(e, [('jetinspect/lidar', 'ERROR', 'no /scan'), ('jetinspect/camera', 'WARN', 'slow')])
        S.apply_transitions(e, [('jetinspect/camera', 'OK', 'ok')])
        r = (await self.get('/api/alerts')).json()
        self.assertEqual([a['name'] for a in r['alerts']], ['jetinspect/camera', 'jetinspect/lidar'])
        opened = (await self.get('/api/alerts?open=true')).json()['alerts']
        self.assertEqual([(a['name'], a['severity']) for a in opened], [('jetinspect/lidar', 'error')])
        lidar = opened[0]['id']
        self.assertEqual((await self.post(f'/api/alerts/{lidar}/ack', 'ops-test-viewer')).status_code, 403)
        ok = await self.post(f'/api/alerts/{lidar}/ack', 'ops-test-operator')
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual(ok.json()['by'], 'kim')
        self.assertEqual((await self.post(f'/api/alerts/{lidar}/ack', 'ops-test-operator')).status_code, 409)
        self.assertEqual((await self.post('/api/alerts/999/ack', 'ops-test-operator')).status_code, 409)
        acked = (await self.get('/api/alerts?open=true')).json()['alerts'][0]
        self.assertEqual(acked['acknowledged_by'], 'kim')
        self.assertIsNotNone(acked['acknowledged_at'])

    async def test_alert_pagination(self):
        e = self.app.state.ops_engine
        for i in range(5):
            S.apply_transitions(e, [(f'n{i}', 'WARN', 'x')])
        first = (await self.get('/api/alerts?limit=2')).json()
        self.assertEqual(len(first['alerts']), 2)
        second = (await self.get(f'/api/alerts?limit=2&before={first["next_before"]}')).json()
        self.assertEqual([a['name'] for a in second['alerts']], ['n2', 'n1'])
        last = (await self.get(f'/api/alerts?limit=2&before={second["next_before"]}')).json()
        self.assertEqual(([a['name'] for a in last['alerts']], last['next_before']), (['n0'], None))

    async def test_event_search_and_validation(self):
        with self.app.state.ops_engine.begin() as c:
            for sev, src, msg in (('error', 'diagnostics', 'jetinspect/lidar: ERROR no /scan'),
                                  ('info', 'diagnostics', 'jetinspect/lidar: OK back'),
                                  ('warning', 'diagnostics', 'jetinspect/camera: WARN slow')):
                c.execute(text('INSERT INTO robot_events (severity, source, message) VALUES (:s, :o, :m)'),
                          {'s': sev, 'o': src, 'm': msg})
        r = (await self.get('/api/memory/events?q=라이다는')).json()
        self.assertEqual(r['keywords'], ['lidar'])
        self.assertEqual(len(r['events']), 2)
        self.assertEqual(len((await self.get('/api/memory/events?q=라이다&severity=error')).json()['events']), 1)
        self.assertEqual((await self.get('/api/memory/events?severity=fatal')).status_code, 400)
        self.assertEqual((await self.get('/api/memory/events?since=yesterday')).status_code, 400)
        self.assertEqual(len((await self.get('/api/memory/events?since=2000-01-01')).json()['events']), 3)

    async def test_locations_and_detections(self):
        e = self.app.state.ops_engine
        S.sync_locations(e, [{'name': 'aisle_a', 'x': 1.0, 'y': 2.0, 'yaw': 0.0, 'type': 'aisle', 'description': '안전통로'}])
        loc = (await self.get('/api/locations')).json()['locations']
        self.assertEqual([(x['name'], x['x']) for x in loc], [('aisle_a', 1.0)])
        rec = S.DetectionRecorder()
        S.record_detections(e, rec.rows(D.validated({'yolo': {'person': [2, 0.91]}, 'apriltag': {'0': [1, 1.0]}}), 0.0))
        det = (await self.get('/api/detections?label=person')).json()['detections']
        self.assertEqual([(d['source'], d['count']) for d in det], [('yolo', 2)])

    async def test_store_outage_is_503(self):
        self.app.state.ops_engine = create_engine('sqlite:////nonexistent/dir/x.db')
        self.assertEqual((await self.get('/api/alerts')).status_code, 503)
        self.app.state.ops_engine = None
        self.assertEqual((await self.get('/api/locations')).status_code, 503)


class EventAnswerTests(unittest.TestCase):
    def setUp(self):
        import memory_routes
        self.m = memory_routes
        self.e = engine()
        with self.e.begin() as c:
            for sev, msg in (('error', 'jetinspect/lidar: ERROR no /scan'), ('info', 'jetinspect/lidar: OK back'),
                             ('info', 'error snapshot saved: bags/snap_1')):
                c.execute(text("INSERT INTO robot_events (severity, source, message) VALUES (:s, 'diagnostics', :m)"),
                          {'s': sev, 'm': msg})

    class NoMemory:
        def memory(self, *args):
            return []

    def test_routing_rule(self):
        for q in ('라이다 오류 언제 났어?', '카메라 고장 기록', '최근 경보 알려줘', '진단 이벤트'):
            self.assertTrue(self.m.is_event_question(q), q)
        for q in ('게이지 마지막 점검 결과', '임무 실패 기록', '통로에 물체 있었어?'):
            self.assertFalse(self.m.is_event_question(q), q)

    def test_event_answer_uses_errors_only(self):
        r = self.m.ask_memory('라이다 오류 언제 났어?', self.NoMemory(), self.e)
        self.assertEqual(r['query']['kind'], 'event')
        self.assertIn('1건', r['answer'])
        self.assertIn('no /scan', r['answer'])
        self.assertEqual(len(r['events']), 1)
        none = self.m.ask_memory('카메라 오류 언제 났어?', self.NoMemory(), self.e)
        self.assertIn('기록이 없습니다', none['answer'])

    def test_keyword_fallback_when_memory_is_empty(self):
        r = self.m.ask_memory('스냅샷 남았어?', self.NoMemory(), self.e)
        self.assertIn('관련 이벤트', r['answer'])
        self.assertIn('snap_1', r['answer'])
        plain = self.m.ask_memory('스냅샷 남았어?', self.NoMemory(), None)    # no engine: unchanged / 엔진 없음
        self.assertNotIn('관련 이벤트', plain['answer'])


class OpsSocketTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        import ops_routes
        ops_routes.PUSH_PERIOD_S = 0.05
        self.app = FastAPI()
        self.app.include_router(router)
        self.app.state.ops_engine = engine()
        self.client = TestClient(self.app, base_url='http://127.0.0.1:8765', client=('127.0.0.1', 50000))
        self.env = patch.dict(os.environ, {'JETINSPECT_LAN_IP': '', 'JETINSPECT_LAN_CIDR': ''})
        self.env.start()
        with auth.lock:
            auth.sessions['ws-viewer'] = ('viewer', time.monotonic() + 120, 'lee')

    def tearDown(self):
        with auth.lock:
            auth.sessions.pop('ws-viewer', None)
        self.env.stop()

    def connect(self, cookie='ws-viewer', origin='http://127.0.0.1:8765'):
        headers = {'origin': origin, 'host': '127.0.0.1:8765'}
        if cookie:
            headers['cookie'] = 'jetinspect_session=' + cookie
        return self.client.websocket_connect('/api/ws', headers=headers)

    def test_rejects_without_session_or_with_foreign_origin(self):
        from starlette.websockets import WebSocketDisconnect
        for kwargs in ({'cookie': None}, {'origin': 'http://evil.example'}, {'origin': ''}):
            with self.assertRaises(WebSocketDisconnect, msg=str(kwargs)):
                with self.connect(**kwargs) as ws:
                    ws.receive_json()

    def test_pushes_on_change_and_closes_on_logout(self):
        from starlette.websockets import WebSocketDisconnect
        with self.connect() as ws:
            first = ws.receive_json()
            self.assertTrue(first['available'])
            self.assertEqual(first['heads']['open_alerts'], 0)
            S.apply_transitions(self.app.state.ops_engine, [('jetinspect/lidar', 'ERROR', 'no /scan')])
            second = ws.receive_json()
            self.assertEqual(second['heads']['open_alerts'], 1)
            with auth.lock:
                auth.sessions.pop('ws-viewer', None)
            with self.assertRaises(WebSocketDisconnect):
                ws.receive_json()


class DetectionSummaryTests(unittest.TestCase):
    def test_summarize_and_fresh(self):
        self.assertEqual(D.summarize([('person', 0.5), ('person', 0.9), ('cup', 0.4), ('', 0.9)]),
                         {'person': [2, 0.9], 'cup': [1, 0.4]})
        latest = {'yolo': (10.0, {'cup': [1, 0.4]}), 'apriltag': (5.0, {'0': [1, 1.0]})}
        self.assertEqual(D.fresh_detections(latest, 11.0), {'yolo': {'cup': [1, 0.4]}})

    def test_validated_drops_bad_rows(self):
        bad = {'yolo': {'a': [1, float('nan')], 'b': [True, 0.5], 'c': [-1, 0.5], 'd': [2, 0.5], 'e': 'x'}, 3: {}, 'x': 1}
        self.assertEqual(D.validated(bad), {'yolo': {'d': [2, 0.5]}})
        self.assertEqual(D.validated(None), {})


    def test_boxes_convert_center_to_corner_and_bound(self):
        got = D.boxes([('cup', 0.4, 100, 50, 20, 10), ('person', 0.9, 10, 10, 4, 4), ('bad', 0.9, 1, 1, 0, 3),
                       ('', 0.9, 1, 1, 2, 2), ('nan', float('nan'), 1, 1, 2, 2)])
        self.assertEqual(got, [{'label': 'person', 'score': 0.9, 'x': 8.0, 'y': 8.0, 'w': 4.0, 'h': 4.0},
                               {'label': 'cup', 'score': 0.4, 'x': 90.0, 'y': 45.0, 'w': 20.0, 'h': 10.0}])
        self.assertEqual(len(D.boxes([('a', 0.5, 5, 5, 1, 1)] * 40)), D.MAX_BOXES)

    def test_validated_boxes_freshness_and_shape(self):
        good = {'received_at': 100.0, 'width': 640, 'height': 480,
                'boxes': [{'label': 'cup', 'score': 0.4, 'x': 1, 'y': 2, 'w': 3, 'h': 4},
                          {'label': 'cup', 'score': 'x', 'x': 1, 'y': 2, 'w': 3, 'h': 4}]}
        out = D.validated_boxes(good, 101.0)
        self.assertEqual((out['width'], len(out['boxes'])), (640, 1))
        self.assertIsNone(D.validated_boxes(good, 104.0), 'stale')
        self.assertIsNone(D.validated_boxes({**good, 'width': 0}, 101.0))
        self.assertIsNone(D.validated_boxes(None, 101.0))

if __name__ == '__main__':
    unittest.main()
