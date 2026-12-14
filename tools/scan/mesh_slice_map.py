#!/usr/bin/env python3
"""2D occupancy map from the room mesh sliced at LiDAR height (checklist 8.14 fallback for "새 2D 지도").

The Gazebo world places the scan mesh in the map frame (room_in_map.ply), so a slice at the LiDAR
plane is what the simulated LiDAR sees. Occupied = slice points in a cell; free = flood fill from a
known free point inside the occupied outline (cells next to walls stay reachable, outside = unknown).
The grid copies the reference map's origin/size/resolution so it can replace it in launch files.
Needs open3d 0.19 (host uv venv, tools/scan/README.md).

한글: 지도 좌표에 놓인 방 메쉬를 LiDAR 높이에서 잘라 2D 지도를 만든다(sim LiDAR가 보는 것과 같음).
점유 = 단면 점이 있는 칸, 빈 칸 = 시작점에서 채우기, 바깥 = 알 수 없음. 격자는 기준 지도와 같게 맞춘다.
Usage: python tools/mesh_slice_map.py room_in_map.ply ~/AI_rover/maps/lap2_20261005.yaml out/map --z 0.15 0.20
"""
import argparse
from collections import deque
from pathlib import Path

import numpy as np
import yaml


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('mesh')
    ap.add_argument('ref_yaml', help='reference map: origin, size and resolution are copied')
    ap.add_argument('out', help='output prefix (writes <out>.pgm and <out>.yaml)')
    ap.add_argument('--z', type=float, nargs=2, default=(0.15, 0.20),
                    help='slice band, m (sim LiDAR plane ~0.16-0.18 m)')
    ap.add_argument('--samples', type=int, default=3_000_000)
    ap.add_argument('--min-points', type=int, default=3, help='slice points needed to mark a cell')
    ap.add_argument('--free-seed', type=float, nargs=2, default=(1.02, 0.37), help='a free point (sim start)')
    ap.add_argument('--margin', type=float, default=0.5, help='grow the grid by this much on each side, m')
    a = ap.parse_args()
    import open3d as o3d
    mesh = o3d.io.read_triangle_mesh(a.mesh)
    pts = np.asarray(mesh.sample_points_uniformly(a.samples).points)
    band = pts[(pts[:, 2] >= a.z[0]) & (pts[:, 2] <= a.z[1])][:, :2]
    ref = yaml.safe_load(Path(a.ref_yaml).read_text())
    res = float(ref['resolution'])
    from PIL import Image
    w0, h0 = Image.open(Path(a.ref_yaml).parent / ref['image']).size
    pad = int(round(a.margin / res))
    ox, oy = ref['origin'][0] - pad * res, ref['origin'][1] - pad * res
    w, h = w0 + 2 * pad, h0 + 2 * pad
    count = np.zeros((h, w), dtype=np.int32)              # row 0 = smallest y here / 여기선 0행이 가장 작은 y
    ix = np.floor((band[:, 0] - ox) / res).astype(int)
    iy = np.floor((band[:, 1] - oy) / res).astype(int)
    ok = (ix >= 0) & (ix < w) & (iy >= 0) & (iy < h)
    np.add.at(count, (iy[ok], ix[ok]), 1)
    occ = count >= a.min_points
    # 빈 칸 채우기: 점유를 한 칸 키운 벽 안에서만 / flood fill inside walls grown by one cell (no leaks)
    grown = occ.copy()
    grown[1:, :] |= occ[:-1, :]
    grown[:-1, :] |= occ[1:, :]
    grown[:, 1:] |= occ[:, :-1]
    grown[:, :-1] |= occ[:, 1:]
    free = np.zeros_like(occ)
    sx, sy = int((a.free_seed[0] - ox) / res), int((a.free_seed[1] - oy) / res)
    q = deque([(sy, sx)])
    free[sy, sx] = True
    while q:
        y, x = q.popleft()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = y + dy, x + dx
            if 0 <= ny < h and 0 <= nx < w and not free[ny, nx] and not grown[ny, nx]:
                free[ny, nx] = True
                q.append((ny, nx))
    if free[0, :].any() or free[-1, :].any() or free[:, 0].any() or free[:, -1].any():
        print('warning: free space reaches the grid edge (outline has a gap)')
    # 벽 옆 한 칸(키운 부분)도 빈 칸으로 / the grown ring next to free space is free too
    ring = grown & ~occ
    near = np.zeros_like(free)
    near[1:, :] |= free[:-1, :]
    near[:-1, :] |= free[1:, :]
    near[:, 1:] |= free[:, :-1]
    near[:, :-1] |= free[:, 1:]
    free |= ring & near
    img = np.full((h, w), 205, dtype=np.uint8)            # unknown / 알 수 없음
    img[free] = 254
    img[occ] = 0
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(img[::-1]).save(out.with_suffix('.pgm'))   # image top row = largest y
    meta = {'image': out.with_suffix('.pgm').name, 'mode': 'trinary', 'resolution': res,
            'origin': [round(ox, 4), round(oy, 4), 0.0], 'negate': 0,
            'occupied_thresh': 0.65, 'free_thresh': 0.25}
    out.with_suffix('.yaml').write_text(yaml.safe_dump(meta, sort_keys=False))
    print(f'band points {len(band)}, grid {w}x{h} @ {res} m, occupied {int(occ.sum())}, free {int(free.sum())}')


if __name__ == '__main__':
    main()
