#!/usr/bin/env python3
"""Does the LiDAR's rear blind sector create false local-costmap obstacles? (offline, real bags, checklist 8.11)

The arm hides about 160 deg behind the robot from the RPLIDAR (no returns there). Nothing should therefore *mark*
new obstacles in that sector: a lethal local-costmap cell that appears there (absent in the previous costmap frame)
is a false-positive candidate. Cells that were already marked while visible and are now behind the robot are
legitimate memory and are counted separately.

  python3 tools/nav/rear_blind_costmap.py bags/real_person/trial_D0* bags/tol015/trial_*
  options: --reach 0.5 (m beyond the body edge)  --json out.json
The blind bearings are measured per bag (1-degree bins with < 1 % LiDAR returns).

Needs /local_costmap/costmap (frame odom), /tf (odom -> base_footprint), /tf_static, /scan in each bag.
Run on the Jetson with tools/diagnostics/memcap.sh -- python3 ...

한글: LiDAR 뒤쪽 약 160° 사각지대(로봇팔에 가려 반환 없음)에서 local costmap에 새 장애물이 생기는지 실기 bag으로 센다.
      그 구역은 아무것도 새로 표시할 수 없으므로, 직전 프레임에 없다가 생긴 lethal 칸이 오탐 후보다. 보일 때 표시된 뒤
      로봇 뒤로 넘어간 칸은 정상 기억으로 따로 센다. 뒤쪽 /scan 반환 수도 함께 센다.
"""
import argparse
import glob
import json
import math
import os
import sys

from rclpy.serialization import deserialize_message
import rosbag2_py
from rosidl_runtime_py.utilities import get_message

BODY_REAR_X = -0.166     # URDF rear shell (tools/sim/avoid_trials.py FOOTPRINT_HALF) / 뒤 덮개
BODY_FRONT_X = 0.15
BODY_HALF_Y = 0.13
BLIND_MAX_RETURN = 0.01  # a 1-degree beam bin with < 1 % returns counts as blind / 반환 1 % 미만이면 사각
LETHAL = 100


def yaw_of(q):
    return math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))


def compose(a, b):
    """2D pose composition a * b. / 2차원 자세 합성."""
    c, s = math.cos(a[2]), math.sin(a[2])
    return (a[0] + c * b[0] - s * b[1], a[1] + s * b[0] + c * b[1], a[2] + b[2])


def inverse(a):
    c, s = math.cos(a[2]), math.sin(a[2])
    return (-c * a[0] - s * a[1], s * a[0] - c * a[1], -a[2])


def body_gap(xb, yb):
    """Distance from a body-frame point to the body rectangle (0 inside). / 차체 사각형까지 거리."""
    dx = max(BODY_REAR_X - xb, 0.0, xb - BODY_FRONT_X)
    dy = max(abs(yb) - BODY_HALF_Y, 0.0)
    return math.hypot(dx, dy)


def blind(xb, yb, lidar, mask):
    """Body-frame point seen from the LiDAR along a measured blind bearing. / 측정된 사각 방향인지."""
    bearing = int(math.degrees(math.atan2(yb - lidar[1], xb - lidar[0]))) % 360
    return mask[bearing]


def read_bag(path):
    reader = rosbag2_py.SequentialReader()
    storage = 'mcap' if glob.glob(os.path.join(path, '*.mcap')) else 'sqlite3'
    reader.open(rosbag2_py.StorageOptions(uri=path, storage_id=storage),
                rosbag2_py.ConverterOptions('cdr', 'cdr'))
    types = {t.name: t.type for t in reader.get_all_topics_and_types()}
    wanted = {'/tf', '/tf_static', '/local_costmap/costmap', '/scan'}
    if not {'/local_costmap/costmap', '/tf', '/scan'} <= set(types):
        return None
    classes = {name: get_message(types[name]) for name in wanted if name in types}
    while reader.has_next():
        topic, data, stamp = reader.read_next()
        if topic in classes:
            yield topic, deserialize_message(data, classes[topic]), stamp


def analyse(path, reach):
    static = {}          # child -> (parent, pose2d)
    odom_base = []       # (t, pose2d) odom -> base_footprint
    costmaps, scans = [], []
    gen = read_bag(path)
    if gen is None:
        return None
    for topic, msg, stamp in gen:
        if topic in ('/tf', '/tf_static'):
            for tr in msg.transforms:
                pose = (tr.transform.translation.x, tr.transform.translation.y, yaw_of(tr.transform.rotation))
                if topic == '/tf_static':
                    static[tr.child_frame_id] = (tr.header.frame_id, pose)
                elif tr.header.frame_id == 'odom' and tr.child_frame_id == 'base_footprint':
                    odom_base.append((stamp, pose))
        elif topic == '/local_costmap/costmap':
            costmaps.append((stamp, msg))
        elif topic == '/scan':
            scans.append((stamp, msg))
    if not odom_base or not costmaps:
        return None

    def to_base(frame):
        """Static chain frame -> base_footprint (2D). / 정적 TF로 base_footprint까지."""
        pose = (0.0, 0.0, 0.0)
        while frame != 'base_footprint':
            if frame not in static:
                return None
            parent, p = static[frame]
            pose = compose(p, pose)
            frame = parent
        return pose

    def pose_at(t):
        lo, hi = 0, len(odom_base) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if odom_base[mid][0] < t:
                lo = mid + 1
            else:
                hi = mid
        return odom_base[lo][1]

    # Measure the blind bearings from this bag's own scans (body frame, 1-degree bins): the arm-hidden sector is
    # where the LiDAR returns (almost) nothing. 한글: 이 bag의 스캔으로 사각 방향(몸 기준 1° 단위)을 잰다.
    lidar = to_base(scans[0][1].header.frame_id) if scans else None
    if lidar is None:
        return None
    seen, hits = [0] * 360, [0] * 360
    for _, sc in scans:
        for i, r in enumerate(sc.ranges):
            b = int(math.degrees(lidar[2] + sc.angle_min + i * sc.angle_increment)) % 360
            seen[b] += 1
            hits[b] += math.isfinite(r) and sc.range_min <= r <= sc.range_max
    mask = [seen[b] > 0 and hits[b] < BLIND_MAX_RETURN * seen[b] for b in range(360)]
    blind_bins = [b if b <= 180 else b - 360 for b in range(360) if mask[b]]
    sector = (min(b for b in blind_bins if b > 0), max(b for b in blind_bins if b < 0)) if blind_bins else None

    prev = None   # the first frame has nothing to compare with / 첫 프레임은 비교 대상 없음
    new_rear, kept_rear, frames_new = 0, 0, 0
    examples = []
    for stamp, cm in costmaps:
        info = cm.info
        res, ox, oy = info.resolution, info.origin.position.x, info.origin.position.y
        lethal = set()
        for idx, v in enumerate(cm.data):
            if v >= LETHAL:
                ix, iy = idx % info.width, idx // info.width
                lethal.add((round(ox + (ix + .5) * res, 3), round(oy + (iy + .5) * res, 3)))
        inv = inverse(pose_at(stamp))
        this_new = 0
        for cell in lethal:
            xb, yb, _ = compose(inv, (cell[0], cell[1], 0.0))
            if body_gap(xb, yb) > reach or not blind(xb, yb, lidar, mask):
                continue
            if prev is None:
                continue
            if cell in prev:
                kept_rear += 1
            else:
                new_rear += 1
                this_new += 1
                if len(examples) < 5:
                    examples.append({'t_s': round((stamp - costmaps[0][0]) / 1e9, 2),
                                     'body_xy': [round(xb, 3), round(yb, 3)]})
        frames_new += this_new > 0
        prev = lethal
    return {'bag': path, 'costmap_frames': len(costmaps), 'frames_with_new_rear': frames_new,
            'new_rear_cells': new_rear, 'kept_rear_cells': kept_rear,
            'blind_deg': sum(mask), 'blind_from_to_deg': sector, 'examples': examples}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('bags', nargs='+')
    ap.add_argument('--reach', type=float, default=0.5)
    ap.add_argument('--json')
    args = ap.parse_args()
    rows = []
    for path in args.bags:
        try:
            row = analyse(path.rstrip('/'), args.reach)
        except Exception as error:   # one broken bag must not stop the survey / 깨진 bag 하나로 멈추지 않음
            print(f'{path}: skipped ({error})', file=sys.stderr)
            continue
        if row is None:
            print(f'{path}: skipped (missing topics)', file=sys.stderr)
            continue
        rows.append(row)
        print('%-45s frames %4d  new-blind %4d (in %3d frames)  kept-blind %5d  blind %d deg %s' % (
            row['bag'][-45:], row['costmap_frames'], row['new_rear_cells'], row['frames_with_new_rear'],
            row['kept_rear_cells'], row['blind_deg'], row['blind_from_to_deg']), flush=True)
    total = {k: sum(r[k] for r in rows) for k in ('costmap_frames', 'new_rear_cells', 'frames_with_new_rear',
                                                  'kept_rear_cells')}
    print('TOTAL', len(rows), 'bags', json.dumps(total))
    if args.json:
        with open(args.json, 'w') as out:
            json.dump({'bags': rows, 'total': total, 'reach_m': args.reach}, out,
                      indent=1)


if __name__ == '__main__':
    main()
