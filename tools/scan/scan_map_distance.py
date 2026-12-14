#!/usr/bin/env python3
"""Sim LiDAR endpoint -> 2D map wall distance at several poses (checklist 8.14 "LiDAR-지도 거리 중앙값 ≤ 5 cm").

The robot model is teleported (gz set_pose) to free poses of the first map; at each pose the /scan
endpoints are put in the map frame with TF (ground-truth localization: run inside
tools/sim/sim_avoid_run.sh, RUNCMD='python3 tools/scan/scan_map_distance.py MAP.yaml[:tx,ty,yawdeg] ...')
and the distance to the nearest occupied cell of each map is reported (median, p90, share within 10 cm).
A map can carry a rigid transform into the world/map frame (e.g. a slam_toolbox map in the scan frame).

한글: 로봇 모델을 첫 지도의 빈 자리 여러 곳으로 순간이동하며 sim LiDAR 끝점과 각 지도 점유 칸의 거리를 잰다.
지도마다 world 좌표로 가는 강체 변환을 붙일 수 있다(스캔 좌표의 slam_toolbox 지도 등).
"""
import argparse
import math
from pathlib import Path
import sys
import time

import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan
import tf2_ros

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'nav'))
from goal_clearance import MapClearance  # noqa: E402


def load(spec):
    """'path.yaml[:tx,ty,yawdeg]' -> occupied cell centres in the world frame (N x 2)."""
    path, _, tf = spec.partition(':')
    m = MapClearance(path)
    pts = np.asarray(m.occupied, dtype=float)
    if tf:
        tx, ty, yaw = (float(v) for v in tf.split(','))
        c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
        pts = np.column_stack((tx + c * pts[:, 0] - s * pts[:, 1], ty + s * pts[:, 0] + c * pts[:, 1]))
    return pts


def nearest_dist(walls, pts, chunk=2000):
    out = []
    for i in range(0, len(pts), chunk):
        d = np.hypot(pts[i:i + chunk, None, 0] - walls[None, :, 0], pts[i:i + chunk, None, 1] - walls[None, :, 1])
        out.append(d.min(axis=1))
    return np.concatenate(out) if out else np.zeros(0)


class Probe(Node):
    def __init__(self, world, model):
        super().__init__('scan_map_distance', parameter_overrides=[
            rclpy.parameter.Parameter('use_sim_time', value=True)])
        from ros_gz_interfaces.srv import SetEntityPose
        self.srv = SetEntityPose
        self.cli = self.create_client(SetEntityPose, f'/world/{world}/set_pose')
        self.model = model
        self.buf = tf2_ros.Buffer()
        self.tfl = tf2_ros.TransformListener(self.buf, self)
        self.scans = []
        self.create_subscription(LaserScan, '/scan', self.scans.append, qos_profile_sensor_data)

    def teleport(self, x, y, yaw):
        req = self.srv.Request()
        req.entity.name, req.entity.type = self.model, 2
        req.pose.position.x, req.pose.position.y, req.pose.position.z = x, y, 0.01
        req.pose.orientation.z, req.pose.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
        fut = self.cli.call_async(req)
        rclpy.spin_until_future_complete(self, fut, timeout_sec=5.0)
        return fut.result() is not None and fut.result().success

    def spin_for(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            rclpy.spin_once(self, timeout_sec=0.02)

    def endpoints(self, scan):
        try:
            t = self.buf.lookup_transform('map', scan.header.frame_id, rclpy.time.Time())
        except tf2_ros.TransformException:
            return None
        q = t.transform.rotation
        yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
        r = np.asarray(scan.ranges, dtype=float)
        a = scan.angle_min + np.arange(len(r)) * scan.angle_increment
        ok = np.isfinite(r) & (r > scan.range_min) & (r < min(scan.range_max, 8.0))
        lx, ly = r[ok] * np.cos(a[ok]), r[ok] * np.sin(a[ok])
        c, s = math.cos(yaw), math.sin(yaw)
        tr = t.transform.translation
        return np.column_stack((tr.x + c * lx - s * ly, tr.y + s * lx + c * ly)), (tr.x, tr.y)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('maps', nargs='+', help='map.yaml[:tx,ty,yawdeg]; poses are sampled from the first')
    ap.add_argument('--poses', type=int, default=10)
    ap.add_argument('--min-clearance', type=float, default=0.45)
    ap.add_argument('--seed', type=int, default=7)
    ap.add_argument('--scans', type=int, default=5, help='scans kept per pose')
    ap.add_argument('--world', default='jetrover_room')
    ap.add_argument('--model', default='jetrover')
    ap.add_argument('--start', type=float, nargs=3, default=(1.02, 0.37, 1.449),
                    help='pose to return the robot to at the end (sim start)')
    ap.add_argument('--at', type=float, nargs=3, action='append', metavar=('X', 'Y', 'YAW_DEG'),
                    help='fixed pose(s) instead of random ones (repeatable)')
    ap.add_argument('--probe', type=float, nargs=2, action='append', metavar=('X', 'Y'),
                    help='report the nearest scan endpoint to this map point (repeatable)')
    ap.add_argument('--both', action='store_true',
                    help='also report map cell -> nearest endpoint (walls the LiDAR does not see)')
    a = ap.parse_args()
    walls = [load(s) for s in a.maps]
    first = MapClearance(a.maps[0].partition(':')[0])
    rng = np.random.default_rng(a.seed)
    # 빈 자리 후보: 첫 지도에서 점유 칸 여유 >= min_clearance인 무작위 칸 / free sample poses
    lo, hi = first.occupied.min(axis=0), first.occupied.max(axis=0)
    poses = []
    for _ in range(20000):
        x, y = rng.uniform(lo[0], hi[0]), rng.uniform(lo[1], hi[1])
        if first.clearance(x, y) >= a.min_clearance and all(math.hypot(x - p[0], y - p[1]) > 0.5 for p in poses):
            poses.append((x, y, rng.uniform(-math.pi, math.pi)))
        if len(poses) >= a.poses:
            break
    if a.at:
        poses = [(x, y, math.radians(yd)) for x, y, yd in a.at]
    rclpy.init()
    p = Probe(a.world, a.model)
    pts, used = [], 0
    try:
        if not p.cli.wait_for_service(timeout_sec=20.0):
            print('set_pose service missing')
            return 1
        for x, y, yaw in poses:
            if not p.teleport(x, y, yaw):
                continue
            p.spin_for(2.5)                       # settle + TF catch up / 안정 대기
            p.scans.clear()
            p.spin_for(1.5)
            kept = 0
            for scan in p.scans[-a.scans:]:
                got = p.endpoints(scan)
                if got is None:
                    continue
                e, (rx, ry) = got
                if math.hypot(rx - x, ry - y) > 0.10:   # TF not caught up / 아직 이전 자세
                    continue
                pts.append(e)
                kept += 1
            used += kept > 0
        p.teleport(a.start[0], a.start[1], a.start[2])
        p.spin_for(1.0)
    finally:
        p.destroy_node()
        rclpy.try_shutdown()
    if not pts:
        print('no scans collected')
        return 1
    allpts = np.concatenate(pts)
    print(f'poses {used}/{len(poses)}, endpoints {len(allpts)}')
    for spec, w in zip(a.maps, walls):
        d = nearest_dist(w, allpts)
        print(f'{spec}: median {np.median(d) * 100:.1f} cm, p90 {np.percentile(d, 90) * 100:.1f} cm, '
              f'within 10 cm {np.mean(d <= 0.10) * 100:.0f} %, PASS(median<=5cm)={np.median(d) <= 0.05}')
        if a.both:
            # 반대 방향: 보이는 범위(끝점 1.5 m 이내) 지도 칸 -> 가장 가까운 끝점 / reverse, cells near the seen area
            near = nearest_dist(allpts, w)
            seen = near <= 1.5
            print(f'   reverse (map cells within 1.5 m of endpoints): n={int(seen.sum())}, '
                  f'median {np.median(near[seen]) * 100:.1f} cm, p90 {np.percentile(near[seen], 90) * 100:.1f} cm, '
                  f'> 15 cm {np.mean(near[seen] > 0.15) * 100:.0f} %')
    for px, py in a.probe or []:
        d = np.hypot(allpts[:, 0] - px, allpts[:, 1] - py)
        i = int(np.argmin(d))
        print(f'probe ({px}, {py}): nearest endpoint {d[i] * 100:.1f} cm at ({allpts[i, 0]:.2f}, {allpts[i, 1]:.2f})')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
