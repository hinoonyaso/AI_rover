#!/usr/bin/env python3
# 한글: MoveIt Servo 경로의 단계별 이동량을 시간순으로 잰다(체크리스트 16 S2, 이동 비율 미달 원인 찾기).
#       변환 노드 입력(TwistStamped) → 변환 노드 출력(JointJog 관절 속도) → Servo 출력(JointTrajectory) → 실제 관절(/joint_states)을
#       시뮬·벽 시간과 함께 기록하고, 명령이 있던 구간에서 관절별로 "명령 적분 / Servo 목표 변화 / 실제 변화"를 비교한다.
#       읽기만 한다(아무것도 발행하지 않음). Gazebo 전용.
"""Per-stage motion along the MoveIt Servo path (checklist 16 S2: why the tip moves less than commanded).

Records, with sim and wall time: /servo_cartesian_bridge/cmd (TwistStamped), /servo_node/delta_joint_cmds
(JointJog from the bridge), /arm_controller/joint_trajectory (Servo output) and /joint_states. Read-only.
At the end prints, per joint over the window where the bridge sent non-zero jog commands (+ settle time):
  jog_integral  = sum(velocity * sim dt) of the bridge output (what was asked)
  servo_delta   = change of Servo's first trajectory point position (what Servo commanded)
  actual_delta  = change of /joint_states (what Gazebo did)
plus message rates (sim and wall) so a clock mismatch shows up.

  python3 tools/manipulation/servo_timeline.py --seconds 25 [--out timeline.jsonl]
"""
import argparse
import json
import sys
import time

JOINTS = ('joint1', 'joint2', 'joint3', 'joint4')


def jog_integral(samples, max_dt=0.1):
    """Sum of velocity*dt per joint from [(t, {joint: v})] (dt to the next sample, capped). / 명령 속도 적분."""
    out = {j: 0.0 for j in JOINTS}
    for (t0, v), (t1, _) in zip(samples, samples[1:]):
        dt = min(max(t1 - t0, 0.0), max_dt)
        for j, vel in v.items():
            if j in out:
                out[j] += vel * dt
    return out


def active_window(jog, threshold=1e-4):
    """(first, last) sim time of non-zero jog commands, or None. / 0이 아닌 명령 구간."""
    times = [t for t, v in jog if any(abs(x) > threshold for x in v.values())]
    return (times[0], times[-1]) if times else None


def value_at(samples, t, joint):
    """Last value of joint at or before t from [(t, {joint: x})], else the first. / t 시점 값."""
    best = None
    for ts, v in samples:
        if joint not in v:
            continue
        if ts <= t or best is None:
            best = v[joint]
        if ts > t:
            break
    return best


def rate(samples):
    """Messages per second over the samples' span. / 초당 메시지 수."""
    if len(samples) < 2:
        return None
    span = samples[-1][0] - samples[0][0]
    return round((len(samples) - 1) / span, 1) if span > 0 else None


def summarise(jog, servo, states, wall, settle=1.0):
    """Per-joint jog integral, Servo delta and actual delta over the active window (+ settle). / 단계별 요약."""
    win = active_window(jog)
    if win is None:
        return {'error': 'no non-zero jog commands'}
    t0, t1 = win
    t_end = t1 + settle
    in_win = [(t, v) for t, v in jog if t0 <= t <= t1 + 0.1]
    integral = jog_integral(in_win)
    rows = {}
    for j in JOINTS:
        s0, s1 = value_at(servo, t0, j), value_at(servo, t_end, j)
        a0, a1 = value_at(states, t0, j), value_at(states, t_end, j)
        rows[j] = {'jog_integral': round(integral[j], 4),
                   'servo_delta': None if s0 is None or s1 is None else round(s1 - s0, 4),
                   'actual_delta': None if a0 is None or a1 is None else round(a1 - a0, 4)}
    w = [(ts, tw) for ts, tw in wall if t0 <= ts <= t1]
    return {'window_sim_s': round(t1 - t0, 3),
            'window_wall_s': round(w[-1][1] - w[0][1], 3) if len(w) > 1 else None,
            'jog_rate_sim_hz': rate(in_win),
            'servo_rate_sim_hz': rate([(t, v) for t, v in servo if t0 <= t <= t1]),
            'joints': rows}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument('--seconds', type=float, default=25.0, help='wall seconds to record')
    ap.add_argument('--out', default=None)
    args = ap.parse_args()

    import rclpy
    import rclpy.executors
    from control_msgs.msg import JointJog
    from geometry_msgs.msg import TwistStamped
    from rclpy.parameter import Parameter
    from sensor_msgs.msg import JointState
    from trajectory_msgs.msg import JointTrajectory

    rclpy.init()
    node = rclpy.create_node('servo_timeline', parameter_overrides=[Parameter('use_sim_time', value=True)])
    jog, servo, states, wall, rows = [], [], [], [], []

    def now():
        return node.get_clock().now().nanoseconds / 1e9

    def on_cmd(m):
        rows.append({'topic': 'cmd', 'sim': now(), 'wall': time.time(),
                     'lin': [m.twist.linear.x, m.twist.linear.y, m.twist.linear.z]})

    def on_jog(m):
        t = now()
        jog.append((t, dict(zip(m.joint_names, m.velocities))))
        wall.append((t, time.time()))
        rows.append({'topic': 'jog', 'sim': t, 'wall': time.time(), 'v': dict(zip(m.joint_names, m.velocities))})

    def on_traj(m):
        if m.points:
            t = now()
            servo.append((t, dict(zip(m.joint_names, m.points[0].positions))))
            rows.append({'topic': 'servo', 'sim': t, 'wall': time.time(), 'n_points': len(m.points),
                         'q0': dict(zip(m.joint_names, m.points[0].positions)),
                         'tfs0': m.points[0].time_from_start.sec + m.points[0].time_from_start.nanosec * 1e-9})

    def on_js(m):
        states.append((now(), dict(zip(m.name, m.position))))

    node.create_subscription(TwistStamped, '/servo_cartesian_bridge/cmd', on_cmd, 50)
    node.create_subscription(JointJog, '/servo_node/delta_joint_cmds', on_jog, 50)
    node.create_subscription(JointTrajectory, '/arm_controller/joint_trajectory', on_traj, 50)
    node.create_subscription(JointState, '/joint_states', on_js, 50)
    end = time.time() + args.seconds
    try:
        while time.time() < end and rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.01)
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException, RuntimeError):
        pass   # stopped by the trial wrapper (RCLError after SIGINT): still summarise / 정리 단계에서 멈춰도 요약은 남긴다
    summary = summarise(jog, servo, states, wall)
    print('SERVO_TIMELINE ' + json.dumps(summary), flush=True)
    if args.out:
        with open(args.out, 'w') as f:
            for r in rows:
                f.write(json.dumps(r) + '\n')
            f.write(json.dumps({'summary': summary}) + '\n')
    node.destroy_node()
    rclpy.try_shutdown()
    return 0


if __name__ == '__main__':
    sys.exit(main())
