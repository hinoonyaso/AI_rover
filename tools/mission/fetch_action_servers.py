#!/usr/bin/env python3
# 한글: FetchObject 액션 서버(prd/fetch-object.md F2). BT가 부르는 두 액션을 제공한다.
#       - align_to_tag(AlignToTag): tag_align.py --skip-nav를 하위 프로세스로 실행(Nav2 대략 접근은 BT가 먼저 끝냄).
#       - fetch_skill(FetchSkill): pick_detected.py를 단계별 옵션(--detect-only, --target --no-check, --verify-only,
#         --place-at)으로 하위 프로세스 실행. 판정·집기 로직은 기존 스크립트 그대로다.
#       취소·시간 초과: 하위 프로세스를 SIGINT→SIGTERM으로 끝내고, move_action·정밀 접근 액션의 목표를 모두 취소해
#       남은 팔·바퀴 동작도 멈춘다(프로세스만 죽이면 move_group이 궤적을 계속 실행한다). 팔이 움직인다(Gazebo부터).
"""FetchObject action servers (prd/fetch-object.md F2). THE ARM MOVES (Gazebo first).

  align_to_tag  jetrover_interfaces/action/AlignToTag   -> tag_align.py --place P --skip-nav [--sim]
  fetch_skill   jetrover_interfaces/action/FetchSkill   -> pick_detected.py COLOUR <step flags>
       detect   --detect-only                         result target = cube in base_footprint
       pick     --target X Y Z [--target-yaw] --no-check
       verify   --verify-only --stow (arm home for driving / 주행 전 팔 홈)
       place    --place-at X Y --stow (params_json {"place_at": [x, y]}, default 0.22 0)

Cancel / timeout: the child gets SIGINT, then SIGTERM after 3 s; then every goal of move_action and of the precise
approach actions is canceled (an empty CancelGoal request = all goals), because killing the client alone leaves
move_group executing its trajectory.

  python3 tools/mission/fetch_action_servers.py [--places tag_places.yaml] [--ros-args -p use_sim_time:=true]

Gazebo only: the real-robot arm is out of scope (prd/fetch-object.md) and needs per-run approval, so main() has
no switch for it. 한글: Gazebo 전용 — 실기 팔은 범위 밖이며 매번 승인이 필요해 실행 인자로 켤 수 없다.
"""
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
PICK = ROOT / 'tools/manipulation/pick_detected.py'
TAG_ALIGN = ROOT / 'src/jetrover_navigation/scripts/tag_align.py'
GZ_CUBE = {'red': 'object_1', 'green': 'object_2', 'blue': 'object_3'}
COLOURS = tuple(GZ_CUBE)
SKILLS = ('detect', 'pick', 'verify', 'place')
# Wall-clock limits. Gazebo with Nav2 + MoveIt runs at RTF 0.3-0.6, where one pick (open, above, down, close,
# attach, lift) took > 120 s (F4 2026-12-20). / 벽시계 제한 — sim RTF 0.3~0.6에서 집기 한 번이 120 s를 넘었다.
DEFAULT_TIMEOUT_S = {'detect': 150.0, 'pick': 360.0, 'verify': 150.0, 'place': 360.0, 'align': 300.0}
DEFAULT_PLACE_AT = (0.22, 0.0)
# Action servers whose goals are all canceled when a step is stopped. / 단계 중단 시 모든 목표를 취소할 액션
ARM_ACTIONS = ('move_action',)
BASE_ACTIONS = ('precise_approach_fine', 'precise_approach')

# "FAIL at: <what>" of pick_detected.py -> reason code. Order matters (first match). / 실패 문구 → 사유 코드
FAIL_CODES = (
    (r'^detect ', 'not_seen'),
    (r'^cube too close', 'too_close'),
    (r'^place target too close', 'too_close'),
    (r'^IK', 'ik_failed'),
    (r'^lift check', 'still_on_floor'),
    (r'^grasp', 'grasp_failed'),
    (r'^look_floor$|^look again$', 'look_pose_failed'),
    (r'^stow$', 'stow_failed'),
    (r'^place check: cube still', 'still_held'),
    (r'^place check', 'place_missed'),
    (r'^carry check: gz pose unavailable', 'sim_pose_unavailable'),   # gz CLI gave no pose (W1) / gz 자세 없음
    (r'^carry check', 'dropped_in_transit'),
    (r'.', 'motion_failed'),
)


def fail_reason(what):
    """Reason code of a pick_detected 'FAIL at:' text. / 실패 문구의 사유 코드."""
    for pattern, code in FAIL_CODES:
        if re.search(pattern, what):
            return code
    return 'motion_failed'


def skill_command(skill, colour, target=None, params=None, real=False, python=sys.executable):
    """argv of one FetchSkill step. target = (x, y, z, yaw|None) for pick. / 단계 하나의 명령."""
    if skill not in SKILLS:
        raise ValueError('unknown_skill')
    if colour not in COLOURS:
        raise ValueError('unknown_colour')
    params = params or {}
    argv = [python, '-u', str(PICK), colour, '--gripper', 'real' if real else 'sim']
    if not real:
        argv.append('--attach')     # sim grasp (troubleshooting/071) / sim 집기 부착
    if skill == 'detect':
        argv.append('--detect-only')
    elif skill == 'pick':
        if target is None:
            raise ValueError('no_target')
        x, y, z, yaw = target
        argv += ['--target', f'{x:.4f}', f'{y:.4f}', f'{z:.4f}', '--no-check']
        if yaw is not None:
            argv += ['--target-yaw', f'{yaw:.4f}']
    elif skill == 'verify':
        # --stow: arm home before the user leg, or the depth cloud gate stops the base (F5 2026-12-20).
        # 한글: 사용자 지점으로 가기 전에 팔을 홈으로(안 하면 depth 게이트 때문에 충돌 감시기가 정지).
        argv += ['--verify-only', '--stow']
    else:
        px, py = params.get('place_at', DEFAULT_PLACE_AT)
        argv += ['--place-at', f'{float(px):.4f}', f'{float(py):.4f}', '--stow']
    return argv


def parse_skill_output(skill, stdout, returncode):
    """(success, reason, detected dict | None, details dict). / 하위 프로세스 출력 해석."""
    detected, fail = None, None
    marker = {'detect': 'DETECTED ', 'pick': 'PICKED ', 'verify': 'VERIFIED ', 'place': 'PLACED '}[skill]
    seen = False
    for line in stdout.splitlines():
        if line.startswith('FAIL at: '):
            fail = line[len('FAIL at: '):].split(';')[0].strip()
        if line.startswith(marker):
            seen = True
            if skill == 'detect':
                try:
                    detected = json.loads(line[len(marker):])
                except json.JSONDecodeError:
                    detected = None
    details = {'skill': skill, 'returncode': returncode}
    if fail is not None:
        details['fail_at'] = fail
        return False, fail_reason(fail), None, details
    if returncode != 0 or not seen or (skill == 'detect' and not detected):
        details['tail'] = stdout[-400:]
        return False, f'{skill}_error', None, details
    if detected:
        details['detected'] = detected
    return True, '', detected, details


def align_command(place, sim=True, places=None, python=sys.executable):
    """argv of the alignment step (Nav2 leg already done by the BT). / 정렬 단계 명령."""
    return ([python, '-u', str(TAG_ALIGN), '--place', place, '--skip-nav'] + (['--sim'] if sim else [])
            + (['--places', str(places)] if places else []))


def parse_align_output(stdout, returncode):
    """(success, reason, residual_json). / tag_align 출력 해석."""
    res = None
    for line in stdout.splitlines():
        if line.startswith('TAG_ALIGN '):
            try:
                res = json.loads(line[len('TAG_ALIGN '):])
            except json.JSONDecodeError:
                res = None
    if res is None:
        return False, 'ALIGN_ERROR' if returncode else 'NO_RESULT', ''
    residual = json.dumps(res['residual']) if res.get('residual') else ''
    if res.get('success'):
        return True, '', residual
    return False, res.get('reason') or 'ALIGN_FAILED', residual


def run_child(argv, should_stop, timeout_s, on_line=None, on_stop=None):
    """Run a child, stopping it on should_stop() or timeout. Returns (rc, stdout, stopped, timed_out).

    한글: 하위 프로세스 실행. 중단 요청·시간 초과면 SIGINT → 3 s 뒤 SIGTERM → 2 s 뒤 SIGKILL.
    on_stop() runs first, before the child is signalled, so the robot-side goals are canceled at once.
    Output goes to a temp file (a full pipe would block the child while we only poll). / 파이프 대신 파일.
    한글: 중단 시 on_stop()을 먼저 불러 로봇 쪽 목표를 바로 취소한 뒤 하위 프로세스를 끝낸다."""
    import tempfile
    with tempfile.TemporaryFile('w+') as out:
        proc = subprocess.Popen(argv, stdout=out, stderr=subprocess.STDOUT, text=True, start_new_session=True,
                                cwd=str(ROOT))
        t0 = time.monotonic()
        stopped = timed_out = False
        read_pos = 0
        while proc.poll() is None:
            if should_stop():
                stopped = True
            elif time.monotonic() - t0 > timeout_s:
                timed_out = True
            if stopped or timed_out:
                break
            if on_line is not None:
                out.seek(read_pos)
                chunk = out.read()
                read_pos = out.tell()
                for line in chunk.splitlines():
                    on_line(line)
            time.sleep(0.1)
        if (stopped or timed_out) and on_stop is not None:
            on_stop()
        if proc.poll() is None:
            for sig, wait_s in ((signal.SIGINT, 3.0), (signal.SIGTERM, 2.0), (signal.SIGKILL, 1.0)):
                try:
                    os.killpg(proc.pid, sig)
                except ProcessLookupError:
                    break
                try:
                    proc.wait(wait_s)
                    break
                except subprocess.TimeoutExpired:
                    continue
        rc = proc.wait()
        out.seek(0)
        return rc, out.read(), stopped, timed_out


class FetchActionServers:
    """align_to_tag + fetch_skill. / 두 액션 서버."""

    def __init__(self, node, real=False, runner=run_child, places=None):
        from rclpy.action import ActionServer, CancelResponse, GoalResponse
        from rclpy.callback_groups import ReentrantCallbackGroup
        from jetrover_interfaces.action import AlignToTag, FetchSkill
        self.node, self.real, self.runner, self.places = node, real, runner, places
        self.AlignToTag, self.FetchSkill = AlignToTag, FetchSkill
        self.last_detection = None     # yaw of the last detect, reused by pick / 마지막 검출(집기에서 방향 재사용)
        self.busy = threading.Lock()   # one arm / base step at a time / 한 번에 한 단계
        group = ReentrantCallbackGroup()
        common = dict(goal_callback=lambda _g: GoalResponse.ACCEPT, cancel_callback=lambda _g: CancelResponse.ACCEPT,
                      callback_group=group)
        self.align = ActionServer(node, AlignToTag, 'align_to_tag', execute_callback=self.execute_align, **common)
        self.skill = ActionServer(node, FetchSkill, 'fetch_skill', execute_callback=self.execute_skill, **common)

    def cancel_all(self, names):
        """Cancel every goal of these actions (empty CancelGoal = all goals). / 모든 목표 취소."""
        from action_msgs.srv import CancelGoal
        clients = [self.node.create_client(CancelGoal, f'{name}/_action/cancel_goal') for name in names]
        for client in clients:
            if client.service_is_ready() or client.wait_for_service(timeout_sec=0.5):
                client.call_async(CancelGoal.Request())
        time.sleep(0.2)                 # let the requests go out / 요청이 나갈 시간
        for client in clients:
            self.node.destroy_client(client)

    def execute_align(self, goal_handle):
        goal = goal_handle.request
        result = self.AlignToTag.Result()
        timeout = goal.timeout_s or DEFAULT_TIMEOUT_S['align']
        with self.busy:
            rc, out, stopped, timed_out = self.runner(
                align_command(goal.place, sim=not self.real, places=self.places), lambda: goal_handle.is_cancel_requested, timeout,
                on_stop=lambda: self.cancel_all(BASE_ACTIONS))
        if stopped:
            goal_handle.canceled()
            result.reason = 'canceled'
            return result
        if timed_out:
            result.reason = 'TIMEOUT'
        else:
            result.success, result.reason, result.residual_json = parse_align_output(out, rc)
        self.node.get_logger().info(f'align {goal.place}: {result.success} {result.reason}')
        if not result.success and result.reason in ('ALIGN_ERROR', 'NO_RESULT'):
            # The child's own words are the only clue (F7 2026-12-21: ALIGN_ERROR with nothing logged).
            # 한글: 하위 프로세스 출력이 유일한 단서라 끝부분을 남긴다.
            self.node.get_logger().warn(f'align rc={rc} tail: {out[-1200:]}')
        goal_handle.succeed()
        return result

    def execute_skill(self, goal_handle):
        goal = goal_handle.request
        result = self.FetchSkill.Result()
        try:
            params = json.loads(goal.params_json) if goal.params_json else {}
            target = None
            if goal.skill == 'pick':
                if not goal.target_frame:
                    raise ValueError('no_target')
                if goal.target_frame != 'base_footprint':
                    raise ValueError('bad_target_frame')
                yaw = None
                last = self.last_detection
                if last and math.hypot(last['x'] - goal.target_x, last['y'] - goal.target_y) < 0.01:
                    yaw = last.get('yaw')
                target = (goal.target_x, goal.target_y, goal.target_z, yaw)
            argv = skill_command(goal.skill, goal.colour, target, params, real=self.real)
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            result.reason = str(exc) if str(exc) in ('unknown_skill', 'unknown_colour', 'no_target',
                                                     'bad_target_frame') else 'bad_goal'
            goal_handle.succeed()
            return result
        timeout = goal.timeout_s or DEFAULT_TIMEOUT_S[goal.skill]
        with self.busy:
            rc, out, stopped, timed_out = self.runner(argv, lambda: goal_handle.is_cancel_requested, timeout,
                                                      on_stop=lambda: self.cancel_all(ARM_ACTIONS))
        if stopped:
            goal_handle.canceled()
            result.reason = 'canceled'
            return result
        if timed_out:
            result.reason = f'{goal.skill}_timeout'
            goal_handle.succeed()
            return result
        ok, reason, detected, details = parse_skill_output(goal.skill, out, rc)
        result.success, result.reason = ok, reason
        if detected:
            self.last_detection = detected
            result.target_frame = detected['frame']
            result.target_x, result.target_y, result.target_z = detected['x'], detected['y'], detected['z']
        if ok and goal.skill == 'place' and not self.real:
            cube = gz_cube_world(goal.colour)
            if cube is not None:
                details['cube_world'] = cube      # Gazebo truth for the drop-off error / 내려놓기 오차용 정답
        result.result_json = json.dumps(details)
        self.node.get_logger().info(f'{goal.skill} {goal.colour}: {ok} {reason}')
        goal_handle.succeed()
        return result


def gz_cube_world(colour):
    """Gazebo truth (x, y, z) of the cube or None (sim only). / sim 큐브 정답 위치."""
    try:
        out = subprocess.run(['gz', 'model', '-m', GZ_CUBE[colour], '-p'], capture_output=True, text=True,
                             timeout=20).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = out.splitlines()
    idx = [i for i, ln in enumerate(lines) if ln.strip().startswith('- Pose ')]
    if not idx or idx[-1] + 1 >= len(lines):
        return None
    try:
        return [round(float(v), 4) for v in lines[idx[-1] + 1].strip(' []').split()]
    except ValueError:
        return None


def main():
    import rclpy
    from rclpy.executors import MultiThreadedExecutor
    argv = list(sys.argv)
    places = None
    if '--places' in argv:
        i = argv.index('--places')
        places = argv[i + 1]
        del argv[i:i + 2]
    rclpy.init(args=argv)
    node = rclpy.create_node('fetch_action_servers')
    FetchActionServers(node, real=False, places=places)
    executor = MultiThreadedExecutor(num_threads=4)
    executor.add_node(node)
    try:
        executor.spin()
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
