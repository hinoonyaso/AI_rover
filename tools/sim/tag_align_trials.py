#!/usr/bin/env python3
# 한글: AprilTag 정렬 sim 반복 시험(체크리스트 10.5, 호스트 전용). 태그 모형을 놓고, 회차마다 로봇을 무작위 출발점으로 옮긴 뒤
#       tag_align.py(Nav2 → 태그 → 정밀 접근)를 돌리고, Gazebo 정답 자세로 태그 기준 정차 오차를 잰다. 실기는 쓰지 않는다.
"""AprilTag alignment trials in Gazebo (checklist 10.5, host only).

Run inside tools/sim/sim_avoid_run.sh (Gazebo + Nav2 + ground-truth localization + precise_approach), e.g.
  APPROACH=1 RUNCMD='python3 tools/sim/tag_align_trials.py --trials 10' bash tools/sim/sim_avoid_run.sh
Starts apriltag_detector itself. Each trial: teleport the robot to a random start, perturb the Nav2 approach
pose, run tag_align.py, read the robot's true pose (`gz model -p`) and compare it with the standoff pose of
the true tag. Prints TAG_TRIAL {json} per trial and TAG_SUMMARY {json}; pass = all within +-2 cm and 2 deg.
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
import tempfile
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src/jetrover_navigation/scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from apriltag_fixture import spawn  # noqa: E402
from cube_repeatability import model_pose, set_pose  # noqa: E402
from tag_align import goal_error, load_places, standoff_goal  # noqa: E402
from start_clearance import footprint_clear, occupied_points  # noqa: E402


def tag_R(yaw):
    """Rotation of a vertical tag whose normal (model +x) points along yaw. / 세운 태그의 회전."""
    z = np.array([math.cos(yaw), math.sin(yaw), 0.0])
    up = np.array([0.0, 0.0, 1.0])
    return np.column_stack([np.cross(up, z), up, z])


def set_initial_pose(x, y, yaw):
    """Tell AMCL the teleported pose (GTLOC=0 runs). / 순간이동한 자세를 AMCL에 알린다."""
    cov = [0.0] * 36
    cov[0] = cov[7] = 0.0025
    cov[35] = 0.003
    msg = ('{header: {frame_id: map}, pose: {pose: {position: {x: %f, y: %f}, orientation: {z: %f, w: %f}}, '
           'covariance: %s}}' % (x, y, math.sin(yaw / 2), math.cos(yaw / 2), cov))
    subprocess.run(['ros2', 'topic', 'pub', '-t', '3', '-r', '2', '/initialpose',
                    'geometry_msgs/msg/PoseWithCovarianceStamped', msg], capture_output=True, timeout=30)


def clear_costmaps():
    for srv in ('/local_costmap/clear_entirely_local_costmap', '/global_costmap/clear_entirely_global_costmap'):
        subprocess.run(['ros2', 'service', 'call', srv, 'nav2_msgs/srv/ClearEntireCostmap', '{}'],
                       capture_output=True, timeout=20)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--trials', type=int, default=10)
    ap.add_argument('--place', default='workstation')
    ap.add_argument('--tag', nargs=4, type=float, default=(1.0, 1.85, 0.10, -math.pi / 2),
                    metavar=('X', 'Y', 'Z', 'YAW'), help='true tag centre and normal yaw')
    ap.add_argument('--start', nargs=3, type=float, default=(1.02, 0.37, math.pi / 2), metavar=('X', 'Y', 'YAW'),
                    help='random start area centre (default: dashboard start point A; obstacle_0 at (1.21, 1.0))')
    ap.add_argument('--start-spread', type=float, default=0.10, help='+- m around --start')
    ap.add_argument('--approach-spread', type=float, default=0.05, help='+- m on the Nav2 approach pose')
    ap.add_argument('--approach-yaw-spread-deg', type=float, default=8.0)
    ap.add_argument('--seed', type=int, default=16)
    ap.add_argument('--amcl', action='store_true',
                    help='AMCL localization (sim_avoid_run GTLOC=0): send the teleported pose as /initialpose')
    ap.add_argument('--align-args', default='', help='extra tag_align.py arguments')
    ap.add_argument('--align-pos-tol', type=float, default=None, help='tag_align --pos-tol (m)')
    ap.add_argument('--align-yaw-tol-deg', type=float, default=None, help='tag_align --yaw-tol-deg')
    ap.add_argument('--out', default=None, help='JSON lines file')
    ap.add_argument('--only', default='', help='comma list of trial numbers to run; others only consume random draws '
                    '(same starts/approaches as a full run) / 지정 회차만 실행, 나머지는 난수만 소비')
    ap.add_argument('--start-clearance', type=float, default=0.03,
                    help='redraw a start whose footprint + this margin (m) overlaps the map; <0 disables '
                         '(2026-12-20: run C trial 10 started on a wall corner) / 출발점 발자국-지도 겹침 시 다시 뽑기')
    ap.add_argument('--map', default=str(ROOT / 'maps/lap2_20261005.yaml'), help='map yaml for --start-clearance')
    ap.add_argument('--repeat', type=int, default=1, help='run each selected trial this many times (same poses) / 같은 회차 반복')
    ap.add_argument('--trace-period', type=float, default=0.5, help='true-pose sample period during a trial (s)')
    args = ap.parse_args()

    # TERM (sim_avoid_run cleanup, outer timeout) -> SystemExit so the finally block stops the detector.
    # 한글: TERM을 받으면 finally에서 검출기를 끄도록 SystemExit으로 바꾼다(새 세션이라 그룹 정리에 안 걸림).
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    rng = random.Random(args.seed)
    only = {int(v) for v in args.only.split(',') if v.strip()}
    walls = occupied_points(args.map) if args.start_clearance >= 0 else []
    place = load_places(ROOT / 'src/jetrover_navigation/config/tag_places.yaml')[args.place]
    tx, ty, tz, tyaw = args.tag
    truth = standoff_goal((tx, ty, tz), tag_R(tyaw), place['standoff_m'], place['lateral_m'])
    print(f'tag {place["tag_id"]} at ({tx}, {ty}, {tz}) normal {math.degrees(tyaw):.0f} deg -> true goal '
          f'({truth[0]:.3f}, {truth[1]:.3f}, {math.degrees(truth[2]):.1f} deg)', flush=True)
    spawn(place['tag_id'], place['tag_size_m'], tx, ty, tz, tyaw)
    det = subprocess.Popen(['ros2', 'run', 'jetrover_perception', 'apriltag_detector.py', '--ros-args',
                            '-p', 'use_sim_time:=true', '-p', f'tag_size_m:={place["tag_size_m"]}'],
                           stdout=open(os.environ.get('LOGDIR', '/tmp') + '/tag_detector.log', 'w'),
                           stderr=subprocess.STDOUT, start_new_session=True)
    rows = []
    out = open(args.out, 'a') if args.out else None
    try:
        time.sleep(5)
        for n in range(1, args.trials + 1):
            redraws = -1
            while True:
                redraws += 1
                sx = args.start[0] + rng.uniform(-args.start_spread, args.start_spread)
                sy = args.start[1] + rng.uniform(-args.start_spread, args.start_spread)
                syaw = args.start[2] + math.radians(rng.uniform(-30, 30))
                if args.start_clearance < 0 or footprint_clear(sx, sy, syaw, walls, args.start_clearance):
                    break
            ax, ay, ayaw = place['approach']
            appr = (ax + rng.uniform(-args.approach_spread, args.approach_spread),
                    ay + rng.uniform(-args.approach_spread, args.approach_spread),
                    ayaw + math.radians(rng.uniform(-args.approach_yaw_spread_deg, args.approach_yaw_spread_deg)))
            if only and n not in only:
                continue
            for rep in range(args.repeat):
                set_pose('jetrover', sx, sy, 0.01, syaw)
                time.sleep(2)
                if args.amcl:
                    set_initial_pose(sx, sy, syaw)
                    time.sleep(2)
                clear_costmaps()
                time.sleep(3)
                t0 = time.time()
                # Files, not pipes: a full pipe would block tag_align while we only poll. / 파이프가 차서 멈추지 않게 파일로
                out_f, err_f = tempfile.TemporaryFile('w+'), tempfile.TemporaryFile('w+')
                p = subprocess.Popen([sys.executable, str(ROOT / 'src/jetrover_navigation/scripts/tag_align.py'),
                                    '--place', args.place, '--sim', '--approach', ','.join(f'{v:.4f}' for v in appr),
                                    *args.align_args.split(),
                                    *([] if args.align_pos_tol is None else ['--pos-tol', str(args.align_pos_tol)]),
                                    *([] if args.align_yaw_tol_deg is None else ['--yaw-tol-deg', str(args.align_yaw_tol_deg)])],
                                     stdout=out_f, stderr=err_f, text=True)
                # Sample the true pose while tag_align runs (diagnoses stuck/turned robots). / 실행 중 실제 자세 기록
                trace = []
                while p.poll() is None and time.time() - t0 < 900:
                    try:
                        tx_, ty_, _, tyaw_ = model_pose('jetrover')
                        trace.append([round(time.time() - t0, 1), round(tx_, 3), round(ty_, 3), round(math.degrees(tyaw_), 1)])
                    except (subprocess.SubprocessError, ValueError):
                        pass
                    time.sleep(args.trace_period)
                if p.poll() is None:
                    p.kill()
                p.wait()
                out_f.seek(0)
                err_f.seek(0)
                stdout, stderr = out_f.read(), err_f.read()
                out_f.close()
                err_f.close()
                res = {}
                for line in stdout.splitlines():
                    if line.startswith('TAG_ALIGN '):
                        res = json.loads(line[len('TAG_ALIGN '):])
                time.sleep(1.0)
                x, y, _, yaw = model_pose('jetrover')
                ex, ey, eyaw = goal_error((x, y, yaw), truth)
                row = {'trial': n, 'repeat': rep + 1, 'start': [round(sx, 3), round(sy, 3), round(math.degrees(syaw), 1)],
                       'approach': [round(appr[0], 3), round(appr[1], 3), round(math.degrees(appr[2]), 1)],
                       'start_redraws': redraws,
                       'success': bool(res.get('success')), 'reason': res.get('reason', 'NO_RESULT'), 'detail': res.get('detail', ''),
                       'approaches': res.get('iterations'), 'wall_s': round(time.time() - t0, 1),
                       'true_err': {'forward_cm': round(ex * 100, 2), 'left_cm': round(ey * 100, 2),
                                    'dist_cm': round(math.hypot(ex, ey) * 100, 2),
                                    'yaw_deg': round(math.degrees(eyaw), 2)},
                       'tag_residual': res.get('residual'), 'tag_spread': res.get('tag_spread')}
                if not row['success']:
                    row['trace'] = trace  # only failures, to keep the file small / 실패 회차만 저장
                row['pass'] = row['success'] and row['true_err']['dist_cm'] <= 2.0 and abs(row['true_err']['yaw_deg']) <= 2.0
                rows.append(row)
                print('TAG_TRIAL ' + json.dumps(row), flush=True)
                if out:
                    out.write(json.dumps(row) + '\n')
                    out.flush()
                if not res:
                    print(stdout[-1500:], stderr[-1500:], flush=True)
    finally:
        try:
            os.killpg(det.pid, signal.SIGTERM)  # SIGINT is ignored when started from a background shell / 백그라운드 셸에서 띄우면 SIGINT 무시됨
        except ProcessLookupError:
            pass
    d = [r['true_err']['dist_cm'] for r in rows]
    a = [abs(r['true_err']['yaw_deg']) for r in rows]
    summary = {'trials': len(rows), 'pass': sum(r['pass'] for r in rows),
               'aligned': sum(r['success'] for r in rows),
               'dist_cm_max': max(d) if d else None, 'dist_cm_mean': round(float(np.mean(d)), 2) if d else None,
               'yaw_deg_max': max(a) if a else None, 'yaw_deg_mean': round(float(np.mean(a)), 2) if a else None}
    print('TAG_SUMMARY ' + json.dumps(summary), flush=True)
    return 0 if rows and summary['pass'] == len(rows) else 1


if __name__ == '__main__':
    sys.exit(main())
