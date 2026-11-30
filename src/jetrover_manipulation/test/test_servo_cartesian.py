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
from servo_cartesian_bridge import (ARM_JOINTS, fk, joint_velocities, load_chain,  # noqa: E402, I100
                                    pitch_axis, task_jacobian, twist_to_task)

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
