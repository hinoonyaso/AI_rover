#!/usr/bin/env python3
# 한글: 색 큐브 시각 서보(S5, prd/moveit-servo.md). cubes/<색>(base_footprint, 큐브 윗면 점)을 저역 통과로 받아
#       손끝이 큐브 위 offset_z(기본 0.16 m)로 가도록 비례 제어 → /servo_cartesian_bridge/cmd. 도구는 수직 쪽으로
#       세우되, 관절이 한계에 다가가면 그 관절들이 한계로 덜 가는 숙임 속도를 대신 쓴다. 검출이 lost_s 넘게 끊기면 즉시 0 명령,
#       오차 arrive_tol 안에 arrive_hold_s 머물면 도착(종료 코드 0), 시간 제한·검출 장기 끊김은 실패(1).
"""Position-based visual servo to a colour cube (S5, prd/moveit-servo.md). Gazebo first.

  ros2 run jetrover_manipulation cube_servo.py --ros-args -p colour:=red -p use_sim_time:=true

Input  cubes/<colour> (geometry_msgs/PointStamped, base_footprint, the cube's top surface; cube_detector.py),
       TF base_footprint -> end_effector_link (fingertip = TOOL_M along its z axis).
Output /servo_cartesian_bridge/cmd (TwistStamped, base_link): tip velocity = kp * (cube + offset_z - tip),
       saturated at max_speed; pitch rate turns the tool towards vertical (kp_pitch), except that with joints
       closer than joint_soft to their limits the pitch rate that least drives them further in is used
       (the 5-joint arm can keep the tip still while changing pitch). State JSON on ~/state.
Stops (zero command) when the detection's image is older than lost_s; arrival = tip error < arrive_tol for
arrive_hold_s; exit 0 on arrival, 1 on time_limit_s or lost for lost_abort_s. Times are ROS (sim) time.
"""
import json
import math
import sys

import numpy as np

TOOL_M = 0.036              # fingertip past end_effector_link (pick_detected.py) / 손끝 오프셋
DEFAULTS = {
    'colour': 'red',
    # 0.12 -> 0.16 (2026-12-14, user decision): at 0.12 the wrist camera is ~0.2 m from the cube, the depth
    # camera's minimum range, and the detection dropped at 4.6 cm from the goal (Gazebo). 한글: 0.12면 카메라-큐브
    # 약 0.2 m(깊이 최소 거리)라 목표 4.6 cm 앞에서 검출이 끊겼다 → 0.16(사용자 결정).
    'offset_z': 0.16,           # tip above the cube's top surface / 큐브 윗면 위 손끝 높이
    'kp': 1.0,                  # 1/s
    'max_speed': 0.03,          # m/s
    'kp_pitch': 0.8,            # 1/s on the tilt from vertical
    'max_pitch_rate': 0.2,      # rad/s
    'joint_limit': 1.67,        # servo.yaml margin 0.03 inside +-1.70 / 관절 한계(여유 포함)
    'joint_soft': 0.15,         # start holding a joint this far from the limit / 한계 앞 이 거리부터 정지
    'filter_alpha': 0.3,        # low-pass on the detection / 검출 저역 통과
    # Age of the detection = now - its IMAGE stamp (2026-12-14): counted from the receipt, frames taken before
    # the cube was removed kept arriving for the detector's processing delay and Servo's output only fell below
    # 10 % 0.55-0.58 s after removal (criterion 0.5 s; lost_s 0.5 -> 0.25 -> 0.15 tried). Frames every 0.066 s.
    # 한글: 검출 나이 = 지금 - 영상 시각. 받은 시각 기준이면 가리기 전 영상의 검출이 처리 지연만큼 더 와서 0.55~0.58 s.
    'lost_s': 0.2,
    'lost_abort_s': 5.0,
    'arrive_tol': 0.01,
    'arrive_hold_s': 0.5,
    'time_limit_s': 40.0,
    'rate_hz': 50.0,
}
ARM_JOINTS = ('joint1', 'joint2', 'joint3', 'joint4', 'joint5')


def signed_tilt(rot, joint1):
    """Tool tilt from straight down (rad) in the arm plane; > 0 = tool leans away from the base.

    A positive pitch rate tips the tool down, so a positive tilt needs a positive rate.
    한글: 수직 아래에서 기운 각(팔 평면). 양수 = 도구가 바깥으로 기욺 → 양의 숙임 속도로 세움.
    """
    z = rot[:, 2]
    radial = np.array([math.cos(joint1), math.sin(joint1), 0.0])
    return math.atan2(float(z @ radial), float(-z[2]))


def saturate(v, limit):
    """Scale vector v down to norm <= limit. / 크기 제한."""
    n = float(np.linalg.norm(v))
    return v * (limit / n) if n > limit else v


class TargetFilter:
    """Exponential low-pass on detections with an age limit. / 검출 저역 통과 + 나이 제한."""

    def __init__(self, alpha, max_age):
        self.alpha, self.max_age = alpha, max_age
        self.value, self.stamp = None, None

    def update(self, point, t):
        p = np.asarray(point, dtype=float)
        self.value = p if self.value is None else self.value + self.alpha * (p - self.value)
        self.stamp = t

    def get(self, t):
        if self.value is None or t - self.stamp > self.max_age:
            return None
        return self.value


def dls_matrix(jac, damping=0.02):
    """M with qdot = M @ task (damped least squares, linear part of joint_velocities). / DLS 행렬."""
    return jac.T @ np.linalg.inv(jac @ jac.T + damping ** 2 * np.eye(jac.shape[0]))


def hold_limits(task, jac, q, cfg):
    """Pick the pitch rate that least drives the joints near their limits further in.

    The one pitch degree of freedom cannot hold two joints at once (look_floor has joint3 and joint4 both at
    1.6), so candidate rates are scanned: cost = sum over joints inside the soft zone of (speed towards the
    limit x depth into the zone), ties broken by closeness to the requested rate. q: joint1..4 positions.
    Returns (task, index of the deepest joint in the soft zone or None). 한글: 한계 근처 관절들이 한계로 덜 가는
    숙임 속도를 후보 중에서 고름(숙임 하나로 두 관절을 동시에 못 막아서).
    """
    m = dls_matrix(jac)
    task = np.array(task, dtype=float)
    soft = cfg['joint_limit'] - cfg['joint_soft']
    depth = np.maximum(np.abs(np.asarray(q, dtype=float)) - soft, 0.0)
    if not np.any(depth > 0):
        return task, None
    sign = np.sign(q)
    lin = m[:, :3] @ task[:3]
    best, best_cost = task[3], None
    for p in np.r_[task[3], np.linspace(-cfg['max_pitch_rate'], cfg['max_pitch_rate'], 81)]:
        qd = lin + m[:, 3] * p
        cost = float(np.sum(np.maximum(qd * sign, 0.0) * depth)) + 1e-4 * abs(p - task[3])
        if best_cost is None or cost < best_cost - 1e-12:
            best, best_cost = p, cost
    task[3] = best
    return task, int(np.argmax(depth))


def servo_task(tip, rot, joint1, target, cfg):
    """Task command (vx, vy, vz, pitch rate) and the tip error (m) towards target + offset_z.

    한글: 목표(큐브 + offset_z)까지 비례 제어 명령과 손끝 오차.
    """
    goal = np.asarray(target, dtype=float) + np.array([0.0, 0.0, cfg['offset_z']])
    err = goal - np.asarray(tip, dtype=float)
    v = saturate(cfg['kp'] * err, cfg['max_speed'])
    pitch = max(-cfg['max_pitch_rate'], min(cfg['max_pitch_rate'], cfg['kp_pitch'] * signed_tilt(rot, joint1)))
    return np.r_[v, pitch], float(np.linalg.norm(err))


def main():
    import rclpy
    from geometry_msgs.msg import PointStamped, TwistStamped
    from rclpy.node import Node
    from sensor_msgs.msg import JointState
    from std_msgs.msg import String
    import tf2_ros

    sys.path.insert(0, __import__('os').path.dirname(__import__('os').path.abspath(__file__)))
    from servo_cartesian_bridge import (GUARD_DEFAULTS, fk, guard_workspace, load_chain,  # noqa: E402
                                        pitch_axis, task_jacobian)

    class CubeServo(Node):
        def __init__(self):
            super().__init__('cube_servo')
            for k, v in DEFAULTS.items():
                self.declare_parameter(k, v)
            self.cfg = {k: self.get_parameter(k).value for k in DEFAULTS}
            self.filter = TargetFilter(self.cfg['filter_alpha'], self.cfg['lost_s'])
            self.buf = tf2_ros.Buffer()
            tf2_ros.TransformListener(self.buf, self)
            self.joints = {}
            self.chain = None
            self.create_subscription(JointState, '/joint_states', lambda m: self.joints.update(zip(m.name, m.position)),
                                     10)
            from rclpy.qos import DurabilityPolicy, QoSProfile
            latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
            self.create_subscription(String, '/robot_description', self._urdf, latched)
            self.create_subscription(PointStamped, f"cubes/{self.cfg['colour']}", self._cube, 10)
            self.pub = self.create_publisher(TwistStamped, '/servo_cartesian_bridge/cmd', 10)
            self.state_pub = self.create_publisher(String, '~/state', 10)
            self.t0 = None
            self.lost_since = None
            self.inside_since = None
            self.result = None
            self.create_timer(1.0 / float(self.cfg['rate_hz']), self._tick)

        def _now(self):
            return self.get_clock().now().nanoseconds / 1e9

        def _urdf(self, msg):
            self.chain = load_chain(msg.data)
            self.foot_z = float(fk(load_chain(msg.data, base='base_footprint', tip='base_link'), {})[2, 3])

        def _cube(self, msg):
            if msg.header.frame_id != 'base_footprint':
                self.get_logger().warn(f'cube in {msg.header.frame_id!r}, need base_footprint', throttle_duration_sec=5)
                return
            stamp = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
            self.filter.update((msg.point.x, msg.point.y, msg.point.z), stamp if stamp > 0 else self._now())

        def _send(self, task):
            out = TwistStamped()
            out.header.stamp = self.get_clock().now().to_msg()
            out.header.frame_id = 'base_link'
            out.twist.linear.x, out.twist.linear.y, out.twist.linear.z = (float(v) for v in task[:3])
            w = task[3] * pitch_axis(self.joints.get('joint1', 0.0))
            out.twist.angular.x, out.twist.angular.y, out.twist.angular.z = (float(v) for v in w)
            self.pub.publish(out)

        def _state(self, **kw):
            self.state_pub.publish(String(data=json.dumps(kw)))

        def _tick(self):
            if self.result is not None:
                return
            now = self._now()
            if self.t0 is None:
                if now <= 0 or self.chain is None or not all(j in self.joints for j in ARM_JOINTS):
                    return
                self.t0 = now
            if now - self.t0 > self.cfg['time_limit_s']:
                return self._finish(1, 'time_limit')
            target = self.filter.get(now)
            if target is None:                           # lost: stop now / 검출 끊김: 즉시 정지
                self._send(np.zeros(4))
                self.lost_since = self.lost_since or now
                self.inside_since = None
                self._state(state='lost', lost_s=round(now - self.lost_since, 2))
                if now - self.lost_since > self.cfg['lost_abort_s']:
                    self._finish(1, 'lost')
                return
            self.lost_since = None
            try:
                tf = self.buf.lookup_transform('base_footprint', 'end_effector_link', rclpy.time.Time())
            except tf2_ros.TransformException:
                return
            t, r = tf.transform.translation, tf.transform.rotation
            rot = _quat_matrix(r.x, r.y, r.z, r.w)
            tip = np.array([t.x, t.y, t.z]) + TOOL_M * rot[:, 2]
            q = {j: self.joints[j] for j in ARM_JOINTS}
            task, err = servo_task(tip, rot, q['joint1'], target, self.cfg)
            # Apply the bridge's workspace guard first, then pick the pitch: the other order let the guard change
            # the velocity after the pitch was chosen and joint4 reached 1.80 (URDF simulation, 2026-12-14).
            # 한글: 브리지 작업 영역 감시를 먼저 적용하고 숙임을 고름(반대 순서면 joint4 1.80까지).
            task, _ = guard_workspace(task, fk(self.chain, q), q['joint1'], GUARD_DEFAULTS, self.foot_z)
            task, held = hold_limits(task, task_jacobian(self.chain, q), [q[j] for j in ARM_JOINTS[:4]], self.cfg)
            if err < self.cfg['arrive_tol']:
                self.inside_since = self.inside_since or now
                if now - self.inside_since >= self.cfg['arrive_hold_s']:
                    return self._finish(0, 'arrived', err=err, tip=tip, target=target)
            else:
                self.inside_since = None
            self._send(task)
            self._state(state='servo', err=round(err, 4), held=held,
                        tilt_deg=round(math.degrees(signed_tilt(rot, q['joint1'])), 1))

        def _finish(self, code, why, **kw):
            for _ in range(5):
                self._send(np.zeros(4))
            info = {'result': why, 'elapsed_s': round(self._now() - (self.t0 or self._now()), 2)}
            for k, v in kw.items():
                info[k] = round(float(v), 4) if np.ndim(v) == 0 else [round(float(x), 4) for x in v]
            self._state(state='done', **info)
            print('CUBE_SERVO ' + json.dumps(info), flush=True)
            self.result = code

    rclpy.init()
    node = CubeServo()
    try:
        while rclpy.ok() and node.result is None:
            rclpy.spin_once(node, timeout_sec=0.05)
    except KeyboardInterrupt:
        node.result = 1
    finally:
        if rclpy.ok():
            node._send(np.zeros(4))
        node.destroy_node()
        rclpy.try_shutdown()
    return node.result if node.result is not None else 1


def _quat_matrix(x, y, z, w):
    """Rotation matrix of a unit quaternion. / 사원수 → 회전 행렬."""
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


if __name__ == '__main__':
    sys.exit(main())
