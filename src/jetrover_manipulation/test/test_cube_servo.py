# 한글: cube_servo.py(S5 시각 서보) 단위시험 — 제어 법칙·포화·필터 나이·관절 한계 정지·도착(실제 URDF 적분, ROS 없음).
# Unit tests for the cube visual servo (no ROS; arrival integrated on the real URDF via xacro).
import math
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'scripts'))
from cube_servo import (DEFAULTS, TOOL_M, TargetFilter, hold_limits, saturate,  # noqa: E402, I100
                        servo_task, signed_tilt)
from servo_cartesian_bridge import (ARM_JOINTS, GUARD_DEFAULTS, fk, guard_workspace,  # noqa: E402, I100
                                    joint_velocities, load_chain, task_jacobian)

XACRO = os.path.join(HERE, '..', '..', 'jetrover_description', 'urdf', 'jetrover.xacro')
SRDF = os.path.join(HERE, '..', 'config', 'jetrover.srdf')
FOOT_Z = 0.1161
CUBE_TOP = 0.03


@pytest.fixture(scope='module')
def chain():
    if not shutil.which('xacro') or not os.path.exists(XACRO):
        pytest.skip('xacro or jetrover_description not available')
    return load_chain(subprocess.run(['xacro', XACRO], check=True, capture_output=True, text=True).stdout)


def look_floor():
    g = [s for s in ET.parse(SRDF).getroot().findall('group_state') if s.get('name') == 'look_floor'][0]
    d = {j.get('name'): float(j.get('value')) for j in g.findall('joint')}
    return {n: d.get(n, 0.0) for n in ARM_JOINTS}


def tip_of(chain, q):
    t = fk(chain, q)
    return t[:3, 3] + [0, 0, FOOT_Z] + TOOL_M * t[:3, 2], t[:3, :3]


def run_servo(chain, cube, seconds=30.0, dt=0.02, cfg=DEFAULTS):
    """Integrate cube_servo + bridge (guards, DLS) from look_floor; return final error, max |q|, tilt."""
    q = look_floor()
    peak = 0.0
    for _ in range(int(seconds / dt)):
        tip, rot = tip_of(chain, q)
        task, err = servo_task(tip, rot, q['joint1'], (*cube, CUBE_TOP), cfg)
        jac = task_jacobian(chain, q)
        task, _ = guard_workspace(task, fk(chain, q), q['joint1'], GUARD_DEFAULTS, FOOT_Z)   # as the node does
        task, _ = hold_limits(task, jac, [q[j] for j in ARM_JOINTS[:4]], cfg)
        task, _ = guard_workspace(task, fk(chain, q), q['joint1'], GUARD_DEFAULTS, FOOT_Z)   # then the bridge
        qd = joint_velocities(jac, task)
        for i, n in enumerate(ARM_JOINTS[:4]):
            q[n] += qd[i] * dt
        peak = max(peak, max(abs(q[n]) for n in ARM_JOINTS[:4]))
    tip, rot = tip_of(chain, q)
    return err, peak, math.degrees(signed_tilt(rot, q['joint1']))


def test_saturate_keeps_direction():
    v = saturate(np.array([0.3, 0.4, 0.0]), 0.05)
    assert np.linalg.norm(v) == pytest.approx(0.05)
    assert v[0] / v[1] == pytest.approx(0.75)
    assert np.allclose(saturate(np.array([0.01, 0, 0]), 0.05), [0.01, 0, 0])


def test_servo_task_points_at_the_goal_above_the_cube():
    rot = np.diag([1.0, -1.0, -1.0])                    # tool straight down / 도구 수직 아래
    task, err = servo_task((0.25, 0.0, 0.24), rot, 0.0, (0.25, 0.0, 0.03), DEFAULTS)
    assert err == pytest.approx(0.05)                   # goal z 0.03 + 0.16 = 0.19 / 목표 0.19
    assert task[2] == pytest.approx(-0.03)              # saturated at max_speed / 포화
    assert task[3] == pytest.approx(0.0)


def test_signed_tilt_sign_matches_the_pitch_direction():
    lean_out = np.array([[0, 0, math.sin(0.2)], [0, 1, 0], [0, 0, -math.cos(0.2)]])   # column z = tool axis
    assert signed_tilt(lean_out, 0.0) == pytest.approx(0.2)    # needs a positive (down) pitch rate
    assert signed_tilt(lean_out, math.pi) == pytest.approx(-0.2)


def test_filter_smooths_and_expires():
    f = TargetFilter(0.5, 0.5)
    assert f.get(0.0) is None
    f.update((0, 0, 0), 0.0)
    f.update((0.1, 0, 0), 0.1)
    assert f.get(0.2)[0] == pytest.approx(0.05)
    assert f.get(0.7) is None                           # older than max_age -> lost / 끊김


def test_hold_limits_stops_a_joint_moving_into_its_limit(chain):
    q = dict(zip(ARM_JOINTS, (0.0, -0.2, 1.62, 1.0, 0.0)))   # joint3 inside the soft zone
    jac = task_jacobian(chain, q)
    task = np.array([-0.03, 0.0, 0.0, 0.0])            # pulling in bends joint3 further / 당기면 joint3 증가
    qd_before = joint_velocities(jac, task)
    assert qd_before[2] > 0
    held_task, held = hold_limits(task, jac, [q[j] for j in ARM_JOINTS[:4]], DEFAULTS)
    assert held == 2
    assert joint_velocities(jac, held_task)[2] < 0.01 * qd_before[2] + 1e-3   # (almost) stopped / 거의 정지


@pytest.mark.parametrize('cube', [(0.27, 0.12), (0.18, 0.05), (0.18, -0.11), (0.25, -0.05)])
def test_arrives_above_the_cube_inside_the_joint_limits(chain, cube):
    err, peak, tilt = run_servo(chain, cube)
    assert err < DEFAULTS['arrive_tol']
    assert peak <= 1.70
