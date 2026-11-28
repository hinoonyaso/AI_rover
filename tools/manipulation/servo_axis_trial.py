#!/usr/bin/env python3
# 한글: MoveIt Servo 축별 시험(S2, prd/moveit-servo-test-plan.md). 한 축(x·y·z·pitch)만 일정 속도로 N초(시뮬 시간)
#       명령한 뒤 끝점 이동·다른 축 이탈·숙임 변화·Servo 상태 코드를 잰다. Gazebo 전용 — 팔이 움직인다.
"""MoveIt Servo single-axis trial (S2). Gazebo only -- THE (SIM) ARM MOVES.

  python3 tools/manipulation/servo_axis_trial.py --axis x --speed 0.03 --seconds 3 [--repeat 3] [--json out.jsonl]

Needs Gazebo (arm_mode:=moveit) and `ros2 launch jetrover_manipulation servo.launch.py`. Switches
the servo to twist mode, commands one task axis (x/y/z in base_link, or tool pitch) for --seconds of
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
    args = ap.parse_args()

    import rclpy
    from rclpy.parameter import Parameter
    from geometry_msgs.msg import TwistStamped
    from moveit_msgs.msg import ServoStatus
    from moveit_msgs.srv import ServoCommandType
    from sensor_msgs.msg import JointState
    import tf2_ros

    rclpy.init()
    node = rclpy.create_node('servo_axis_trial', parameter_overrides=[Parameter('use_sim_time', value=True)])
    buf = tf2_ros.Buffer()
    tf2_ros.TransformListener(buf, node)
    joints, codes = {}, []
    node.create_subscription(JointState, '/joint_states', lambda m: joints.update(zip(m.name, m.position)), 10)
    node.create_subscription(ServoStatus, args.servo + '/status', lambda m: codes.append(m.code), 10)
    pub = node.create_publisher(TwistStamped, args.servo + '/delta_twist_cmds', 10)
    switch = node.create_client(ServoCommandType, args.servo + '/switch_command_type')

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

    if not switch.wait_for_service(timeout_sec=10.0):
        sys.exit(f'no {args.servo}/switch_command_type (servo.launch.py running?)')
    fut = switch.call_async(ServoCommandType.Request(command_type=ServoCommandType.Request.TWIST))
    rclpy.spin_until_future_complete(node, fut, timeout_sec=5.0)
    if not fut.result() or not fut.result().success:
        sys.exit('could not switch the servo to twist mode')
    start = time.time()
    while ('joint1' not in joints or not buf.can_transform('base_link', 'end_effector_link', rclpy.time.Time())) \
            and time.time() - start < 10:
        rclpy.spin_once(node, timeout_sec=0.1)

    idx = AXES[args.axis]
    task = np.zeros(4)
    task[idx] = args.speed
    for run in range(args.repeat):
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
        expected = args.speed * args.seconds
        if idx < 3:
            along = float(d[idx])
            off = float(np.linalg.norm(np.delete(d, idx)))
        else:
            along = pitch1 - pitch0
            off = float(np.linalg.norm(d))
        row = {'axis': args.axis, 'speed': args.speed, 'seconds': args.seconds, 'run': run + 1,
               'expected': round(expected, 4), 'along': round(along, 4),
               'ratio': round(along / expected, 3) if expected else None,
               'off_axis_m': round(off, 4), 'pitch_change_deg': round(math.degrees(pitch1 - pitch0), 2),
               'stop_after_s': stop_after, 'status_codes': sorted(set(codes)),
               'start_xyz': [round(v, 3) for v in p0], 'start_pitch_deg': round(math.degrees(pitch0), 1)}
        print(json.dumps(row))
        if args.json:
            with open(args.json, 'a') as f:
                f.write(json.dumps(row) + '\n')
        task = -task if args.repeat > 1 else task   # come back on the next run / 다음 회차는 반대로
    node.destroy_node()
    rclpy.try_shutdown()
    return 0


if __name__ == '__main__':
    sys.exit(main())
