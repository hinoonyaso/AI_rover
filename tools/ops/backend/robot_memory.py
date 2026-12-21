"""Robot memory: what missions observed, where and when (prd/semantic-map-memory.md M1/M2, checklist 25).

entries_for(...) turns a finished mission into memory rows (inspection verdicts, aisle objects with map
positions, mission outcome, failures); the mission store writes them in the same transaction as the
terminal state. answer(...) replies to a Korean question from stored rows only: no record -> "기록이 없습니다".
Every answer says where the record came from (Gazebo simulation / mock simulation / real robot).

한글: 임무가 끝나면 무엇을 어디서 언제 봤는지 기록하고(같은 트랜잭션), 질문에는 기록으로만 답한다.
"""
import json
import re

KINDS = ('inspection', 'object', 'mission', 'failure')
SOURCES = {'gazebo': 'Gazebo 시뮬레이션', 'simulation': '모의 임무', 'real': '실제 로봇'}
MAX_ROWS = 5000
STATION_KINDS = {'inspect_gauge': 'gauge_a', 'inspect_valve': 'valve_a', 'inspect_aisle': 'aisle_a',
                 'inspect_stack_light': 'stack_light_a'}
MISSION_NAMES = {'inspect_gauge': '게이지 점검', 'inspect_valve': '밸브 점검', 'inspect_aisle': '안전통로 점검',
                 'inspect_stack_light': '경광등 점검', 'navigate_demo': '시범 주행', 'return_to_start': '출발점 복귀',
                 'inspection_demo': '모의 점검', 'inspect_tour': '점검 순회', 'fetch_object': '물건 가져오기',
                 'inspect_and_fetch': '점검 후 물건 가져오기'}
CUBE_NAMES = {'red': '빨간', 'green': '초록', 'blue': '파란'}
STATE_NAMES = {'succeeded': '성공', 'failed': '실패', 'canceled': '취소', 'interrupted': '중단'}
COLOR_NAMES = {'red': '빨강', 'yellow': '노랑', 'green': '초록'}
LAMP_STATES = {'on': '켜짐', 'off': '꺼짐', 'blinking': '깜빡임'}


def _entry(kind, subject, state, summary, details=None, x=None, y=None):
    return {'kind': kind, 'subject': subject, 'state': state, 'summary': summary[:300],
            'details': json.dumps(details or {}, ensure_ascii=False)[:4000], 'x': x, 'y': y}


def entries_for(mission_kind, mode, outcome, reason, result):
    """Memory rows for a mission that just reached a terminal state. / 끝난 임무의 기억 행."""
    name = MISSION_NAMES.get(mission_kind, mission_kind)
    result = result if isinstance(result, dict) else {}
    rows = [_entry('mission', mission_kind, outcome, f'{name} {STATE_NAMES.get(outcome, outcome)}'
                   + (f' ({reason})' if reason and outcome != 'succeeded' else ''), {'reason': reason})]
    if outcome in ('failed', 'interrupted'):
        diag = result.get('diagnostics') or {}
        rows.append(_entry('failure', STATION_KINDS.get(mission_kind, mission_kind), outcome,
                           f'{name} {STATE_NAMES[outcome]}: {reason}'
                           + (f' / {diag.get("reason")}' if isinstance(diag, dict) and diag.get('reason') else ''),
                           {'reason': reason, 'diagnostics': diag}))
    inspection = result.get('inspection')
    if outcome == 'succeeded' and isinstance(inspection, dict):
        rows += _inspection_rows(inspection)
    colors = result.get('colors')
    if outcome == 'succeeded' and mission_kind == 'inspect_stack_light' and isinstance(colors, dict):
        rows.append(_stack_light_row('stack_light_a', colors))
    # Inspection tour (prd/mission-bt.md B7): one row per station, also for a tour stopped part way.
    # 한글: 점검 순회는 지점마다 기록(중간에 멈춘 순회도 그때까지).
    tour = result.get('tour')
    if isinstance(tour, dict):
        for item in tour.get('stations') or []:
            if item['state'] == 'failed':
                rows.append(_entry('failure', item['station'], 'failed',
                                   f'점검 순회 {item["station"]} 실패: {item["reason"]}', {'reason': item['reason']}))
            elif item['state'] == 'observed':
                rows.append(_stack_light_row(item['station'], item['inspection']['colors']))
            else:
                rows += _inspection_rows(item['inspection'])
    # FetchObject (prd/fetch-object.md F7): where the cube ended up (Gazebo truth, map = world frame in this sim).
    # 한글: 물건 가져오기 — 큐브가 놓인 자리(Gazebo 정답, 이 sim은 지도와 월드 좌표가 같다).
    fetch = result.get('fetch')
    if isinstance(fetch, dict) and isinstance(fetch.get('cube'), list):
        x, y, z = fetch['cube']
        name = f'{CUBE_NAMES.get(fetch.get("colour"), "")} 큐브'.strip()
        where = '사용자 지점에 내려놓음' if outcome == 'succeeded' else ('바닥' if z < 0.05 else f'높이 {z:.2f} m')
        rows.append(_entry('object', f'cube_{fetch.get("colour")}', outcome,
                           f'{name} ({x:.2f}, {y:.2f}) {where}'
                           + (f', 목표와 {fetch["drop_err_cm"]:.1f} cm' if fetch.get('drop_err_cm') is not None else ''),
                           {'colour': fetch.get('colour'), 'z': z, 'drop_err_cm': fetch.get('drop_err_cm'),
                            'failed_step': fetch.get('failed_step')}, x=x, y=y))
    return rows


def _stack_light_row(station, colors):
    text = ', '.join(f'{COLOR_NAMES[c]} {LAMP_STATES.get(v.get("state"), v.get("state"))}'
                     for c, v in colors.items() if c in COLOR_NAMES and isinstance(v, dict))
    return _entry('inspection', station, 'observed', f'경광등 {text}', colors)


def _inspection_rows(inspection):
    """Rows of one gauge / valve / aisle verdict (+ aisle objects). / 판정 한 건의 기억 행."""
    rows = []
    verdict = '정상' if inspection['state'] == 'normal' else '이상'
    if inspection['type'] == 'gauge':
        low, high = inspection['normal_range']
        text = f'압력 게이지 {inspection["value"]} {inspection["unit"]} {verdict} (정상 {low}~{high} {inspection["unit"]})'
    elif inspection['type'] == 'valve':
        text = (f'밸브 {"열림" if inspection["valve"] == "open" else "닫힘"} {verdict} '
                f'(정상 {"열림" if inspection["normal_state"] == "open" else "닫힘"})')
    else:
        count = len(inspection['objects'])
        text = f'안전통로 {"비어 있음" if inspection["aisle"] == "clear" else f"막힘(물체 {count}개)"} {verdict}'
    rows.append(_entry('inspection', inspection['station'], inspection['state'], text, inspection))
    for i, o in enumerate(inspection.get('objects') or []):
        rows.append(_entry('object', inspection['station'], 'present',
                           f'안전통로 물체 {i + 1}: 높이 {round(o["height"] * 100)} cm, '
                           f'크기 {round(o["size_x"] * 100)}×{round(o["size_y"] * 100)} cm, 위치 ({o["x"]}, {o["y"]}) m',
                           o, o['x'], o['y']))
    return rows


def source_name(mode):
    return SOURCES.get(mode, mode)


# ---- questions / 질문 ----
LATEST = ('마지막', '최근', '최신', '방금', '지난')
FAILURE = ('실패', '오류', '에러', '문제', '안됐', '못했')
OBJECT = ('물체', '장애물', '이물질', '막혀', '막힌')
ABNORMAL = ('이상', '비정상', '고장')
COUNT = ('몇번', '몇 번', '횟수', '몇회', '몇 회')


def plan(question, semantic_map=None):
    """Structured query from a Korean question: subject, kind, state filter, count or latest. / 질문 -> 조회 조건."""
    import semantic_map as sm
    q = sm.normalize(question)
    place = sm.resolve(question, semantic_map)['place'] if semantic_map else None
    # A named place without an inspection station keeps its own id as subject, so it matches nothing instead
    # of falling back to "any subject" ("출발점 점검 결과" answered with the aisle, 2026-12-04).
    # 한글: 점검 지점이 없는 장소는 자기 id로 찾아 아무것도 안 나오게 한다(다른 지점 결과로 답하던 문제).
    query = {'subject': (place.get('station') or place['id']) if place else None,
             'place': place['name'] if place else None, 'kind': None, 'state': None,
             'count': any(sm.normalize(w) in q for w in COUNT), 'limit': 1}
    if any(w in q for w in OBJECT):
        query['kind'] = 'object'
    elif any(w in q for w in FAILURE):
        query['kind'] = 'failure'
    else:
        query['kind'] = 'inspection'
    if any(w in q for w in ABNORMAL):
        query['state'] = 'abnormal'
    if query['kind'] == 'object':
        query['limit'] = 10            # every object of the latest aisle check / 최근 통로 점검의 물체 모두
    return query


def when(recorded_at):
    """'12월 4일 01:23' in Korean time from an ISO UTC string. / 한국 시각 표기."""
    from datetime import datetime, timedelta, timezone
    try:
        t = datetime.fromisoformat(recorded_at).astimezone(timezone(timedelta(hours=9)))
    except (TypeError, ValueError):
        return str(recorded_at)
    return f'{t.month}월 {t.day}일 {t:%H:%M}'


def answer(question, fetch, semantic_map=None):
    """Answer from records only. fetch(subject, kind, state, limit) -> rows newest first. / 기록으로만 답한다."""
    query = plan(question, semantic_map)
    if query['kind'] == 'object' and query['subject'] is None:
        query['subject'] = 'aisle_a'
    rows = fetch(query['subject'], query['kind'], query['state'], 200 if query['count'] else query['limit'])
    if query['kind'] == 'object' and rows:
        # Objects of the latest mission only (older checks may have been cleared). / 가장 최근 임무의 물체만.
        rows = [r for r in rows if r['mission_id'] == rows[0]['mission_id']]
    target = query['place'] or {'object': '안전통로', 'failure': '임무'}.get(query['kind'], '점검')
    if not rows:
        if query['kind'] == 'object':
            return {'answer': f'{target}에서 물체를 본 기록이 없습니다.', 'records': [], 'query': query}
        if query['kind'] == 'failure':
            return {'answer': f'{target} 실패 기록이 없습니다.', 'records': [], 'query': query}
        import semantic_map as sm
        return {'answer': f'{sm.topic(f"{target} 점검 결과")} 기록에 없습니다.', 'records': [], 'query': query}
    if query['count']:
        text = f'{target} 기록은 {len(rows)}건입니다. 가장 최근: {rows[0]["summary"]} ({when(rows[0]["recorded_at"])}).'
    else:
        lines = '; '.join(r['summary'] for r in rows)
        text = f'{lines} — {when(rows[0]["recorded_at"])}'
    sources = sorted({source_name(r['source']) for r in rows})
    text += f' [{", ".join(sources)} 기록]'
    return {'answer': text, 'records': [r['id'] for r in rows], 'query': query}


def compact_question(text):
    return re.sub(r'\s+', '', text)
