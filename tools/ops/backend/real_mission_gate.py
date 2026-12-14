"""V2 real-robot voice mission safety gate (prd/voice-mission-control.md, "안전 게이트").

Pure decision code: every input is passed in, so each gate can be refused in a unit test without
a robot. A real-robot voice request reaches the confirmation step only when all gates pass, and
the confirmation itself must come from the dashboard button (2026-12-14 decision: voice "확인" is
refused for real missions). Nothing here moves the robot; the real execution path is a later,
separately approved V2 step.

한글: V2 실기 음성 임무 안전 게이트. 입력을 모두 인자로 받는 순수 판정 코드라 로봇 없이 게이트별 거부
시험이 가능하다. 모든 게이트를 통과해야 확인 단계로 가고, 실기 확인은 대시보드 버튼만 허용한다(12-14 결정).
여기서는 로봇을 움직이지 않는다. 실제 실행 경로는 별도 승인 후 V2 실기 단계에서 만든다.
"""
import json
import math
from pathlib import Path
import threading
import time

ARM_SECONDS = 600.0            # operator arm switch lifetime / 실기 허용 스위치 유지 시간(10분)
BATTERY_MIN_V = 10.3           # same as the real avoidance test gate / 실기 회피 시험 기준과 같음
STREAM_MAX_AGE_S = 1.0         # IMU, LiDAR, depth obstacle points / 센서 수신 최대 경과 시간
HOME_TOLERANCE_RAD = 0.10      # arm home pose check, joint1..4 / 팔 홈 자세 허용 오차
# base.yaml arm_home_pose_rad (joint1..joint5, gripper); joint5/gripper are not checked.
# 한글: base.yaml의 홈 자세. 손목 회전(joint5)·그리퍼는 주행 시야와 무관해 검사하지 않는다.
HOME_POSE_RAD = {'joint1': 0.0042, 'joint2': -0.6618, 'joint3': 1.6629, 'joint4': 1.45}
MIN_CLEARANCE_M = 0.40         # tools/nav/goal_clearance.py MIN_CLEARANCE_M (DirStop deadlock, 065)
ISSUES_FILE = Path(__file__).with_name('real_safety_issues.json')
ACTIVE_STATES = ('created', 'queued', 'running')


class ArmSwitch:
    """Time-limited operator switch that allows real-robot voice requests.

    한글: 실기 음성 요청을 허용하는 시간 제한 스위치(운영자가 대시보드에서 켠다).
    """

    def __init__(self, seconds=ARM_SECONDS, clock=time.monotonic):
        self.seconds, self.clock = float(seconds), clock
        self.lock = threading.Lock()
        self.until, self.by = None, None

    def arm(self, by='operator'):
        with self.lock:
            self.until, self.by = self.clock() + self.seconds, by
        return self.state()

    def disarm(self):
        with self.lock:
            self.until, self.by = None, None
        return self.state()

    def remaining(self):
        with self.lock:
            if self.until is None:
                return 0.0
            left = self.until - self.clock()
            if left <= 0:
                self.until, self.by = None, None   # expired: off for good / 만료되면 꺼짐
                return 0.0
            return left

    def state(self):
        left = self.remaining()
        return {'armed': left > 0, 'remaining_s': round(left, 1), 'by': self.by if left > 0 else None}


def load_issues(path=ISSUES_FILE):
    """Open safety issues that block real mission kinds; unreadable file blocks everything.

    한글: 실기 임무 유형을 막는 미해결 안전 이슈. 파일을 못 읽으면 전부 막는다(fail closed).
    """
    try:
        data = json.loads(Path(path).read_text())
        issues = data['issues']
        if not isinstance(issues, list):
            raise ValueError
        return issues
    except (OSError, ValueError, KeyError, TypeError):
        return [{'id': 'issues-file', 'open': True, 'blocks': ['*'],
                 'title': '안전 이슈 목록을 읽지 못함'}]


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def robot_ready(status, missions, collision_monitor_active, now):
    """Reasons the robot is not ready (empty = ready). / 로봇 준비 미충족 사유(비면 준비됨)."""
    reasons = []
    status = status or {}
    battery = status.get('battery_voltage')
    if not _finite(battery):
        reasons.append('배터리 전압 미수신')
    elif battery < BATTERY_MIN_V:
        reasons.append(f'배터리 {battery:.2f} V < {BATTERY_MIN_V} V')
    streams = status.get('streams') or {}
    for name, label in (('imu', 'IMU'), ('scan', 'LiDAR'), ('depth_obstacles', '깊이 장애물 점')):
        age = (streams.get(name) or {}).get('age_seconds')
        if not _finite(age) or age > STREAM_MAX_AGE_S:
            reasons.append(f'{label} 수신 없음 또는 {STREAM_MAX_AGE_S:.0f}초 넘게 끊김')
    snapshot_time = status.get('timestamp')
    if not _finite(snapshot_time) or not 0 <= now - snapshot_time < 3.0:
        reasons.append('로봇 상태 스냅샷이 오래됨')
    joints = ((status.get('arm') or {}).get('joints')) or {}
    for name, home in HOME_POSE_RAD.items():
        joint = joints.get(name) or {}
        value = joint.get('position_rad')
        if not joint.get('fresh') or not _finite(value):
            reasons.append(f'팔 {name} 위치 미확인')
        elif abs(value - home) > HOME_TOLERANCE_RAD:
            reasons.append(f'팔 {name}이 홈 자세가 아님({value:.2f} rad)')
    try:
        active = bool(collision_monitor_active())
    except Exception:  # noqa: BLE001 - any query failure is "not active" / 조회 실패는 비활성
        active = False
    if not active:
        reasons.append('collision_monitor가 active가 아님')
    if missions is None:
        reasons.append('임무 저장소 미연결')
    elif any(m.get('state') in ACTIVE_STATES for m in missions):
        reasons.append('진행 중인 임무가 있음')
    return reasons


def evaluate(kind, *, switch, status, missions, collision_monitor_active, clearance, points,
             issues=None, now=None):
    """Check every V2 gate for a real mission request; returns {'ok', 'failures'}.

    clearance(x, y) -> metres to the nearest LiDAR-visible obstacle (goal_clearance.MapClearance).
    points: {label: (x, y) or None} - the start point / goal of the request; missing = refused.
    All gates are evaluated so the operator sees every reason at once.
    한글: 모든 게이트를 검사해 실패 사유를 한꺼번에 돌려준다.
    """
    now = time.time() if now is None else now
    failures = []
    if not switch.state()['armed']:
        failures.append({'gate': 'arm', 'reason': '실기 허용 스위치가 꺼져 있음'})
    for reason in robot_ready(status, missions, collision_monitor_active, now):
        failures.append({'gate': 'ready', 'reason': reason})
    if not points:
        failures.append({'gate': 'clearance', 'reason': '검사할 출발점·목표가 없음'})
    for label, point in (points or {}).items():
        if point is None or len(point) < 2 or not all(_finite(v) for v in point[:2]):
            failures.append({'gate': 'clearance', 'reason': f'{label} 좌표 없음'})
            continue
        try:
            value = float(clearance(point[0], point[1]))
        except Exception:  # noqa: BLE001 - map/costmap unavailable / 지도 없음
            failures.append({'gate': 'clearance', 'reason': f'{label} 여유를 계산하지 못함'})
            continue
        if not math.isfinite(value) and value != math.inf:
            failures.append({'gate': 'clearance', 'reason': f'{label} 여유 값이 잘못됨'})
        elif value < MIN_CLEARANCE_M:
            failures.append({'gate': 'clearance',
                             'reason': f'{label} 장애물 여유 {value:.2f} m < {MIN_CLEARANCE_M} m'})
    for issue in load_issues() if issues is None else issues:
        blocks = issue.get('blocks') or []
        if issue.get('open', True) and ('*' in blocks or kind in blocks):
            failures.append({'gate': 'safety_issue',
                             'reason': f"미해결 안전 이슈 {issue.get('id')}: {issue.get('title', '')}"})
    return {'ok': not failures, 'failures': failures}


def spoken_refusal(result, limit=3):
    """Short Korean refusal listing the first reasons. / 첫 사유 몇 개를 담은 짧은 거부 문장."""
    reasons = [f['reason'] for f in result['failures'][:limit]]
    more = len(result['failures']) - len(reasons)
    tail = f' 외 {more}건' if more > 0 else ''
    return '실기 임무를 시작할 수 없습니다. ' + ', '.join(reasons) + tail + '.'
