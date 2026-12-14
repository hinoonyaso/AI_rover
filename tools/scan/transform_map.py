#!/usr/bin/env python3
"""Resample a map_server map through a rigid 2D transform into an axis-aligned grid.

Used to bring the room1 slam_toolbox map (scan frame) into the map/world frame with the mesh
alignment T_map<-scan (2026-12-15, checklist 8.14) without relying on a yaw in the map origin.
Nearest-neighbour sampling keeps the trinary values (0 occupied, 254 free, 205 unknown); a target
cell is occupied if >= --occ-min of its 3x3 sub-samples hit an occupied source cell (default 3: keeps
thin walls without growing them; 1 thickened walls by ~1 cell, 541 -> 835 cells).

한글: 지도를 강체 변환(x, y, yaw)으로 옮겨 축 정렬 격자로 다시 샘플링한다. 얇은 벽이 끊기지 않게
목표 칸의 3×3 부분 표본 중 --occ-min개(기본 3) 이상이 점유면 점유(1이면 벽이 약 1칸 두꺼워졌다).
Usage: python3 tools/scan/transform_map.py in.yaml out_prefix --tf 0.720 -0.162 15.75
"""
import argparse
import math
from pathlib import Path
import sys

import numpy as np
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'nav'))
from goal_clearance import read_pgm  # noqa: E402


def write_pgm(path, img):
    h, w = img.shape
    Path(path).write_bytes(f'P5\n{w} {h}\n255\n'.encode() + img.astype(np.uint8).tobytes())


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('src_yaml')
    ap.add_argument('out', help='output prefix (<out>.pgm, <out>.yaml)')
    ap.add_argument('--tf', type=float, nargs=3, required=True, metavar=('X', 'Y', 'YAW_DEG'),
                    help='pose of the source map frame in the target frame')
    ap.add_argument('--occ-min', type=int, default=3, help='occupied sub-samples (of 9) to mark a cell')
    a = ap.parse_args()
    meta = yaml.safe_load(Path(a.src_yaml).read_text())
    src = read_pgm(Path(a.src_yaml).parent / meta['image'])          # row 0 = largest y
    if meta.get('negate', 0):
        raise SystemExit('negate maps are not supported')
    res = float(meta['resolution'])
    sox, soy = meta['origin'][0], meta['origin'][1]
    if len(meta['origin']) > 2 and abs(meta['origin'][2]) > 1e-9:
        raise SystemExit('source origin yaw must be 0')
    sh, sw = src.shape
    tx, ty, yaw = a.tf[0], a.tf[1], math.radians(a.tf[2])
    c, s = math.cos(yaw), math.sin(yaw)
    # 원본 네 모서리를 옮겨 목표 격자 범위 / target extent from the transformed source corners
    xs = np.array([sox, sox + sw * res, sox, sox + sw * res])
    ys = np.array([soy, soy, soy + sh * res, soy + sh * res])
    cx, cy = tx + c * xs - s * ys, ty + s * xs + c * ys
    ox, oy = math.floor(cx.min() / res) * res, math.floor(cy.min() / res) * res
    w, h = int(math.ceil((cx.max() - ox) / res)), int(math.ceil((cy.max() - oy) / res))
    out = np.full((h, w), 205, dtype=np.uint8)
    occ_hits = np.zeros((h, w), dtype=np.int32)
    free_hits = np.zeros((h, w), dtype=np.int32)
    for fx in (0.17, 0.5, 0.83):
        for fy in (0.17, 0.5, 0.83):
            jj, ii = np.mgrid[0:h, 0:w]
            px, py = ox + (ii + fx) * res, oy + (jj + fy) * res          # target frame, row 0 = smallest y
            # 원본 좌표로 역변환 / back to the source frame
            qx, qy = c * (px - tx) + s * (py - ty), -s * (px - tx) + c * (py - ty)
            si = np.floor((qx - sox) / res).astype(int)
            sj = np.floor((qy - soy) / res).astype(int)
            ok = (si >= 0) & (si < sw) & (sj >= 0) & (sj < sh)
            v = np.full((h, w), 205, dtype=np.int32)
            v[ok] = src[sh - 1 - sj[ok], si[ok]]
            occ_hits += v < 100
            free_hits += v > 250
    occ = occ_hits >= a.occ_min
    out[free_hits >= 5] = 254
    out[occ] = 0
    prefix = Path(a.out)
    write_pgm(prefix.with_suffix('.pgm'), out[::-1])
    prefix.with_suffix('.yaml').write_text(yaml.safe_dump(
        {'image': prefix.with_suffix('.pgm').name, 'mode': 'trinary', 'resolution': res,
         'origin': [round(ox, 4), round(oy, 4), 0.0], 'negate': 0,
         'occupied_thresh': meta.get('occupied_thresh', 0.65), 'free_thresh': meta.get('free_thresh', 0.25)},
        sort_keys=False))
    print(f'{w}x{h} @ {res}, origin ({ox:.3f}, {oy:.3f}); occupied {int(occ.sum())} '
          f'(source {int((src < 100).sum())}), free {int((out == 254).sum())}')


if __name__ == '__main__':
    main()
