#!/usr/bin/env python3
# 한글: 점검 지점 등록 파일(config/inspection_stations.yaml)을 읽고 검증한다(prd/equipment-inspection.md I1).
#       잘못된 파일은 통째로 거부한다 — 일부만 맞는 설정으로 점검하면 판정이 조용히 틀린다.
"""Load and validate the inspection station registry (config/inspection_stations.yaml).

A bad file is rejected as a whole: inspecting with a half-valid station would silently give wrong
verdicts. `load(path)` returns {station_id: station dict}; `validate(data)` raises ValueError with
every problem found.
"""
import math
from pathlib import Path

import yaml

TYPES = ('stack_light', 'gauge', 'valve', 'aisle')
IMAGE_SIZE = (640, 360)          # colour image width, height / 컬러 영상 크기


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _check_pose(where, pose, errors):
    if not isinstance(pose, dict) or not all(_number(pose.get(k)) for k in ('x', 'y', 'yaw')):
        errors.append(f'{where}: robot_pose needs numeric x, y, yaw')


def _check_roi(where, roi, required, errors):
    if roi is None:
        if required:
            errors.append(f'{where}: roi [x, y, w, h] is required for this type')
        return
    if (not isinstance(roi, list) or len(roi) != 4 or not all(isinstance(v, int) and not isinstance(v, bool)
                                                              for v in roi)):
        errors.append(f'{where}: roi must be 4 integers [x, y, w, h]')
        return
    x, y, w, h = roi
    if w < 16 or h < 16 or x < 0 or y < 0 or x + w > IMAGE_SIZE[0] or y + h > IMAGE_SIZE[1]:
        errors.append(f'{where}: roi {roi} outside the {IMAGE_SIZE[0]}x{IMAGE_SIZE[1]} image or smaller than 16 px')


def _check_gauge(where, g, errors):
    if not isinstance(g, dict):
        errors.append(f'{where}: gauge settings missing')
        return
    keys = ('min_angle_deg', 'max_angle_deg', 'min_value', 'max_value')
    if not all(_number(g.get(k)) for k in keys):
        errors.append(f'{where}: gauge needs numeric {", ".join(keys)}')
        return
    sweep = (g['min_angle_deg'] - g['max_angle_deg']) % 360.0
    if not 30.0 <= sweep <= 340.0:
        errors.append(f'{where}: clockwise sweep {sweep:.0f} deg from min to max angle is implausible')
    if g['max_value'] <= g['min_value']:
        errors.append(f'{where}: max_value must be above min_value')
    normal = g.get('normal_range')
    if (not isinstance(normal, list) or len(normal) != 2 or not all(_number(v) for v in normal)
            or not g['min_value'] <= normal[0] < normal[1] <= g['max_value']):
        errors.append(f'{where}: normal_range must be [low, high] inside the scale')
    if not isinstance(g.get('unit'), str) or not g['unit']:
        errors.append(f'{where}: gauge unit missing')


def _check_valve(where, v, errors):
    if not isinstance(v, dict):
        errors.append(f'{where}: valve settings missing')
        return
    if not all(_number(v.get(k)) for k in ('pipe_axis_deg', 'open_max_deg', 'closed_min_deg')):
        errors.append(f'{where}: valve needs numeric pipe_axis_deg, open_max_deg, closed_min_deg')
        return
    if not 0 < v['open_max_deg'] < v['closed_min_deg'] < 90:
        errors.append(f'{where}: need 0 < open_max_deg < closed_min_deg < 90')
    hues = v.get('handle_hue')
    if (not isinstance(hues, list) or not hues
            or not all(isinstance(r, list) and len(r) == 2 and all(isinstance(h, int) and 0 <= h <= 179 for h in r)
                       and r[0] <= r[1] for r in hues)):
        errors.append(f'{where}: handle_hue must be [[low, high], ...] OpenCV hues 0..179')
    if v.get('normal_state') not in ('open', 'closed'):
        errors.append(f'{where}: normal_state must be open or closed')


def _check_aisle(where, a, errors):
    if not isinstance(a, dict):
        errors.append(f'{where}: aisle settings missing')
        return
    poly = a.get('polygon')
    if (not isinstance(poly, list) or len(poly) < 3
            or not all(isinstance(p, list) and len(p) == 2 and all(_number(c) for c in p) for p in poly)):
        errors.append(f'{where}: polygon needs at least 3 [x, y] map points')
    else:
        area = 0.5 * abs(sum(poly[i][0] * poly[i - 1][1] - poly[i - 1][0] * poly[i][1] for i in range(len(poly))))
        if area < 0.01:
            errors.append(f'{where}: polygon area {area:.4f} m^2 is too small')
    if not (_number(a.get('min_height_m')) and 0.01 <= a['min_height_m'] <= 0.2):
        errors.append(f'{where}: min_height_m must be 0.01..0.2 m')
    if not (_number(a.get('min_coverage')) and 0 < a['min_coverage'] <= 1):
        errors.append(f'{where}: min_coverage must be in (0, 1]')
    if not (isinstance(a.get('min_points'), int) and a['min_points'] >= 1):
        errors.append(f'{where}: min_points must be a positive integer')


def validate(data):
    """Return {id: station}; raise ValueError listing every problem. / 문제를 모두 모아 거부."""
    errors = []
    if not isinstance(data, dict) or data.get('version') != 1 or not isinstance(data.get('stations'), list):
        raise ValueError('registry needs version: 1 and a stations list')
    stations = {}
    for i, s in enumerate(data['stations']):
        where = f'station[{i}]'
        if not isinstance(s, dict):
            errors.append(f'{where}: not a mapping')
            continue
        sid = s.get('id')
        if not isinstance(sid, str) or not sid.replace('_', '').isalnum():
            errors.append(f'{where}: id must be letters, digits and _')
            continue
        where = f'station {sid}'
        if sid in stations:
            errors.append(f'{where}: duplicate id')
        kind = s.get('type')
        if kind not in TYPES:
            errors.append(f'{where}: type must be one of {TYPES}')
            continue
        _check_pose(where, s.get('robot_pose'), errors)
        _check_roi(where, s.get('roi'), kind in ('gauge', 'valve'), errors)
        {'gauge': _check_gauge, 'valve': _check_valve, 'aisle': _check_aisle}.get(
            kind, lambda *_: None)(where, s.get(kind), errors)
        fixture = s.get('fixture')
        if fixture is not None and (not isinstance(fixture, dict) or not isinstance(fixture.get('sdf'), str)
                                    or not isinstance(fixture.get('name'), str)
                                    or len(fixture.get('position') or []) != 3
                                    or len(fixture.get('orientation') or []) != 4):
            errors.append(f'{where}: fixture needs sdf, name, position[3], orientation[4]')
        stations[sid] = s
    if errors:
        raise ValueError('; '.join(errors))
    return stations


def load(path=None):
    """Load the registry (default: this package's config). / 등록 파일을 읽는다."""
    if path is None:
        here = Path(__file__).resolve().parent
        candidates = [here.parent / 'config' / 'inspection_stations.yaml']
        try:
            from ament_index_python.packages import get_package_share_directory
            candidates.append(Path(get_package_share_directory('jetrover_perception')) / 'config'
                              / 'inspection_stations.yaml')
        except Exception:  # noqa: BLE001 - not in a ROS environment / ROS 밖
            pass
        path = next((p for p in candidates if p.exists()), candidates[0])
    return validate(yaml.safe_load(Path(path).read_text()))


if __name__ == '__main__':
    import sys
    for sid, s in load(sys.argv[1] if len(sys.argv) > 1 else None).items():
        print(f'{sid:16s} {s["type"]:12s} pose {s["robot_pose"]}')
