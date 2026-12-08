#!/usr/bin/env python3
# 한글: MoveIt Servo 축별 시험(S2, prd/moveit-servo-test-plan.md). 한 축(x·y·z·pitch)만 일정 속도로 N초(시뮬 시간)
#       명령한 뒤 끝점 이동·다른 축 이탈·숙임 변화·Servo 상태 코드를 잰다. Gazebo 전용 — 팔이 움직인다.
"""MoveIt Servo single-axis trial (S2). Gazebo only -- THE (SIM) ARM MOVES.

  python3 tools/manipulation/servo_axis_trial.py --axis x --speed 0.03 --seconds 3 [--repeat 3] [--json out.jsonl]

Needs Gazebo (arm_mode:=moveit) and `ros2 launch jetrover_manipulation servo.launch.py`. Sends
/servo_cartesian_bridge/cmd (troubleshooting/066), commands one task axis (x/y/z in base_link, or tool pitch) for --seconds of
SIM time, then zero, and reports the end-effector displacement (TF base_link -> end_effector_link):
commanded-axis ratio to speed*seconds, off-axis drift and the servo status codes seen.
"""
import argparse
import json
import math
from pathlib import Path
import sys
import time

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from servo_common import quat_to_matrix, task_twist, tool_pitch  # noqa: E402

AXES = {'x': 0, 'y': 1, 'z': 2, 'pitch': 3}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument('--axis', choices=AXES, required=True)
    ap.add_argument('--speed', type=float, required=True, help='m/s, or rad/s for pitch (sign = direction)')
    ap.add_argument('--seconds', type=float, default=3.0, help='sim seconds of motion')
    ap.add_argument('--repeat', type=int, default=1)
    ap.add_argument('--servo', default='/servo_node')
    ap.add_argument('--json', default=None, help='append one JSON line per run')
    # Start away from joint limits: the home pose has joint3 1.663, at the limit (troubleshooting/066).
    # 한글: 관절 한계에서 먼 자세에서 시작(홈 자세 joint3 1.663은 한계에 붙어 있다).
    ap.add_argument('--start-joints', type=float, nargs=5, default=None, metavar='Q',
                    help='joint1..5 to reach first (one 4 s trajectory to arm_controller), e.g. 0 -0.4 1.3 1.2 0')
    # Per-direction start poses (2026-12-09, user decision): no single pose of this 5-joint arm keeps all 8 directions
    # inside the joint position/velocity limits for 3 s, so each direction gets its own start pose and every run goes
    # back to it. 한글: 방향별 시작 자세(사용자 결정) — 매 회차 같은 방향, 시작 자세로 되돌아간 뒤 시작.
    ap.add_argument('--same-direction', action='store_true',
                    help='every run in the same direction, returning to --start-joints before each run')
    args = ap.parse_args()

    import rclpy
    from rclpy.parameter import Parameter
    from geometry_msgs.msg import TwistStamped
    from builtin_interfaces.msg import Duration
    from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint
    from moveit_msgs.msg import ServoStatus
    from sensor_msgs.msg import JointState
    import tf2_ros

    rclpy.init()
    node = rclpy.create_node('servo_axis_trial', parameter_overrides=[Parameter('use_sim_time', value=True)])
    buf = tf2_ros.Buffer()
    tf2_ros.TransformListener(buf, node)
    joints, codes = {}, []
    node.create_subscription(JointState, '/joint_states', lambda m: joints.update(zip(m.name, m.position)), 10)
    node.create_subscription(ServoStatus, args.servo + '/status', lambda m: codes.append(m.code), 10)
    pub = node.create_publisher(TwistStamped, '/servo_cartesian_bridge/cmd', 10)
    arm = node.create_publisher(JointTrajectory, '/arm_controller/joint_trajectory', 10)

    def spin_for(sim_s):
        end = node.get_clock().now().nanoseconds + int(sim_s * 1e9)
        while node.get_clock().now().nanoseconds < end:
            rclpy.spin_once(node, timeout_sec=0.01)

    def ee_pose():
        t = buf.lookup_transform('base_link', 'end_effector_link', rclpy.time.Time()).transform
        r = quat_to_matrix(t.rotation.x, t.rotation.y, t.rotation.z, t.rotation.w)
        return np.array([t.translation.x, t.translation.y, t.translation.z]), tool_pitch(r)

    def send(lin, ang):
        msg = TwistStamped()
        msg.header.stamp = node.get_clock().now().to_msg()
        msg.header.frame_id = 'base_link'
        msg.twist.linear.x, msg.twist.linear.y, msg.twist.linear.z = (float(v) for v in lin)
        msg.twist.angular.x, msg.twist.angular.y, msg.twist.angular.z = (float(v) for v in ang)
        pub.publish(msg)

    # Wait for the cartesian bridge (servo.launch.py) to listen. / 변환 노드가 구독할 때까지 대기.
    t_wait = time.time()
    while pub.get_subscription_count() == 0 and time.time() - t_wait < 10:
        rclpy.spin_once(node, timeout_sec=0.1)
    if pub.get_subscription_count() == 0:
        sys.exit('no /servo_cartesian_bridge/cmd subscriber (servo.launch.py running?)')
    start = time.time()
    while ('joint1' not in joints or not buf.can_transform('base_link', 'end_effector_link', rclpy.time.Time())) \
            and time.time() - start < 10:
        rclpy.spin_once(node, timeout_sec=0.1)

    names = ['joint1', 'joint2', 'joint3', 'joint4', 'joint5']

    def go_start():
        # Joint-space P control through Servo (limits/collisions still checked). / Servo 관절 조그로 시작 자세까지.
        # One trajectory point straight to the Gazebo arm controller (4 s). Driving there through Servo joint
        # jog with a P loop overshot (joint3 ended at -1.56 instead of 1.3, 2026-11-30): Servo integrates its own
        # state. 한글: Gazebo 팔 컨트롤러에 궤적 한 점(4 s). Servo 관절 조그 P 제어는 크게 지나쳤다.
        # Check arrival and resend: one run (2026-12-09) silently stayed at home (controller not ready yet) and
        # its z commands hit the joint4 limit. 한글: 도착 확인 후 재전송 — 한 회차가 홈 자세에 남아 joint4 한계에 걸렸다.
        for attempt in range(3):
            traj = JointTrajectory(joint_names=names)
            traj.points = [JointTrajectoryPoint(positions=[float(v) for v in args.start_joints],
                                                time_from_start=Duration(sec=4))]
            arm.publish(traj)
            spin_for(6.0)
            spin_for(1.0)
            err = max(abs(joints[n] - v) for n, v in zip(names, args.start_joints))
            print('start joints', {n: round(joints[n], 3) for n in names}, f'max error {err:.3f}', file=sys.stderr)
            if err < 0.03:
                break
        else:
            sys.exit('start pose not reached (arm_controller?)')

    if args.start_joints:
        go_start()

    idx = AXES[args.axis]
    task = np.zeros(4)
    task[idx] = args.speed
    for run in range(args.repeat):
        if args.same_direction and args.start_joints and run > 0:
            go_start()
        spin_for(0.5)
        p0, pitch0 = ee_pose()
        j1 = joints['joint1']
        codes.clear()
        end = node.get_clock().now().nanoseconds + int(args.seconds * 1e9)
        while node.get_clock().now().nanoseconds < end:
            send(*task_twist(task[:3], task[3], j1))
            spin_for(0.02)
        stop_t = node.get_clock().now().nanoseconds
        moving = True
        last = ee_pose()[0]
        stop_after = None
        # Zero commands until the tip stops (< 1 mm per 0.1 s) or 3 s. / 멈출 때까지 0 명령.
        while moving and node.get_clock().now().nanoseconds - stop_t < 3e9:
            send([0, 0, 0], [0, 0, 0])
            spin_for(0.1)
            now = ee_pose()[0]
            if np.linalg.norm(now - last) < 0.001:
                moving = False
                stop_after = (node.get_clock().now().nanoseconds - stop_t) / 1e9
            last = now
        p1, pitch1 = ee_pose()
        d = p1 - p0
        expected = task[idx] * args.seconds      # signed: even runs go back / 부호 포함(짝수 회차는 되돌아감)
        if idx < 3:
            along = float(d[idx])
            off = float(np.linalg.norm(np.delete(d, idx)))
        else:
            along = pitch1 - pitch0
            off = float(np.linalg.norm(d))
        row = {'axis': args.axis, 'speed': float(task[idx]), 'seconds': args.seconds, 'run': run + 1,
               'expected': round(expected, 4), 'along': round(along, 4),
               'ratio': round(along / expected, 3) if expected else None,
               'off_axis_m': round(off, 4), 'pitch_change_deg': round(math.degrees(pitch1 - pitch0), 2),
               'stop_after_s': stop_after, 'status_codes': sorted(set(codes)),
               'delta_xyz': [round(float(v), 4) for v in d], 'start_xyz': [round(v, 3) for v in p0],
               'start_pitch_deg': round(math.degrees(pitch0), 1)}
        print(json.dumps(row))
        if args.json:
            with open(args.json, 'a') as f:
                f.write(json.dumps(row) + '\n')
        if not args.same_direction:
            task = -task if args.repeat > 1 else task   # come back on the next run / 다음 회차는 반대로
    node.destroy_node()
    rclpy.try_shutdown()
    return 0


if __name__ == '__main__':
    sys.exit(main())
