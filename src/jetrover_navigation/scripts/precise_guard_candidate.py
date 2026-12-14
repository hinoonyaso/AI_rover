#!/usr/bin/env python3
"""
Offline swept-disc costmap experiment; this does not control a robot.

한글: 이동 경로를 보수적인 원의 궤적으로 검사하는 오프라인 실험이며 로봇을 제어하지 않는다.
"""
import math


def path_clear(data, width, height, resolution, origin, start, end, radius, blocked_at=100):
    """
    Check a swept disc against an axis-aligned OccupancyGrid, failing closed.

    한글: 축 정렬 OccupancyGrid에서 이동하는 원을 검사하고 유효하지 않으면 차단한다.
    Unknown cells (-1), outside-map regions and invalid checked cells are blocked. A cell is
    conservatively treated as a circumscribed disc, including its boundary and corners.
    한글: 미지 셀·지도 밖·잘못된 입력은 차단하며 셀의 외접원으로 모서리도 포함한다.
    This experiment makes no claim about freshness, sensing, footprint selection or stopping.
    """
    try:
        if (not isinstance(width, int) or isinstance(width, bool) or width <= 0 or
                not isinstance(height, int) or isinstance(height, bool) or height <= 0 or
                len(data) != width * height or len(origin) != 2 or len(start) != 2 or
                len(end) != 2 or not isinstance(blocked_at, int) or not 1 <= blocked_at <= 100):
            return False
        vals = (resolution, radius, *origin, *start, *end)
        if not all(math.isfinite(v) for v in vals) or resolution <= 0 or radius <= 0:
            return False
        ox, oy = origin
        ax, ay = start
        bx, by = end
        # Reject outside-map coverage, even if the centreline remains inside.
        # 한글: 중심선이 지도 안에 있어도 원이 경계를 벗어나면 차단한다.
        if (min(ax, bx) - radius < ox or min(ay, by) - radius < oy or
                max(ax, bx) + radius > ox + width * resolution or
                max(ay, by) + radius > oy + height * resolution):
            return False
        padding = radius + resolution / math.sqrt(2.0)
        x0 = max(0, math.floor((min(ax, bx) - padding - ox) / resolution))
        x1 = min(width - 1, math.floor((max(ax, bx) + padding - ox) / resolution))
        y0 = max(0, math.floor((min(ay, by) - padding - oy) / resolution))
        y1 = min(height - 1, math.floor((max(ay, by) + padding - oy) / resolution))
        dx, dy = bx - ax, by - ay
        length_sq = dx * dx + dy * dy
        for iy in range(y0, y1 + 1):
            cy = oy + (iy + 0.5) * resolution
            for ix in range(x0, x1 + 1):
                value = data[iy * width + ix]
                if not isinstance(value, int) or value < -1 or value > 100:
                    return False
                if value != -1 and value < blocked_at:
                    continue
                cx = ox + (ix + 0.5) * resolution
                t = 0.0
                if length_sq:
                    t = max(0.0, min(1.0, ((cx - ax) * dx + (cy - ay) * dy) / length_sq))
                if math.hypot(cx - (ax + t * dx), cy - (ay + t * dy)) <= padding:
                    return False
        return True
    except (TypeError, ValueError, OverflowError, IndexError):
        return False


def _wrap(a):
    return math.atan2(math.sin(a), math.cos(a))


def footprint_path_clear(data, width, height, resolution, origin, start, end, half_length,
                         half_width, margin=0.02, blocked_at=100, step_m=0.01, step_rad=0.035,
                         why=None, overlap=False):
    """
    Check the body rectangle swept from start (x, y, yaw) to end (x, y, yaw), failing closed.

    한글: 차체 사각형(반길이·반폭 + margin)이 start에서 end 자세까지 x·y·yaw를 보간하며 쓸고 가는
    영역을 검사한다. 원(0.30 m) 검사가 상자 옆 정상 경로까지 막아 회귀했다(2026-12-14, S2 0/20).
    Only cells >= blocked_at (lethal; inflation is not checked) and unknown (-1) block.
    A cell blocks when its centre is inside the rectangle grown by margin + half the cell
    diagonal. Poses are interpolated every step_m / step_rad (at most 400). Outside-map
    corners and invalid input block. If why is a list, the blocking reason is appended to it.
    overlap=True tests the exact cell square against the rectangle grown by margin only
    (separating axes: world x/y and body x/y) instead of centre + half diagonal.
    한글: overlap=True면 셀 사각형과 (margin만 키운) 차체 사각형의 실제 겹침을 분리축으로 검사한다
    (12-14 사용자 결정: 중심+대각선 절반 3.8 cm가 실제 간격 5~7 cm 시나리오까지 막았다).
    한글: why(리스트)를 주면 차단 이유(셀 좌표·값·보간 순번)를 덧붙인다.
    """
    try:
        if (not isinstance(width, int) or isinstance(width, bool) or width <= 0 or
                not isinstance(height, int) or isinstance(height, bool) or height <= 0 or
                len(data) != width * height or len(origin) != 2 or len(start) != 3 or
                len(end) != 3 or not isinstance(blocked_at, int) or not 1 <= blocked_at <= 100):
            return False
        vals = (resolution, half_length, half_width, margin, step_m, step_rad,
                *origin, *start, *end)
        if (not all(math.isfinite(v) for v in vals) or resolution <= 0 or half_length <= 0 or
                half_width <= 0 or margin < 0 or step_m <= 0 or step_rad <= 0):
            return False
        ox, oy = origin
        dyaw = _wrap(end[2] - start[2])
        n = math.ceil(max(math.hypot(end[0] - start[0], end[1] - start[1]) / step_m,
                          abs(dyaw) / step_rad, 1.0))
        if n > 400:
            return False
        poses = [(start[0] + (end[0] - start[0]) * i / n,
                  start[1] + (end[1] - start[1]) * i / n,
                  start[2] + dyaw * i / n) for i in range(n + 1)]
        half = resolution / 2.0
        pad = margin if overlap else margin + resolution / math.sqrt(2.0)
        hl, hw = half_length + pad, half_width + pad
        reach = math.hypot(hl, hw)
        xs = [p[0] for p in poses]
        ys = [p[1] for p in poses]
        # 사각형 모서리가 지도 밖이면 차단 / any rectangle corner outside the map blocks
        bl, bw = half_length + margin, half_width + margin
        xmax, ymax = ox + width * resolution, oy + height * resolution
        for x, y, yaw in poses:
            c, s = math.cos(yaw), math.sin(yaw)
            for sx, sy in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
                px = x + c * sx * bl - s * sy * bw
                py = y + s * sx * bl + c * sy * bw
                if not (ox <= px <= xmax and oy <= py <= ymax):
                    if why is not None:
                        why.append(f'corner ({px:.2f}, {py:.2f}) outside map')
                    return False
        x0 = max(0, math.floor((min(xs) - reach - ox) / resolution))
        x1 = min(width - 1, math.floor((max(xs) + reach - ox) / resolution))
        y0 = max(0, math.floor((min(ys) - reach - oy) / resolution))
        y1 = min(height - 1, math.floor((max(ys) + reach - oy) / resolution))
        trig = [(x, y, math.cos(yaw), math.sin(yaw)) for x, y, yaw in poses]
        for iy in range(y0, y1 + 1):
            cy = oy + (iy + 0.5) * resolution
            for ix in range(x0, x1 + 1):
                value = data[iy * width + ix]
                if not isinstance(value, int) or value < -1 or value > 100:
                    return False
                if value != -1 and value < blocked_at:
                    continue
                cx = ox + (ix + 0.5) * resolution
                for i, (x, y, c, s) in enumerate(trig):
                    dx, dy = cx - x, cy - y
                    if overlap:
                        ac, as_ = abs(c), abs(s)
                        hit = (abs(c * dx + s * dy) <= hl + half * (ac + as_) and
                               abs(-s * dx + c * dy) <= hw + half * (ac + as_) and
                               abs(dx) <= hl * ac + hw * as_ + half and
                               abs(dy) <= hl * as_ + hw * ac + half)
                    else:
                        hit = abs(c * dx + s * dy) <= hl and abs(-s * dx + c * dy) <= hw
                    if hit:
                        if why is not None:
                            why.append(f'cell ({cx:.3f}, {cy:.3f}) value {value} at pose {i}/{n} '
                                       f'body ({c * dx + s * dy:+.3f}, {-s * dx + c * dy:+.3f})')
                        return False
        return True
    except (TypeError, ValueError, OverflowError, IndexError):
        return False
