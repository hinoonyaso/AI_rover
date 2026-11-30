#!/usr/bin/env python3
# 한글: 손끝 4축 속도(x·y·z + 숙임) → 관절 속도 → MoveIt Servo 관절 조그 입력. 5축 팔에서는 Servo의 twist 입력이
#       특이점 계산(6축 가정) 때문에 항상 비상정지하므로(troubleshooting/066) 변환을 여기서 하고, 관절 한계·충돌·평활·
#       명령 끊김 정지는 Servo가 그대로 맡는다(prd/moveit-servo.md, 체크리스트 16 S2).
"""Tip velocity (x, y, z + tool pitch) -> joint velocities -> MoveIt Servo joint-jog input.

MoveIt Servo's twist input always emergency-stops on this 5-joint arm (its singularity check reads
the 6th singular value of a 6x5 Jacobian, troubleshooting/066), so the Cartesian conversion is done
here and Servo keeps doing joint limits, collision checks, smoothing and the command timeout.

Input  ~/cmd (geometry_msgs/TwistStamped, frame base_link or base_footprint): linear = tip velocity;
       the angular part is projected on the arm's pitch axis (normal of the vertical arm plane, set by
       joint1); its other components are ignored (the arm cannot follow them).
Output /servo_node/delta_joint_cmds (control_msgs/JointJog) for joint1..joint4; joint5 (wrist roll)
       is held. Commands older than cmd_timeout_s are not forwarded (Servo then stops on its own timeout).
Math: 4x4 task Jacobian (rows x, y, z, pitch; columns joint1..4) from the URDF by finite differences,
damped least squares, joint speed cap.
"""
import math
import xml.etree.ElementTree as ET

import numpy as np

ARM_JOINTS = ('joint1', 'joint2', 'joint3', 'joint4', 'joint5')
ACTIVE = 4          # joint1..joint4 move; joint5 (wrist roll) is held / joint5는 고정


def _rpy(r, p, y):
    cr, sr, cp, sp, cy, sy = math.cos(r), math.sin(r), math.cos(p), math.sin(p), math.cos(y), math.sin(y)
    return np.array([[cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
                     [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
                     [-sp, cp * sr, cp * cr]])


def _axis_angle(a, t):
    a = np.asarray(a, dtype=float) / np.linalg.norm(a)
    k = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + math.sin(t) * k + (1 - math.cos(t)) * k @ k


def load_chain(urdf_xml, base='base_link', tip='end_effector_link'):
    """Joint chain base -> tip as (origin 4x4, axis or None, joint name) tuples. / 기저→끝 관절 사슬."""
    joints = {j.find('child').get('link'): j for j in ET.fromstring(urdf_xml).findall('joint')}
    chain, link = [], tip
    while link != base:
        if link not in joints:
            raise ValueError(f'{tip} is not below {base} in the URDF')
        j = joints[link]
        o = j.find('origin')
        m = np.eye(4)
        if o is not None:
            m[:3, :3] = _rpy(*map(float, (o.get('rpy') or '0 0 0').split()))
            m[:3, 3] = list(map(float, (o.get('xyz') or '0 0 0').split()))
        axis = None
        if j.get('type') in ('revolute', 'continuous'):
            axis = np.array(list(map(float, j.find('axis').get('xyz').split())))
        chain.append((m, axis, j.get('name')))
        link = j.find('parent').get('link')
    return chain[::-1]


def fk(chain, positions):
    """Tip pose (4x4) in the base frame; positions maps joint name -> angle. / 정기구학."""
    t = np.eye(4)
    for origin, axis, name in chain:
        t = t @ origin
        if axis is not None:
            r = np.eye(4)
            r[:3, :3] = _axis_angle(axis, positions.get(name, 0.0))
            t = t @ r
    return t


def pitch_axis(joint1):
    """Axis (base frame) about which a positive rate tips the tool down. / 양의 속도가 도구를 숙이는 축."""
    return np.array([-math.sin(joint1), math.cos(joint1), 0.0])


def task_jacobian(chain, positions, eps=1e-6):
    """4x4 Jacobian: rows tip x, y, z and pitch rate; columns joint1..joint4. / 4×4 작업 야코비안."""
    t0 = fk(chain, positions)
    axis = pitch_axis(positions['joint1'])
    jac = np.zeros((4, ACTIVE))
    for i, name in enumerate(ARM_JOINTS[:ACTIVE]):
        q = dict(positions)
        q[name] += eps
        t1 = fk(chain, q)
        jac[:3, i] = (t1[:3, 3] - t0[:3, 3]) / eps
        d = t1[:3, :3] @ t0[:3, :3].T
        omega = np.array([d[2, 1] - d[1, 2], d[0, 2] - d[2, 0], d[1, 0] - d[0, 1]]) / (2 * eps)
        jac[3, i] = omega @ axis
    return jac


def joint_velocities(jac, task, damping=0.02, max_joint_speed=0.5):
    """Damped least squares, then scale all joints so none exceeds max_joint_speed. / 감쇠 최소제곱 + 속도 상한."""
    jjt = jac @ jac.T + (damping ** 2) * np.eye(jac.shape[0])
    qdot = jac.T @ np.linalg.solve(jjt, np.asarray(task, dtype=float))
    peak = np.max(np.abs(qdot))
    if peak > max_joint_speed:
        qdot *= max_joint_speed / peak
    return qdot


def twist_to_task(linear, angular, joint1):
    """Convert TwistStamped parts to (vx, vy, vz, pitch_rate); angular is projected on the pitch axis."""
    return np.array([linear[0], linear[1], linear[2], float(np.dot(angular, pitch_axis(joint1)))])


def main():
    import rclpy
    import rclpy.executors
    from control_msgs.msg import JointJog
    from geometry_msgs.msg import TwistStamped
    from moveit_msgs.srv import ServoCommandType
    from rclpy.node import Node
    from rclpy.qos import DurabilityPolicy, QoSProfile
    from sensor_msgs.msg import JointState
    from std_msgs.msg import String

    class Bridge(Node):
        def __init__(self):
            super().__init__('servo_cartesian_bridge')
            self.declare_parameter('servo', '/servo_node')
            self.declare_parameter('rate_hz', 50.0)
            self.declare_parameter('cmd_timeout_s', 0.2)
            self.declare_parameter('damping', 0.02)
            self.declare_parameter('max_joint_speed', 0.5)
            servo = self.get_parameter('servo').value
            self.timeout = float(self.get_parameter('cmd_timeout_s').value)
            self.damping = float(self.get_parameter('damping').value)
            self.max_speed = float(self.get_parameter('max_joint_speed').value)
            self.chain = None
            self.joints = {}
            self.cmd = None
            self.cmd_time = None
            self.mode_ok = False
            latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
            self.create_subscription(String, '/robot_description', self._urdf_cb, latched)
            self.create_subscription(JointState, '/joint_states', self._joint_cb, 10)
            self.create_subscription(TwistStamped, '~/cmd', self._cmd_cb, 10)
            self.pub = self.create_publisher(JointJog, servo + '/delta_joint_cmds', 10)
            self.switch = self.create_client(ServoCommandType, servo + '/switch_command_type')
            self.create_timer(1.0 / float(self.get_parameter('rate_hz').value), self._tick)

        def _urdf_cb(self, msg):
            self.chain = load_chain(msg.data)
            self.get_logger().info(f'arm chain loaded: {len(self.chain)} joints base_link -> end_effector_link')

        def _joint_cb(self, msg):
            self.joints.update(zip(msg.name, msg.position))

        def _cmd_cb(self, msg):
            if msg.header.frame_id not in ('', 'base_link', 'base_footprint'):
                self.get_logger().warn(f'ignoring command in frame {msg.header.frame_id!r} (base_link only)',
                                       throttle_duration_sec=5.0)
                return
            self.cmd = msg
            self.cmd_time = self.get_clock().now()

        def _ensure_joint_jog(self):
            # Servo starts in joint-jog mode, but another client may have switched it. / 관절 조그 모드 보장.
            if self.mode_ok or not self.switch.service_is_ready():
                return
            fut = self.switch.call_async(ServoCommandType.Request(command_type=ServoCommandType.Request.JOINT_JOG))
            fut.add_done_callback(lambda f: setattr(self, 'mode_ok', bool(f.result() and f.result().success)))

        def _tick(self):
            self._ensure_joint_jog()
            if self.chain is None or self.cmd is None or not all(j in self.joints for j in ARM_JOINTS):
                return
            age = (self.get_clock().now() - self.cmd_time).nanoseconds / 1e9
            if age > self.timeout:
                return          # Servo stops on its own command timeout / Servo가 스스로 정지
            m = self.cmd.twist
            task = twist_to_task((m.linear.x, m.linear.y, m.linear.z),
                                 (m.angular.x, m.angular.y, m.angular.z), self.joints['joint1'])
            jac = task_jacobian(self.chain, {j: self.joints[j] for j in ARM_JOINTS})
            qdot = joint_velocities(jac, task, self.damping, self.max_speed)
            out = JointJog()
            out.header.stamp = self.get_clock().now().to_msg()
            out.joint_names = list(ARM_JOINTS[:ACTIVE])
            out.velocities = [float(v) for v in qdot]
            self.pub.publish(out)

    rclpy.init()
    node = Bridge()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
        pass   # launch stop (SIGINT) / launch 종료
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
