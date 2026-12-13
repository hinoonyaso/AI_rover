# 한글: servo_cartesian_bridge.py의 4축 변환 시험(ROS 없이, 실제 URDF를 xacro로 생성).
# Unit tests for the 4-axis tip-velocity -> joint-velocity conversion (no ROS; real URDF via xacro).
import math
import os
import shutil
import subprocess
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts'))
from servo_cartesian_bridge import (ARM_JOINTS, GUARD_DEFAULTS, TOOL_M, condition,  # noqa: E402, I100
                                    fk, guard_workspace, joint_velocities, limit_approach, load_chain,
                                    pitch_axis, singularity_scale, task_jacobian, twist_to_task)

HOME = dict(zip(ARM_JOINTS, (0.0042, -0.6618, 1.6629, 1.45, 0.0168)))
XACRO = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'jetrover_description', 'urdf',
                     'jetrover.xacro')


@pytest.fixture(scope='module')
def chain():
    if not shutil.which('xacro') or not os.path.exists(XACRO):
        pytest.skip('xacro or jetrover_description not available')
    return load_chain(subprocess.run(['xacro', XACRO], check=True, capture_output=True, text=True).stdout)


def tool_pitch(t):
    return math.asin(max(-1.0, min(1.0, -t[2, 2])))


def integrate(chain, task, seconds=1.0, dt=0.02, start=HOME):
    q = dict(start)
    for _ in range(int(seconds / dt)):
        qdot = joint_velocities(task_jacobian(chain, q), task)
        for i, name in enumerate(ARM_JOINTS[:4]):
            q[name] += qdot[i] * dt
    return q


@pytest.mark.parametrize('axis', [0, 1, 2])
def test_each_linear_axis_moves_only_that_axis(chain, axis):
    task = np.zeros(4)
    task[axis] = 0.02                               # 2 cm/s for 1 s / 1초 동안 2 cm/s
    t0, t1 = fk(chain, HOME), fk(chain, integrate(chain, task))
    d = t1[:3, 3] - t0[:3, 3]
    assert d[axis] == pytest.approx(0.02, rel=0.1)
    assert np.linalg.norm(np.delete(d, axis)) < 0.002
    assert abs(tool_pitch(t1) - tool_pitch(t0)) < math.radians(1.0)


def test_pitch_tips_the_tool_down_without_moving_the_tip(chain):
    t0, t1 = fk(chain, HOME), fk(chain, integrate(chain, [0, 0, 0, 0.2]))
    assert tool_pitch(t1) - tool_pitch(t0) == pytest.approx(0.2, rel=0.1)
    assert np.linalg.norm(t1[:3, 3] - t0[:3, 3]) < 0.002


def test_joint5_is_held_and_speed_is_capped(chain):
    qdot = joint_velocities(task_jacobian(chain, HOME), [1.0, 0, 0, 0], max_joint_speed=0.5)
    assert len(qdot) == 4
    assert np.max(np.abs(qdot)) == pytest.approx(0.5)


def test_twist_angular_is_projected_on_the_pitch_axis():
    j1 = 0.6
    task = twist_to_task((0.01, 0, 0), 0.3 * pitch_axis(j1) + np.array([0, 0, 0.5]), j1)
    np.testing.assert_allclose(task, [0.01, 0, 0, 0.3])


# --- S4 guards (한글: S4 안전 감시) ---
FOOT_Z = 0.1161
LOW = dict(zip(ARM_JOINTS, (0.0, 0.6, 1.2, 1.0, 0.0)))     # fingertip 0.14 m above the floor


def points(chain, q):
    t = fk(chain, q)
    wrist = t[:3, 3] + [0, 0, FOOT_Z]
    return wrist, wrist + TOOL_M * t[:3, 2]


def guarded_run(chain, task, seconds, start, guard=True, dt=0.02):
    """Integrate the bridge loop (guards + DLS + singularity scale); return the visited points and conds."""
    q = dict(start)
    trace = []
    for _ in range(int(seconds / dt)):
        cmd = np.array(task, dtype=float)
        if guard:
            cmd, _ = guard_workspace(cmd, fk(chain, q), q['joint1'], GUARD_DEFAULTS, FOOT_Z)
        jac = task_jacobian(chain, q)
        qdot = joint_velocities(jac, cmd)
        if guard:
            nxt = dict(q)
            for i, name in enumerate(ARM_JOINTS[:4]):
                nxt[name] += qdot[i] * GUARD_DEFAULTS['lookahead_s']
            qdot = qdot * singularity_scale(condition(jac), condition(task_jacobian(chain, nxt)),
                                            GUARD_DEFAULTS['cond_lower'], GUARD_DEFAULTS['cond_hard'])
        for i, name in enumerate(ARM_JOINTS[:4]):
            q[name] += qdot[i] * dt
        trace.append((*points(chain, q), condition(task_jacobian(chain, q))))
    return q, trace


def test_limit_approach_scales_to_zero_at_the_surface():
    n = np.array([0.0, 0.0, 1.0])
    v = np.array([0.01, 0.0, -0.05])
    assert limit_approach(v, 0.05, n, 0.03, 0.05)[1] is False            # outside the slow zone
    half, hit = limit_approach(v, 0.015, n, 0.03, 0.05)
    assert hit and half[2] == pytest.approx(-0.025) and half[0] == pytest.approx(0.01)
    assert limit_approach(v, 0.0, n, 0.03, 0.05)[0][2] == pytest.approx(0.0)
    assert limit_approach(np.array([0, 0, 0.02]), -0.01, n, 0.03, 0.05)[1] is False   # leaving is free


def test_floor_stops_the_fingertip_above_the_margin(chain):
    floor = GUARD_DEFAULTS['floor_z'] + GUARD_DEFAULTS['floor_margin']
    _, free = guarded_run(chain, (0, 0, -0.025, 0), 6.0, LOW, guard=False)
    assert min(p[1][2] for p in free) < floor - 0.02                   # without the guard it goes through
    _, trace = guarded_run(chain, (0, 0, -0.025, 0), 6.0, LOW)
    assert min(p[1][2] for p in trace) >= floor - 0.002
    assert abs(trace[-1][1][2] - trace[-2][1][2]) < 1e-4               # stopped / 멈춤


def test_floor_keeps_the_sliding_component(chain):
    q, trace = guarded_run(chain, (0, 0, -0.025, 0), 6.0, LOW)
    x0 = trace[-1][1][0]
    _, slide = guarded_run(chain, (0.02, 0, -0.025, 0), 1.0, q)
    assert slide[-1][1][0] - x0 > 0.012                                # moves along the floor / 바닥을 따라 이동
    assert min(p[1][2] for p in slide) >= GUARD_DEFAULTS['floor_margin'] - 0.002


def test_pitch_near_the_floor_does_not_dig_the_fingertip_in(chain):
    q, _ = guarded_run(chain, (0, 0, -0.025, 0), 6.0, LOW)
    _, trace = guarded_run(chain, (0, 0, 0, -0.2), 2.0, q)               # tool tips up about the wrist
    _, trace2 = guarded_run(chain, (0, 0, 0, 0.2), 2.0, q)
    assert min(p[1][2] for p in trace + trace2) >= GUARD_DEFAULTS['floor_margin'] - 0.002


def test_body_box_is_not_entered(chain):
    home = dict(zip(ARM_JOINTS, (0.0042, -0.6618, 1.6629, 1.45, 0.0168)))
    lo, hi = np.array(GUARD_DEFAULTS['body_min']), np.array(GUARD_DEFAULTS['body_max'])
    for task in ((-0.03, 0, -0.03, 0), (0, 0, -0.04, 0), (-0.04, 0, 0, 0)):
        _, trace = guarded_run(chain, task, 5.0, home)
        for wrist, tip, _ in trace:
            for p in (wrist, tip):
                inside = np.all(p > lo + 0.003) and np.all(p < hi - 0.003)
                assert not inside, (task, p)


def test_body_front_is_not_entered_from_a_pose_inside_the_joint_limits(chain):
    near = dict(zip(ARM_JOINTS, (0.38, 0.91, 1.16, 1.22, 0.0)))        # reaches the body in 1.2 s unguarded
    lo, hi = np.array(GUARD_DEFAULTS['body_min']), np.array(GUARD_DEFAULTS['body_max'])

    def entered(trace):
        return any(np.all(p > lo + 0.003) and np.all(p < hi - 0.003) for w, t, _ in trace for p in (w, t))

    assert entered(guarded_run(chain, (-0.03, 0, 0, 0), 3.0, near, guard=False)[1])
    _, trace = guarded_run(chain, (-0.03, 0, 0, 0), 5.0, near)
    assert not entered(trace)
    assert abs(trace[-1][1][0] - trace[-2][1][0]) < 1e-4                # stopped at the face / 앞면에서 멈춤


def test_singularity_is_approached_only_up_to_the_hard_limit(chain):
    start = dict(zip(ARM_JOINTS, (0.0, 0.3, 0.9, 0.6, 0.0)))
    _, free = guarded_run(chain, (0.04, 0, 0.0, 0), 6.0, start, guard=False)
    assert max(c for *_, c in free) > GUARD_DEFAULTS['cond_hard']
    q, trace = guarded_run(chain, (0.04, 0, 0.0, 0), 6.0, start)
    assert max(c for *_, c in trace) <= GUARD_DEFAULTS['cond_hard'] * 1.05
    _, back = guarded_run(chain, (-0.04, 0, 0.0, 0), 1.0, q)               # leaving is not slowed
    assert trace[-1][1][0] - back[-1][1][0] > 0.02                       # DLS near it: ~65 % of 0.04


def test_singularity_scale():
    assert singularity_scale(50, 60, 80, 160) == 1.0
    assert singularity_scale(120, 125, 80, 160) == pytest.approx(0.5)
    assert singularity_scale(170, 180, 80, 160) == 0.0
    assert singularity_scale(170, 150, 80, 160) == 1.0                    # leaving / 벗어남
