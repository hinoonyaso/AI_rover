# 한글: tag_align.py 순수 함수 시험(ROS 없이) — 장소 표 읽기, 태그 → 정차 자세, 관측 평균, 목표 기준 오차(10.4 L0).
# Unit tests for the pure helpers of tag_align.py.
import math
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts'))
from tag_align import goal_error, load_places, mean_tag, spread, standoff_goal  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def wall_tag(yaw_normal):
    """Vertical tag whose face normal points along yaw_normal (tag y up, z = normal)."""
    z = np.array([math.cos(yaw_normal), math.sin(yaw_normal), 0.0])
    up = np.array([0.0, 0.0, 1.0])
    return np.column_stack([np.cross(up, z), up, z])


def test_package_places_file_loads():
    places = load_places(os.path.join(HERE, '..', 'config', 'tag_places.yaml'))
    w = places['workstation']
    assert w['tag_id'] == 0 and w['standoff_m'] == 0.40 and len(w['approach']) == 3


def test_bad_standoff_rejected(tmp_path):
    f = tmp_path / 'p.yaml'
    f.write_text('places:\n  a: {tag_id: 1, standoff_m: 0.05}\n')
    with pytest.raises(ValueError):
        load_places(str(f))


def test_standoff_in_front_and_facing():
    # 태그가 -y를 보고 (1.0, 1.85)에 있으면 로봇은 (1.0, 1.45)에서 +y를 본다
    g = standoff_goal((1.0, 1.85, 0.16), wall_tag(-math.pi / 2), 0.40)
    assert g[0] == pytest.approx(1.0) and g[1] == pytest.approx(1.45) and g[2] == pytest.approx(math.pi / 2)


def test_lateral_is_robot_left():
    g = standoff_goal((0.0, 0.0, 0.2), wall_tag(math.pi), 0.5, lateral=0.1)
    # robot at (-0.5, 0) facing +x; its left is +y / 로봇 왼쪽은 +y
    assert g[0] == pytest.approx(-0.5) and g[1] == pytest.approx(0.1) and g[2] == pytest.approx(0.0)


def test_horizontal_tag_gives_none():
    assert standoff_goal((0, 0, 0), np.eye(3), 0.4) is None


def test_mean_and_spread():
    obs = [(np.array([1.0, 2.0 + d, 0.2]), wall_tag(-math.pi / 2 + math.radians(a)))
           for d, a in ((0.0, 0.0), (0.01, 1.0), (-0.01, -1.0))]
    pos, R = mean_tag(obs)
    assert pos[1] == pytest.approx(2.0)
    assert math.atan2(R[1, 2], R[0, 2]) == pytest.approx(-math.pi / 2, abs=1e-9)
    dp, da = spread(obs)
    assert dp == pytest.approx(0.01) and da == pytest.approx(1.0, abs=1e-6)


def test_goal_error_in_goal_frame():
    goal = (1.0, 1.45, math.pi / 2)
    ex, ey, eyaw = goal_error((0.98, 1.46, math.pi / 2 + 0.02), goal)
    # goal faces +y: forward = +y, left = -x / 목표가 +y를 보면 앞 = +y, 왼쪽 = -x
    assert ex == pytest.approx(0.01) and ey == pytest.approx(0.02) and eyaw == pytest.approx(0.02)
