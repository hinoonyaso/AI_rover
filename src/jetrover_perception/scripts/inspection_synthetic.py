#!/usr/bin/env python3
# 한글: 설비 점검 판정기 시험용 합성 영상(prd/equipment-inspection.md). 게이지·밸브 RGB와 통로 깊이 영상을
#       정답과 함께 만든다. 조명·흐림·잡음·원근·위치 흔들림을 넣는다. 실제 설비 영상의 대체가 아니다.
"""Synthetic test images for the inspection judges (prd/equipment-inspection.md).

gauge_image(value, cfg, rng, ...) -> (640x360 RGB, truth)   analog dial with ticks, numbers, needle
All images come with their ground truth; variation: lighting, blur, noise, perspective, position jitter.
Not a substitute for real equipment images.
"""
import math

import cv2
import numpy as np

from gauge_reader import needle_angle_for_value

W, H = 640, 360


def _background(rng):
    img = np.full((H, W, 3), rng.integers(60, 140), np.uint8)
    for _ in range(12):     # clutter rectangles / 배경 잡동사니
        x, y = int(rng.integers(0, W)), int(rng.integers(0, H))
        cv2.rectangle(img, (x, y), (x + int(rng.integers(10, 80)), y + int(rng.integers(10, 80))),
                      [int(v) for v in rng.integers(30, 200, 3)], -1)
    return img


def _pt(cx, cy, r, deg):
    a = math.radians(deg)
    return int(round(cx + r * math.cos(a))), int(round(cy - r * math.sin(a)))


def _finish(img, rng, light, blur, noise, tilt_deg, center):
    """Perspective tilt around the dial centre, lighting, blur, noise. / 원근·조명·흐림·잡음."""
    if tilt_deg:
        ax = math.radians(tilt_deg) * (1 if rng.random() < 0.5 else -1)
        cx, cy = center
        s = math.cos(ax)
        if rng.random() < 0.5:       # tilt about the vertical axis: x squeezed / 세로축 기울기
            src = np.float32([[cx - 100, cy - 100], [cx + 100, cy - 100], [cx + 100, cy + 100], [cx - 100, cy + 100]])
            k = 100 * s
            d = 100 * 0.15 * math.sin(ax)
            dst = np.float32([[cx - k, cy - 100 - d], [cx + k, cy - 100 + d], [cx + k, cy + 100 - d], [cx - k, cy + 100 + d]])
        else:                        # tilt about the horizontal axis / 가로축 기울기
            src = np.float32([[cx - 100, cy - 100], [cx + 100, cy - 100], [cx + 100, cy + 100], [cx - 100, cy + 100]])
            k = 100 * s
            d = 100 * 0.15 * math.sin(ax)
            dst = np.float32([[cx - 100 - d, cy - k], [cx + 100 + d, cy - k], [cx + 100 - d, cy + k], [cx - 100 + d, cy + k]])
        img = cv2.warpPerspective(img, cv2.getPerspectiveTransform(src, dst), (W, H), borderMode=cv2.BORDER_REPLICATE)
    img = np.clip(img.astype(np.float32) * light, 0, 255)
    if blur > 0:
        img = cv2.GaussianBlur(img, (0, 0), blur)
    img = img + rng.normal(0, noise, img.shape)
    return np.clip(img, 0, 255).astype(np.uint8)


def gauge_image(value, cfg, rng, roi=(220, 40, 200, 200), radius=None, jitter=15, light=1.0, blur=0.0,
                noise=3.0, tilt_deg=0.0, needle=True):
    """Gauge photo with the needle at `value`; truth has the true value and dial. / 정답 값의 게이지 영상."""
    img = _background(rng)
    x, y, w, h = roi
    # Fixed dial size (Gazebo: radius 74 px) - a wider ROI must not grow the dial. / 영역을 넓혀도 눈금판 크기는 고정.
    r = radius or 80.0
    cx = x + w / 2 + rng.uniform(-jitter, jitter)
    cy = y + h / 2 + rng.uniform(-jitter, jitter)
    c = (int(round(cx)), int(round(cy)))
    cv2.circle(img, c, int(r + 6), (40, 40, 40), -1, cv2.LINE_AA)          # bezel / 테두리
    cv2.circle(img, c, int(r), (235, 235, 228), -1, cv2.LINE_AA)           # face / 눈금판
    sweep = (cfg['min_angle_deg'] - cfg['max_angle_deg']) % 360.0
    span = cfg['max_value'] - cfg['min_value']
    for i in range(51):                                                    # ticks / 눈금
        a = cfg['min_angle_deg'] - sweep * i / 50
        major = i % 5 == 0
        cv2.line(img, _pt(cx, cy, r * (0.78 if major else 0.85), a), _pt(cx, cy, r * 0.95, a), (20, 20, 20),
                 2 if major else 1, cv2.LINE_AA)
        if i % 10 == 0:
            label = f'{cfg["min_value"] + span * i / 50:g}'
            tx, ty = _pt(cx, cy, r * 0.64, a)
            cv2.putText(img, label, (tx - 6 * len(label), ty + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.4 * r / 84,
                        (30, 30, 30), 1, cv2.LINE_AA)
    lo, hi = cfg['normal_range']                                           # green normal arc / 정상 구간
    a_lo, a_hi = needle_angle_for_value(lo, cfg), needle_angle_for_value(hi, cfg)
    cv2.ellipse(img, c, (int(r * 0.9), int(r * 0.9)), 0, -a_lo, -a_hi + (360 if a_hi > a_lo else 0),
                (60, 160, 60), 3, cv2.LINE_AA)
    angle = needle_angle_for_value(value, cfg)
    if needle:
        cv2.line(img, _pt(cx, cy, r * 0.18, angle + 180), _pt(cx, cy, r * 0.82, angle), (15, 15, 15),
                 max(2, int(r / 28)), cv2.LINE_AA)
    cv2.circle(img, c, int(r * 0.08), (25, 25, 25), -1, cv2.LINE_AA)       # hub / 축
    img = _finish(img, rng, light, blur, noise, tilt_deg, (cx, cy))
    return img, {'value': value, 'angle_deg': angle, 'center': (cx, cy), 'radius': r}


def valve_image(handle_to_pipe_deg, cfg, rng, roi=(220, 60, 200, 180), jitter=15, light=1.0, blur=0.0, noise=3.0,
                tilt_deg=0.0, roll_deg=0.0, handle=True, size=200):
    """Ball valve on a pipe along pipe_axis_deg (+ camera roll) with the red lever at the given angle.

    Truth: the lever-to-pipe angle as drawn (before tilt). 한글: 배관 위 볼 밸브, 빨간 손잡이를 주어진 각도로 그린다.
    """
    img = _background(rng)
    # Drawn at a fixed size (like the Gazebo fixture), centred in the ROI; a wider ROI must not grow the valve.
    # 한글: 고정 크기로 그린다(영역을 넓혀도 밸브가 커지지 않게).
    x, y, w0, h0 = roi
    w, h = size, 0.9 * size
    cx = x + w0 / 2 + rng.uniform(-jitter, jitter)
    cy = y + h0 / 2 + rng.uniform(-jitter, jitter)
    pipe = cfg['pipe_axis_deg'] + roll_deg
    L = 0.48 * w
    cv2.line(img, _pt(cx, cy, L, pipe), _pt(cx, cy, L, pipe + 180), (150, 150, 155), int(0.16 * h), cv2.LINE_AA)
    for s in (+1, -1):                                                    # flanges / 플랜지
        fx, fy = _pt(cx, cy, 0.36 * w, pipe + (0 if s > 0 else 180))
        cv2.line(img, _pt(fx, fy, 0.14 * h, pipe + 90), _pt(fx, fy, 0.14 * h, pipe - 90), (110, 110, 115),
                 int(0.05 * w), cv2.LINE_AA)
    body = cv2.boxPoints(((cx, cy), (0.30 * w, 0.26 * h), -pipe))
    cv2.fillPoly(img, [body.astype(np.int32)], (70, 70, 75), cv2.LINE_AA)
    lever = pipe + handle_to_pipe_deg
    if handle:
        cv2.line(img, _pt(cx, cy, 0.06 * w, lever + 180), _pt(cx, cy, 0.40 * w, lever), (200, 25, 25),
                 max(6, int(0.06 * w)), cv2.LINE_AA)
        cv2.circle(img, (int(cx), int(cy)), int(0.045 * w), (60, 60, 60), -1, cv2.LINE_AA)
    img = _finish(img, rng, light, blur, noise, tilt_deg, (cx, cy))
    return img, {'handle_to_pipe_deg': handle_to_pipe_deg, 'center': (cx, cy)}


# ---- aisle depth / 통로 깊이 ----
DEPTH_INTRINSICS = (460.0, 460.0, 320.0, 180.0)         # fx, fy, cx, cy (640x360, synthetic) / 합성용


def camera_in_map(robot_pose, pitch_down_deg=45.0, offset=(0.162, -0.013, 0.348), extra_tilt_deg=(0.0, 0.0)):
    """4x4 map <- camera optical frame for a robot at (x, y, yaw) with the arm at home. / 지도 <- 카메라."""
    x, y, yaw = robot_pose
    p = np.radians(pitch_down_deg + extra_tilt_deg[0])
    roll = np.radians(extra_tilt_deg[1])
    s, c = np.sin(p), np.cos(p)
    r_base = np.column_stack(((0.0, -1.0, 0.0), (-s, 0.0, -c), (c, 0.0, -s)))   # optical -> base (pitched)
    cr, sr = np.cos(roll), np.sin(roll)
    r_base = np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]]) @ r_base
    cy, sy = np.cos(yaw), np.sin(yaw)
    r_map = np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]])
    t = np.eye(4)
    t[:3, :3] = r_map @ r_base
    t[:3, 3] = np.array([x, y, 0.0]) + r_map @ np.asarray(offset)
    return t


def aisle_depth(robot_pose, boxes, rng, noise_mm=4.0, true_tilt_deg=(0.0, 0.0), dropout=0.02, pitch_down_deg=45.0):
    """Depth image (mm) of the floor z=0 plus axis-aligned boxes (xmin, xmax, ymin, ymax, zmax) in the map.

    true_tilt_deg: camera pose error the judge does not know about (pitch, roll). / 판정기가 모르는 실제 기울기 오차.
    """
    t = camera_in_map(robot_pose, pitch_down_deg, extra_tilt_deg=true_tilt_deg)
    fx, fy, cx, cy = DEPTH_INTRINSICS
    vs, us = np.indices((H, W)).astype(float)
    d = np.stack(((us - cx) / fx, (vs - cy) / fy, np.ones_like(us)), axis=-1)
    r = d @ t[:3, :3].T
    o = t[:3, 3]
    with np.errstate(divide='ignore', invalid='ignore'):
        s = np.where(r[..., 2] < 0, -o[2] / r[..., 2], np.inf)
        for b in boxes:
            lo = np.array([b[0], b[2], 0.0]) - o
            hi = np.array([b[1], b[3], b[4]]) - o
            t1, t2 = lo / r, hi / r
            near = np.max(np.minimum(t1, t2), axis=-1)
            far = np.min(np.maximum(t1, t2), axis=-1)
            hit = (near <= far) & (near > 0)
            s = np.where(hit & (near < s), near, s)
    depth = np.where(np.isfinite(s) & (s < 4.0), s * 1000.0 + rng.normal(0, noise_mm, s.shape), 0)
    depth[rng.random(depth.shape) < dropout] = 0
    return np.clip(depth, 0, 65535).astype(np.uint16)
