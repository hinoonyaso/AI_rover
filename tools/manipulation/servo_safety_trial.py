#!/usr/bin/env python3
# 한글: MoveIt Servo 안전 동작 시험(S4, prd/moveit-servo-test-plan.md). 바닥·차체 상자·작업 영역·특이점·관절 한계 쪽으로
#       계속 명령하고 멈추는 위치를 재며, 명령을 갑자기 끊었을 때 멈추는 시간을 잰다. Gazebo 전용 — (시뮬) 팔이 움직인다.
"""MoveIt Servo safety trial (S4). Gazebo only -- THE (SIM) ARM MOVES.

  python3 tools/manipulation/servo_safety_trial.py --case floor [--repeat 3] [--json out.jsonl]
  cases: floor body workspace singularity joint_limit timeout self_collision (or all)

Needs Gazebo (arm_mode:=moveit) and servo.launch.py (servo_cartesian_bridge with its S4 guards). Each case
drives the arm to a start pose, keeps commanding /servo_cartesian_bridge/cmd towards a limit and records,
in SIM time, the wrist (end_effector_link) and fingertip (+0.036 m along its z axis) in base_footprint, the
joints, the bridge guard state (~/guard) and the Servo status codes. `timeout` stops publishing without a
zero command and measures the time to the tip slowing below 10 % of the command (S3 criterion).
`self_collision` turns the bridge guard off to see what Servo's own collision check does.
"""
import argparse
import json
from pathlib import Path
import sys
import time

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from servo_common import quat_to_matrix, servo_slow_time, task_twist  # noqa: E402

NAMES = ['joint1', 'joint2', 'joint3', 'joint4', 'joint5']
TOOL_M = 0.036
LOW = [0.0, 0.6, 1.2, 1.0, 0.0]        # fingertip x 0.28, z 0.14 (tool down) / 손끝 낮은 자세
MID = [0.0, -0.4, 1.3, 1.2, 0.0]       # S2 start pose, fingertip x 0.22, z 0.34
REACH = [0.0, 0.3, 0.9, 0.6, 0.0]      # fingertip x 0.35, z 0.36 (forward) / 앞으로 뻗은 자세
# From LOW the joint limits stop an x- command at x 0.256, long before the body (2026-12-13 Gazebo). This pose
# reaches the body front (x 0.17) in 1.2 s inside the joint limits (URDF sampling). 한글: LOW에서는 관절 한계가
# 먼저 막아 차체까지 못 감 → 관절 한계 안에서 차체 앞면에 닿는 자세(표본 탐색).
NEAR_BODY = [0.38, 0.91, 1.16, 1.22, 0.0]   # fingertip x 0.20, y -0.07, z 0.08
JOINT_LIMIT = 1.70                      # config/joint_limits.yaml
BODY_MIN, BODY_MAX = np.array([-0.20, -0.16, -1.0]), np.array([0.17, 0.16, 0.21])
# phases: (task x, y, z m/s, pitch rad/s), seconds, guard on
CASES = {
    'floor': dict(start=LOW, phases=[((0, 0, -0.025, 0), 7.0, True), ((0.02, 0, -0.02, 0), 3.0, True)]),
    'body': dict(start=NEAR_BODY, phases=[((-0.03, 0, 0, 0), 5.0, True)]),
    'workspace': dict(start=REACH, params={'workspace_max': [0.38, 0.40, 0.70]},
                      phases=[((0.03, 0, 0, 0), 4.0, True)]),
    'singularity': dict(start=REACH, phases=[((0.04, 0, 0, 0), 8.0, True), ((-0.04, 0, 0, 0), 1.0, True)]),
    'joint_limit': dict(start=MID, phases=[((0, 0, 0, -0.25), 7.0, True)]),
    'timeout': dict(start=MID, phases=[((0, 0.03, 0, 0), 2.0, True)], abrupt=True),
    'self_collision': dict(start=NEAR_BODY, phases=[((-0.03, 0, 0, 0), 5.0, False)]),
}


def inside_body(p, tol=0.003):
    """True when p is more than tol inside the robot body box. / 차체 상자 안."""
    return bool(np.all(p > BODY_MIN + tol) and np.all(p < BODY_MAX - tol))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument('--case', choices=list(CASES) + ['all'], required=True)
    ap.add_argument('--repeat', type=int, default=1)
    ap.add_argument('--servo', default='/servo_node')
    ap.add_argument('--json', default=None, help='append one JSON line per run')
    args = ap.parse_args()

    import rclpy
    from builtin_interfaces.msg import Duration
    from geometry_msgs.msg import TwistStamped
    from moveit_msgs.msg import ServoStatus
    from rcl_interfaces.msg import Parameter as ParamMsg, ParameterType, ParameterValue
    from rcl_interfaces.srv import SetParameters
    from rclpy.parameter import Parameter
    from sensor_msgs.msg import JointState
    from std_msgs.msg import String
    import tf2_ros
    from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint

    rclpy.init()
    node = rclpy.create_node('servo_safety_trial', parameter_overrides=[Parameter('use_sim_time', value=True)])
    buf = tf2_ros.Buffer()
    tf2_ros.TransformListener(buf, node)
    joints, codes, guards = {}, [], []
    node.create_subscription(JointState, '/joint_states', lambda m: joints.update(zip(m.name, m.position)), 10)
    node.create_subscription(ServoStatus, args.servo + '/status', lambda m: codes.append(m.code), 10)
    node.create_subscription(String, '/servo_cartesian_bridge/guard', lambda m: guards.append(json.loads(m.data)), 10)
    pub = node.create_publisher(TwistStamped, '/servo_cartesian_bridge/cmd', 10)
    arm = node.create_publisher(JointTrajectory, '/arm_controller/joint_trajectory', 10)
    servo_out = []       # (sim time, max |joint velocity| of the first point Servo sends) / Servo 출력 관절 속도
    node.create_subscription(JointTrajectory, '/arm_controller/joint_trajectory',
                             lambda m: servo_out.append((now(), max((abs(v) for v in m.points[0].velocities),
                                                                    default=0.0) if m.points else 0.0)), 10)
    setp = node.create_client(SetParameters, '/servo_cartesian_bridge/set_parameters')

    def now():
        return node.get_clock().now().nanoseconds / 1e9

    def spin_for(sim_s):
        end = now() + sim_s
        while now() < end:
            rclpy.spin_once(node, timeout_sec=0.01)

    def points(stamped=False):
        tf = buf.lookup_transform('base_footprint', 'end_effector_link', rclpy.time.Time())
        t = tf.transform
        r = quat_to_matrix(t.rotation.x, t.rotation.y, t.rotation.z, t.rotation.w)
        wrist = np.array([t.translation.x, t.translation.y, t.translation.z])
        if stamped:
            return tf.header.stamp.sec + tf.header.stamp.nanosec * 1e-9, wrist + TOOL_M * r[:, 2]
        return wrist, wrist + TOOL_M * r[:, 2]

    def send(task):
        msg = TwistStamped()
        msg.header.stamp = node.get_clock().now().to_msg()
        msg.header.frame_id = 'base_link'
        lin, ang = task_twist(task[:3], task[3], joints['joint1'])
        msg.twist.linear.x, msg.twist.linear.y, msg.twist.linear.z = (float(v) for v in lin)
        msg.twist.angular.x, msg.twist.angular.y, msg.twist.angular.z = (float(v) for v in ang)
        pub.publish(msg)

    def set_params(values):
        req = SetParameters.Request()
        for name, value in values.items():
            if isinstance(value, bool):
                v = ParameterValue(type=ParameterType.PARAMETER_BOOL, bool_value=value)
            else:
                v = ParameterValue(type=ParameterType.PARAMETER_DOUBLE_ARRAY,
                                   double_array_value=[float(x) for x in value])
            req.parameters.append(ParamMsg(name=name, value=v))
        fut = setp.call_async(req)
        rclpy.spin_until_future_complete(node, fut, timeout_sec=5.0)
        if not fut.done() or not all(r.successful for r in fut.result().results):
            sys.exit(f'set_parameters failed: {values}')

    def go_start(q):
        # One trajectory point to the Gazebo arm controller, check, resend (servo_axis_trial.py). / 시작 자세.
        for _ in range(3):
            traj = JointTrajectory(joint_names=NAMES)
            traj.points = [JointTrajectoryPoint(positions=[float(v) for v in q], time_from_start=Duration(sec=4))]
            arm.publish(traj)
            spin_for(7.0)
            err = max(abs(joints[n] - v) for n, v in zip(NAMES, q))
            if err < 0.03:
                return
        sys.exit(f'start pose not reached (max error {err:.3f})')

    t_wait = time.time()
    while (pub.get_subscription_count() == 0 or 'joint1' not in joints
           or not buf.can_transform('base_footprint', 'end_effector_link', rclpy.time.Time())) \
            and time.time() - t_wait < 20:
        rclpy.spin_once(node, timeout_sec=0.1)
    if pub.get_subscription_count() == 0 or not setp.wait_for_service(timeout_sec=10):
        sys.exit('servo_cartesian_bridge not running (servo.launch.py?)')

    cases = list(CASES) if args.case == 'all' else [args.case]
    for name in cases:
        case = CASES[name]
        for run in range(args.repeat):
            set_params({'guard_enabled': True, 'workspace_max': [0.45, 0.40, 0.70]})
            go_start(case['start'])
            if case.get('params'):
                set_params(case['params'])
            spin_for(0.5)
            codes.clear()
            guards.clear()
            trace = []           # (t, phase, wrist, tip, joints) / 시간, 단계, 손목, 손끝, 관절
            phase_rows = []
            for k, (task, seconds, guard_on) in enumerate(case['phases']):
                set_params({'guard_enabled': guard_on})
                g0 = len(guards)
                c0 = len(codes)
                t_end = now() + seconds
                next_sample = now()
                while now() < t_end:
                    send(np.array(task, dtype=float))
                    spin_for(0.02)
                    if now() >= next_sample:
                        trace.append((now(), k, *points(), [joints[n] for n in NAMES]))
                        next_sample += 0.05
                last_cmd = now()
                tip_speed = None
                slow_after = None
                profile = []
                cmd_speed = float(np.linalg.norm(task[:3])) or None
                if case.get('abrupt') or k == len(case['phases']) - 1:
                    # No zero command: the bridge must stop the arm on its own (timeout case); otherwise this is
                    # just the end of the last phase. 한글: 0 명령 없이 끊음 — 브리지가 스스로 멈춰야 함.
                    # Speed from TF samples with distinct stamps over >= 0.1 s: the first run (2026-12-13) read the
                    # same transform twice and reported a stop after 0.05 s. 한글: TF 시각이 다른 샘플로 0.1 s 이상
                    # 구간 속도(같은 변환을 두 번 읽어 0.05 s 정지로 잘못 잼).
                    hist = [points(stamped=True)]
                    profile = []         # (s since the last command, tip speed) / 마지막 명령 뒤 속도 곡선
                    while now() - last_cmd < 3.0:
                        spin_for(0.02)
                        ts, p = points(stamped=True)
                        if ts <= hist[-1][0]:
                            continue
                        hist.append((ts, p))
                        trace.append((now(), k, *points(), [joints[n] for n in NAMES]))
                        old = [h for h in hist if h[0] <= ts - 0.1]
                        if not old:
                            continue
                        t0, p0 = old[-1]
                        tip_speed = float(np.linalg.norm(p - p0) / (ts - t0))
                        profile.append((round(ts - last_cmd, 3), round(tip_speed, 4)))
                        if slow_after is None and cmd_speed and tip_speed < 0.1 * cmd_speed:
                            slow_after = round(ts - last_cmd, 3)   # end of the window / 구간 끝 시각
                            if not case.get('abrupt'):
                                break
                ph = [r for r in trace if r[1] == k]
                tail = [r for r in ph if r[0] >= last_cmd - 0.5 and r[0] <= last_cmd]
                end_speed = None
                if len(tail) >= 2:
                    end_speed = float(np.linalg.norm(tail[-1][3] - tail[0][3]) / max(tail[-1][0] - tail[0][0], 1e-3))
                lim = sorted({x for g in guards[g0:] for x in g.get('limits', [])})
                conds = [g['cond'] for g in guards[g0:] if g.get('cond') is not None]
                phase_rows.append({
                    'task': list(task), 'seconds': seconds, 'guard': guard_on,
                    'tip_start': [round(v, 4) for v in ph[0][3]], 'tip_end': [round(v, 4) for v in ph[-1][3]],
                    'tip_min_z': round(min(r[3][2] for r in ph), 4), 'wrist_min_z': round(min(r[2][2] for r in ph), 4),
                    'tip_min_x': round(min(r[3][0] for r in ph), 4), 'tip_max_x': round(max(r[3][0] for r in ph), 4),
                    'body_entered': any(inside_body(r[2]) or inside_body(r[3]) for r in ph),
                    'max_abs_joint': round(max(max(abs(v) for v in r[4][:4]) for r in ph), 4),
                    'speed_last_0_5s': None if end_speed is None else round(end_speed, 4),
                    'guard_limits': lim, 'cond_max': max(conds) if conds else None,
                    'servo_codes': sorted(set(codes[c0:])),
                    'slow_after_s': slow_after,
                    'servo_slow_s': None if not (case.get('abrupt') or k == len(case['phases']) - 1) else (
                        None if servo_slow_time(servo_out, last_cmd) is None
                        else round(servo_slow_time(servo_out, last_cmd), 3)),
                    'stop_profile': profile[::3],
                    'servo_cmd_profile': [(round(t - last_cmd, 3), round(v, 4)) for t, v in servo_out
                                          if last_cmd - 0.1 <= t <= last_cmd + 1.5][::3]})
            row = {'case': name, 'run': run + 1, 'start': case['start'], 'phases': phase_rows}
            print(json.dumps(row), flush=True)
            if args.json:
                with open(args.json, 'a') as f:
                    f.write(json.dumps(row) + '\n')
            spin_for(0.5)
    set_params({'guard_enabled': True, 'workspace_max': [0.45, 0.40, 0.70]})
    node.destroy_node()
    rclpy.try_shutdown()
    return 0


if __name__ == '__main__':
    sys.exit(main())
