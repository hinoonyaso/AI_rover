"""Own one isolated Gazebo environment and its dashboard mission.

한글: 대시보드 임무 한 건의 격리 Gazebo 환경을 생성하고 정리한다.
"""
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile
import time
import uuid

import yaml

from gazebo_nav_trial import cyclone_participant_uri, require_simulation

ROOT_FOR_IMPORT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_FOR_IMPORT / 'tools/ops/backend'))
import bag_recorder  # noqa: E402  (prd/mission-rosbag.md R1, no ROS imports)

ROOT = Path(__file__).resolve().parents[2]
SESSION_TOKEN_ENV = 'JETINSPECT_SESSION_TOKEN'


def session_processes(token):
    """Return PID -> process group of every process that inherited this session token (children, grandchildren).

    한글: 이 세션 표식을 물려받은 모든 프로세스(자식·손자)의 PID와 프로세스 그룹.
    """
    marker = f'{SESSION_TOKEN_ENV}={token}'.encode()
    found = {}
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit() or int(entry.name) == os.getpid():
            continue
        try:
            if marker in (entry / 'environ').read_bytes().split(b'\0'):
                found[int(entry.name)] = os.getpgid(int(entry.name))
        except (OSError, ProcessLookupError):
            continue
    return found


def watchdog(session_pid, token):
    """Separate process: once the session is gone, unwind whatever it left with SIGINT -> SIGTERM -> SIGKILL.

    A SIGKILLed session (OOM killer, kill -9) used to orphan Gazebo/Nav2/rosbag on the host, and the view relay kept
    the ssh channel open so the dashboard mission never ended (prd/offline-remaining-plan-20261222.md R,
    troubleshooting/076). After a normal end the session has already stopped everything and this finds nothing.
    한글: 별도 프로세스. 세션이 사라지면 남긴 프로세스를 SIGINT → SIGTERM → SIGKILL로 정리한다. 세션이 SIGKILL로 죽으면
    Gazebo·Nav2·rosbag이 고아로 남고 경로 중계가 ssh 채널을 잡아 대시보드 임무가 끝나지 않았다. 정상 종료 뒤에는
    이미 다 정리돼 있어 아무것도 찾지 않는다.
    """
    while True:
        try:
            os.kill(session_pid, 0)
        except ProcessLookupError:
            break
        time.sleep(1)
    for sig, wait in ((signal.SIGINT, 10), (signal.SIGTERM, 5), (signal.SIGKILL, 2)):
        left = session_processes(token)
        if not left:
            return
        for group in set(left.values()):
            try:
                os.killpg(group, sig)
            except (ProcessLookupError, PermissionError):
                pass
        end = time.monotonic() + wait
        while time.monotonic() < end and session_processes(token):
            time.sleep(.5)


def start_watchdog(env):
    """Tag the session environment and start its watchdog (no ssh channel inherited).

    한글: 세션 환경에 표식을 달고 감시 프로세스를 띄운다(ssh 채널을 물려받지 않음).
    """
    token = uuid.uuid4().hex
    env[SESSION_TOKEN_ENV] = token
    clean = {k: v for k, v in env.items() if k != SESSION_TOKEN_ENV}
    subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '--watchdog', str(os.getpid()), token],
                     env=clean, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, close_fds=True)
    return token


class Canceled(Exception):
    pass


def stop_group(process):
    """Stop only a process group started by this session. / 이 세션이 시작한 프로세스 그룹만 종료한다."""
    if process is None:
        return
    for sig, delay in ((signal.SIGINT, 2), (signal.SIGTERM, 1), (signal.SIGKILL, 1)):
        try:
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            break
        end = time.monotonic() + delay
        while time.monotonic() < end:
            process.poll()
            try:
                os.killpg(process.pid, 0)
            except ProcessLookupError:
                break
            time.sleep(.1)
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        raise RuntimeError('gazebo_cleanup_unconfirmed') from None


def check_cancel():
    """Treat an explicit cancel or closed parent pipe as cancellation. / 취소 또는 부모 연결 종료를 처리한다."""
    # Pause/resume before driving starts mean nothing; only cancel (or EOF) stops preparation.
    # 한글: 주행 전 일시정지·재개는 의미가 없어 무시하고, 취소(또는 입력 종료)만 준비를 멈춘다.
    if select.select([sys.stdin], [], [], 0)[0]:
        line = sys.stdin.readline()
        if not line or line.strip() not in ('pause', 'resume'):
            raise Canceled()


def run_child(argv, env, procs):
    """Run one mission child to its end: forward pause/resume/cancel, pass its lines through, return its
    MISSION_RESULT dict (None if it printed none). The child joins `procs` for cleanup.
    한글: 임무 하위 실행 하나를 끝까지 돌린다 — 일시정지·재개·취소 전달, 출력 중계, MISSION_RESULT 반환.
    """
    child = subprocess.Popen(argv, cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, start_new_session=True)
    procs.append(child)
    cancel_sent = False
    buffer = b''
    result = None
    while child.poll() is None or select.select([child.stdout], [], [], 0)[0]:
        ready, _, _ = select.select([child.stdout, sys.stdin], [], [], .2)
        if sys.stdin in ready and not cancel_sent:
            # Forward pause/resume; anything else (or EOF) is a single cancel.
            # 한글: 일시정지·재개는 그대로 전달하고, 그 밖의 입력(또는 종료)은 취소 한 번으로 보낸다.
            line = sys.stdin.readline()
            command = line.strip() if line and line.strip() in ('pause', 'resume') else 'cancel'
            cancel_sent = command == 'cancel'
            try:
                child.stdin.write(command.encode() + b'\n')
                child.stdin.flush()
            except (BrokenPipeError, OSError):
                pass
        if child.stdout in ready:
            chunk = os.read(child.stdout.fileno(), 65536)
            if not chunk:
                break
            buffer += chunk
            while b'\n' in buffer:
                line, buffer = buffer.split(b'\n', 1)
                if line.startswith(b'MISSION_RESULT '):
                    try:
                        result = json.loads(line[len(b'MISSION_RESULT '):])
                    except ValueError:
                        pass
                else:
                    print(line.decode(errors='replace'), flush=True)
    return result if isinstance(result, dict) else None


def failed_if_aborted(result):
    """The dashboard contract has no "aborted": an emergency abort is a failed mission (reason kept).
    한글: 대시보드 계약에 aborted가 없으므로 비상 중단은 실패(사유 emergency_abort 유지)로 넘긴다."""
    if isinstance(result, dict) and result.get('state') == 'aborted':
        result['state'] = 'failed'
    return result


def run_inspect_and_fetch(tour_args, fetch_args, return_args, env, procs):
    """One-world mission (prd/sim-one-world-fetch.md): tour -> place tag and cube -> fetch -> return, stopping at the
    first leg that does not succeed. The result keeps the tour's stations and the fetch steps done so far.
    한글: 한 월드 임무 — 순회 → 태그·큐브 배치 → 가져오기 → 복귀. 성공하지 못한 구간에서 멈추고 그때까지의 결과를 남긴다.
    """
    tour = failed_if_aborted(run_child(tour_args, env, procs))
    if tour is None:
        raise RuntimeError('gazebo_result_unconfirmed')
    stations = {k: tour[k] for k in ('stations', 'judged', 'failed') if k in tour}
    if tour.get('state') != 'succeeded':
        return {'state': tour.get('state'), 'reason': tour.get('reason'), **stations}
    # The fetch child spawns the tag and moves the cube only now: the cube spot lies inside aisle_a.
    # 한글: 태그와 큐브는 이제서야 놓는다(큐브 자리가 통로 점검 영역 안).
    print('MISSION_STAGE gazebo_navigation', flush=True)
    fetch = failed_if_aborted(run_child(fetch_args, env, procs))
    if fetch is None:
        raise RuntimeError('gazebo_result_unconfirmed')
    part = {'fetch': fetch['fetch']} if isinstance(fetch.get('fetch'), dict) else {}
    if fetch.get('state') != 'succeeded':
        return {'state': fetch.get('state'), 'reason': fetch.get('reason'), **stations, **part}
    back = run_child(return_args, env, procs)
    if back is None:
        raise RuntimeError('gazebo_result_unconfirmed')
    if back.get('state') != 'succeeded':
        return {'state': back.get('state'), 'reason': back.get('reason'), **stations, **part}
    return {'state': 'succeeded', 'reason': 'inspect_fetch_completed', **stations, **part}


RELAUNCH_MARK = '==== SESSION: Nav2 relaunch'
NAV2_ATTEMPTS = 3              # first launch + 2 relaunches / 첫 실행 + 재실행 2회


def wait_log(path, text, process, timeout):
    """Wait for a bounded startup signal while accepting cancellation.

    한글: 취소를 처리하면서 제한 시간 내 기동 신호를 기다린다.
    """
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        check_cancel()
        if process.poll() is not None:
            raise RuntimeError('gazebo_start_failed')
        if path.exists():
            content = path.read_text(errors='replace')
            if text == 'localization_ready':
                if any('[lifecycle_manager_localization]' in line and 'Managed nodes are active' in line for line in content.splitlines()):
                    return
            elif text == 'nav2_ready':
                # Both lifecycle managers active, counted after the last relaunch marker only.
                # 한글: 두 lifecycle 관리자 모두 활성(마지막 재실행 표시 이후만 본다).
                lines = content.rsplit(RELAUNCH_MARK, 1)[-1].splitlines()
                if all(any(f'[lifecycle_manager_{part}]' in line and 'Managed nodes are active' in line for line in lines)
                       for part in ('localization', 'navigation')):
                    return
            elif text in content:
                return
        time.sleep(.5)
    raise RuntimeError('gazebo_start_timeout')


def run_checked(command, env, log, timeout):
    """Run one owned setup command with timeout and cancellation. / 소유한 준비 명령을 시간 제한과 취소 처리로 실행한다."""
    process = subprocess.Popen(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                               start_new_session=True)
    try:
        end = time.monotonic() + timeout
        while process.poll() is None and time.monotonic() < end:
            check_cancel()
            time.sleep(.2)
        if process.poll() is None or process.returncode != 0:
            raise RuntimeError('gazebo_fixture_unavailable')
    finally:
        stop_group(process)


SIM_NAV_PARAMS = 'tools/nav/ab_params/nav2_params_sim_tol05.yaml'
INSPECT_NAV_PARAMS = 'tools/nav/ab_params/nav2_params_sim_inspect.yaml'
# Clear spawn for return missions; must match gazebo_nav_trial.py RETURN_START (troubleshooting/065).
# 한글: 복귀 임무용 여유 있는 시작점. gazebo_nav_trial.py RETURN_START와 같아야 한다.
RETURN_SPAWN = (1.30, 0.40, 1.45)
# FetchObject (prd/fetch-object.md F7): the F5/F6-validated sim setup — mesh world with the cubes, its own SLAM map,
# MoveIt arm and sim grasp attach, default Nav2 parameters. fetch_trials.py --managed places the tag and the cube,
# starts move_group, detectors and the skill servers, and runs the BT once.
# 한글: 물건 가져오기는 F5·F6에서 검증한 sim 구성(큐브 있는 메쉬 월드·그 지도·MoveIt·sim 부착·기본 Nav2 설정)을 그대로 쓴다.
FETCH_COLOURS = ('red', 'green', 'blue')
FETCH_WORLD = 'room_lap2_objects.sdf'
FETCH_MAP = 'maps/room1_slam_20261215.yaml'
FETCH_LAYOUT = 'tools/sim/fetch_sim_places.yaml'
FETCH_MAX_PARTICIPANTS = 60
# One-world tour + fetch (prd/sim-one-world-fetch.md): box world with the three cubes parked outside the room.
# 한글: 한 월드 점검 후 가져오기 — 큐브 3개를 방 밖에 둔 상자 월드.
COMBO_WORLD = 'lap2_room_box_fetch.sdf'


def workspace_paths(config):
    """Point absolute ``.../jetrover_ws/install/...`` paths at this checkout's install.

    Tracked variants hard-code ``/home/sang/jetrover_ws/install`` (BT XML); a clone elsewhere
    (host ``~/AI_rover``) would otherwise load another checkout's files.
    한글: 추적 변형의 절대 경로(BT XML)를 현재 체크아웃의 install로 바꾼다. 다른 위치의 복제본이
    다른 체크아웃의 파일을 읽지 않게 한다.
    """
    if isinstance(config, dict):
        return {key: workspace_paths(value) for key, value in config.items()}
    if isinstance(config, list):
        return [workspace_paths(value) for value in config]
    if isinstance(config, str) and '/jetrover_ws/install/' in config:
        return str(ROOT / 'install') + '/' + config.split('/jetrover_ws/install/', 1)[1]
    return config


def navigation_nav_params(directory):
    """Sim-validated Nav2 variant for navigation missions (2026-11-22, troubleshooting/065).

    The dashboard used ``nav2_params_mppi.yaml`` generated on 2026-10-11, before the official
    parameters changed; ``nav2_params_sim_tol05.yaml`` is the latest variant validated in Gazebo.
    한글: 주행 임무용 시뮬 검증 변형. 예전 10-11 생성 MPPI 파일 대신 Gazebo에서 검증한 최신 변형을 쓴다.
    """
    config = workspace_paths(yaml.safe_load((ROOT / SIM_NAV_PARAMS).read_text()))
    target = directory / 'navigation_nav.yaml'
    target.write_text(yaml.safe_dump(config, sort_keys=False))
    return target


def station_nav_params(directory):
    """Gauge / valve / aisle missions: the validated drive variant with a 5 cm / 5 deg arrival tolerance.

    The judges hold at +-5 cm / +-5 deg (I6, 2026-12-03), so the 3 cm needed by the stack light's fixed regions
    is not required. The MPPI inspection file (10-11) lacks later settings (depth clearing, failure tolerance)
    and its runs aborted or failed bringup on 2026-12-03 (stack light too).
    한글: 판정기가 ±5 cm·±5°를 견디므로(I6) 검증된 주행 설정 + 5 cm·5° 도착 허용을 쓴다. MPPI 점검 파일은 이후 설정이
    빠져 있고 12-03에 주행 중단·기동 실패가 났다(경광등도).
    """
    config = workspace_paths(yaml.safe_load((ROOT / SIM_NAV_PARAMS).read_text()))
    goal = config['controller_server']['ros__parameters']['general_goal_checker']
    goal['xy_goal_tolerance'] = 0.05
    # 0.087 -> 0.05 rad (2026-12-04): yaw shifts the image most; runs stopped ~6 deg off lost the dial/lever.
    # 한글: 회전이 영상을 가장 크게 옮긴다. 약 6° 어긋난 도착에서 눈금판·레버가 영역 밖으로 나갔다.
    goal['yaw_goal_tolerance'] = 0.05
    # DWB's own "near goal" distance must be inside the goal checker: with FollowPath 0.18 m the robot stopped
    # 16 cm short, rotation-only ("Nonrotation command near goal") while the checker wanted 5 cm (2026-12-03).
    # 한글: DWB의 도착 근처 거리(0.18)가 도착 판정(5 cm)보다 크면 16 cm 앞에서 회전만 하며 멈췄다 → 4 cm.
    config['controller_server']['ros__parameters']['FollowPath']['xy_goal_tolerance'] = 0.04
    target = directory / 'station_nav.yaml'
    target.write_text(yaml.safe_dump(config, sort_keys=False))
    return target


def inspection_nav_params(directory):
    """Limit simulated inspection pose error for camera visibility.

    한글: 카메라 시야 확보를 위해 시뮬레이션 점검의 도착 오차를 제한한다.
    """
    # Inspection keeps the MPPI variant it was validated with (now tracked as nav2_params_sim_inspect.yaml):
    # the DWB sim variant with a 3 cm tolerance found no valid trajectory in front of the fixture
    # (troubleshooting/065, 2026-11-23). 한글: 점검은 검증된 MPPI 설정을 쓴다(이제 git 추적). DWB 시뮬 변형 + 3 cm로는
    # 픽스처 앞에서 유효 궤적이 없어 진행하지 못했다.
    config = workspace_paths(yaml.safe_load((ROOT / INSPECT_NAV_PARAMS).read_text()))
    goal = config['controller_server']['ros__parameters']['general_goal_checker']
    goal['xy_goal_tolerance'] = 0.03
    goal['yaw_goal_tolerance'] = 0.08
    target = directory / 'inspection_nav.yaml'
    target.write_text(yaml.safe_dump(config, sort_keys=False))
    return target


SCENARIOS = {    # fixture state per scenario / 시나리오별 모형 상태
    'gauge': {'normal': {'value': 3.2}, 'abnormal': {'value': 7.5}},
    'valve': {'normal': {'angle': 0.0}, 'abnormal': {'angle': 90.0}},
    'aisle': {'normal': {'box': None}, 'abnormal': {'box': 0.05}},
}


# Inspection tour presets (prd/mission-bt.md B6): visit order and fixture state. The order keeps the 5 cm aisle box
# (abnormal) off the routes: the aisle comes last, approached from gauge_t. blocked_t lies outside the walls, so
# Nav2 cannot reach it -> recorded as failed and the tour goes on (user decision 2026-12-06).
# 한글: 점검 순회 프리셋(방문 순서·모형 상태). 통로 상자(이상)가 경로에 걸리지 않게 통로를 마지막에 둔다.
#       blocked_t는 벽 밖이라 도달 불가 → 실패로 기록하고 다음 지점.
TOUR_PRESETS = {
    'normal': (('stack_light_a', 'valve_t', 'gauge_t', 'aisle_a'), 'normal'),
    'abnormal': (('stack_light_a', 'valve_t', 'gauge_t', 'aisle_a'), 'abnormal'),
    'unreachable': (('stack_light_a', 'blocked_t', 'gauge_t'), 'normal'),
}
TOUR_EXTRA_POSES = {'blocked_t': (-0.90, 1.90, 0.0)}   # outside the room / 방 밖


COMBO_CUBES = ('object_1', 'object_2', 'object_3')


def detach_parked_cubes(env, log):
    """Release the parked cubes before the tour (W4 2026-12-22, troubleshooting/075).

    gz DetachableJoint creates its joint attached at startup, so with grasp_attach:=true the three cubes parked at
    (8, 11-12) were welded to link5 more than 10 m away for the whole tour: every leg failed (DWB hits / no path)
    while the same tour without them passed. fetch_trials.py detaches them too, but only after the tour.
    Sent three times per cube like pick_detected.py (one detach was lost on 2026-12-20).
    한글: DetachableJoint는 시작할 때 붙은 채로 만들어져, 방 밖에 둔 큐브 3개가 순회 내내 10 m 넘게 link5에
    고정돼 있었다(모든 구간 실패, 큐브 없는 같은 순회는 통과). 가져오기 도구도 떼지만 순회가 끝난 뒤라 늦다.
    detach 한 번이 사라진 적이 있어(12-20) 큐브마다 세 번 보낸다.
    """
    for model in COMBO_CUBES:
        for _ in range(3):
            run_checked(['gz', 'topic', '-t', f'/grasp_attach/{model}/detach', '-m', 'gz.msgs.Empty', '-p', ' '],
                        env, log, 20)
    log.write('combo: parked cubes detached\n')
    log.flush()


def spawn_stack_light(env, log, log_path):
    """Spawn the stack light in front of its station pose (stack_light_a). / 경광등 모형을 띄운다."""
    fixture = ROOT / 'tools/mission/stack_light_robot_view.sdf'
    run_checked(['ros2', 'run', 'ros_gz_sim', 'create', '-world', 'jetrover_room', '-file', str(fixture),
                 '-name', 'robot_view_stack_light'], env, log, 30)
    pose = ('name: "robot_view_stack_light", position: {x: 1.001, y: 1.770, z: 0.158}, '
            'orientation: {x: -0.301, y: 0.301, z: 0.640, w: 0.640}')
    run_checked(['gz', 'service', '-s', '/world/jetrover_room/set_pose', '--reqtype', 'gz.msgs.Pose',
                 '--reptype', 'gz.msgs.Boolean', '--timeout', '5000', '--req', pose], env, log, 10)
    log.flush()
    if 'data: true' not in log_path.read_text(errors='replace'):
        raise RuntimeError('gazebo_fixture_unavailable')


def tour_stations(scenario):
    """[(id, x, y, yaw)] for the preset, poses from the registry. / 프리셋 지점과 등록 자세."""
    sys.path.insert(0, str(ROOT / 'src/jetrover_perception/scripts'))
    import inspection_stations
    registry = inspection_stations.load(ROOT / 'src/jetrover_perception/config/inspection_stations.yaml')
    out = []
    for sid in TOUR_PRESETS[scenario][0]:
        if sid in TOUR_EXTRA_POSES:
            out.append((sid, *TOUR_EXTRA_POSES[sid]))
        else:
            pose = registry[sid]['robot_pose']
            out.append((sid, pose['x'], pose['y'], pose['yaw']))
    return out, registry


def spawn_station_fixture(kind, scenario, env, log, station_id=None):
    """Spawn the gauge / valve / aisle fixture for the scenario (I7). / 시나리오의 점검 모형을 띄운다."""
    sys.path.insert(0, str(ROOT / 'tools/mission'))
    import make_inspection_fixture as fixture
    from check_inspection_station import fixture_pose
    station = fixture.station(kind, station_id)
    setting = SCENARIOS[kind][scenario]
    if kind in ('gauge', 'valve'):
        name, pose = station['fixture']['name'], fixture_pose(station['fixture'])
        text = (fixture.gauge_sdf(setting['value'], station) if kind == 'gauge'
                else fixture.valve_sdf(setting['angle'], station))
    else:
        boxes = []
        if setting['box']:
            cx, cy = (sum(p[i] for p in station['aisle']['polygon']) / len(station['aisle']['polygon']) for i in (0, 1))
            boxes = [(cx - 0.05, cx + 0.05, cy - 0.05, cy + 0.05, setting['box'])]
        text, name, pose = fixture.aisle_sdf(boxes), 'inspection_aisle_objects', (0, 0, 0, 0, 0, 0)
    path = Path(tempfile.mkdtemp(prefix='jetinspect-fixture-')) / f'{name}.sdf'
    path.write_text(text)
    x, y, z, roll, pitch, yaw = (f'{v:.5f}' for v in pose)
    # `create` ignores the SDF model pose, so the pose goes on the command line (I5).
    # 한글: create는 SDF 안의 자세를 무시하므로 자세를 인자로 넘긴다.
    run_checked(['ros2', 'run', 'ros_gz_sim', 'create', '-world', 'jetrover_room', '-file', str(path), '-name', name,
                 '-x', x, '-y', y, '-z', z, '-R', roll, '-P', pitch, '-Y', yaw], env, log, 30)


def start_mission_bag(kind, env):
    """Start the mission rosbag (prd/mission-rosbag.md R1) and announce its path; None if disabled or disk is low.

    JETINSPECT_MISSION_BAG=0 disables it. Old bags are pruned first (20 GB / 14 days, user decision 2026-12-16).
    한글: 임무 rosbag을 시작하고 경로를 MISSION_INFO로 알린다. 오래된 bag을 먼저 정리하고, 디스크가 부족하면 건너뛴다.
    """
    if os.environ.get('JETINSPECT_MISSION_BAG', '1') == '0':
        return None
    root = Path(os.environ.get('JETINSPECT_MISSION_BAG_DIR', str(ROOT / 'Log/mission_bags')))
    for path, size in bag_recorder.prune(root):
        print(f'MISSION_INFO bag_pruned={path} bytes={size}', flush=True)
    if not bag_recorder.disk_ok(root):
        print('MISSION_INFO bag_skipped=disk_low', flush=True)
        return None
    out = root / f'{time.strftime("%Y%m%d_%H%M%S")}_{kind}'
    bag = bag_recorder.BagProcess(bag_recorder.record_command(out), env=env, cwd=ROOT,
                                  log=(root / f'{out.name}.log').open('w'))
    print(f'MISSION_INFO bag={out}', flush=True)
    return bag


def main():
    """Prepare, run, and clean up an isolated Gazebo mission. / 격리 Gazebo 임무를 준비·실행·정리한다."""
    if sys.argv[1:2] == ['--watchdog'] and len(sys.argv) == 4:
        watchdog(int(sys.argv[2]), sys.argv[3])
        return
    require_simulation()
    # Station kinds take an optional scenario that sets the fixture: normal / abnormal (I7).
    # 한글: 점검 지점 임무는 모형 상태를 정하는 시나리오(normal/abnormal)를 선택적으로 받는다.
    station_kinds = ('inspect_gauge', 'inspect_valve', 'inspect_aisle')
    # inspect_tour takes a preset: normal / abnormal / unreachable (prd/mission-bt.md B6). / 순회 프리셋.
    if (len(sys.argv) not in (2, 3) or sys.argv[1] not in ('navigate_demo', 'inspect_stack_light', 'return_to_start',
                                                           'inspect_tour', 'fetch_object', 'inspect_and_fetch',
                                                           *station_kinds)
            or (len(sys.argv) == 3 and not (sys.argv[1] in station_kinds and sys.argv[2] in ('normal', 'abnormal')
                                            or sys.argv[1] == 'inspect_tour' and sys.argv[2] in TOUR_PRESETS
                                            or sys.argv[1] in ('fetch_object', 'inspect_and_fetch')
                                            and sys.argv[2] in FETCH_COLOURS))):
        raise ValueError('unsupported simulated mission')
    tour = sys.argv[1] == 'inspect_tour'
    fetch = sys.argv[1] == 'fetch_object'
    # inspect_and_fetch: the normal tour, then the fetch, then home, in the box world with the cubes.
    # 한글: 점검 후 물건 가져오기 — 정상 순회 → 가져오기 → 복귀(큐브를 넣은 상자 월드).
    combo = sys.argv[1] == 'inspect_and_fetch'
    scenario = sys.argv[2] if len(sys.argv) == 3 else ('green' if fetch or combo else 'normal')
    tour_scenario = 'normal' if combo else scenario
    env = os.environ.copy()
    if not env.get('GZ_PARTITION', '').startswith('jetinspect_dashboard_'):
        raise RuntimeError('dedicated Gazebo partition required')
    if (fetch or combo) and env.get('RMW_IMPLEMENTATION') == 'rmw_cyclonedds_cpp':
        # Cyclone with loopback-only discovery allows participant indices 0-9 by default; Gazebo + Nav2 + MoveIt +
        # detectors + skill servers are more, and tag_align then failed "Failed to find a free participant index"
        # (F7 2026-12-21). Applied for the whole session so every participant probes the same range.
        # 한글: Cyclone 루프백 탐색은 기본 참가자 번호가 0~9뿐이라 물건 가져오기 세션에서 모자랐다 → 세션 전체에서 늘린다.
        env['CYCLONEDDS_URI'] = cyclone_participant_uri(FETCH_MAX_PARTICIPANTS)
    # Termination also unwinds the owned child groups instead of orphaning them.
    # 한글: 종료 신호에도 소유한 하위 프로세스 그룹을 정리한다.
    def terminate(_sig, _frame):
        raise Canceled()
    signal.signal(signal.SIGTERM, terminate)
    signal.signal(signal.SIGINT, terminate)
    gazebo = nav = server = bag = relay = None
    children = []   # mission children, in start order / 임무 하위 실행(시작 순)
    result = None
    with tempfile.TemporaryDirectory(prefix='jetinspect-session-', dir='/tmp') as folder:
        directory = Path(folder)
        try:
            nodes = subprocess.run(['ros2', 'node', 'list', '--no-daemon', '--spin-time', '2'],
                                   env=env, capture_output=True, text=True, timeout=12, check=True)
            conflicts = {'/base_node', '/controller_manager', '/amcl', '/map_server', '/bt_navigator', '/ros_gz_bridge'}
            if conflicts.intersection(nodes.stdout.splitlines()):
                raise RuntimeError('gazebo_environment_busy')
            start_watchdog(env)   # before the first owned child / 첫 하위 프로세스보다 먼저
            check_cancel()
            with (directory / 'gazebo.log').open('w+') as gzlog, (directory / 'nav.log').open('w+') as navlog, (directory / 'setup.log').open('w+') as setup:
                # Every dashboard mission starts at the clear spawn; the wall-side default made
                # planning from the start fail intermittently (troubleshooting/065).
                # 한글: 모든 대시보드 임무는 여유 있는 시작점에서 출발한다(벽 옆 기본값은 간헐적으로 경로 실패).
                spawn = [f'x:={RETURN_SPAWN[0]}', f'y:={RETURN_SPAWN[1]}', f'yaw:={RETURN_SPAWN[2]}']
                if fetch:
                    start = yaml.safe_load((ROOT / FETCH_LAYOUT).read_text())['fetch']['start']
                    spawn = [f'x:={start["x"]}', f'y:={start["y"]}', f'yaw:={start["yaw"]}', f'world:={FETCH_WORLD}',
                             'arm_mode:=moveit', 'grasp_attach:=true']
                if combo:
                    spawn += [f'world:={COMBO_WORLD}', 'arm_mode:=moveit', 'grasp_attach:=true']
                gazebo = subprocess.Popen(['ros2', 'launch', 'jetrover_gazebo', 'sim.launch.py', 'gui:=false', 'depth_obstacles:=true', *spawn],
                                          cwd=ROOT, env=env, stdout=gzlog, stderr=subprocess.STDOUT,
                                          start_new_session=True)
                wait_log(directory / 'gazebo.log', 'Configured and activated mecanum_drive_controller', gazebo, 100)
                if combo:
                    detach_parked_cubes(env, setup)
                if sys.argv[1] == 'inspect_stack_light':
                    spawn_stack_light(env, setup, directory / 'setup.log')
                if sys.argv[1] in station_kinds:
                    spawn_station_fixture(sys.argv[1][len('inspect_'):], scenario, env, setup)
                if tour or combo:
                    stations, registry = tour_stations(tour_scenario)
                    fixture_state = TOUR_PRESETS[tour_scenario][1]
                    for sid, *_ in stations:
                        kind = registry[sid]['type'] if sid in registry else None
                        if kind == 'stack_light':
                            spawn_stack_light(env, setup, directory / 'setup.log')
                        elif kind in ('gauge', 'valve', 'aisle'):
                            spawn_station_fixture(kind, fixture_state, env, setup, sid)
                # Stack light too: its judge finds the lamps by colour, and the MPPI inspection file failed on 2026-12-03.
                # 한글: 경광등도 같은 설정(램프를 색으로 찾으므로 위치 오차에 강함, MPPI 점검 설정은 12-03 실패).
                nav_params = (station_nav_params(directory) if sys.argv[1] in ('inspect_stack_light', 'inspect_tour', 'inspect_and_fetch', *station_kinds)
                              else navigation_nav_params(directory))
                # precise_approach node on (default): inspection spots and the return leg use the precise-arrival BT
                # (checklist 9.7, user decision 2026-12-13). 한글: 정밀 접근 노드를 띄운다(점검 지점·복귀는 정밀 도착 BT).
                nav_command = ['ros2', 'launch', 'jetrover_navigation', 'nav2.launch.py', 'use_sim_time:=true',
                               f'params_file:={nav_params}']
                if fetch:   # F5/F6 setup: default parameters, the mesh world's map, start pose from the trial driver
                    nav_command = ['ros2', 'launch', 'jetrover_navigation', 'nav2.launch.py', 'use_sim_time:=true',
                                   f'map:={ROOT / FETCH_MAP}', 'auto_localize:=false']
                if combo:
                    # AMCL on the lap2 map stopped ~7.6 cm short of the user point and the drop missed 10 cm in 2 of 5
                    # (W5 2026-12-22, troubleshooting/075): scan-match relocalize before each precise approach.
                    # 한글: lap2 지도 AMCL이 사용자 지점에서 약 7.6 cm 치우쳐 5회 중 2회 놓기 실패 → 정밀 접근 전 재위치.
                    # Min score 0.70: fixtures / desk / tag are not in the lap2 map and kept every match below 0.80
                    # (relocalize was refused at all 8 stops). 한글: 지도에 없는 물체 때문에 모든 매칭이 0.80 아래였다.
                    # normal: not before tag alignment's fine approaches (a reset between them broke convergence,
                    # NOT_CONVERGED). 한글: 태그 정렬(fine) 전에는 하지 않는다(반복 사이 재위치로 수렴 실패).
                    nav_command += ['relocalize:=normal', 'relocalize_min_score:=0.70']
                nav = subprocess.Popen(nav_command, cwd=ROOT, env=env, stdout=navlog, stderr=subprocess.STDOUT,
                                       start_new_session=True)
                # Fast DDS sometimes drops a lifecycle change_state response ("failed to send response ... client will
                # not receive response"): the lifecycle manager then waits forever (map_server, amcl, controller_server
                # seen). Both managers are normally active 1 / 6 s after launch, so wait for both and relaunch Nav2 up to
                # twice after 40 s (troubleshooting/067). 한글: Fast DDS가 상태 전환 응답을 가끔 잃어 lifecycle 관리자가
                # 영원히 기다린다. 두 관리자는 보통 1·6초 만에 활성화되므로 둘 다 기다리고 40초 안에 안 되면 최대 2번 다시 띄운다.
                for attempt in range(NAV2_ATTEMPTS):
                    try:
                        wait_log(directory / 'nav.log', 'nav2_ready', nav, 40)
                        break
                    except RuntimeError as error:
                        if str(error) != 'gazebo_start_timeout' or attempt == NAV2_ATTEMPTS - 1:
                            raise
                    stop_group(nav)
                    navlog.write(f'\n{RELAUNCH_MARK} {attempt + 1}: lifecycle not active after 40 s ====\n')
                    navlog.flush()
                    print('MISSION_STAGE gazebo_nav_relaunch', flush=True)
                    nav = subprocess.Popen(nav_command, cwd=ROOT, env=env, stdout=navlog, stderr=subprocess.STDOUT,
                                           start_new_session=True)
                if tour or combo:
                    # Localize with the trial's checks (sim clock, spawn pose, AMCL) but send no goal, then start the
                    # inspection action server; the BT runner drives the tour.
                    # 한글: 시험 실행기의 확인(시뮬 시계·시작 자세·AMCL)으로 위치만 맞추고 목표는 보내지 않는다.
                    #       그다음 점검 액션 서버를 띄우고 BT 실행기가 순회한다.
                    run_checked(['/usr/bin/python3', str(ROOT / 'tools/mission/gazebo_nav_trial.py'), '--prepare-only',
                                 '--clear-start'], env, setup, 90)
                    setup.flush()
                    if 'simulation preparation complete' not in (directory / 'setup.log').read_text(errors='replace'):
                        raise RuntimeError('gazebo_start_failed')
                    inspect_log = (directory / 'inspect.log').open('w')
                    server = subprocess.Popen(['/usr/bin/python3', str(ROOT / 'tools/mission/inspection_action_server.py'),
                                               '--ros-args', '-p', 'use_sim_time:=true'],
                                              cwd=ROOT, env=env, stdout=inspect_log, stderr=subprocess.STDOUT,
                                              start_new_session=True)
                bag = start_mission_bag(sys.argv[1], env)
                print('MISSION_STAGE gazebo_navigation', flush=True)
                args = ['/usr/bin/python3', str(ROOT / 'tools/mission/gazebo_nav_trial.py'), '--managed']
                if sys.argv[1] == 'inspect_stack_light':
                    args.append('--inspect')
                if sys.argv[1] in station_kinds:
                    args.append('--inspect-' + sys.argv[1][len('inspect_'):])
                if sys.argv[1] == 'return_to_start':
                    args.append('--return')
                else:
                    args.append('--clear-start')
                if fetch:
                    args = ['/usr/bin/python3', str(ROOT / 'tools/sim/fetch_trials.py'), '--managed', '--amcl',
                            '--colour', scenario]
                    env['LOGDIR'] = str(directory)      # helper logs kept with the session logs / 보조 노드 로그도 세션 로그로
                if tour or combo:
                    args = [str(ROOT / 'install/jetrover_mission/lib/jetrover_mission/mission_bt_runner')]
                    for sid, x, y, yaw in stations:
                        args += ['--station', f'{sid}={x},{y},{yaw}']
                    args += ['--nav-bt', str(ROOT / 'install/jetrover_navigation/share/jetrover_navigation/config/'
                                             'behavior_trees/navigate_to_pose_precise.xml')]
                    args += ['--ros-args', '-p', 'use_sim_time:=true']
                # Global path for the dashboard map; the tour's BT runner prints no pose, so the relay does
                # (checklist 19). Its stdout is ours; each line is one write below PIPE_BUF.
                # 한글: 대시보드 지도용 전역 경로. 순회 BT 실행기는 위치를 출력하지 않아 중계 노드가 대신한다.
                relay = subprocess.Popen(['/usr/bin/python3', str(ROOT / 'tools/mission/mission_view_relay.py'),
                                          *(['--pose'] if tour or fetch or combo else [])],
                                         cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stderr=setup,
                                         start_new_session=True)
                if combo:
                    fetch_args = ['/usr/bin/python3', str(ROOT / 'tools/sim/fetch_trials.py'), '--managed', '--from-here',
                                  '--colour', scenario]
                    env['LOGDIR'] = str(directory)      # helper logs kept with the session logs / 보조 노드 로그도 세션 로그로
                    return_args = ['/usr/bin/python3', str(ROOT / 'tools/mission/gazebo_nav_trial.py'), '--managed',
                                   '--return-only']
                    result = run_inspect_and_fetch(args, fetch_args, return_args, env, children)
                else:
                    result = run_child(args, env, children)
                if not isinstance(result, dict):
                    raise RuntimeError('gazebo_result_unconfirmed')
                if tour or fetch:
                    failed_if_aborted(result)
        except Canceled:
            result = {'state': 'canceled', 'reason': 'gazebo_preparation_canceled'}
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            reason = str(error) if str(error) in ('gazebo_environment_busy', 'gazebo_start_failed', 'gazebo_start_timeout',
                                                  'gazebo_fixture_unavailable', 'gazebo_result_unconfirmed') else 'gazebo_start_failed'
            result = {'state': 'interrupted', 'reason': reason}
        finally:
            # Close the bag first so it ends cleanly while the topics still exist. 한글: 토픽이 살아 있을 때 bag을 먼저 닫는다.
            if bag is not None and bag.stop() != 0:
                print('MISSION_INFO bag_stop=unclean', flush=True)
            try:
                for process in (relay, *reversed(children), server, nav, gazebo):
                    stop_group(process)
            except RuntimeError:
                result = {'state': 'interrupted', 'reason': 'gazebo_cleanup_unconfirmed'}
            # Optional diagnostics: keep the session logs before the temporary folder is removed.
            # 한글: 진단용 선택 기능. 임시 폴더가 지워지기 전에 세션 로그를 지정 폴더로 복사한다.
            keep = os.environ.get('JETINSPECT_SESSION_LOG_DIR')
            if keep:
                target = Path(keep) / time.strftime('%Y%m%d_%H%M%S')
                target.mkdir(parents=True, exist_ok=True)
                for log in directory.glob('*.log'):
                    (target / log.name).write_bytes(log.read_bytes())
        print('MISSION_RESULT ' + json.dumps(result), flush=True)


if __name__ == '__main__':
    main()
