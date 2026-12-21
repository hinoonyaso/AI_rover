"""Pure mission contract; it never talks to a robot or database.

한글: 로봇이나 데이터베이스에 접근하지 않는 임무 상태 계약이다.
"""
from enum import StrEnum
from uuid import UUID


class MissionState(StrEnum):
    """Mission lifecycle values. / 임무 생명주기 상태 값."""
    CREATED = 'created'
    QUEUED = 'queued'
    RUNNING = 'running'
    CANCEL_REQUESTED = 'cancel_requested'
    SUCCEEDED = 'succeeded'
    FAILED = 'failed'
    CANCELED = 'canceled'
    INTERRUPTED = 'interrupted'


# Cancellation may race a final result: accept a confirmed outcome, never infer one.
# 한글: 취소 요청과 완료 결과가 경쟁할 수 있으므로 확인된 결과만 반영한다.
TRANSITIONS = {
    MissionState.CREATED: frozenset((MissionState.QUEUED, MissionState.CANCELED)),
    MissionState.QUEUED: frozenset((MissionState.RUNNING, MissionState.CANCEL_REQUESTED, MissionState.FAILED, MissionState.INTERRUPTED)),
    MissionState.RUNNING: frozenset((MissionState.CANCEL_REQUESTED, MissionState.SUCCEEDED, MissionState.FAILED, MissionState.INTERRUPTED)),
    MissionState.CANCEL_REQUESTED: frozenset((MissionState.CANCELED, MissionState.SUCCEEDED, MissionState.FAILED, MissionState.INTERRUPTED)),
    MissionState.SUCCEEDED: frozenset(),
    MissionState.FAILED: frozenset(),
    MissionState.CANCELED: frozenset(),
    MissionState.INTERRUPTED: frozenset(),
}


class ContractError(ValueError):
    """Machine-readable contract failure. / 기계 판독 가능한 계약 오류."""
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def validate_transition(current, target):
    """Validate one state transition. / 상태 전이 한 건을 검증한다."""
    try:
        current, target = MissionState(current), MissionState(target)
    except (ValueError, TypeError):
        raise ContractError('invalid_state') from None
    if target not in TRANSITIONS[current]:
        raise ContractError('invalid_transition')
    return target


STATION_KINDS = ('inspect_gauge', 'inspect_valve', 'inspect_aisle')
# Inspection tour presets (prd/mission-bt.md B6/B7); must match gazebo_managed_session.TOUR_PRESETS.
# 한글: 점검 순회 프리셋. gazebo_managed_session.TOUR_PRESETS와 같아야 한다.
TOUR_SCENARIOS = ('normal', 'abnormal', 'unreachable')


def validate_create_request(payload):
    """Validate a simulation-only request and normalize its idempotency key.

    한글: 시뮬레이션 전용 요청을 검증하고 중복 방지 키를 정규화한다.
    """
    if not isinstance(payload, dict) or set(payload) != {'request_id', 'mode', 'kind', 'parameters'}:
        raise ContractError('invalid_request')
    try:
        key = payload['request_id']
        if not isinstance(key, str) or len(key) != 36 or str(UUID(key)) != key:
            raise ValueError()
    except (ValueError, AttributeError, TypeError):
        raise ContractError('invalid_request_id') from None
    if payload['mode'] not in ('simulation', 'gazebo'):
        raise ContractError('mode_unavailable')
    supported = {'simulation': ('inspection_demo',),
                 'gazebo': ('navigate_demo', 'inspect_stack_light', 'return_to_start', 'inspect_tour',
                            'fetch_object', 'inspect_and_fetch', *STATION_KINDS)}[payload['mode']]
    if payload['kind'] not in supported:
        raise ContractError('unsupported_kind')
    parameters = payload['parameters']
    # Station inspections may choose the simulated fixture state (prd/equipment-inspection.md I7).
    # 한글: 점검 지점 임무는 가상 모형 상태(normal/abnormal)를 고를 수 있다.
    allowed = ({}, {'scenario': 'normal'}, {'scenario': 'abnormal'}) if payload['kind'] in STATION_KINDS else ({},)
    if payload['kind'] == 'inspect_tour':
        allowed = ({}, *({'scenario': name} for name in TOUR_SCENARIOS))
    # FetchObject picks one sim cube colour (prd/fetch-object.md F7); none = green (red matches the room mesh, 074).
    # 한글: 물건 가져오기는 큐브 색을 고른다. 없으면 초록(빨강은 방 메쉬와 겹침, troubleshooting/074).
    # inspect_and_fetch (prd/sim-one-world-fetch.md): normal tour then the fetch, same colour choice.
    # 한글: 점검 후 물건 가져오기 — 정상 순회 뒤 가져오기, 큐브 색 선택은 같다.
    if payload['kind'] in ('fetch_object', 'inspect_and_fetch'):
        allowed = ({}, *({'colour': name} for name in FETCH_COLOURS))
    if not isinstance(parameters, dict) or parameters not in allowed:
        raise ContractError('invalid_parameters')
    return {'request_id': key, 'mode': payload['mode'], 'kind': payload['kind'], 'parameters': dict(parameters)}


def valid_inspection_result(result):
    """Validate simulated color evidence before recording success. / 성공 기록 전 색상 관측 근거를 검증한다."""
    import math
    if not isinstance(result, dict) or set(result) != {'red', 'yellow', 'green'}:
        return False
    for value in result.values():
        if not isinstance(value, dict) or set(value) != {'state', 'reason', 'samples', 'duration_s'}:
            return False
        if (value['state'] not in ('on', 'off', 'blinking') or value['reason'] is not None or
                type(value['samples']) is not int or value['samples'] < 5 or
                type(value['duration_s']) not in (float, int) or
                not math.isfinite(value['duration_s']) or value['duration_s'] < 2):
            return False
    return True


def valid_inspection_diagnostics(value):
    """Validate bounded, non-sensitive simulated inspection evidence.

    한글: 제한된 가상 점검 진단값만 저장하도록 검증한다.
    """
    counts = {'received', 'invalid_time', 'gap_resets', 'invalid_format', 'window_frames'}
    reasons = {'insufficient_observation', 'target_not_visible', 'ambiguous_brightness',
               'incomplete_cycle', 'invalid_region', 'fixture_not_found'}
    if not isinstance(value, dict) or set(value) != counts | {'color_reasons'}:
        return False
    if any(type(value[k]) is not int or not 0 <= value[k] <= 1000000 for k in counts):
        return False
    colors = value['color_reasons']
    return (isinstance(colors, dict) and set(colors) <= {'red', 'yellow', 'green'} and
            all(isinstance(reason, str) and reason in reasons for reason in colors.values()))


def _finite(value, low=-1e6, high=1e6):
    import math
    return type(value) in (int, float) and math.isfinite(value) and low <= value <= high


def valid_station_inspection(kind, value):
    """Validate a gauge / valve / aisle verdict before recording success (I7). / 지점 점검 결과 검증.

    Only decided verdicts (normal / abnormal) are results; unknown is a failed inspection.
    한글: 정상/이상으로 판정된 것만 결과다. 판정 불가는 점검 실패로 기록한다.
    """
    if kind not in STATION_KINDS or not isinstance(value, dict):
        return False
    typ = kind[len('inspect_'):]
    common = {'station', 'type', 'state', 'frames', 'read_frames'}
    extra = {'gauge': {'value', 'unit', 'normal_range'}, 'valve': {'valve', 'normal_state', 'angle_to_pipe_deg'},
             'aisle': {'aisle', 'coverage', 'objects'}}[typ]
    if set(value) != common | extra or value['type'] != typ or value['state'] not in ('normal', 'abnormal'):
        return False
    if (not isinstance(value['station'], str) or not 0 < len(value['station']) <= 64
            or any(type(value[k]) is not int or not 3 <= value[k] <= 1000 for k in ('frames', 'read_frames'))):
        return False
    if typ == 'gauge':
        rng = value['normal_range']
        return (_finite(value['value']) and isinstance(value['unit'], str) and len(value['unit']) <= 16
                and isinstance(rng, list) and len(rng) == 2 and all(_finite(v) for v in rng)
                and (value['state'] == 'normal') == (rng[0] <= value['value'] <= rng[1]))
    if typ == 'valve':
        return (value['valve'] in ('open', 'closed') and value['normal_state'] in ('open', 'closed')
                and _finite(value['angle_to_pipe_deg'], 0, 90)
                and (value['state'] == 'normal') == (value['valve'] == value['normal_state']))
    objects = value['objects']
    return (value['aisle'] in ('clear', 'blocked') and _finite(value['coverage'], 0, 1)
            and isinstance(objects, list) and len(objects) <= 50
            and all(isinstance(o, dict) and set(o) == {'x', 'y', 'size_x', 'size_y', 'height'}
                    and all(_finite(o[k]) for k in o) for o in objects)
            and (value['aisle'] == 'blocked') == bool(objects)
            and (value['state'] == 'normal') == (value['aisle'] == 'clear'))


FETCH_COLOURS = ('red', 'green', 'blue')
FETCH_STEP_STATES = ('ok', 'failed', 'canceled', 'aborted', 'skipped')


def _finite_number(value):
    import math
    return type(value) in (float, int) and math.isfinite(value)


def valid_fetch_result(value, succeeded=False):
    """Validate a FetchObject result (prd/fetch-object.md F7): steps with their state, the Gazebo cube position,
    the drop target and the error. A success needs the cube within 10 cm of the target.
    한글: 물건 가져오기 결과 검증 — 단계별 상태, Gazebo 큐브 위치, 내려놓기 목표, 오차. 성공은 10 cm 이내여야 한다."""
    keys = {'colour', 'failed_step', 'steps', 'cube', 'drop_target', 'user', 'drop_err_cm'}
    if not isinstance(value, dict) or set(value) != keys or value['colour'] not in FETCH_COLOURS:
        return False
    if value['failed_step'] is not None and (not isinstance(value['failed_step'], str) or len(value['failed_step']) > 32):
        return False
    steps = value['steps']
    if not isinstance(steps, list) or len(steps) > 12:
        return False
    for item in steps:
        if (not isinstance(item, dict) or set(item) != {'step', 'state', 'reason'} or not isinstance(item['step'], str)
                or not 0 < len(item['step']) <= 32 or item['state'] not in FETCH_STEP_STATES
                or not isinstance(item['reason'], str) or len(item['reason']) > 64):
            return False
    cube = value['cube']
    if cube is not None and (not isinstance(cube, list) or len(cube) != 3 or not all(map(_finite_number, cube))):
        return False
    for key in ('drop_target', 'user'):
        if not isinstance(value[key], list) or len(value[key]) != 2 or not all(map(_finite_number, value[key])):
            return False
    err = value['drop_err_cm']
    if err is not None and (not _finite_number(err) or err < 0):
        return False
    if succeeded and (cube is None or err is None or err > 10.0 or cube[2] >= 0.05
                      or not steps or steps[-1]['state'] != 'ok'):   # a retried pick keeps its failed try
        return False
    return True


def valid_tour_result(value):
    """Validate an inspection-tour result (prd/mission-bt.md B7): per station a decided verdict, the stack light's
    colours, or a failure with its reason. Counts must match. / 점검 순회 결과 검증.

    한글: 지점마다 판정(정상/이상), 경광등 색 관측, 또는 사유가 있는 실패. 개수가 맞아야 한다.
    """
    if not isinstance(value, dict) or set(value) != {'stations', 'judged', 'failed'}:
        return False
    stations = value['stations']
    if not isinstance(stations, list) or not 1 <= len(stations) <= 10:
        return False
    failed = 0
    for item in stations:
        if not isinstance(item, dict) or set(item) != {'station', 'state', 'reason', 'inspection'}:
            return False
        sid, state, reason, inspection = item['station'], item['state'], item['reason'], item['inspection']
        if not isinstance(sid, str) or not 0 < len(sid) <= 64 or not isinstance(reason, str) or len(reason) > 64:
            return False
        if state == 'failed':
            failed += 1
            if inspection is not None or not reason:
                return False
        elif state == 'observed':
            if (not isinstance(inspection, dict) or set(inspection) != {'type', 'colors'}
                    or inspection['type'] != 'stack_light' or not valid_inspection_result(inspection['colors'])):
                return False
        elif state in ('normal', 'abnormal'):
            if (not isinstance(inspection, dict) or inspection.get('type') not in ('gauge', 'valve', 'aisle')
                    or not valid_station_inspection('inspect_' + inspection['type'], inspection)
                    or inspection['state'] != state or inspection['station'] != sid):
                return False
        else:
            return False
    return value['judged'] == len(stations) - failed and value['failed'] == failed


def valid_station_diagnostics(value):
    """Validate bounded station-inspection diagnostics (no images). / 지점 점검 진단값 검증(영상 없음)."""
    counts = {'colour', 'depth', 'tf_missing'}
    if not isinstance(value, dict) or set(value) != counts | {'station', 'type', 'reason', 'frame_reasons'}:
        return False
    return (all(type(value[k]) is int and 0 <= value[k] <= 1000000 for k in counts)
            and value['type'] in ('gauge', 'valve', 'aisle') and isinstance(value['station'], str)
            and len(value['station']) <= 64 and isinstance(value['reason'], str) and len(value['reason']) <= 64
            and isinstance(value['frame_reasons'], list) and len(value['frame_reasons']) <= 10
            and all(isinstance(r, str) and len(r) <= 64 for r in value['frame_reasons']))
