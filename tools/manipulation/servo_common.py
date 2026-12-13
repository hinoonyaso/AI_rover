#!/usr/bin/env python3
# 한글: MoveIt Servo 도구 공통 함수(ROS 없이 시험 가능). 5축 팔이라 제어 축은 위치 x·y·z + 숙임(pitch)
#       (prd/moveit-servo.md). 숙임 축은 팔이 놓인 수직 평면의 법선(joint1 각도로 정함)이다.
"""Shared helpers for the MoveIt Servo tools (pure, testable without ROS).

The arm has 5 joints, so the controlled task axes are x, y, z (base_link) and the tool pitch
(prd/moveit-servo.md). The pitch axis is the normal of the vertical plane the arm lies in, which
joint1 sets: rotating about it tips the tool down/up without twisting the wrist.
Tool axis = z of end_effector_link (points down when the gripper points at the floor).
"""
import math

import numpy as np

# key -> (task index, sign); task = (x, y, z, pitch). / 키 -> (작업 축, 부호)
KEYMAP = {
    'w': (0, +1), 's': (0, -1),      # forward / back (base x) / 앞뒤
    'a': (1, +1), 'd': (1, -1),      # left / right (base y) / 좌우
    'r': (2, +1), 'f': (2, -1),      # up / down / 위아래
    'q': (3, +1), 'e': (3, -1),      # tool pitch down / up / 숙이기·들기
}


def pitch_axis(joint1):
    """Return the unit axis (base_link) about which a positive rate tips the tool DOWN for this joint1.

    The arm plane contains base z and the direction (cos j1, sin j1, 0); tipping the tool down
    (toward -z) while facing that direction is a rotation about (-sin j1, cos j1, 0) with a positive
    angle: forward x rotates toward -z about +y. 한글: 양의 속도가 도구를 아래로 숙이는 축.
    """
    return np.array([-math.sin(joint1), math.cos(joint1), 0.0])


def task_twist(linear_xyz, pitch_rate, joint1):
    """(linear[3], angular[3]) in base_link for the 4 task axes. / 4축 명령 -> 기저 좌표 twist."""
    return np.asarray(linear_xyz, dtype=float), pitch_rate * pitch_axis(joint1)


def key_task(key, linear_speed, pitch_speed):
    """Task command (vx, vy, vz, pitch_rate) for one key; zeros for any other key."""
    task = np.zeros(4)
    if key in KEYMAP:
        axis, sign = KEYMAP[key]
        task[axis] = sign * (pitch_speed if axis == 3 else linear_speed)
    return task


def clamp_task(task, linear_max, pitch_max):
    """Saturate the linear part by its norm and the pitch rate by magnitude. / 속도 상한."""
    task = np.asarray(task, dtype=float).copy()
    norm = np.linalg.norm(task[:3])
    if norm > linear_max > 0:
        task[:3] *= linear_max / norm
    task[3] = max(-pitch_max, min(pitch_max, task[3]))
    return task


def quat_to_matrix(x, y, z, w):
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def tool_pitch(rotation):
    """Angle (rad) of the tool axis below horizontal: 0 level, +pi/2 straight down. / 도구 숙임 각."""
    tool_z = np.asarray(rotation)[:, 2]
    return math.asin(max(-1.0, min(1.0, -tool_z[2])))


def servo_slow_time(samples, t_ref, frac=0.1, window=0.5):
    """Seconds from t_ref until Servo's commanded joint speed drops below frac of its level before t_ref.

    samples: [(sim time, max |joint velocity| of the first point Servo sent)]. The level is the median over
    `window` s before t_ref. Stop criterion of S3/S4 (user decision 2026-12-14: judged on Servo's output; the
    Gazebo joints then trail the position command by ~0.5 s). Returns None if it never drops.
    한글: Servo 출력 관절 속도가 t_ref 직전 수준의 frac 아래로 떨어지기까지의 시간(S3·S4 정지 기준, 사용자 결정).
    """
    before = sorted(v for t, v in samples if t_ref - window <= t <= t_ref)
    if not before or before[len(before) // 2] <= 0:
        return None
    level = before[len(before) // 2]
    for t, v in sorted(samples):
        if t >= t_ref and v < frac * level:
            return t - t_ref
    return None
