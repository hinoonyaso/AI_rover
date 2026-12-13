#!/usr/bin/env python3
# 한글: S3 키보드 노드 Gazebo 시험(prd/moveit-servo-test-plan.md S3). servo_keyboard.py를 가상 터미널(pty)로 띄우고
#       사람이 키를 누르고 있는 것처럼(첫 입력 → 0.5 s 뒤 33 ms 간격 자동 반복) 키를 넣은 뒤 놓는다. 키를 놓은 뒤
#       0 명령까지·끝점 정지까지 시간(벽시계), 명령 최대 속도(상한 확인), 끝점이 키 방향으로 움직였는지를 잰다.
#       Gazebo 전용 — 시뮬레이션 팔이 움직인다.
"""Keyboard teleop trial in Gazebo (S3). THE (SIM) ARM MOVES.

  TRIAL_CMD="python3 tools/manipulation/servo_keyboard_trial.py --json out.jsonl" bash tools/sim/servo_trial_run.sh

Starts `servo_keyboard.py` on a pseudo terminal, goes to a per-key start pose (the S2 per-direction poses), holds a key
like a person would (press, 0.5 s auto-repeat delay, repeats every 33 ms) for --hold seconds, releases, and measures
(wall clock): release -> last non-zero command; release -> slow (tip speed, or pitch rate, < 10 % of the command:
the S3 criterion) and -> still (every joint < 0.01 rad/s) in sim time (still also in wall time), the real-time
factor while the key was held, the largest commanded speeds (caps 0.05 m/s / 0.3 rad/s) and the tip motion along
the key's axis.
"""
import argparse
import json
import math
import os
from pathlib import Path
import pty
import subprocess
import sys
import time

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from servo_common import quat_to_matrix, servo_slow_time, tool_pitch  # noqa: E402

# key -> (axis index, sign, scale-down presses, start joints j1..j5) — start poses from S2 (2026-12-09)
# 한글: 키 → (축, 부호, 속도 배율 낮춤 횟수, 시작 관절). z+·숙임+는 S2처럼 느리게(배율 0.75 / 0.5).
KEYS = {
    'w': (0, 1, 0, (0, -0.7, 1.3, 1.0, 0)),
    's': (0, -1, 0, (0, -0.4, 1.2, 0.8, 0)),
    'a': (1, 1, 0, (0, -0.3, 1.0, 1.0, 0)),
    'd': (1, -1, 0, (0, -0.2, 1.0, 0.9, 0)),
    'r': (2, 1, 1, (0, 0.4, 1.5, 0.4, 0)),
    'f': (2, -1, 0, (0, 0.5, 1.3, 0.8, 0)),
    't': (3, 1, 2, (0, 0.1, 1.4, -0.4, 0)),
    'g': (3, -1, 0, (0, 0.2, 1.3, -0.4, 0)),
}
NAMES = ['joint1', 'joint2', 'joint3', 'joint4', 'joint5']


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument('--keys', default='wsadrftg')
    ap.add_argument('--hold', type=float, default=2.0, help='wall seconds the key is held')
    ap.add_argument('--repeat', type=int, default=3)
    ap.add_argument('--tap', action='store_true', help='also one single press (no auto-repeat) per key')
    ap.add_argument('--json', default=None)
    args = ap.parse_args()

    import rclpy
    from builtin_interfaces.msg import Duration
    from geometry_msgs.msg import TwistStamped
    from rclpy.parameter import Parameter
    from sensor_msgs.msg import JointState
    import tf2_ros
    from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint

    rclpy.init()
    node = rclpy.create_node('servo_keyboard_trial', parameter_overrides=[Parameter('use_sim_time', value=True)])
    buf = tf2_ros.Buffer()
    tf2_ros.TransformListener(buf, node)
    joints, cmds = {}, []
    node.create_subscription(JointState, '/joint_states', lambda m: joints.update(zip(m.name, m.position)), 10)

    def cmd_cb(m):
        lin = math.sqrt(m.twist.linear.x ** 2 + m.twist.linear.y ** 2 + m.twist.linear.z ** 2)
        ang = math.sqrt(m.twist.angular.x ** 2 + m.twist.angular.y ** 2 + m.twist.angular.z ** 2)
        cmds.append((time.time(), lin, ang))
    node.create_subscription(TwistStamped, '/servo_cartesian_bridge/cmd', cmd_cb, 50)
    servo_out = []   # (sim time, max |joint velocity| Servo commands) — S3 stop criterion / Servo 출력 속도
    node.create_subscription(JointTrajectory, '/arm_controller/joint_trajectory',
                             lambda m: servo_out.append((node.get_clock().now().nanoseconds / 1e9,
                                                         max((abs(v) for v in m.points[0].velocities), default=0.0)
                                                         if m.points else 0.0)), 50)
    arm = node.create_publisher(JointTrajectory, '/arm_controller/joint_trajectory', 10)

    def spin_wall(s):
        end = time.time() + s
        while time.time() < end:
            rclpy.spin_once(node, timeout_sec=0.005)

    def ee_pose():
        t = buf.lookup_transform('base_link', 'end_effector_link', rclpy.time.Time()).transform
        r = quat_to_matrix(t.rotation.x, t.rotation.y, t.rotation.z, t.rotation.w)
        return np.array([t.translation.x, t.translation.y, t.translation.z]), tool_pitch(r)

    def go_start(q):
        for _ in range(3):
            traj = JointTrajectory(joint_names=NAMES)
            traj.points = [JointTrajectoryPoint(positions=[float(v) for v in q], time_from_start=Duration(sec=4))]
            arm.publish(traj)
            spin_wall(7.0)
            if max(abs(joints[n] - v) for n, v in zip(NAMES, q)) < 0.03:
                return
        sys.exit('start pose not reached (arm_controller?)')

    start = time.time()
    while ('joint1' not in joints or not buf.can_transform('base_link', 'end_effector_link', rclpy.time.Time())) \
            and time.time() - start < 15:
        rclpy.spin_once(node, timeout_sec=0.1)

    # 키보드 노드를 가상 터미널에서 / keyboard node on a pseudo terminal (it refuses a non-tty stdin)
    master, slave = pty.openpty()
    kb = subprocess.Popen(['ros2', 'run', 'jetrover_manipulation', 'servo_keyboard.py'], stdin=slave,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    os.close(slave)
    spin_wall(3.0)
    if kb.poll() is not None:
        sys.exit(f'servo_keyboard.py exited ({kb.returncode})')

    def key(c):
        os.write(master, c.encode())

    def sim_now():
        return node.get_clock().now().nanoseconds * 1e-9

    def spin_sim(sim_s):
        end = sim_now() + sim_s
        while sim_now() < end:
            rclpy.spin_once(node, timeout_sec=0.005)

    def wait_stopped(t_from, sim_from, axis, cmd_speed):
        # Two stop times after release, sampled every 0.05 SIM s (user decision 2026-12-13: S3 is judged by "slow"):
        #   slow  = tip speed (or pitch rate for t/g) < 10 % of the commanded speed -- looks stopped to the operator
        #   still = every arm joint < 0.01 rad/s (strict; the smoothing filter tail takes ~0.8 s)
        # 한글: 놓은 뒤 정지 시각 둘(시뮬 0.05 s 간격). slow = 끝점 속도(숙임 키는 숙임 속도)가 명령의 10 % 미만
        #       (S3 판정 기준, 사용자 결정 2026-12-13), still = 모든 관절 0.01 rad/s 미만(엄격, 참고용).
        dt = 0.05
        last_q = [joints[n] for n in NAMES]
        last_p, last_pitch = ee_pose()
        s_slow = None
        while time.time() - t_from < 8.0:
            spin_sim(dt)
            q = [joints[n] for n in NAMES]
            p, pitch = ee_pose()
            speed = abs(pitch - last_pitch) / dt if axis == 3 else float(np.linalg.norm(p - last_p)) / dt
            if s_slow is None and speed < 0.1 * cmd_speed:
                s_slow = sim_now() - sim_from
            if max(abs(a - b) for a, b in zip(q, last_q)) < 0.01 * dt:
                return time.time() - t_from, sim_now() - sim_from, s_slow
            last_q, last_p, last_pitch = q, p, pitch
        return None, None, s_slow

    try:
        for k in args.keys:
            axis, sign, slow, q = KEYS[k]
            modes = ['hold'] * args.repeat + (['tap'] if args.tap else [])
            for run, mode in enumerate(modes, 1):
                go_start(q)
                for _ in range(3):
                    key(']')                       # scale back to 1.0 / 배율 1.0으로
                for _ in range(slow):
                    key('[')
                spin_wall(0.5)
                p0, pitch0 = ee_pose()
                cmds.clear()
                t0, s0 = time.time(), sim_now()
                key(k)
                if mode == 'hold':
                    spin_wall(0.5)                 # auto-repeat delay / 자동 반복 시작 전
                    while time.time() - t0 < args.hold:
                        key(k)
                        spin_wall(0.033)
                t_rel, s_rel = time.time(), sim_now()   # last key event = release / 마지막 키 = 놓음
                cmd_speed = max((c[2] if axis == 3 else c[1] for c in cmds), default=0.0)
                t_stop, s_stop, s_slow = wait_stopped(t_rel, s_rel, axis, cmd_speed)
                spin_wall(0.5)
                p1, pitch1 = ee_pose()
                moving = [c for c in cmds if c[1] > 1e-9 or c[2] > 1e-9]
                last_cmd = (moving[-1][0] - t_rel) if moving else None
                d = p1 - p0
                along = float(d[axis]) if axis < 3 else pitch1 - pitch0
                off = float(np.linalg.norm(np.delete(d, axis))) if axis < 3 else float(np.linalg.norm(d))
                row = {'key': k, 'mode': mode, 'run': run, 'held_s': round(t_rel - t0, 2),
                       'release_to_zero_cmd_s': None if last_cmd is None else round(last_cmd, 3),
                       'release_to_stop_s': None if t_stop is None else round(t_stop, 2),
                       'release_to_stop_sim_s': None if s_stop is None else round(s_stop, 2),
                       'release_to_slow_sim_s': None if s_slow is None else round(s_slow, 2),
                       # S3 criterion since 2026-12-14 (user decision): Servo's commanded joint speed < 10 % /
                       # 한글: S3 판정(사용자 결정) — Servo 출력 관절 속도가 10 % 미만이 되기까지(시뮬 시간)
                       'release_to_servo_slow_sim_s': (None if servo_slow_time(servo_out, s_rel) is None
                                                       else round(servo_slow_time(servo_out, s_rel), 3)),
                       'rtf_hold': round((s_rel - s0) / max(t_rel - t0, 1e-3), 2) if mode == 'hold' else None,
                       'max_lin_cmd': round(max((c[1] for c in cmds), default=0.0), 4),
                       'max_ang_cmd': round(max((c[2] for c in cmds), default=0.0), 4),
                       'along': round(along, 4), 'direction_ok': bool(along * sign > 0),
                       'off_axis_m': round(off, 4)}
                print(json.dumps(row), flush=True)
                if args.json:
                    with open(args.json, 'a') as f:
                        f.write(json.dumps(row) + '\n')
    finally:
        key(' ')
        key('q')
        try:
            kb.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(kb.pid, 2)
        os.close(master)
        node.destroy_node()
        rclpy.try_shutdown()
    return 0


if __name__ == '__main__':
    sys.exit(main())
