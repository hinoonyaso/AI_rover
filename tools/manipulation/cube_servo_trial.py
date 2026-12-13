#!/usr/bin/env python3
# 한글: 시각 서보 Gazebo 시험(S5, prd/moveit-servo-test-plan.md). 팔을 관찰 자세(look_floor)로 두고 빨간 큐브를
#       자리마다 놓은 뒤 cube_servo.py를 돌려 손끝이 큐브(Gazebo 정답) 위 0.12 m에 도착한 오차를 잰다. --occlude는
#       접근 중 큐브를 시야 밖으로 치우고 손끝이 멈추는 시간을 잰다. Gazebo 전용 — (시뮬) 팔이 움직인다.
"""Visual-servo trial in Gazebo (S5). Simulation only -- THE (SIM) ARM MOVES.

  python3 tools/manipulation/cube_servo_trial.py [--spots "x,y;..."] [--repeat 3] [--occlude | --pick] [--json out.jsonl]

Needs Gazebo (arm_mode:=moveit), servo.launch.py and cube_detector.py (tools/sim/servo_trial_run.sh with
EXTRA_CMD). Per run: arm to look_floor (one trajectory to arm_controller), red cube (object_1) to the spot
(robot frame), other cubes out of view, run cube_servo.py, then compare the fingertip (end_effector_link +
0.036 m along its z axis, base_footprint) with the truth: centre of the cube's top face + offset_z.
--occlude: once the servo is moving, move the cube 3 m away and time the tip slowing below 10 % of
max_speed (TF samples with distinct stamps, 0.1 s windows) from the moment the cube was moved.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'sim'))
from cube_repeatability import CUBE_HALF, model_pose, robot_from_world, set_pose, world_from_robot  # noqa: E402
from servo_common import quat_to_matrix, servo_slow_time  # noqa: E402


def set_pose_cmd(name, x, y, z):
    """Return the gz set_pose command line (run without blocking). / 막지 않고 돌릴 gz set_pose 명령."""
    req = f'name: "{name}", position: {{x: {x}, y: {y}, z: {z}}}, orientation: {{x: 0, y: 0, z: 0, w: 1}}'
    return ['gz', 'service', '-s', '/world/jetrover_room/set_pose', '--reqtype', 'gz.msgs.Pose',
            '--reptype', 'gz.msgs.Boolean', '--timeout', '3000', '--req', req]


NAMES = ['joint1', 'joint2', 'joint3', 'joint4', 'joint5']
LOOK_FLOOR = [0.0, -0.35, 1.6, 1.6, 0.0]       # SRDF group_state look_floor
TOOL_M = 0.036
OFFSET_Z = 0.16                                # cube_servo.py default (2026-12-14)
MAX_SPEED = 0.03                               # cube_servo.py default


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument('--spots', default='0.27,0.12;0.18,0.05;0.18,-0.11', help='robot-frame "x,y;..." (m)')
    ap.add_argument('--repeat', type=int, default=3)
    ap.add_argument('--occlude', action='store_true')
    ap.add_argument('--servo-args', default='', help='extra -p name:=value for cube_servo.py')
    ap.add_argument('--pick', action='store_true',
                    help='S6: after arriving, run pick_detected.py red --from-here (needs move_group)')
    ap.add_argument('--json', default=None)
    args = ap.parse_args()
    spots = [tuple(float(v) for v in s.split(',')) for s in args.spots.split(';') if s.strip()]

    import rclpy
    from builtin_interfaces.msg import Duration
    from geometry_msgs.msg import PointStamped
    from rclpy.parameter import Parameter
    from sensor_msgs.msg import JointState
    import tf2_ros
    from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint

    rclpy.init()
    node = rclpy.create_node('cube_servo_trial', parameter_overrides=[Parameter('use_sim_time', value=True)])
    buf = tf2_ros.Buffer()
    tf2_ros.TransformListener(buf, node)
    joints = {}
    node.create_subscription(JointState, '/joint_states', lambda m: joints.update(zip(m.name, m.position)), 10)
    arm = node.create_publisher(JointTrajectory, '/arm_controller/joint_trajectory', 10)
    servo_out = []       # (sim time, max |joint velocity| Servo commands) / Servo 출력 관절 속도
    node.create_subscription(JointTrajectory, '/arm_controller/joint_trajectory',
                             lambda m: servo_out.append((now(), max((abs(v) for v in m.points[0].velocities),
                                                                    default=0.0) if m.points else 0.0)), 50)
    seen = []            # image stamps of red-cube detections / 빨간 큐브 검출의 이미지 시각
    node.create_subscription(PointStamped, 'cubes/red',
                             lambda m: seen.append(m.header.stamp.sec + m.header.stamp.nanosec * 1e-9), 10)

    def now():
        return node.get_clock().now().nanoseconds / 1e9

    def spin_for(sim_s):
        end = now() + sim_s
        while now() < end:
            rclpy.spin_once(node, timeout_sec=0.01)

    def tip(stamped=False):
        tf = buf.lookup_transform('base_footprint', 'end_effector_link', rclpy.time.Time())
        t, r = tf.transform.translation, tf.transform.rotation
        p = np.array([t.x, t.y, t.z]) + TOOL_M * quat_to_matrix(r.x, r.y, r.z, r.w)[:, 2]
        return (tf.header.stamp.sec + tf.header.stamp.nanosec * 1e-9, p) if stamped else p

    def go(q):
        for _ in range(3):
            traj = JointTrajectory(joint_names=NAMES)
            traj.points = [JointTrajectoryPoint(positions=[float(v) for v in q], time_from_start=Duration(sec=4))]
            arm.publish(traj)
            spin_for(7.0)
            if max(abs(joints[n] - v) for n, v in zip(NAMES, q)) < 0.03:
                return
        sys.exit('look_floor not reached')

    t_wait = time.time()
    while ('joint1' not in joints or not buf.can_transform('base_footprint', 'end_effector_link', rclpy.time.Time())) \
            and time.time() - t_wait < 20:
        rclpy.spin_once(node, timeout_sec=0.1)
    for name, x, y in (('object_2', 1.20, 0.20), ('object_3', 1.30, 0.20)):     # out of view / 시야 밖으로
        set_pose(name, x, y, CUBE_HALF)

    cmd = ['ros2', 'run', 'jetrover_manipulation', 'cube_servo.py', '--ros-args', '-p', 'use_sim_time:=true',
           '-p', 'colour:=red'] + sum((['-p', a] for a in args.servo_args.split()), [])
    for sx, sy in spots:
        for run in range(args.repeat):
            go(LOOK_FLOOR)
            rx, ry, _, ryaw = model_pose('jetrover')
            wx, wy = world_from_robot((rx, ry, ryaw), sx, sy)
            set_pose('object_1', wx, wy, CUBE_HALF)
            spin_for(2.0)
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            row = {'spot': [sx, sy], 'run': run + 1, 'occlude': args.occlude}
            t_start = time.time()
            if args.occlude:
                p0 = tip()
                while time.time() - t_start < 60 and np.linalg.norm(tip() - p0) < 0.03:
                    spin_for(0.05)                        # wait until it is clearly moving / 움직이기 시작
                # Move the cube while spinning: a blocking gz call left /clock unprocessed, so now() afterwards was
                # stale and the delay read too long (2026-12-14). The last frame that still saw the cube bounds the
                # removal from the other side. 한글: 옮기는 동안에도 spin(막으면 now()가 옛 값이라 지연이 길게
                # 잡힘). 큐브가 마지막으로 보인 프레임 시각을 반대쪽 경계로 함께 남긴다.
                t_before = now()
                mover = subprocess.Popen(set_pose_cmd('object_1', wx + 3.0, wy, CUBE_HALF),
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                while mover.poll() is None:
                    rclpy.spin_once(node, timeout_sec=0.01)
                t_occ = now()
                hist = [tip(stamped=True)]
                slow, profile = None, []
                while now() - t_occ < 3.0:
                    spin_for(0.02)
                    ts, p = tip(stamped=True)
                    if ts <= hist[-1][0]:
                        continue
                    hist.append((ts, p))
                    old = [h for h in hist if h[0] <= ts - 0.1]
                    if not old:
                        continue
                    speed = float(np.linalg.norm(p - old[-1][1]) / (ts - old[-1][0]))
                    profile.append((round(ts - t_occ, 3), round(speed, 4)))
                    if slow is None and speed < 0.1 * MAX_SPEED:
                        slow = round(ts - t_occ, 3)
                ss = servo_slow_time(servo_out, t_occ)
                last_seen = max((t for t in seen if t <= t_occ + 1.0), default=None)
                ss_seen = None if last_seen is None else servo_slow_time(servo_out, last_seen)
                row.update(set_pose_sim_s=round(t_occ - t_before, 3),
                           last_seen_before_s=None if last_seen is None else round(t_occ - last_seen, 3),
                           last_seen_to_servo_slow_s=None if ss_seen is None else round(ss_seen, 3))
                row.update(occluded_to_slow_s=slow, occluded_to_servo_slow_s=None if ss is None else round(ss, 3),
                           profile=profile[::3])
            # Keep spinning while the servo runs: blocking here left /tf and /joint_states queued and the final
            # pose read stale (2026-12-14). 한글: 기다리는 동안에도 spin(막으면 끝난 뒤 옛 TF·관절을 읽었다).
            while proc.poll() is None and time.time() - t_start < 120:
                spin_for(0.1)
            if proc.poll() is None:
                proc.kill()
            out, _ = proc.communicate(timeout=10)
            line = [ln for ln in out.splitlines() if ln.startswith('CUBE_SERVO ')]
            row['exit_code'] = proc.returncode
            row['servo'] = json.loads(line[-1][len('CUBE_SERVO '):]) if line else None
            row['wall_s'] = round(time.time() - t_start, 1)
            if not args.occlude:
                spin_for(1.0)
                cx, cy, cz, _ = model_pose('object_1')
                rx, ry, _, ryaw = model_pose('jetrover')
                tx, ty = robot_from_world((rx, ry, ryaw), cx, cy)
                goal = np.array([tx, ty, cz + CUBE_HALF + OFFSET_Z])
                p = tip()
                row.update(truth_goal=[round(v, 4) for v in goal], tip=[round(v, 4) for v in p],
                           err_m=round(float(np.linalg.norm(p - goal)), 4),
                           err_xyz_mm=[round(float(v) * 1000, 1) for v in p - goal],
                           joints=[round(joints[n], 3) for n in NAMES])
            if args.pick and row['exit_code'] == 0:
                # S6: hand over to the MoveIt pick from the servo's stop pose. 한글: 서보 정지 자세에서 집기로 넘김.
                pick = subprocess.Popen([sys.executable, str(HERE / 'pick_detected.py'), 'red', '--from-here'],
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                t_pick = time.time()
                while pick.poll() is None and time.time() - t_pick < 240:
                    spin_for(0.1)
                if pick.poll() is None:
                    pick.kill()
                pout, _ = pick.communicate(timeout=10)
                lines = [ln for ln in pout.splitlines() if ln.startswith(('PICKED', 'FAIL', '  '))]
                row.update(pick_exit=pick.returncode, pick_wall_s=round(time.time() - t_pick, 1), pick_log=lines)
                cx, cy, cz, _ = model_pose('object_1')
                row['cube_z_after'] = round(cz, 4)           # lifted cube is well above 0.015 / 들린 큐브 높이
            print(json.dumps(row), flush=True)
            if args.json:
                with open(args.json, 'a') as f:
                    f.write(json.dumps(row) + '\n')
    node.destroy_node()
    rclpy.try_shutdown()
    return 0


if __name__ == '__main__':
    sys.exit(main())
