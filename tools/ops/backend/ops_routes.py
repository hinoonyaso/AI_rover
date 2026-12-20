"""Operations data API (prd/ops-data-completion.md P1-P5). / 운영 데이터 API.

GET  /api/alerts?open=&limit=&before=          -> alerts newest first (+ next_before)
POST /api/alerts/{id}/ack                      -> acknowledge (operator only, enforced by access_guard)
GET  /api/memory/events?q=&severity=&source=&since=&until=&limit=&before=  -> robot_events search
GET  /api/locations                            -> places mirrored from semantic_map.yaml
GET  /api/detections?label=&limit=&before=     -> detection summaries newest first
WS   /api/ws                                   -> {"type": "ops", "heads": ...} on change (checked every 2 s)
The engine comes from app.state.ops_engine (set by app.py lifespan) so tests can pass SQLite.
한글: 경보·이벤트 이력·장소·검출 조회 API. 엔진은 app.state.ops_engine으로 받아 시험에서 SQLite를 쓴다.
"""
import asyncio
import re
from datetime import datetime

from fastapi import APIRouter, HTTPException, Query, Request, WebSocket, WebSocketDisconnect

import ops_store
from access_control import session_role, session_user, websocket_role

router = APIRouter()
SEVERITIES = ('info', 'warning', 'error')
_TIME = re.compile(r'^\d{4}-\d{2}-\d{2}( \d{2}:\d{2}(:\d{2})?)?$')


def engine(request):
    value = getattr(request.app.state, 'ops_engine', None)
    if value is None:
        raise HTTPException(status_code=503, detail='ops_store_unavailable')
    return value


def stamp(value):
    """ISO text for datetimes (MySQL) and strings (SQLite) alike. / 시각을 문자열로."""
    return value.isoformat(sep=' ') if isinstance(value, datetime) else value


def public(row, keys=('raised_at', 'updated_at', 'cleared_at', 'acknowledged_at', 'recorded_at', 'synced_at')):
    return {k: (stamp(v) if k in keys else v) for k, v in row.items()}


def guarded(call):
    try:
        return call()
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001 - DB failure is reported as 503, never hidden / DB 오류는 503
        raise HTTPException(status_code=503, detail='ops_store_unavailable') from None


@router.get('/api/alerts')
def alerts(request: Request, open: bool = Query(default=False), limit: int = Query(default=50, ge=1, le=200),
           before: int | None = Query(default=None, ge=1)):
    rows, nxt = guarded(lambda: ops_store.list_alerts(engine(request), open, limit, before))
    return {'alerts': [public(r) for r in rows], 'next_before': nxt}


@router.post('/api/alerts/{alert_id}/ack')
def ack(request: Request, alert_id: int):
    user = session_user(request) or 'operator'
    if not guarded(lambda: ops_store.acknowledge(engine(request), alert_id, user)):
        raise HTTPException(status_code=409, detail='not_found_or_already_acknowledged')
    return {'acknowledged': alert_id, 'by': user}


@router.get('/api/memory/events')
def events(request: Request, q: str = Query(default='', max_length=200),
           severity: str | None = Query(default=None), source: str | None = Query(default=None, max_length=64),
           since: str | None = Query(default=None), until: str | None = Query(default=None),
           limit: int = Query(default=50, ge=1, le=200), before: int | None = Query(default=None, ge=1)):
    if severity is not None and severity not in SEVERITIES:
        raise HTTPException(status_code=400, detail='invalid_severity')
    for value in (since, until):
        if value is not None and not _TIME.match(value):
            raise HTTPException(status_code=400, detail='invalid_time')
    rows, nxt = guarded(lambda: ops_store.search_events(engine(request), q, severity, source, since, until, limit, before))
    return {'events': [public(r) for r in rows], 'next_before': nxt, 'keywords': ops_store.expand(ops_store.keywords(q))}


@router.get('/api/locations')
def locations(request: Request):
    return {'locations': [public(r) for r in guarded(lambda: ops_store.list_locations(engine(request)))]}


@router.get('/api/detections')
def detections(request: Request, label: str | None = Query(default=None, max_length=64),
               limit: int = Query(default=50, ge=1, le=200), before: int | None = Query(default=None, ge=1)):
    rows, nxt = guarded(lambda: ops_store.list_detections(engine(request), limit, label, before))
    return {'detections': [public(r) for r in rows], 'next_before': nxt}


PUSH_PERIOD_S = 2.0


@router.websocket('/api/ws')
async def ops_socket(websocket: WebSocket):
    """Push a change fingerprint; the browser re-fetches the panels (polling stays as the fallback, P6).

    The session is re-checked every period, so logout or expiry closes the socket.
    한글: 변경 요약을 밀어 주고 브라우저가 패널을 다시 읽는다. 세션은 주기마다 다시 확인한다(로그아웃·만료 시 닫음).
    """
    if not websocket_role(websocket):
        await websocket.close(code=4401)
        return
    await websocket.accept()
    last = None
    try:
        while True:
            if not session_role(websocket):
                await websocket.close(code=4401)
                return
            engine = getattr(websocket.app.state, 'ops_engine', None)
            try:
                current = await asyncio.to_thread(ops_store.heads, engine) if engine is not None else None
            except Exception:  # noqa: BLE001 - report outage, keep the socket / 저장소 장애는 알리고 연결 유지
                current = 'unavailable'
            if current != last:
                await websocket.send_json({'type': 'ops', 'heads': current if isinstance(current, dict) else None,
                                           'available': isinstance(current, dict)})
                last = current
            await asyncio.sleep(PUSH_PERIOD_S)
    except (WebSocketDisconnect, RuntimeError):
        return
