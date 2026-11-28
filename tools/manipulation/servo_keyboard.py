#!/usr/bin/env python3
# 한글: 키보드로 팔 끝을 Cartesian 속도로 움직인다(S3, prd/moveit-servo.md). Gazebo 전용 — 팔이 움직인다.
#       w/s 앞뒤, a/d 좌우, r/f 위아래, q/e 숙이기/들기, 스페이스 정지, Ctrl-C 종료. 키를 떼면(반복 입력이 끊기면) 정지.
"""Keyboard Cartesian jog through MoveIt Servo (S3). Gazebo only -- THE (SIM) ARM MOVES.

  python3 tools/manipulation/servo_keyboard.py [--linear 0.03] [--pitch 0.2]

Keys: w/s forward/back, a/d left/right, r/f up/down (base_link), q/e tool pitch down/up,
space stop, Ctrl-C quit. A key is held by the terminal's auto-repeat; when repeats stop for
--hold seconds the command returns to zero (and the servo also stops on its own command timeout).
"""
import argparse
from pathlib import Path
import select
import sys
import termios
import time
import tty

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from servo_common import clamp_task, key_task, task_twist  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument('--linear', type=float, default=0.03, help='m/s per key (max 0.05)')
    ap.add_argument('--pitch', type=float, default=0.2, help='rad/s per key (max 0.3)')
    ap.add_argument('--hold', type=float, default=0.25, help='s a key stays active after its last repeat')
    ap.add_argument('--servo', default='/servo_node')
    args = ap.parse_args()

    import rclpy
    from rclpy.parameter import Parameter
    from geometry_msgs.msg import TwistStamped
    from moveit_msgs.srv import ServoCommandType
    from sensor_msgs.msg import JointState

    rclpy.init()
    node = rclpy.create_node('servo_keyboard', parameter_overrides=[Parameter('use_sim_time', value=True)])
    joints = {}
    node.create_subscription(JointState, '/joint_states', lambda m: joints.update(zip(m.name, m.position)), 10)
    pub = node.create_publisher(TwistStamped, args.servo + '/delta_twist_cmds', 10)
    switch = node.create_client(ServoCommandType, args.servo + '/switch_command_type')
    if not switch.wait_for_service(timeout_sec=10.0):
        sys.exit(f'no {args.servo}/switch_command_type (servo.launch.py running?)')
    fut = switch.call_async(ServoCommandType.Request(command_type=ServoCommandType.Request.TWIST))
    rclpy.spin_until_future_complete(node, fut, timeout_sec=5.0)
    print(__doc__.split('\n\n')[2])

    task, last_key = np.zeros(4), 0.0
    old = termios.tcgetattr(sys.stdin)
    try:
        tty.setcbreak(sys.stdin.fileno())
        while rclpy.ok():
            if select.select([sys.stdin], [], [], 0.02)[0]:
                key = sys.stdin.read(1)
                task = np.zeros(4) if key == ' ' else clamp_task(key_task(key, args.linear, args.pitch), 0.05, 0.3)
                last_key = time.monotonic()
            if time.monotonic() - last_key > args.hold:
                task = np.zeros(4)
            lin, ang = task_twist(task[:3], task[3], joints.get('joint1', 0.0))
            msg = TwistStamped()
            msg.header.stamp = node.get_clock().now().to_msg()
            msg.header.frame_id = 'base_link'
            msg.twist.linear.x, msg.twist.linear.y, msg.twist.linear.z = (float(v) for v in lin)
            msg.twist.angular.x, msg.twist.angular.y, msg.twist.angular.z = (float(v) for v in ang)
            pub.publish(msg)
            rclpy.spin_once(node, timeout_sec=0.0)
    except KeyboardInterrupt:
        pass
    finally:
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old)
        pub.publish(TwistStamped())    # zero / 정지
        node.destroy_node()
        rclpy.try_shutdown()
    return 0


if __name__ == '__main__':
    sys.exit(main())
