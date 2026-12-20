# 한글: 무작위 출발점의 로봇 발자국이 지도 장애물과 겹치는지 검사한다(10.5 꼬리, 2026-12-20).
#       태그 시험 10회차는 출발점 발자국 안에 벽 모서리가 들어와 collision_monitor FootprintStop이 끝까지 정지시켰다.
"""Footprint-vs-map clearance check for random sim start poses (checklist 10.5, 2026-12-20).

Tag trial 10 (run C) teleported the robot so a wall corner of the map lay inside its footprint; the
collision_monitor FootprintStop polygon then held the robot for the whole 6 min Nav2 timeout.
"""
import math
from pathlib import Path

import numpy as np

# Body half sizes from the FootprintStop polygon (nav2_params.yaml). / FootprintStop 다각형 반 크기
HALF_LENGTH = 0.20
HALF_WIDTH = 0.15


def read_pgm(path):
    """Read a binary (P5) PGM image. / 이진 PGM을 읽는다."""
    data = Path(path).read_bytes()
    fields, pos = [], 0
    while len(fields) < 4:
        while data[pos:pos + 1].isspace():
            pos += 1
        if data[pos:pos + 1] == b'#':
            pos = data.index(b'\n', pos) + 1
            continue
        end = pos
        while not data[end:end + 1].isspace():
            end += 1
        fields.append(data[pos:end])
        pos = end
    if fields[0] != b'P5':
        raise ValueError('only binary P5 PGM is supported')
    width, height = int(fields[1]), int(fields[2])
    pixels = np.frombuffer(data, np.uint8, width * height, pos + 1)
    return pixels.reshape(height, width)


def occupied_points(map_yaml):
    """World (x, y) of occupied map cells. / 점유 셀의 지도 좌표."""
    import yaml
    path = Path(map_yaml)
    meta = yaml.safe_load(path.read_text())
    img = read_pgm(path.parent / meta['image'])
    pixel = img.astype(float) / 255.0
    occ = (pixel if meta.get('negate', 0) else 1.0 - pixel) > meta.get('occupied_thresh', 0.65)
    rows, cols = np.nonzero(occ)
    res = meta['resolution']
    ox, oy = meta['origin'][:2]
    xs = ox + (cols + 0.5) * res
    ys = oy + (img.shape[0] - rows - 0.5) * res
    return np.column_stack([xs, ys])


def footprint_clear(x, y, yaw, points, margin=0.03):
    """True when no point lies in the footprint grown by margin. / 여유를 더한 발자국 안에 점이 없으면 True."""
    if len(points) == 0:
        return True
    d = np.asarray(points) - (x, y)
    c, s = math.cos(yaw), math.sin(yaw)
    local_x = d[:, 0] * c + d[:, 1] * s
    local_y = -d[:, 0] * s + d[:, 1] * c
    inside = (np.abs(local_x) <= HALF_LENGTH + margin) & (np.abs(local_y) <= HALF_WIDTH + margin)
    return not bool(inside.any())
