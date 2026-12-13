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
Guards (S4, base_footprint frame, applied before the conversion): the wrist (end_effector_link) and the
fingertip (TOOL_M further along the tool axis) may not approach the floor (+ floor_margin), the robot body box
or leave the workspace box: inside slow_zone of a surface the approach speed falls linearly to 0 at the
surface; sliding along it and moving away stay free. Near a singularity (condition number of the 4x4
Jacobian between cond_lower and cond_hard) a command that makes it worse is scaled down, to 0 at cond_hard.
When the input stops, zero commands are sent for zero_hold_s so Servo stops at once, not after its own timeout.
State on ~/guard (std_msgs/String, JSON).
"""
# 한글(S4 안전): 손목·손끝 두 점이 바닥(+여유)·차체 상자에 다가가거나 작업 영역 상자를 벗어나는 성분을 경계 slow_zone 전부터
#       줄여 경계에서 0으로(미끄러짐·멀어짐은 그대로). 특이점(4×4 야코비안 조건수) cond_lower~cond_hard에서 나빠지는 명령을
#       줄이고 cond_hard에서 0. 입력이 끊기면 0 명령을 zero_hold_s 동안 보내 Servo가 바로 멈추게 함. 상태는 ~/guard(JSON).
import json
import math
import xml.etree.ElementTree as ET

import numpy as np

ARM_JOINTS = ('joint1', 'joint2', 'joint3', 'joint4', 'joint5')
ACTIVE = 4          # joint1..joint4 move; joint5 (wrist roll) is held / joint5는 고정
TOOL_M = 0.036      # fingertip past end_effector_link along its z axis (tools/manipulation/pick_detected.py) / 손끝
GUARD_DEFAULTS = {
    'floor_z': 0.0,                         # floor height in base_footprint (sim 0; real arm -0.034, pick_detected)
    'floor_margin': 0.03,                   # stop 3 cm above the floor / 바닥 + 3 cm에서 정지
    'body_min': [-0.20, -0.16, -1.0],       # chassis + LiDAR (front 0.15, LiDAR top ~0.20) + 2 cm / 차체 상자
    'body_max': [0.17, 0.16, 0.21],
    'workspace_min': [-0.30, -0.40, -1.0],  # keep-in box for both points / 작업 영역 상자
    'workspace_max': [0.45, 0.40, 0.70],
    'slow_zone': 0.03,                      # approach speed -> 0 over the last 3 cm / 마지막 3 cm에서 감속
    # Servo latency + smoothing carried the tip 0.4 mm past the floor limit (2026-12-13 Gazebo), so every
    # surface stops 2 mm early. 한글: Servo 지연·평활로 0.4 mm 넘어감 → 모든 경계 2 mm 앞에서 정지.
    'lag_buffer': 0.002,
    'linear_max': 0.05,                     # m/s, = servo.yaml scale.linear
    'cond_lower': 80.0,                     # normal poses 22..45 / 정상 자세 22~45
    'cond_hard': 160.0,                     # elbow stretched joint3 ~0.2 rad / 팔꿈치 거의 폄
    # 0.3 was tried (2026-12-13): no change, the stop overshoots to condition 203 either way (3 mm of tip
    # travel: the number climbs steeply as the elbow straightens). 한글: 0.3도 시험 — 차이 없음(조건수 203, 손끝 3 mm).
    'lookahead_s': 0.1,
    'zero_hold_s': 0.2,                     # zero commands for this long after the input stops / 끊긴 뒤 0 명령 유지
}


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


def box_constraints(p, cfg):
    """Return (name, distance, normal) of every limit surface for point p (base_footprint).

    distance < 0 = violated. 한글: 점 p와 바닥·차체·작업 영역 경계 사이 (이름, 거리, 바깥 방향 법선).
    """
    out = [('floor', p[2] - (cfg['floor_z'] + cfg['floor_margin']), np.array([0.0, 0.0, 1.0]))]
    lo, hi = np.asarray(cfg['body_min'], float), np.asarray(cfg['body_max'], float)
    outside = np.maximum(lo - p, 0.0) + np.maximum(p - hi, 0.0)
    gap = np.maximum(lo - p, p - hi)          # per axis; > 0 = outside on that axis
    if np.any(outside > 0):
        d = float(np.linalg.norm(outside))
        n = np.where(p < lo, -1.0, np.where(p > hi, 1.0, 0.0)) * (outside > 0)
        out.append(('body', d, n / np.linalg.norm(n)))
    else:                                     # inside: leave through the nearest face / 안: 가장 가까운 면으로
        k = int(np.argmax(gap))
        n = np.zeros(3)
        n[k] = 1.0 if (p[k] - lo[k]) > (hi[k] - p[k]) else -1.0
        out.append(('body', float(gap[k]), n))
    wlo, whi = np.asarray(cfg['workspace_min'], float), np.asarray(cfg['workspace_max'], float)
    for k, axis in enumerate('xyz'):
        e = np.zeros(3)
        e[k] = 1.0
        out.append((f'workspace_{axis}-', p[k] - wlo[k], e))
        out.append((f'workspace_{axis}+', whi[k] - p[k], -e))
    return out


def limit_approach(v, d, n, slow_zone, vmax):
    """Cap the speed towards a surface (along -n) at vmax * d / slow_zone (0 at or past it). / 접근 속도 제한."""
    allowed = -vmax * min(max(d / slow_zone, 0.0), 1.0)
    vn = float(v @ n)
    return (v + (allowed - vn) * n, True) if vn < allowed - 1e-12 else (v, False)


def guard_workspace(task, ee, joint1, cfg, foot_z):
    """Apply the floor/body/workspace limits to a task command at end-effector pose ee (base_link 4x4).

    Returns (task, names of the limits that changed it). 한글: 작업 영역 제한 적용.
    """
    task = np.array(task, dtype=float)
    v = task[:3].copy()
    w = task[3] * pitch_axis(joint1)
    offsets = (np.zeros(3), TOOL_M * ee[:3, 2])                 # wrist, fingertip / 손목, 손끝
    shift = np.array([0.0, 0.0, foot_z])
    active = set()
    for _ in range(2):                                          # two passes so both points hold / 두 점 모두
        for r in offsets:
            p = ee[:3, 3] + r + shift
            for name, d, n in box_constraints(p, cfg):
                d -= cfg['lag_buffer']
                if d > cfg['slow_zone']:
                    continue
                vp = v + np.cross(w, r)
                vp2, hit = limit_approach(vp, d, n, cfg['slow_zone'], cfg['linear_max'])
                if hit:
                    v += vp2 - vp
                    active.add(name)
    task[:3] = v
    return task, sorted(active)


def condition(jac):
    """Condition number of the task Jacobian (inf when singular). / 조건수."""
    sv = np.linalg.svd(jac, compute_uv=False)
    return float('inf') if sv[-1] < 1e-9 else float(sv[0] / sv[-1])


def singularity_scale(cond_now, cond_next, lower, hard):
    """1 when leaving or far from a singularity, falling to 0 at `hard` when approaching it. / 특이점 감속 비율."""
    if cond_next <= cond_now or cond_now <= lower:
        return 1.0
    if cond_now >= hard:
        return 0.0
    return (hard - cond_now) / (hard - lower)


def main():
    import rclpy
    import rclpy.executors
    from control_msgs.msg import JointJog
    from geometry_msgs.msg import TwistStamped
    from moveit_msgs.srv import ServoCommandType
    from rcl_interfaces.msg import SetParametersResult
    from rclpy.node import Node
    from rclpy.qos import DurabilityPolicy, QoSProfile
    from sensor_msgs.msg import JointState
    from std_msgs.msg import String

    class Bridge(Node):
        def __init__(self):
            super().__init__('servo_cartesian_bridge')
            self.declare_parameter('servo', '/servo_node')
            self.declare_parameter('rate_hz', 50.0)
            # 0.2 -> 0.1 (2026-12-14): Servo stopped commanding 0.38-0.41 s after the input stopped (0.2 here +
            # ~0.2 in Servo); stops are judged on Servo's output (user decision). Inputs publish at 50 Hz.
            # 한글: 0.2 → 0.1 — 입력이 끊긴 뒤 Servo 출력 정지까지 0.38~0.41 s였다(정지 판정은 Servo 출력 기준, 사용자 결정).
            self.declare_parameter('cmd_timeout_s', 0.1)
            self.declare_parameter('damping', 0.02)
            self.declare_parameter('max_joint_speed', 0.5)
            self.declare_parameter('guard_enabled', True)
            for key, value in GUARD_DEFAULTS.items():
                self.declare_parameter(key, value)
            self.guard_enabled = bool(self.get_parameter('guard_enabled').value)
            self.cfg = {k: self.get_parameter(k).value for k in GUARD_DEFAULTS}
            self.foot_z = None      # base_link height above base_footprint (URDF) / base_link 높이
            self.add_on_set_parameters_callback(self._set_params)    # tests narrow the box / 시험 중 변경 허용
            self.stopped = True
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
            self.guard_pub = self.create_publisher(String, '~/guard', 10)
            self.switch = self.create_client(ServoCommandType, servo + '/switch_command_type')
            self.create_timer(1.0 / float(self.get_parameter('rate_hz').value), self._tick)

        def _set_params(self, params):
            for p in params:
                if p.name == 'guard_enabled':
                    self.guard_enabled = bool(p.value)
                elif p.name in GUARD_DEFAULTS:
                    self.cfg[p.name] = list(p.value) if isinstance(GUARD_DEFAULTS[p.name], list) else float(p.value)
            return SetParametersResult(successful=True)

        def _urdf_cb(self, msg):
            self.chain = load_chain(msg.data)
            self.foot_z = float(fk(load_chain(msg.data, base='base_footprint', tip='base_link'), {})[2, 3])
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
            self.stopped = False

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
                # Input stopped: zero commands for zero_hold_s. One zero took 0.82 s to stop the tip (2026-12-13);
                # the keyboard's run of zeros stopped it in 0.05-0.3 s. 한글: 입력 끊김 → 0 명령을 zero_hold_s 동안
                # (한 번만 보내면 0.82 s, 키보드처럼 이어 보내면 0.05~0.3 s).
                if not self.stopped:
                    self._publish(np.zeros(ACTIVE))
                    self._report({'state': 'timeout'})
                    if age > self.timeout + float(self.cfg['zero_hold_s']):
                        self.stopped = True
                return
            m = self.cmd.twist
            q = {j: self.joints[j] for j in ARM_JOINTS}
            task = twist_to_task((m.linear.x, m.linear.y, m.linear.z),
                                 (m.angular.x, m.angular.y, m.angular.z), q['joint1'])
            active, scale, cond_now = [], 1.0, None
            if self.guard_enabled and self.foot_z is not None:
                task, active = guard_workspace(task, fk(self.chain, q), q['joint1'], self.cfg, self.foot_z)
            jac = task_jacobian(self.chain, q)
            qdot = joint_velocities(jac, task, self.damping, self.max_speed)
            if self.guard_enabled:
                q_next = dict(q)
                for i, name in enumerate(ARM_JOINTS[:ACTIVE]):
                    q_next[name] += qdot[i] * float(self.cfg['lookahead_s'])
                cond_now = condition(jac)
                scale = singularity_scale(cond_now, condition(task_jacobian(self.chain, q_next)),
                                          float(self.cfg['cond_lower']), float(self.cfg['cond_hard']))
                qdot = qdot * scale
                if scale < 1.0:
                    active.append('singularity')
            self._publish(qdot)
            self._report({'state': 'active', 'limits': active, 'scale': round(scale, 3),
                          'cond': None if cond_now is None or math.isinf(cond_now) else round(cond_now, 1)})

        def _publish(self, qdot):
            out = JointJog()
            out.header.stamp = self.get_clock().now().to_msg()
            out.joint_names = list(ARM_JOINTS[:ACTIVE])
            out.velocities = [float(v) for v in qdot]
            self.pub.publish(out)

        def _report(self, state):
            self.guard_pub.publish(String(data=json.dumps(state)))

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
