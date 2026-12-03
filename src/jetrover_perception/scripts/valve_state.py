#!/usr/bin/env python3
# 한글: 1/4회전 밸브 상태 판정(prd/equipment-inspection.md I3). 등록 영역 안에서 손잡이를 색으로 분할하고 주성분 방향을
#       배관 방향과 비교한다: 평행 = OPEN, 수직 = CLOSED, 사이 = 부분 열림(unknown). 관측이 부족하면 unknown.
#       고전 CV만 사용(YOLO 없음), 실제 밸브로 검증한 값 아님.
"""Quarter-turn valve state (prd/equipment-inspection.md I3), classical CV only.

read_frame(image, roi, cfg) -> handle blob by colour inside the ROI, its principal direction, angle to the
                              registered pipe axis: <= open_max_deg OPEN, >= closed_min_deg CLOSED, between
                              = partly open (unknown).
read(frames, roi, cfg)      -> verdict when enough frames agree; normal if it matches normal_state.
Angles: image degrees, 0 = right, counter-clockwise positive (y up), handle directions modulo 180.
"""
import cv2
import numpy as np

MIN_AREA_FRACTION = 0.004        # handle blob area / ROI area / 손잡이 최소 면적 비율
MIN_ELONGATION = 2.5             # major/minor axis ratio; below = seen end-on or not a lever / 길쭉함
# A second handle-coloured blob at least this fraction of the largest makes the handle ambiguous: in the
# synthetic set a red box next to the valve was taken for the lever and read exactly 0 or 90 deg (5/300,
# 2026-12-03). 한글: 손잡이 색 덩어리가 둘 이상 비슷한 크기면 어느 쪽이 손잡이인지 모르므로 unknown.
AMBIGUOUS_FRACTION = 0.5
# Lever pixels must come within this fraction of min(ROI w, h) of the ROI centre (valve hub). / 허브 근접 기준
# 0.35 -> 0.6 (I6 rerun 2026-12-03): with the robot 5 cm aside the lever's nearest pixel was 81 px from the ROI centre.
# 한글: 로봇이 5 cm 옆이면 레버 가장 가까운 점이 영역 중심에서 81 px였다.
HUB_DISTANCE_FRACTION = 0.6


def _unknown(reason, **extra):
    return {'state': 'unknown', 'reason': reason, **extra}


def handle_mask(rgb_crop, hue_ranges):
    """Binary mask of handle-coloured pixels. / 손잡이 색 픽셀."""
    hsv = cv2.cvtColor(rgb_crop, cv2.COLOR_RGB2HSV)
    mask = np.zeros(hsv.shape[:2], np.uint8)
    for low, high in hue_ranges:
        mask |= cv2.inRange(hsv, (int(low), 100, 50), (int(high), 255, 255))
    return cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))


def _blob_direction(labels, k):
    ys, xs = np.nonzero(labels == k)
    pts = np.stack([xs, -ys], axis=1).astype(float)      # y up / y 위쪽
    pts -= pts.mean(axis=0)
    evals, evecs = np.linalg.eigh(np.cov(pts.T))
    major = evecs[:, 1]
    elongation = float(np.sqrt(evals[1] / max(evals[0], 1e-9)))
    return float(np.degrees(np.arctan2(major[1], major[0])) % 180.0), elongation, int(len(xs))


def handle_direction(mask, min_area=0, hub=None, max_hub_distance=None):
    """(angle_deg mod 180, elongation, area) of the lever blob, None, or 'ambiguous'. / 손잡이 덩어리 방향.

    Candidates are blobs of at least min_area that are elongated like a lever; stubby blobs of the same
    colour (a red box nearby) are ignored. Two comparable lever-like blobs -> 'ambiguous'.
    한글: 손잡이처럼 길쭉한 덩어리만 후보. 비슷한 크기의 후보가 둘이면 'ambiguous'.
    """
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    blobs = [(int(stats[k, cv2.CC_STAT_AREA]), k) for k in range(1, count)
             if stats[k, cv2.CC_STAT_AREA] >= max(min_area, 20)]
    if hub is not None:
        # The lever is attached at the valve hub (the registered valve centre = ROI centre): drop blobs that do
        # not come near it, e.g. a red bar at the ROI edge (I6, 2026-12-03). 한글: 손잡이는 밸브 중심에 붙어 있다 →
        # 중심 가까이 오지 않는 덩어리(영역 가장자리의 빨간 막대 등)는 뺀다.
        ys, xs = np.indices(labels.shape)
        near = []
        for area, k in blobs:
            sel = labels == k
            d = np.min(np.hypot(xs[sel] - hub[0], ys[sel] - hub[1]))
            if d <= max_hub_distance:
                near.append((area, k))
        blobs = near
    if not blobs:
        return None
    described = sorted(((area, k, _blob_direction(labels, k)) for area, k in blobs), reverse=True)
    levers = [d for d in described if d[2][1] >= MIN_ELONGATION]
    if not levers:
        return described[0][2]          # reported as not elongated / 길쭉하지 않음으로 보고
    if len(levers) > 1 and levers[1][0] >= AMBIGUOUS_FRACTION * levers[0][0]:
        return 'ambiguous'
    return levers[0][2]


def angle_to_pipe(handle_deg, pipe_deg):
    """Smallest angle (0..90) between two undirected lines. / 두 직선 사이 각(0~90)."""
    d = abs(handle_deg - pipe_deg) % 180.0
    return min(d, 180.0 - d)


def read_frame(image, roi, cfg):
    """One RGB frame -> {'state': open|closed, 'angle_to_pipe_deg'} or unknown. / 한 장 판정."""
    if not isinstance(image, np.ndarray) or image.ndim != 3 or image.dtype != np.uint8:
        return _unknown('bad_image')
    x, y, w, h = roi
    mask = handle_mask(image[y:y + h, x:x + w], cfg['handle_hue'])
    found = handle_direction(mask, MIN_AREA_FRACTION * w * h, hub=(w / 2, h / 2),
                             max_hub_distance=HUB_DISTANCE_FRACTION * min(w, h))
    if found == 'ambiguous':
        return _unknown('ambiguous_handle')
    if found is None or found[2] < MIN_AREA_FRACTION * w * h:
        return _unknown('handle_not_found')
    direction, elongation, area = found
    if elongation < MIN_ELONGATION:
        return _unknown('handle_not_elongated', elongation=round(elongation, 2))
    d = angle_to_pipe(direction, cfg['pipe_axis_deg'])
    if d <= cfg['open_max_deg']:
        state = 'open'
    elif d >= cfg['closed_min_deg']:
        state = 'closed'
    else:
        return _unknown('partially_open', angle_to_pipe_deg=round(d, 1))
    return {'state': state, 'angle_to_pipe_deg': d, 'handle_deg': direction, 'area': area}


def read(frames, roi, cfg, min_frames=3, min_agreement=0.8):
    """Verdict over frames: normal / abnormal (with 'valve' = open|closed) or unknown. / 여러 장 판정."""
    readings = [read_frame(f, roi, cfg) for f in frames]
    states = [r['state'] for r in readings if r['state'] in ('open', 'closed')]
    base = {'frames': len(frames), 'read_frames': len(states)}
    if len(states) < min_frames:
        reasons = sorted({r['reason'] for r in readings if r['state'] == 'unknown'})
        return _unknown('insufficient_readings', **base, frame_reasons=reasons)
    top = max(('open', 'closed'), key=states.count)
    if states.count(top) < min_agreement * len(frames):
        return _unknown('inconsistent_readings', **base, open=states.count('open'), closed=states.count('closed'))
    angles = [r['angle_to_pipe_deg'] for r in readings if r['state'] == top]
    return {'state': 'normal' if top == cfg['normal_state'] else 'abnormal', 'valve': top,
            'normal_state': cfg['normal_state'], 'angle_to_pipe_deg': round(float(np.median(angles)), 1), **base}
