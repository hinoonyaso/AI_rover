"""Read-only summary for the robot screen /hmi (checklist 20, prd/robot-screen-hmi.md). No ROS, no DB access here.

Inputs are what the app already has: ros_status() (battery, diagnostics), recent mission rows, and the robot voice
snapshot. Stale or missing inputs become "unknown" instead of keeping an old value. No secrets, paths or sessions.
Battery levels are display rules only (safety stays in base_node): >= 11.0 V ok, 10.0-11.0 V caution, < 10.0 V charge
(AGENTS.md: ask for a charge below 10 V).

한글: 본체 화면용 읽기 전용 요약. 앱이 이미 가진 값(센서 상태·최근 임무·음성 상태)만 쓴다. 오래됐거나 없으면
"미확인"으로 바꾼다. 배터리 단계는 표시 규칙일 뿐이다(안전 판단은 base_node).
"""

from datetime import datetime


def _epoch(value):
    """Epoch seconds from an ISO text (mission rows) or a number, else None. / ISO 문자열·숫자를 초로."""
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except ValueError:
        return None


ACTIVE = ('created', 'queued', 'running', 'cancel_requested')
TERMINAL = ('succeeded', 'failed', 'canceled', 'interrupted')
MISSION_NAMES = {'navigate_demo': '주행 시험', 'inspect_stack_light': '경광등 점검', 'return_to_start': '출발점 복귀',
                 'inspect_tour': '점검 순회', 'fetch_object': '물건 가져오기', 'inspect_gauge': '게이지 점검', 'inspect_valve': '밸브 점검',
                 'inspect_aisle': '통로 점검', 'fetch_object': '물건 가져오기',
                 'inspect_and_fetch': '점검 후 물건 가져오기'}
VOICE_STAGES = ('waiting_wake', 'recording', 'transcribing', 'answering', 'speaking', 'off', 'error')


def battery(robot):
    """{voltage, level} from ros_status(). / 배터리 전압과 단계."""
    if not robot or robot.get('status') != 'monitoring' or robot.get('battery_voltage') is None:
        return {'voltage': None, 'level': 'unknown'}
    shown = robot.get('battery_display_calibrated_v') or robot['battery_voltage']
    level = 'ok' if shown >= 11.0 else 'caution' if shown >= 10.0 else 'charge'
    return {'voltage': round(float(shown), 2), 'level': level}


def robot_state(robot):
    """{level, problems} from the fresh /diagnostics items. / 진단 집계로 로봇 상태."""
    if not robot or robot.get('status') != 'monitoring' or not robot.get('diagnostics'):
        return {'level': 'unknown', 'problems': []}
    items = robot['diagnostics'].get('items', [])
    errors = [i['name'] for i in items if i.get('level') == 'ERROR']
    warnings = [i['name'] for i in items if i.get('level') == 'WARN']
    level = 'error' if errors else 'warning' if warnings else 'ok'
    return {'level': level, 'problems': [str(n)[:64] for n in (errors + warnings)[:3]]}


def mission_state(rows, now):
    """(current mission | None, last finished | None, mode, motion) from recent rows (newest first)."""
    current = next((r for r in rows if r.get('state') in ACTIVE), None)
    last = next((r for r in rows if r.get('state') in TERMINAL), None)
    cur = None
    if current:
        started = _epoch(current.get('started_at') or current.get('created_at'))
        cur = {'kind': current.get('kind'), 'name': MISSION_NAMES.get(current.get('kind'), current.get('kind')),
               'state': current['state'], 'stage': current.get('stage'), 'mode': current.get('mode'),
               'elapsed_s': round(max(0.0, now - started), 0) if started is not None else None}
    done = None
    if last:
        done = {'kind': last.get('kind'), 'name': MISSION_NAMES.get(last.get('kind'), last.get('kind')),
                'state': last['state'], 'reason': last.get('reason'), 'finished_at': last.get('finished_at')}
    stage = (cur or {}).get('stage') or ''
    if cur and cur['state'] == 'cancel_requested':
        motion = 'canceling'
    elif cur and ('returning' in stage or cur['kind'] == 'return_to_start'):
        motion = 'returning'
    elif cur and 'paused' in stage:
        motion = 'paused'
    elif not cur and done and done['reason'] == 'emergency_abort':
        motion = 'aborted'
    elif not cur and done and done['state'] == 'canceled':
        motion = 'canceled'
    else:
        motion = 'none'
    return cur, done, ('auto' if cur and cur['state'] in ('queued', 'running', 'cancel_requested') else 'idle'), motion


def summary(robot, rows, voice, now):
    """The /api/hmi body. rows None = mission store unavailable. / /api/hmi 응답."""
    cur, done, mode, motion = mission_state(rows or [], now)
    stage = (voice or {}).get('stage')
    return {'generated_at': now, 'monitor': (robot or {}).get('status') == 'monitoring',
            'battery': battery(robot), 'robot': robot_state(robot),
            'missions_available': rows is not None, 'mission': cur, 'last_mission': done,
            'mode': mode if rows is not None else 'unknown', 'manual': 'unknown', 'motion': motion,
            'voice': {'stage': stage if stage in VOICE_STAGES else 'unknown',
                      'running': bool((voice or {}).get('running'))}}
