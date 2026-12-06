#!/usr/bin/env python3
# 한글: 아날로그 게이지 판독(prd/equipment-inspection.md I2). 등록 영역 안에서 눈금판 원을 찾고(Hough), 중심에서
#       방사 방향으로 가장 어두운 각도를 바늘로 본 뒤 눈금 보정으로 값을 낸다. 관측이 부족하면 unknown —
#       정상으로 보고하지 않는다. 고전 CV만 사용(YOLO 없음), 실제 계기로 검증한 값 아님.
"""Analog gauge reading (prd/equipment-inspection.md I2), classical CV only.

read_frame(image, roi, cfg)  -> one frame: dial circle (Hough inside the registered ROI), needle angle
                               (darkest radial direction in the 20-60 % radius band, away from the
                               tick marks and numbers), value from the scale calibration.
read(frames, roi, cfg)      -> verdict over several frames: median value, spread check, normal range.
Angles: image degrees, 0 = right (+x), counter-clockwise positive; the dial sweeps clockwise from
min_angle_deg to max_angle_deg. Anything not observed well enough is 'unknown' with a reason.
"""
import cv2
import numpy as np

ANGLE_STEP_DEG = 1.0
BAND = (0.20, 0.60)              # radial band sampled for the needle (fraction of the dial radius)
MIN_CONTRAST = 4.0               # needle darkness above the median, in robust standard deviations
SCALE_MARGIN_DEG = 4.0           # tolerated needle angle beyond the scale ends / 눈금 끝 넘어 허용 각도


def _unknown(reason, **extra):
    return {'state': 'unknown', 'reason': reason, **extra}


def find_dial(gray, roi):
    """(cx, cy, r) of the dial in full-image pixels, or None. / 눈금판 원(전체 영상 좌표)."""
    x, y, w, h = roi
    crop = cv2.medianBlur(gray[y:y + h, x:x + w], 5)
    size = min(w, h)
    # minRadius 0.25 -> 0.15 of the ROI (2026-12-06): arriving ~6 cm farther made the dial r~63 px, below
    # 0.25 x 260 = 65 px, and it was not found. 한글: 조금 멀리 서면 눈금판이 최소 반지름보다 작아 못 찾았다.
    circles = cv2.HoughCircles(crop, cv2.HOUGH_GRADIENT, dp=1.2, minDist=size,
                               param1=100, param2=30, minRadius=int(0.15 * size), maxRadius=int(0.55 * size))
    if circles is None:
        return None
    # Largest circle whose centre is well inside the ROI. / ROI 안쪽 중심의 가장 큰 원.
    best = None
    for cx, cy, r in circles[0]:
        if r < cx < w - r * 0.6 and r * 0.6 < cy < h - r * 0.6 and (best is None or r > best[2]):
            best = (float(cx) + x, float(cy) + y, float(r))
    if best is None:
        cx, cy, r = circles[0][0]
        best = (float(cx) + x, float(cy) + y, float(r))
    return best


def fit_rim(gray, dial):
    """Perspective correction: ellipse fitted to the face/bezel edge -> (centre, 2x2 circle->image map, radius).

    A tilted dial images as an ellipse, which bent needle angles by up to ~5 % of full scale at 20 deg
    tilt (synthetic, 2026-12-03). Rim points = strongest bright-to-dark step along rays from the Hough
    centre; the ellipse's affine map is used to sample the needle in "front-view" angles.
    한글: 기울어진 눈금판은 타원으로 보여 바늘 각도가 휜다 → 테두리 타원을 맞춰 정면 각도로 바늘을 샘플링한다.
    Falls back to the Hough circle (identity map) when the fit is implausible. / 맞춤이 이상하면 원 그대로.
    """
    cx, cy, r = dial
    angles = np.radians(np.arange(0.0, 360.0, 5.0))
    radii = r * np.linspace(0.75, 1.35, 61)
    xs = (cx + np.outer(np.cos(angles), radii)).astype(np.float32)
    ys = (cy - np.outer(np.sin(angles), radii)).astype(np.float32)
    prof = cv2.remap(cv2.GaussianBlur(gray, (0, 0), 1.0).astype(np.float32), xs, ys, cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_REPLICATE)
    step = prof[:, :-1] - prof[:, 1:]                      # bright -> dark going outward / 밖으로 밝음->어두움
    k = np.argmax(step, axis=1)
    strong = step[np.arange(len(k)), k] > 25
    pts = np.stack([xs[np.arange(len(k)), k], ys[np.arange(len(k)), k]], axis=1)[strong]
    identity = ((cx, cy), np.eye(2), r)
    if len(pts) < 24:
        return identity
    (ex, ey), (d1, d2), ang = cv2.fitEllipse(pts.astype(np.float32))
    a, b = max(d1, d2) / 2, min(d1, d2) / 2
    if not (0.5 * r < a < 1.6 * r and b / a > 0.6 and np.hypot(ex - cx, ey - cy) < 0.3 * r):
        return identity
    # Unit-circle direction (math angles, y up) -> image offset: rotate the axes of the ellipse.
    # 한글: 원 위 방향 -> 영상 위치. 타원 축 방향(OpenCV 각도, d1 축)으로 늘린다.
    t = np.radians(ang)
    u1 = np.array([np.cos(t), -np.sin(t)])                 # d1 axis in "y up" coordinates / d1 축
    u2 = np.array([np.sin(t), np.cos(t)])
    m = np.column_stack([u1, u2]) @ np.diag([d1 / 2 / a, d2 / 2 / a]) @ np.column_stack([u1, u2]).T
    return (float(ex), float(ey)), m, float(a)


def needle_angle(gray, center, radius, warp=None):
    """(angle_deg, contrast) of the darkest radial direction. / 가장 어두운 방사 방향과 대비.

    warp: 2x2 map from front-view directions to image offsets (fit_rim); angles are then front-view.
    """
    cx, cy = center
    angles = np.radians(np.arange(0.0, 360.0, ANGLE_STEP_DEG))
    radii = radius * np.linspace(BAND[0], BAND[1], 24)
    dirs = np.stack([np.cos(angles), np.sin(angles)], axis=1)          # y up / y 위쪽
    if warp is not None:
        dirs = dirs @ np.asarray(warp).T
    xs = cx + np.outer(dirs[:, 0], radii)
    ys = cy - np.outer(dirs[:, 1], radii)              # image y grows downward / 영상 y는 아래로
    samples = cv2.remap(gray.astype(np.float32), xs.astype(np.float32), ys.astype(np.float32),
                        cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    darkness = 255.0 - samples.mean(axis=1)
    darkness = np.convolve(np.r_[darkness[-2:], darkness, darkness[:2]], np.ones(5) / 5, mode='valid')
    peak = int(np.argmax(darkness))
    spread = 1.4826 * np.median(np.abs(darkness - np.median(darkness))) + 1e-6
    contrast = float((darkness[peak] - np.median(darkness)) / spread)
    # Sub-degree refinement by a parabola through the peak. / 꼭짓점 포물선 보간.
    left, mid, right = darkness[peak - 1], darkness[peak], darkness[(peak + 1) % len(darkness)]
    denom = left - 2 * mid + right
    offset = 0.5 * (left - right) / denom if denom < 0 else 0.0
    return ((peak + offset) * ANGLE_STEP_DEG) % 360.0, contrast


def angle_to_value(angle_deg, cfg):
    """Scale value for a needle angle, or None outside the scale (+- margin). / 각도 -> 값."""
    sweep = (cfg['min_angle_deg'] - cfg['max_angle_deg']) % 360.0
    travel = (cfg['min_angle_deg'] - angle_deg) % 360.0      # clockwise from the min mark / 최소 눈금부터 시계 방향
    if travel > sweep + SCALE_MARGIN_DEG:
        if 360.0 - travel <= SCALE_MARGIN_DEG:                # just below the min mark / 최소 눈금 바로 아래
            travel = 0.0
        else:
            return None
    travel = min(travel, sweep)
    return cfg['min_value'] + travel / sweep * (cfg['max_value'] - cfg['min_value'])


def read_frame(image, roi, cfg):
    """One RGB frame -> {'value', 'angle_deg', 'dial', 'contrast'} or unknown. / 한 장 판독."""
    if not isinstance(image, np.ndarray) or image.ndim != 3 or image.dtype != np.uint8:
        return _unknown('bad_image')
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    dial = find_dial(gray, roi)
    if dial is None:
        return _unknown('dial_not_found')
    center, warp, radius = fit_rim(gray, dial)
    angle, contrast = needle_angle(gray, center, radius, warp)
    if contrast < MIN_CONTRAST:
        return _unknown('needle_unclear', dial=dial, contrast=round(contrast, 1))
    value = angle_to_value(angle, cfg)
    if value is None:
        return _unknown('needle_outside_scale', dial=dial, angle_deg=round(angle, 1))
    return {'state': 'read', 'value': value, 'angle_deg': angle, 'dial': dial, 'contrast': contrast}


def read(frames, roi, cfg, min_frames=3, max_spread_fraction=0.02):
    """Verdict over frames: normal / abnormal / unknown with the median value. / 여러 장 판정."""
    readings = [read_frame(f, roi, cfg) for f in frames]
    values = [r['value'] for r in readings if r['state'] == 'read']
    full_scale = cfg['max_value'] - cfg['min_value']
    base = {'frames': len(frames), 'read_frames': len(values), 'unit': cfg.get('unit', '')}
    if len(values) < min_frames:
        reasons = sorted({r['reason'] for r in readings if r['state'] == 'unknown'})
        return _unknown('insufficient_readings', **base, frame_reasons=reasons)
    spread = float(np.percentile(values, 90) - np.percentile(values, 10))
    if spread > max_spread_fraction * full_scale:
        return _unknown('unstable_reading', **base, spread=round(spread, 3))
    value = float(np.median(values))
    low, high = cfg['normal_range']
    state = 'normal' if low <= value <= high else 'abnormal'
    return {'state': state, 'value': round(value, 3), 'normal_range': [low, high], **base,
            'spread': round(spread, 3)}


def needle_angle_for_value(value, cfg):
    """Inverse of angle_to_value (used by the synthetic generator and Gazebo fixtures). / 값 -> 각도."""
    sweep = (cfg['min_angle_deg'] - cfg['max_angle_deg']) % 360.0
    frac = (value - cfg['min_value']) / (cfg['max_value'] - cfg['min_value'])
    return (cfg['min_angle_deg'] - frac * sweep) % 360.0
