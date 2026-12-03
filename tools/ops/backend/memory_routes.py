"""Robot memory API (prd/semantic-map-memory.md M2). / 로봇 기억 조회 API.

GET /api/memory?subject=&kind=&state=&limit=&before=   -> memory rows, newest first
GET /api/memory/ask?q=...                              -> answer from records only (+ record ids)
Read-only; answers never go beyond stored records. / 조회 전용, 기록에 없는 답은 하지 않는다.
"""
import json

from fastapi import APIRouter, HTTPException, Query, Request

import robot_memory
from places_routes import current_map

router = APIRouter(prefix='/api/memory')


def manager(request):
    value = getattr(request.app.state, 'mission_manager', None)
    if value is None or not hasattr(value, 'memory'):
        raise HTTPException(status_code=503, detail='memory_unavailable')
    return value


def public(row):
    out = dict(row)
    try:
        out['details'] = json.loads(out.get('details') or '{}')
    except ValueError:
        out['details'] = {}
    out['source_name'] = robot_memory.source_name(out.get('source'))
    return out


@router.get('')
def list_memory(request: Request, subject: str | None = Query(default=None, max_length=64),
                kind: str | None = Query(default=None, max_length=32), state: str | None = Query(default=None, max_length=32),
                limit: int = Query(default=50, ge=1, le=200), before: int | None = Query(default=None, ge=1)):
    if kind is not None and kind not in robot_memory.KINDS:
        raise HTTPException(status_code=400, detail='invalid_kind')
    try:
        rows = manager(request).memory(subject, kind, state, limit, before)
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001 - database failure is reported, not hidden / DB 오류
        raise HTTPException(status_code=503, detail='memory_unavailable') from None
    return {'memory': [public(r) for r in rows], 'next_before': rows[-1]['id'] if len(rows) == limit else None}


def ask_memory(question, mission_manager):
    """Shared with voice: answer a question from memory records. / 음성과 공유하는 기억 답변."""
    try:
        places = current_map()
    except (OSError, ValueError):
        places = None
    return robot_memory.answer(question, lambda s, k, st, n: mission_manager.memory(s, k, st, n), places)


@router.get('/ask')
def ask(request: Request, q: str = Query(min_length=1, max_length=200)):
    try:
        return ask_memory(q, manager(request))
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        raise HTTPException(status_code=503, detail='memory_unavailable') from None
