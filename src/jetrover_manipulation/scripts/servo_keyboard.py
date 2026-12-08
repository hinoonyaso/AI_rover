#!/usr/bin/env python3
# 한글: 키보드로 손끝 속도(x·y·z + 숙임)를 내는 노드 → /servo_cartesian_bridge/cmd(TwistStamped, base_link).
#       터미널은 키를 "놓는" 사건을 주지 않으므로, 키 자동 반복이 끊기면 놓은 것으로 본다: 첫 입력 뒤에는 자동 반복이
#       시작될 때까지(기본 0.55 s), 반복 중에는 짧게(기본 0.15 s) 기다리고, 새 입력이 없으면 0을 보낸다(체크리스트 16 S3).
"""Keyboard tip-velocity teleop for the MoveIt Servo bridge (checklist 16 S3, prd/moveit-servo.md).

Keys (lower case):  w/s  x +/-   a/d  y +/-   r/f  z +/-   t/g  pitch +/- (+ tips the tool down)
                    space  stop  ]/[  speed scale up/down   q  quit
Publishes geometry_msgs/TwistStamped on /servo_cartesian_bridge/cmd (frame base_link) at rate_hz while a key
is held and a few zero messages after release. A terminal reports no key-release events, so a key counts as
released when its auto-repeat stops: first_hold_s after the first press (covers the auto-repeat delay) and
repeat_hold_s once repeats are arriving. Speeds are clamped to max_linear / max_angular.
"""
import math

# key -> (task index, sign); task = (vx, vy, vz, pitch_rate) / 키 → (축 번호, 부호)
KEYMAP = {
    'w': (0, 1.0), 's': (0, -1.0),
    'a': (1, 1.0), 'd': (1, -1.0),
    'r': (2, 1.0), 'f': (2, -1.0),
    't': (3, 1.0), 'g': (3, -1.0),
}
SCALE_STEPS = (0.25, 0.5, 0.75, 1.0)


class KeyTeleop:
    """Pure key -> task-velocity logic (no ROS, no terminal) so it can be unit tested.

    linear / angular  speeds at scale 1.0 (m/s, rad/s), clamped to max_linear / max_angular
    """

    def __init__(self, linear=0.03, angular=0.2, max_linear=0.05, max_angular=0.3,
                 first_hold_s=0.55, repeat_hold_s=0.15):
        self.linear = min(abs(linear), max_linear)
        self.angular = min(abs(angular), max_angular)
        self.max_linear, self.max_angular = max_linear, max_angular
        self.first_hold_s, self.repeat_hold_s = first_hold_s, repeat_hold_s
        self.scale_i = len(SCALE_STEPS) - 1
        self.key, self.pressed_at, self.last_at, self.repeats = None, None, None, 0
        self.quit = False

    @property
    def scale(self):
        return SCALE_STEPS[self.scale_i]

    def on_key(self, key, now):
        """Handle one key event (a press or an auto-repeat) at time `now` (s)."""
        if key == 'q':
            self.quit = True
            self.stop()
        elif key == ' ':
            self.stop()
        elif key == ']':
            self.scale_i = min(self.scale_i + 1, len(SCALE_STEPS) - 1)
        elif key == '[':
            self.scale_i = max(self.scale_i - 1, 0)
        elif key in KEYMAP:
            if key == self.key and self.last_at is not None:
                self.repeats += 1          # same key again = auto-repeat / 같은 키 반복
            else:
                self.key, self.pressed_at, self.repeats = key, now, 0
            self.last_at = now
        # 다른 키는 무시 / other keys are ignored

    def stop(self):
        self.key, self.pressed_at, self.last_at, self.repeats = None, None, None, 0

    def held(self, now):
        """True while the current key still counts as held."""
        if self.key is None:
            return False
        hold = self.first_hold_s if self.repeats == 0 else self.repeat_hold_s
        if now - self.last_at > hold:
            self.stop()
            return False
        return True

    def command(self, now):
        """(vx, vy, vz, pitch_rate) to send at time `now`; zeros when no key is held."""
        task = [0.0, 0.0, 0.0, 0.0]
        if self.held(now):
            axis, sign = KEYMAP[self.key]
            if axis < 3:
                task[axis] = sign * min(self.linear * self.scale, self.max_linear)
            else:
                task[axis] = sign * min(self.angular * self.scale, self.max_angular)
        return task


def pitch_angular(rate, joint1):
    """Angular velocity vector for a tool pitch rate: about the arm's pitch axis (-sin j1, cos j1, 0).

    Matches servo_cartesian_bridge.pitch_axis (the bridge projects angular on that axis).
    """
    return (-math.sin(joint1) * rate, math.cos(joint1) * rate, 0.0)


def main():
    import select
    import sys
    import termios
    import tty

    import rclpy
    from geometry_msgs.msg import TwistStamped
    from sensor_msgs.msg import JointState

    rclpy.init()
    node = rclpy.create_node('servo_keyboard')
    p = {k: node.declare_parameter(k, v).value for k, v in (
        ('linear', 0.03), ('angular', 0.2), ('max_linear', 0.05), ('max_angular', 0.3),
        ('first_hold_s', 0.55), ('repeat_hold_s', 0.15), ('rate_hz', 50.0), ('frame_id', 'base_link'),
        ('topic', '/servo_cartesian_bridge/cmd'))}
    teleop = KeyTeleop(p['linear'], p['angular'], p['max_linear'], p['max_angular'],
                       p['first_hold_s'], p['repeat_hold_s'])
    pub = node.create_publisher(TwistStamped, p['topic'], 10)
    joint1 = [0.0]

    def joint_cb(msg):
        if 'joint1' in msg.name:
            joint1[0] = msg.position[msg.name.index('joint1')]
    node.create_subscription(JointState, '/joint_states', joint_cb, 10)

    def publish(task):
        msg = TwistStamped()
        msg.header.stamp = node.get_clock().now().to_msg()
        msg.header.frame_id = p['frame_id']
        msg.twist.linear.x, msg.twist.linear.y, msg.twist.linear.z = task[:3]
        msg.twist.angular.x, msg.twist.angular.y, msg.twist.angular.z = pitch_angular(task[3], joint1[0])
        pub.publish(msg)

    if not sys.stdin.isatty():
        sys.exit('servo_keyboard needs a terminal (run with ros2 run in a terminal, not from a launch file)')
    print(__doc__.split('\n\n')[1] if '\n\n' in __doc__ else __doc__)
    old = termios.tcgetattr(sys.stdin)
    period = 1.0 / p['rate_hz']
    zeros_left = 0
    clock = node.get_clock()
    try:
        tty.setcbreak(sys.stdin.fileno())
        while rclpy.ok() and not teleop.quit:
            rclpy.spin_once(node, timeout_sec=0.0)
            if select.select([sys.stdin], [], [], period)[0]:
                key = sys.stdin.read(1).lower()
                teleop.on_key(key, clock.now().nanoseconds * 1e-9)
                if key in '[]':
                    print(f'\rspeed scale {teleop.scale:.2f}   ', end='', flush=True)
            task = teleop.command(clock.now().nanoseconds * 1e-9)
            if any(task):
                publish(task)
                zeros_left = 5             # a few zeros after release / 놓은 뒤 0을 몇 번
            elif zeros_left:
                publish(task)
                zeros_left -= 1
    finally:
        # 끝날 때 0 명령 / always end with a zero command
        publish([0.0, 0.0, 0.0, 0.0])
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old)
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
