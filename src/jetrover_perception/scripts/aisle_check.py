#!/usr/bin/env python3
# 한글: 안전통로 장애물 판정(prd/equipment-inspection.md I4). 깊이 점을 지도 좌표로 옮겨 등록한 통로 다각형 안만 남기고,
#       그 안의 바닥 평면에서 min_height 이상 솟은 점을 5 cm 격자로 묶어 물체로 본다. 통로가 충분히 안 보이면 unknown.
#       2 cm 미만의 납작한 이물질은 깊이로 못 본다(RGB 검출은 비범위).
"""Safe-aisle check (prd/equipment-inspection.md I4).

Depth -> map points -> aisle polygon -> floor plane
-> raised points (>= min_height) grouped on a 5 cm grid -> BLOCKED / CLEAR, or unknown when too little of
the aisle is seen. Heights are measured from the floor fitted in the same frame (troubleshooting/061), so
camera tilt errors cancel. Objects flatter than min_height (2 cm) are not seen by depth.
"""
import numpy as np

from floor_plane import fit_floor_plane

CELL_M = 0.05
FLOOR_WINDOW_M = 0.06            # floor candidates around the low surface / 낮은 면 주변 바닥 후보 범위
MAX_FLOOR_TILT_DEG = 12.0        # fitted floor plausibility (camera pose error) / 바닥 평면 타당성
MAX_FLOOR_OFFSET_M = 0.15
MIN_FLOOR_FRACTION = 0.6         # non-raised aisle points on the plane (within 1.5 cm) / 솟지 않은 점 중 평면 위 비율
MAX_BELOW_FRACTION = 0.10        # points > 3 cm below the plane / 평면 3 cm 아래 점 비율
MAX_OBJECT_HEIGHT_M = 1.0


def _unknown(reason, **extra):
    return {'state': 'unknown', 'reason': reason, **extra}


def inside_polygon(xy, polygon):
    """Vectorised even-odd point-in-polygon. / 점이 다각형 안인지."""
    poly = np.asarray(polygon, dtype=float)
    x, y = xy[:, 0], xy[:, 1]
    inside = np.zeros(len(xy), bool)
    for (x1, y1), (x2, y2) in zip(poly, np.roll(poly, -1, axis=0)):
        crosses = (y1 > y) != (y2 > y)
        with np.errstate(divide='ignore', invalid='ignore'):
            xi = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
        inside ^= crosses & (x < xi)
    return inside


def depth_to_map(depth_mm, intrinsics, map_from_camera, stride=4):
    """Optical-frame depth image -> Nx3 map points (sampled every `stride` px). / 깊이 -> 지도 좌표 점."""
    fx, fy, cx, cy = intrinsics
    d = depth_mm[::stride, ::stride].astype(np.float32) / 1000.0
    vs, us = np.indices(d.shape)
    us, vs = us * stride, vs * stride
    valid = d > 0
    z = d[valid]
    cam = np.stack([(us[valid] - cx) * z / fx, (vs[valid] - cy) * z / fy, z], axis=1)
    return cam @ map_from_camera[:3, :3].T + map_from_camera[:3, 3]


def _cells(xy, origin):
    return np.floor((xy - origin) / CELL_M).astype(int)


def robust_floor(pts):
    """Floor plane from the lowest surface inside the aisle, or None when the fit is not trustworthy.

    Candidates are taken relative to the low surface (25th height percentile), not to z = 0: with the camera
    pose off (the real robot's camera TF was ~7 deg / 5 cm off, troubleshooting/061; a robot tilted on an
    edge in Gazebo put the floor at -9 cm) an absolute +-8 cm window kept only part of the floor, the plane
    tilted and a 5 cm box was reported CLEAR (I6, 2026-12-03). Seed on the lowest 40 %, refine within 1.5 cm,
    then reject implausible fits so a bad floor gives unknown, never CLEAR.
    한글: 바닥 후보를 z = 0이 아니라 낮은 면(높이 25 백분위) 기준으로 잡는다. 카메라 자세가 틀어지면 고정 창(±8 cm)이
    바닥 일부만 남겨 평면이 기울고 5 cm 상자를 CLEAR로 보고했다(I6). 맞춤이 이상하면 None → unknown.
    """
    if len(pts) < 30:
        return None
    base = np.percentile(pts[:, 2], 25)
    floor = pts[np.abs(pts[:, 2] - base) <= FLOOR_WINDOW_M]
    if len(floor) < 30:
        return None
    low = floor[floor[:, 2] <= np.percentile(floor[:, 2], 40)]
    a = np.column_stack((low[:, 0], low[:, 1], np.ones(len(low))))
    seed = np.linalg.lstsq(a, low[:, 2], rcond=None)[0]
    resid = floor[:, 2] - (seed[0] * floor[:, 0] + seed[1] * floor[:, 1] + seed[2])
    plane = fit_floor_plane(floor[np.abs(resid) <= 0.015])
    if plane is None:
        return None
    centre = pts[:, :2].mean(axis=0)
    height = pts[:, 2] - (plane[0] * pts[:, 0] + plane[1] * pts[:, 1] + plane[2])
    if (np.degrees(np.arctan(np.hypot(plane[0], plane[1]))) > MAX_FLOOR_TILT_DEG
            or abs(plane[0] * centre[0] + plane[1] * centre[1] + plane[2]) > MAX_FLOOR_OFFSET_M
            or np.mean(np.abs(height[height < 0.02]) <= 0.015) < MIN_FLOOR_FRACTION
            or np.mean(height < -0.03) > MAX_BELOW_FRACTION):
        return None
    return plane


def check_frame(points_map, cfg):
    """One frame of map points -> CLEAR / BLOCKED with objects, or unknown. / 한 장 판정."""
    poly = np.asarray(cfg['polygon'], dtype=float)
    pts = points_map[inside_polygon(points_map[:, :2], poly)]
    plane = robust_floor(pts)
    if plane is None:
        return _unknown('floor_not_reliable', points=int(len(pts)))
    height = pts[:, 2] - (plane[0] * pts[:, 0] + plane[1] * pts[:, 1] + plane[2])
    # Coverage: 5 cm cells of the polygon with any observation. / 관측된 격자 비율.
    origin = poly.min(axis=0)
    gx, gy = np.meshgrid(np.arange(origin[0] + CELL_M / 2, poly[:, 0].max(), CELL_M),
                         np.arange(origin[1] + CELL_M / 2, poly[:, 1].max(), CELL_M))
    centers = np.stack([gx.ravel(), gy.ravel()], axis=1)
    centers = centers[inside_polygon(centers, poly)]
    seen = {tuple(c) for c in _cells(pts[:, :2], origin)}
    coverage = sum(tuple(c) in seen for c in _cells(centers, origin)) / max(len(centers), 1)
    raised = pts[(height >= cfg['min_height_m']) & (height <= MAX_OBJECT_HEIGHT_M)]
    raised_h = height[(height >= cfg['min_height_m']) & (height <= MAX_OBJECT_HEIGHT_M)]
    objects = []
    if len(raised):
        cells = _cells(raised[:, :2], origin)
        keys = {}
        for i, c in enumerate(map(tuple, cells)):
            keys.setdefault(c, []).append(i)
        todo, groups = set(keys), []
        while todo:                                    # 8-connected flood fill / 8방향 연결
            stack, group = [todo.pop()], []
            while stack:
                c = stack.pop()
                group.extend(keys[c])
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        n = (c[0] + dx, c[1] + dy)
                        if n in todo:
                            todo.remove(n)
                            stack.append(n)
            groups.append(group)
        for g in groups:
            if len(g) < cfg['min_points']:
                continue
            xy = raised[g, :2]
            objects.append({'x': round(float(xy[:, 0].mean()), 3), 'y': round(float(xy[:, 1].mean()), 3),
                            'size_x': round(float(np.ptp(xy[:, 0])) + CELL_M, 3),
                            'size_y': round(float(np.ptp(xy[:, 1])) + CELL_M, 3),
                            'height': round(float(raised_h[g].max()), 3), 'points': len(g)})
    # Coverage only gates a CLEAR claim: a found object blocks the aisle whatever lies in its shadow
    # (10 cm boxes shadowed >10 % of the aisle and became unknown, 2026-12-03).
    # 한글: 관측 비율은 CLEAR 주장에만 필요하다. 물체를 찾았으면 그 그림자와 상관없이 BLOCKED.
    if not objects and coverage < cfg['min_coverage']:
        return _unknown('insufficient_coverage', coverage=round(coverage, 2))
    return {'state': 'blocked' if objects else 'clear', 'objects': objects, 'coverage': round(coverage, 2),
            'floor_tilt_deg': round(float(np.degrees(np.arctan(np.hypot(plane[0], plane[1])))), 2)}


def read(frames, cfg, min_frames=3, min_agreement=0.8):
    """Verdict over frames of map points: clear (normal) / blocked (abnormal) / unknown. / 여러 장 판정."""
    results = [check_frame(f, cfg) for f in frames]
    states = [r['state'] for r in results if r['state'] in ('clear', 'blocked')]
    base = {'frames': len(frames), 'read_frames': len(states)}
    if len(states) < min_frames:
        reasons = sorted({r['reason'] for r in results if r['state'] == 'unknown'})
        return _unknown('insufficient_readings', **base, frame_reasons=reasons)
    top = max(('clear', 'blocked'), key=states.count)
    if states.count(top) < min_agreement * len(frames):
        return _unknown('inconsistent_readings', **base, clear=states.count('clear'), blocked=states.count('blocked'))
    last = next(r for r in reversed(results) if r['state'] == top)
    return {'state': 'normal' if top == 'clear' else 'abnormal', 'aisle': top, 'objects': last['objects'],
            'coverage': last['coverage'], **base}
