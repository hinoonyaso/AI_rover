#!/usr/bin/env python3
# 한글: Gazebo(호스트)에서 큐브 3D 인식의 반복 정밀도와 정답 대비 오차를 잰다(체크리스트 13).
#       팔을 관찰 자세(look_floor)로 두고, 빨간 큐브를 지정한 자리(로봇 기준 x, y, yaw)에 차례로 놓은 뒤
#       cubes/red_pose를 자리마다 N개 모아 Gazebo 모델 자세(정답)와 비교한다. 팔이 움직인다(시뮬레이션만).
#       gazebo + move_group(mode:=real) + cube_detector.py가 떠 있어야 한다 — tools/sim/cube_repeat.sh가 띄운다.
"""Repeatability and ground-truth error of the cube 3D detection in Gazebo (checklist 13). Simulation only.

Moves the simulated arm to look_floor, puts the red cube (gz model object_1) at each spot given in the robot
frame, collects N cubes/red_pose samples per spot and compares them with the Gazebo model poses (truth: the
centre of the cube's top face in base_footprint, yaw folded to [-45, 45) deg because a cube repeats every 90 deg).
Prints one JSON line per spot (CUBE_SPOT ...) and a summary (CUBE_SUMMARY ...).

  python3 tools/sim/cube_repeatability.py [--spots "x,y,yawdeg;..."] [--samples 20] [--out FILE.json]
"""
import argparse
import json
import math
import os
import re
import subprocess
import sys
import time
import types

import numpy as np
from geometry_msgs.msg import PoseStamped

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'manipulation'))
import moveit_t7 as T  # noqa: E402

CUBE_HALF = 0.015                                  # object_1 is a 3 cm cube / 3 cm 큐브
DEFAULT_SPOTS = '0.27,0.12,0;0.25,-0.05,20;0.32,0.03,-30'
FLOAT3 = re.compile(r'\[\s*(-?[\d.eE+-]+)\s+(-?[\d.eE+-]+)\s+(-?[\d.eE+-]+)\s*\]')


def parse_gz_pose(text):
    """((x, y, z), (roll, pitch, yaw)) from `gz model -m NAME -p` output. 한글: gz 모델 자세 출력 해석."""
    rows = [tuple(float(v) for v in m.groups()) for m in FLOAT3.finditer(text.split('Pose', 1)[-1])]
    if len(rows) < 2:
        raise ValueError(f'no pose in: {text[-200:]!r}')
    return rows[0], rows[1]


def fold_yaw(a):
    """Angle folded to [-pi/4, pi/4) (a square looks the same every 90 deg). 한글: 90° 주기로 접기."""
    return (a + math.pi / 4) % (math.pi / 2) - math.pi / 4


def world_from_robot(robot_xyz_yaw, x, y):
    """World xy of a point given in the robot frame. 한글: 로봇 기준 점의 월드 좌표."""
    rx, ry, ryaw = robot_xyz_yaw
    c, s = math.cos(ryaw), math.sin(ryaw)
    return rx + c * x - s * y, ry + s * x + c * y


def robot_from_world(robot_xyz_yaw, wx, wy):
    """Robot-frame xy of a world point. 한글: 월드 점의 로봇 기준 좌표."""
    rx, ry, ryaw = robot_xyz_yaw
    c, s = math.cos(ryaw), math.sin(ryaw)
    dx, dy = wx - rx, wy - ry
    return c * dx + s * dy, -s * dx + c * dy


def summarise(samples, truth):
    """Error statistics of pose samples [(x, y, z, yaw)] against truth (x, y, z, yaw) in metres / degrees.
    한글: 샘플들의 정답 대비 평균 오차(치우침)·표준편차·최대 오차."""
    a = np.asarray(samples, float)
    t = np.asarray(truth, float)
    err = a[:, :3] - t[:3]
    yaw_err = np.array([math.degrees(fold_yaw(y - t[3])) for y in a[:, 3]])
    planar = np.hypot(err[:, 0], err[:, 1])
    return {'n': len(a),
            'bias_mm': [round(float(v) * 1000, 1) for v in err.mean(axis=0)],
            'std_mm': [round(float(v) * 1000, 2) for v in err.std(axis=0)],
            'xy_err_mean_mm': round(float(planar.mean()) * 1000, 1),
            'xy_err_max_mm': round(float(planar.max()) * 1000, 1),
            'yaw_bias_deg': round(float(yaw_err.mean()), 2), 'yaw_std_deg': round(float(yaw_err.std()), 2),
            'yaw_err_max_deg': round(float(np.abs(yaw_err).max()), 2)}


def gz(*args):
    return subprocess.run(['gz', *args], capture_output=True, text=True, timeout=10).stdout


def model_pose(name, tries=5):
    # The gz CLI sometimes answers empty under load (fetch F5 2026-12-20 stopped a 5-trial run) -> retry.
    # 한글: 부하가 크면 gz CLI가 가끔 빈 응답을 준다(F5 5회 시험이 중간에 멈춤) → 몇 번 다시 묻는다.
    for i in range(tries):
        try:
            (x, y, z), (_, _, yaw) = parse_gz_pose(gz('model', '-m', name, '-p'))
            return x, y, z, yaw
        except (ValueError, subprocess.TimeoutExpired):
            if i == tries - 1:
                raise
            time.sleep(1.0)


def set_pose(name, x, y, z, yaw=0.0):
    req = (f'name: "{name}", position: {{x: {x}, y: {y}, z: {z}}}, '
           f'orientation: {{x: 0, y: 0, z: {math.sin(yaw / 2)}, w: {math.cos(yaw / 2)}}}')
    subprocess.run(['gz', 'service', '-s', '/world/jetrover_room/set_pose', '--reqtype', 'gz.msgs.Pose',
                    '--reptype', 'gz.msgs.Boolean', '--timeout', '3000', '--req', req],
                   capture_output=True, timeout=10, check=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument('--spots', default=DEFAULT_SPOTS, help='robot-frame "x,y,yaw_deg;..." (m, deg)')
    ap.add_argument('--samples', type=int, default=20)
    ap.add_argument('--settle', type=float, default=2.0, help='seconds after moving the cube')
    ap.add_argument('--timeout', type=float, default=30.0, help='max seconds per spot')
    ap.add_argument('--out', default=None)
    args = ap.parse_args()
    spots = [tuple(float(v) for v in s.split(',')) for s in args.spots.split(';') if s.strip()]

    rig = T.Rig(types.SimpleNamespace(scale=0.3, tol=0.05, settle=1.5, temp_stop=None))
    if not rig.move.wait_for_server(timeout_sec=15):
        sys.exit('move_action not available')
    poses = []
    rig.n.create_subscription(PoseStamped, 'cubes/red_pose', lambda m: poses.append(m), 10)
    if not rig.go('look_floor', 'arm', T.named_states()['look_floor']):
        sys.exit('look_floor failed')
    rig.spin(2.0)
    rx, ry, _, ryaw = model_pose('jetrover')
    robot = (rx, ry, ryaw)

    results = []
    for sx, sy, syaw in spots:
        wx, wy = world_from_robot(robot, sx, sy)
        set_pose('object_1', wx, wy, CUBE_HALF, ryaw + math.radians(syaw))
        rig.spin(args.settle)
        cx, cy, cz, cyaw = model_pose('object_1')
        rx, ry, _, ryaw_now = model_pose('jetrover')                  # the robot may creep / 로봇 미끄럼 반영
        tx, ty = robot_from_world((rx, ry, ryaw_now), cx, cy)
        truth = (tx, ty, cz + CUBE_HALF, fold_yaw(cyaw - ryaw_now))
        poses.clear()
        t0 = time.monotonic()
        while len(poses) < args.samples and time.monotonic() - t0 < args.timeout:
            rig.spin(0.1)
        samples = []
        for m in poses[:args.samples]:
            q = m.pose.orientation
            samples.append((m.pose.position.x, m.pose.position.y, m.pose.position.z,
                            2 * math.atan2(q.z, q.w)))
        row = {'spot': [sx, sy, syaw], 'truth': [round(v, 4) for v in truth[:3]] + [round(math.degrees(truth[3]), 2)],
               'seconds': round(time.monotonic() - t0, 1)}
        row.update(summarise(samples, truth) if samples else {'n': 0})
        print('CUBE_SPOT ' + json.dumps(row), flush=True)
        results.append(row)

    ok = [r for r in results if r['n'] >= args.samples]
    summary = {'spots': len(results), 'complete': len(ok), 'samples_per_spot': args.samples,
               'worst_xy_err_max_mm': max((r['xy_err_max_mm'] for r in ok), default=None),
               'worst_std_mm': max((max(r['std_mm']) for r in ok), default=None),
               'worst_yaw_err_max_deg': max((r['yaw_err_max_deg'] for r in ok), default=None)}
    print('CUBE_SUMMARY ' + json.dumps(summary), flush=True)
    if args.out:
        with open(args.out, 'w') as f:
            json.dump({'summary': summary, 'spots': results}, f, indent=1)
    return 0 if len(ok) == len(results) else 1


if __name__ == '__main__':
    sys.exit(main())
