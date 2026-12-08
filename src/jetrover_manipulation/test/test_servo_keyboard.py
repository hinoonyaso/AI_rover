# 한글: servo_keyboard.py의 키 → 손끝 속도 로직 시험(ROS·터미널 없이). 체크리스트 16 S3.
# Unit tests for the keyboard teleop logic (no ROS, no terminal).
import math
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts'))
from servo_keyboard import KEYMAP, KeyTeleop, pitch_angular  # noqa: E402


def test_each_key_moves_one_axis_with_sign():
    for key, (axis, sign) in KEYMAP.items():
        t = KeyTeleop()
        t.on_key(key, 0.0)
        cmd = t.command(0.01)
        speed = t.linear if axis < 3 else t.angular
        assert cmd[axis] == pytest.approx(sign * speed)
        assert all(v == 0.0 for i, v in enumerate(cmd) if i != axis)


def test_release_after_single_press_stops_within_first_hold():
    t = KeyTeleop(first_hold_s=0.55, repeat_hold_s=0.15)
    t.on_key('w', 0.0)
    assert t.command(0.5)[0] > 0
    assert t.command(0.56) == [0.0, 0.0, 0.0, 0.0]


def test_release_during_auto_repeat_stops_within_repeat_hold():
    t = KeyTeleop(first_hold_s=0.55, repeat_hold_s=0.15)
    t.on_key('r', 0.0)
    for k in range(1, 20):                 # 0.5 s delay then 33 ms repeats / 반복 입력
        t.on_key('r', 0.5 + 0.033 * k)
    last = 0.5 + 0.033 * 19
    assert t.command(last + 0.14)[2] > 0
    assert t.command(last + 0.16) == [0.0, 0.0, 0.0, 0.0]   # stop < 0.5 s after release


def test_space_and_quit_stop():
    t = KeyTeleop()
    t.on_key('a', 0.0)
    t.on_key(' ', 0.1)
    assert t.command(0.1) == [0.0] * 4
    t.on_key('a', 0.2)
    t.on_key('q', 0.3)
    assert t.quit and t.command(0.3) == [0.0] * 4


def test_switching_key_changes_axis_immediately():
    t = KeyTeleop()
    t.on_key('w', 0.0)
    t.on_key('d', 0.05)
    cmd = t.command(0.06)
    assert cmd[0] == 0.0 and cmd[1] < 0


def test_speed_caps_never_exceeded():
    t = KeyTeleop(linear=1.0, angular=5.0, max_linear=0.05, max_angular=0.3)
    for _ in range(5):
        t.on_key(']', 0.0)
    for key in KEYMAP:
        t.on_key(key, 1.0)
        cmd = t.command(1.0)
        assert max(abs(v) for v in cmd[:3]) <= 0.05 + 1e-12
        assert abs(cmd[3]) <= 0.3 + 1e-12


def test_scale_steps_clamp():
    t = KeyTeleop(linear=0.04)
    for _ in range(10):
        t.on_key('[', 0.0)
    t.on_key('w', 0.0)
    assert t.command(0.0)[0] == pytest.approx(0.01)


def test_unknown_key_ignored():
    t = KeyTeleop()
    t.on_key('x', 0.0)
    assert t.command(0.0) == [0.0] * 4


def test_pitch_angular_matches_bridge_axis():
    j1 = 0.4
    ang = pitch_angular(0.2, j1)
    assert ang == pytest.approx((-math.sin(j1) * 0.2, math.cos(j1) * 0.2, 0.0))
