"""Robot memory API (prd/semantic-map-memory.md M2). / 로봇 기억 조회 API.

GET /api/memory?subject=&kind=&state=&limit=&before=   -> memory rows, newest first
GET /api/memory/ask?q=...                              -> answer from records only (+ record ids)
Read-only; answers never go beyond stored records. / 조회 전용, 기록에 없는 답은 하지 않는다.
"""
import json

from fastapi import APIRouter, HTTPException, Query, Request

import ops_store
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


EVENT_WORDS = ('경보', '알람', '이벤트', '진단')
SYMPTOM_WORDS = ('오류', '에러', '고장', '문제', '이상', '경고', '실패', '멈췄', '끊겼', '안됐', '안 됐')


def stamp(value):
    return value.isoformat(sep=' ') if hasattr(value, 'isoformat') else value


def is_event_question(question):
    """Device + symptom ('라이다 오류 언제 났어?') or alarm words, but not mission failures. / 이벤트 이력 질문인가."""
    if '임무' in question:
        return False
    devices = [w for w in ops_store.expand(ops_store.keywords(question)) if w in ops_store.SYNONYMS.values()]
    return any(w in question for w in EVENT_WORDS) or bool(devices) and any(w in question for w in SYMPTOM_WORDS)


def event_answer(question, engine):
    """Answer from robot_events warnings/errors only (prd/ops-data-completion.md P2). / 경보·오류 이력으로 답한다."""
    rows, _ = ops_store.search_events(engine, question, limit=200)
    rows = [r for r in rows if r['severity'] in ('warning', 'error')]
    words = ops_store.keywords(question)
    target = ' '.join(words) if words else '로봇'
    if not rows:
        return {'answer': f'{target} 관련 경보·오류 기록이 없습니다.', 'records': [], 'events': [], 'query': {'kind': 'event'}}
    latest = rows[0]
    text = (f'{target} 관련 경보·오류 기록은 최근 {len(rows)}건{"(이상)" if len(rows) == 200 else ""}입니다. '
            f'가장 최근: {latest["message"]} ({robot_memory.when(stamp(latest["recorded_at"]))}). [진단 이벤트 기록]')
    return {'answer': text, 'records': [], 'events': [r['id'] for r in rows[:20]], 'query': {'kind': 'event'}}


def ask_memory(question, mission_manager, events_engine=None):
    """Shared with voice: answer a question from memory records, or from event history. / 음성과 공유하는 기억 답변.

    Event questions go to robot_events; a memory answer with no record gets related events by keyword (P3).
    한글: 장치 오류 질문은 이벤트 이력으로, 기억에 없는 질문은 키워드로 찾은 관련 이벤트를 덧붙인다.
    """
    if events_engine is not None and is_event_question(question):
        try:
            return event_answer(question, events_engine)
        except Exception:  # noqa: BLE001 - fall back to memory records / 기억 답변으로
            pass
    try:
        places = current_map()
    except (OSError, ValueError):
        places = None
    result = robot_memory.answer(question, lambda s, k, st, n: mission_manager.memory(s, k, st, n), places)
    if events_engine is not None and not result['records'] and ops_store.keywords(question):
        try:
            related, _ = ops_store.search_events(events_engine, question, limit=3, any_word=True)
        except Exception:  # noqa: BLE001
            related = []
        if related:
            lines = '; '.join(f'{r["message"]} ({robot_memory.when(stamp(r["recorded_at"]))})' for r in related)
            result = {**result, 'answer': f'{result["answer"]} 관련 이벤트: {lines} [이벤트 기록]',
                      'events': [r['id'] for r in related]}
    return result


@router.get('/ask')
def ask(request: Request, q: str = Query(min_length=1, max_length=200)):
    try:
        return ask_memory(q, manager(request), getattr(request.app.state, 'ops_engine', None))
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        raise HTTPException(status_code=503, detail='memory_unavailable') from None
