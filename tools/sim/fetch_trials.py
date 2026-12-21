#!/usr/bin/env python3
# 한글: Gazebo FetchObject 시험(prd/fetch-object.md F3~F6, 호스트 전용, 실기 미사용). sim_avoid_run.sh(RUNCMD) 안에서 돌린다.
#       move_group·큐브 검출기·태그 검출기·FetchObject 액션 서버를 직접 띄우고, 회차마다 큐브·로봇을 다시 놓은 뒤
#       mission_bt_runner --mission fetch를 실행해 단계·결과·내려놓은 큐브의 정답 위치 오차를 기록한다.
"""FetchObject trials in Gazebo (prd/fetch-object.md F3-F6, host only).

Run inside tools/sim/sim_avoid_run.sh with the mesh world, MoveIt arm and grasp attach, e.g.
  GTLOC=0 APPROACH=1 SIMARGS='arm_mode:=moveit grasp_attach:=true' \\
  RUNCMD='python3 tools/sim/fetch_trials.py --trials 5 --out Log/fetch/trials.jsonl' bash tools/sim/sim_avoid_run.sh
Starts move_group, cube_detector, apriltag_detector and fetch_action_servers itself (process groups, stopped at
the end). Layout: tools/sim/fetch_sim_places.yaml. Prints FETCH_TRIAL {json} per trial and FETCH_SUMMARY {json}.
  --check-only        F3: servers up, RTF, tag seen from the desk stop pose, one cube detection (the arm moves)
  --cancel-at STAGE   F6: send "cancel" when a MISSION_STAGE line starts with STAGE (e.g. fetch_pick)
  --abort-at STAGE    F6: publish /mission/abort true at that stage
"""
import argparse
import json
import math
import os
from pathlib import Path
import random
import signal
import subprocess
import sys
import threading
import time

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from apriltag_fixture import spawn  # noqa: E402
from cube_repeatability import model_pose, set_pose  # noqa: E402
from tag_align_trials import clear_costmaps, set_initial_pose  # noqa: E402

GZ_CUBE = {'red': 'object_1', 'green': 'object_2', 'blue': 'object_3'}
LAYOUT = Path(__file__).resolve().parent / 'fetch_sim_places.yaml'
# Saves one /depth_cam/color/image_raw frame (taken after detect-only, i.e. in look_floor). / 컬러 영상 한 장 저장
SAVE_FRAME = '''
import sys, rclpy, numpy as np, cv2
from sensor_msgs.msg import Image
rclpy.init(); n = rclpy.create_node('fetch_frame'); got = []
n.create_subscription(Image, '/depth_cam/color/image_raw', lambda m: got.append(m), 1)
while not got: rclpy.spin_once(n, timeout_sec=0.5)
m = got[0]; a = np.frombuffer(m.data, np.uint8).reshape(m.height, m.width, -1)
cv2.imwrite(sys.argv[1], cv2.cvtColor(a[:, :, :3], cv2.COLOR_RGB2BGR) if m.encoding.lower().startswith('rgb') else a)
'''


def drop_target(user, ahead):
    """World (x, y) where the cube should land: ahead of the user stop pose. / 내려놓을 정답 위치."""
    x, y, yaw = user
    return x + ahead * math.cos(yaw), y + ahead * math.sin(yaw)


def cube_spot(desk_stop, ahead, jitter, rng):
    """Cube (x, y, yaw) ahead of the desk stop pose with jitter. / 작업대 정차점 앞 큐브 자리."""
    x, y, yaw = desk_stop
    j = lambda: rng.uniform(-jitter, jitter)  # noqa: E731
    return x + ahead * math.cos(yaw) + j(), y + ahead * math.sin(yaw) + j(), math.radians(rng.uniform(-30, 30))


def parse_runner_line(line):
    """('stage', text) | ('result', dict) | None. / 실행기 출력 줄 해석."""
    if line.startswith('MISSION_STAGE '):
        return 'stage', line[len('MISSION_STAGE '):].strip()
    if line.startswith('MISSION_RESULT '):
        try:
            return 'result', json.loads(line[len('MISSION_RESULT '):])
        except json.JSONDecodeError:
            return None
    return None


def station_arg(name, pose):
    return ['--station', f'{name}={pose[0]},{pose[1]},{pose[2]}']


def gz_attach(colour, what):
    subprocess.run(['gz', 'topic', '-t', f'/grasp_attach/{GZ_CUBE[colour]}/{what}', '-m', 'gz.msgs.Empty',
                    '-p', ' '], timeout=20, check=False, capture_output=True)


def rtf():
    """Gazebo real-time factor or None. / 실시간 비율."""
    try:
        out = subprocess.run(['gz', 'topic', '-e', '-t', '/world/jetrover_room/stats', '-n', '1'],
                             capture_output=True, text=True, timeout=15).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in out.splitlines():
        if 'real_time_factor' in line:
            try:
                return round(float(line.split(':')[1]), 3)
            except ValueError:
                return None
    return None


def action_ready(names, timeout_s):
    """True when every action name is listed. / 액션이 모두 보이면 True."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout_s:
        out = subprocess.run(['ros2', 'action', 'list'], capture_output=True, text=True, timeout=20).stdout.split()
        if all(f'/{n}' in out for n in names):
            return True
        time.sleep(3)
    return False


class Helpers:
    """Background nodes in their own process groups. / 보조 노드(프로세스 그룹)."""

    def __init__(self, logdir):
        self.logdir, self.procs = logdir, []

    def start(self, name, argv):
        log = open(os.path.join(self.logdir, f'fetch_{name}.log'), 'w')
        self.procs.append((name, subprocess.Popen(argv, stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
                                                  cwd=str(ROOT))))

    def stop(self):
        for sig, wait_s in ((signal.SIGINT, 8), (signal.SIGTERM, 3), (signal.SIGKILL, 1)):
            alive = [p for _, p in self.procs if p.poll() is None]
            for p in alive:
                try:
                    os.killpg(p.pid, sig)
                except ProcessLookupError:
                    pass
            t0 = time.monotonic()
            while any(p.poll() is None for p in alive) and time.monotonic() - t0 < wait_s:
                time.sleep(0.2)


def arm_link_pose():
    """(x, y, z) of link5 in the world, or None (motion check). / link5 월드 위치."""
    try:
        out = subprocess.run(['gz', 'model', '-m', 'jetrover', '-l', 'link5', '-p'], capture_output=True, text=True,
                             timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = out.splitlines()
    idx = [i for i, ln in enumerate(lines) if ln.strip().startswith('- Pose ')]
    if not idx:
        return None
    try:
        return [float(v) for v in lines[idx[-1] + 1].strip(' []').split()]
    except (ValueError, IndexError):
        return None


ARM_JOINTS = ('joint1', 'joint2', 'joint3', 'joint4', 'joint5')


class JointWatch:
    """Arm /joint_states history (monotonic s, rad[5]) in a background rclpy thread.
    The gz CLI takes ~2 s per call, too slow for a 1 s motion check (F6, 2026-12-20).
    한글: /joint_states로 팔 관절 이력 기록 — gz CLI는 한 번에 약 2 s라 1 s 단위 확인에 못 쓴다."""

    def __init__(self):
        import rclpy
        from rclpy.executors import SingleThreadedExecutor
        from sensor_msgs.msg import JointState
        self.hist, self.lock = [], threading.Lock()
        rclpy.init()
        self.node = rclpy.create_node('fetch_trials_joint_watch')
        self.node.create_subscription(JointState, '/joint_states', self._cb, 50)
        # Abort from an already running node, like the dashboard; `ros2 topic pub` alone takes 1-3 s to start.
        # 한글: 대시보드처럼 이미 떠 있는 노드로 중단 발행 — `ros2 topic pub`은 뜨는 데만 1~3 s.
        from std_msgs.msg import Bool
        self.abort_pub = self.node.create_publisher(Bool, '/mission/abort', 10)
        self._bool = Bool
        self.ex = SingleThreadedExecutor()
        self.ex.add_node(self.node)
        threading.Thread(target=self.ex.spin, daemon=True).start()

    def _cb(self, msg):
        pos = dict(zip(msg.name, msg.position))
        if all(j in pos for j in ARM_JOINTS):
            with self.lock:
                self.hist.append((time.monotonic(), [pos[j] for j in ARM_JOINTS]))
                del self.hist[:-3000]

    def window(self, t0, t1):
        with self.lock:
            return [(t, q) for t, q in self.hist if t0 <= t <= t1]

    def travel_deg(self, t0, t1):
        """Largest joint change (deg) between t0 and t1, or None without samples. / 구간 최대 관절 변화."""
        w = self.window(t0, t1)
        if len(w) < 2:
            return None
        return round(max(math.degrees(max(q[i] for _, q in w) - min(q[i] for _, q in w)) for i in range(5)), 2)

    def last_move_s(self, t_stop, t_end, eps_deg=0.3):
        """s after t_stop of the last sample still > eps from the final pose. / 마지막으로 움직인 시각."""
        w = self.window(t_stop, t_end)
        if len(w) < 2:
            return None
        final = w[-1][1]
        moving = [t for t, q in w if max(abs(math.degrees(a - b)) for a, b in zip(q, final)) > eps_deg]
        return round((moving[-1] - t_stop) if moving else 0.0, 2)

    def trace(self, t_ref, t0, t1, step=0.25):
        """[[s from t_ref, deg x5], ...] every `step` s for the record. / 기록용 관절 궤적."""
        out, nxt = [], t0
        for t, q in self.window(t0, t1):
            if t >= nxt:
                out.append([round(t - t_ref, 2)] + [round(math.degrees(v), 1) for v in q])
                nxt = t + step
        return out

    def abort(self):
        self.abort_pub.publish(self._bool(data=True))

    def close(self):
        import rclpy
        self.ex.shutdown()
        self.node.destroy_node()
        rclpy.shutdown()


JOINTS = None   # set in main when --cancel-at/--abort-at is used / 정지 시험일 때만 띄움


def moving_before_stop(delay, wait_s=90.0, min_deg=1.0):
    """Wait `delay` s, then (with /joint_states) until the arm is really moving (> min_deg in 0.5 s, max wait_s);
    return the arm joint travel (deg) in the last 1 s, so a 0 s settle is not an arm that never moved.
    F6 2026-12-20: a fixed delay kept landing while MoveIt was still planning (arm still).
    한글: 지연 뒤 팔이 실제로 움직이기 시작할 때까지 기다렸다가 직전 1 s 관절 이동(°)을 돌려준다
    (고정 지연은 MoveIt 계획 중이라 팔이 서 있을 때 걸렸다)."""
    time.sleep(delay)
    if not JOINTS:
        return None
    t0 = time.monotonic()
    while time.monotonic() - t0 < wait_s:
        now = time.monotonic()
        if (JOINTS.travel_deg(now - 0.5, now) or 0.0) > min_deg:
            break
        time.sleep(0.1)
    now = time.monotonic()
    return JOINTS.travel_deg(now - 1.0, now)


def settle_time(t_stop, period=0.3, window=6.0, eps=0.003):
    """Seconds after t_stop until the base and arm stop moving (> eps m; arm also from /joint_states). / 정지까지 걸린 시간."""
    samples = []
    while time.monotonic() - t_stop < window:
        base = model_pose('jetrover')
        link = arm_link_pose()
        samples.append((time.monotonic() - t_stop, base[:2], link))
        time.sleep(period)
    last_move = 0.0
    for (t0, b0, l0), (t1, b1, l1) in zip(samples, samples[1:]):
        moved = math.dist(b0, b1) > eps or (l0 and l1 and math.dist(l0, l1) > eps)
        if moved:
            last_move = t1
    arm = JOINTS.last_move_s(t_stop, time.monotonic()) if JOINTS else None
    return round(max(last_move, arm or 0.0), 2)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--trials', type=int, default=5)
    # green by default (2026-12-20): in the mesh world a dark red-brown wall texture passes the widened red range
    # (3201 px blob vs the cube's 1726 px) and cube_detector takes the largest blob; green and blue had 0 px.
    # 한글: 메쉬 월드의 적갈색 벽이 넓힌 빨강 범위에 걸려(벽 3201 px > 큐브 1726 px) 초록을 기본으로 한다.
    ap.add_argument('--colour', default='green', choices=tuple(GZ_CUBE))
    ap.add_argument('--layout', default=str(LAYOUT))
    ap.add_argument('--seed', type=int, default=20)
    ap.add_argument('--cube-jitter', type=float, default=0.02, help='+- m on the cube spot')
    ap.add_argument('--amcl', action='store_true', help='send the teleported start as /initialpose (GTLOC=0)')
    ap.add_argument('--trial-timeout', type=float, default=1500.0)
    ap.add_argument('--check-only', action='store_true')
    ap.add_argument('--cancel-at', default=None)
    ap.add_argument('--abort-at', default=None)
    ap.add_argument('--stop-delay', type=float, default=3.0,
                    help='s after the stage starts; then waits until the arm moves (needs /joint_states)')
    ap.add_argument('--success-cm', type=float, default=10.0)
    ap.add_argument('--out', default=None)
    ap.add_argument('--managed', action='store_true',
                    help='F7 dashboard session: one mission, pass MISSION_* lines through, stdin cancel/pause/resume, '
                         'print MISSION_RESULT with the Gazebo drop check')
    ap.add_argument('--from-here', action='store_true',
                    help='keep the robot where it is (no teleport, no /initialpose): the fetch after a tour in one '
                         'world (prd/sim-one-world-fetch.md)')
    args = ap.parse_args()
    global JOINTS
    if args.cancel_at or args.abort_at:
        JOINTS = JointWatch()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    logdir = os.environ.get('LOGDIR', '/tmp')
    layout = yaml.safe_load(open(args.layout))['fetch']
    st = layout['stations']
    desk = (st['desk']['x'], st['desk']['y'], st['desk']['yaw'])
    user = (st['user']['x'], st['user']['y'], st['user']['yaw'])
    tag = layout['tag']
    desk_stop = (tag['x'] + 0.40 * math.cos(tag['yaw']), tag['y'] + 0.40 * math.sin(tag['yaw']), tag['yaw'] + math.pi)
    start = (layout['start']['x'], layout['start']['y'], layout['start']['yaw'])
    drop = drop_target(user, layout['drop_ahead_m'])
    rng = random.Random(args.seed)
    sim = ['--ros-args', '-p', 'use_sim_time:=true']

    helpers = Helpers(logdir)
    rows = []
    out = open(args.out, 'a') if args.out else None
    try:
        # DetachableJoint starts attached (troubleshooting/071 notes): detach all first. / 처음엔 붙은 채로 뜬다
        for colour in GZ_CUBE:
            gz_attach(colour, 'detach')
        spawn(0, 0.10, tag['x'], tag['y'], tag['z'], tag['yaw'])
        helpers.start('move_group', ['ros2', 'launch', 'jetrover_manipulation', 'move_group.launch.py', 'mode:=real',
                                     'use_sim_time:=true'])
        time.sleep(15)
        helpers.start('cube_detector', ['ros2', 'run', 'jetrover_perception', 'cube_detector.py', *sim])
        helpers.start('apriltag', ['ros2', 'run', 'jetrover_perception', 'apriltag_detector.py', *sim,
                                   '-p', 'tag_size_m:=0.1'])
        helpers.start('servers', [sys.executable, str(ROOT / 'tools/mission/fetch_action_servers.py'),
                                  '--places', args.layout, *sim])
        ready = action_ready(['move_action', 'align_to_tag', 'fetch_skill', 'navigate_to_pose',
                              'precise_approach_fine'], 120)
        print('FETCH_READY ' + json.dumps({'actions': ready, 'rtf': rtf()}), flush=True)
        if not ready:
            if args.managed:
                print('MISSION_RESULT ' + json.dumps({'state': 'interrupted', 'reason': 'gazebo_start_failed'}), flush=True)
            return 1
        if args.check_only:
            return check_only(args, desk_stop, rng, layout)
        if args.managed:
            row = run_trial(1, args, rng, layout, start, desk, user, desk_stop, drop, sim)
            # Full row (Gazebo truth trace included) kept with the session logs for diagnosis (W4 2026-12-22).
            # 한글: 진단용으로 시험 행 전체(Gazebo 정답 위치 기록 포함)를 세션 로그 폴더에 남긴다.
            with open(os.path.join(logdir, 'fetch_trial.log'), 'w') as kept:
                json.dump(row, kept, default=str)
            print('MISSION_RESULT ' + json.dumps(managed_result(row, user, drop)), flush=True)
            return 0

        for n in range(1, args.trials + 1):
            row = run_trial(n, args, rng, layout, start, desk, user, desk_stop, drop, sim)
            rows.append(row)
            print('FETCH_TRIAL ' + json.dumps(row), flush=True)
            if out:
                out.write(json.dumps(row) + '\n')
                out.flush()
    finally:
        helpers.stop()
    ok = [r for r in rows if r['pass']]
    errs = [r['drop_err_cm'] for r in rows if r.get('drop_err_cm') is not None]
    summary = {'trials': len(rows), 'pass': len(ok),
               'failed_steps': [r['result'].get('failed_step') for r in rows if not r['pass']],
               'drop_err_cm_max': max(errs) if errs else None,
               'wall_s_mean': round(sum(r['wall_s'] for r in rows) / len(rows), 1) if rows else None}
    print('FETCH_SUMMARY ' + json.dumps(summary), flush=True)
    return 0


def place_cube(args, rng, layout, desk_stop):
    for colour in GZ_CUBE:
        gz_attach(colour, 'detach')
    for i, (colour, model) in enumerate(GZ_CUBE.items()):
        if colour != args.colour:
            set_pose(model, 8.0, 11.0 + 0.5 * i, 0.015)     # park the others outside the room / 나머지는 방 밖
    cx, cy, cyaw = cube_spot(desk_stop, layout['cube_ahead_m'], args.cube_jitter, rng)
    set_pose(GZ_CUBE[args.colour], cx, cy, 0.015, cyaw)
    return cx, cy, cyaw


def check_only(args, desk_stop, rng, layout):
    """F3: tag seen from the desk stop pose and one cube detection. / 동시 기동 확인."""
    place_cube(args, rng, layout, desk_stop)
    set_pose('jetrover', desk_stop[0], desk_stop[1], 0.01, desk_stop[2])
    if args.amcl:
        set_initial_pose(*desk_stop)
    time.sleep(4)
    tag_seen = subprocess.run(['ros2', 'topic', 'echo', '--once', '--field', 'detections', '/apriltag/detections'],
                              capture_output=True, text=True, timeout=30).stdout.strip()
    det = subprocess.run([sys.executable, str(ROOT / 'tools/manipulation/pick_detected.py'), args.colour,
                          '--gripper', 'sim', '--attach', '--detect-only'], capture_output=True, text=True,
                         timeout=180, cwd=str(ROOT))
    line = next((ln for ln in det.stdout.splitlines() if ln.startswith('DETECTED ')), None)
    # One colour frame in the look_floor pose detect-only left the arm in. / 관찰 자세 영상 한 장
    subprocess.run([sys.executable, '-c', SAVE_FRAME, os.path.join(os.environ.get('LOGDIR', '/tmp'), 'fetch_view.png')],
                   capture_output=True, timeout=60)
    robot, cube = model_pose('jetrover'), model_pose(GZ_CUBE[args.colour])
    report = {'tag_seen': bool(tag_seen) and tag_seen != '[]', 'cube': json.loads(line[9:]) if line else None,
              'detect_rc': det.returncode, 'rtf': rtf(),
              'truth': {'robot': [round(v, 3) for v in robot[:2]] + [round(math.degrees(robot[3]), 1)],
                        'cube': [round(v, 3) for v in cube[:3]], 'desk_stop': [round(v, 3) for v in desk_stop[:2]]}}
    print('FETCH_CHECK ' + json.dumps(report), flush=True)
    if not line:
        print(det.stdout[-1500:], det.stderr[-800:], flush=True)
    return 0 if report['tag_seen'] and line else 1


def forward_stdin(proc):
    """Managed session: pass pause/resume through, anything else or EOF is one cancel.
    한글: 관리 세션 입력 — 일시정지·재개는 그대로, 그 밖의 입력이나 EOF는 취소 한 번."""
    for line in sys.stdin:
        command = line.strip() if line.strip() in ('pause', 'resume') else 'cancel'
        try:
            proc.stdin.write(command + '\n')
            proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            return
        if command == 'cancel':
            return
    try:
        proc.stdin.write('cancel\n')
        proc.stdin.flush()
    except (BrokenPipeError, OSError, ValueError):
        pass


def managed_result(row, user, drop):
    """MISSION_RESULT for the dashboard from one trial row (prd/fetch-object.md F7).
    A success needs the Gazebo check too: the cube on the floor within --success-cm of the drop spot.
    한글: 대시보드용 결과. 성공은 Gazebo 확인(바닥, 내려놓기 지점 10 cm 이내)까지 통과해야 한다."""
    result = dict(row.get('result') or {})
    state = result.get('state')
    if state == 'aborted':
        state, result['reason'] = 'failed', 'emergency_abort'   # no 'aborted' in the dashboard contract / 계약에 없음
    if state not in ('succeeded', 'failed', 'canceled'):
        state, result['reason'] = 'interrupted', 'fetch_result_unconfirmed'
    if state == 'succeeded' and not row.get('pass'):
        state, result['reason'] = 'failed', 'fetch_place_unconfirmed'
    end = row.get('cube_end')
    fetch = {'colour': row.get('colour'), 'failed_step': result.get('failed_step'),
             'steps': [{'step': s.get('step'), 'state': s.get('state'), 'reason': s.get('reason') or ''}
                       for s in (result.get('steps') or [])][:12],
             'cube': end, 'drop_target': [round(drop[0], 3), round(drop[1], 3)], 'user': [user[0], user[1]],
             'drop_err_cm': row.get('drop_err_cm')}
    return {'state': state, 'reason': result.get('reason') or ('fetch_completed' if state == 'succeeded' else 'unknown'),
            'fetch': fetch}


def run_trial(n, args, rng, layout, start, desk, user, desk_stop, drop, sim):
    cx, cy, cyaw = place_cube(args, rng, layout, desk_stop)
    # --from-here (one-world mission after the tour): the robot stays where it is and AMCL keeps its estimate.
    # 한글: 순회 뒤 이어서 할 때는 로봇을 옮기지 않고 AMCL 추정도 그대로 둔다.
    if not args.from_here:
        set_pose('jetrover', start[0], start[1], 0.01, start[2])
        time.sleep(2)
        if args.amcl:
            set_initial_pose(*start)
            time.sleep(2)
    clear_costmaps()
    time.sleep(3)
    argv = ['ros2', 'run', 'jetrover_mission', 'mission_bt_runner', '--mission', 'fetch', *station_arg('desk', desk),
            *station_arg('user', user), '--place', 'fetch_desk', '--colour', args.colour,
            '--skill-timeout', '400', '--align-timeout', '400',   # slow sim (RTF 0.3-0.6) / 느린 sim
            # Same precise-approach BT as the dashboard tour: the default BT stopped 13.5 cm / 12 deg off the user
            # point (F5b trial 1, drop error 11.4 cm). / 순회와 같은 정밀 접근 BT(기본 BT는 사용자 지점에서 13.5 cm 벗어남).
            '--nav-bt', str(ROOT / 'install/jetrover_navigation/share/jetrover_navigation/config/behavior_trees/'
                                   'navigate_to_pose_precise.xml'), *sim]
    placed = model_pose(GZ_CUBE[args.colour])
    t0 = time.monotonic()
    # Gazebo truth every 2 s (robot x, y, yaw deg; cube x, y, z) for diagnosis. / 2 s마다 정답 위치 기록
    trace, tracing = [], threading.Event()

    def sample():
        while not tracing.wait(2.0):
            try:
                r, c = model_pose('jetrover'), model_pose(GZ_CUBE[args.colour])
                trace.append([round(time.monotonic() - t0, 1), round(r[0], 3), round(r[1], 3),
                              round(math.degrees(r[3]), 1), round(c[0], 3), round(c[1], 3), round(c[2], 3)])
            except Exception:  # noqa: BLE001 - diagnosis only / 진단용
                pass
    sampler = threading.Thread(target=sample, daemon=True)
    sampler.start()
    proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            start_new_session=True, cwd=str(ROOT))
    stages, result, stop = [], {}, {}
    timer = threading.Timer(args.trial_timeout, lambda: proc.stdin.write('cancel\n') or proc.stdin.flush())
    timer.start()
    if args.managed:
        threading.Thread(target=forward_stdin, args=(proc,), daemon=True).start()
    try:
        for line in proc.stdout:
            if args.managed and line.startswith('MISSION_') and not line.startswith('MISSION_RESULT '):
                print(line.rstrip('\n'), flush=True)     # stages / BT node for the dashboard / 대시보드로 전달
            parsed = parse_runner_line(line)
            if not parsed:
                continue
            kind, value = parsed
            if kind == 'result':
                result = value
                continue
            stages.append([round(time.monotonic() - t0, 1), value])
            if args.cancel_at and value.startswith(args.cancel_at) and not stop:
                moving = moving_before_stop(args.stop_delay)  # let the step really start moving / 실제로 움직이기 시작하게
                stop = {'kind': 'cancel', 'stage': value, 't': time.monotonic(), 'arm_deg_1s': moving,
                        'wall': time.time()}
                proc.stdin.write('cancel\n')
                proc.stdin.flush()
            if args.abort_at and value.startswith(args.abort_at) and not stop:
                moving = moving_before_stop(args.stop_delay)
                stop = {'kind': 'abort', 'stage': value, 't': time.monotonic(), 'arm_deg_1s': moving,
                        'wall': time.time()}
                JOINTS.abort()
        proc.wait(30)
    finally:
        timer.cancel()
        tracing.set()
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGINT)
    row = {'trial': n, 'colour': args.colour, 'cube_start': [round(cx, 3), round(cy, 3), round(math.degrees(cyaw), 1)],
           'cube_placed_truth': [round(v, 3) for v in placed[:3]], 'trace': trace,
           'wall_s': round(time.monotonic() - t0, 1), 'stages': stages, 'result': result}
    if stop:
        row['stop'] = {'kind': stop['kind'], 'stage': stop['stage'], 'settle_s': settle_time(stop['t']),
                       'arm_deg_1s': stop['arm_deg_1s'], 'wall': round(stop['wall'], 3)}
        if JOINTS:   # whole pick stage around the stop, to see when the arm really moves / 정지 앞뒤 관절 궤적
            row['stop']['arm_trace'] = JOINTS.trace(stop['t'], stop['t'] - 40.0, stop['t'] + 8.0)
        # the abort latch stays set in this runner only; a new runner starts clear / 비상 중단은 실행기마다 새로
    time.sleep(1.0)
    cube = model_pose(GZ_CUBE[args.colour])
    row['cube_end'] = [round(cube[0], 3), round(cube[1], 3), round(cube[2], 3)]
    row['drop_err_cm'] = round(100 * math.dist(cube[:2], drop), 2)
    row['pass'] = result.get('state') == 'succeeded' and row['drop_err_cm'] <= args.success_cm and cube[2] < 0.05
    return row


if __name__ == '__main__':
    sys.exit(main())
