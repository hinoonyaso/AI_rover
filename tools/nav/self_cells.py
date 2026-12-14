#!/usr/bin/env python3
"""
Find what marks lethal local-costmap cells right around the robot body (9.4a guard diagnosis).

한글: 차체 주변(기본 ±0.40 m)의 lethal costmap 셀, /scan 점, depth 장애물 점을 차체(base_footprint)
좌표로 모아 2.5 cm 격자로 센다. 12-14 가드 진단에서 차체 뒤 모서리 밖(−0.21, ±0.175)에 늘 lethal 셀이
있었는데, 그 출처(scan/depth)를 가리기 위한 읽기 전용 도구다. 로봇을 움직이지 않는다.

Usage (sim, ROS_DOMAIN_ID=31): python3 tools/nav/self_cells.py --seconds 60
"""
import argparse
import collections
import math
import time

from nav_msgs.msg import OccupancyGrid
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan, PointCloud2
from sensor_msgs_py import point_cloud2
import tf2_ros


def yaw_of(q):
    return math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))


class SelfCells(Node):
    def __init__(self, box, base, depth_topic, ring, zmin):
        super().__init__('self_cells', parameter_overrides=[
            rclpy.parameter.Parameter('use_sim_time', value=True)])
        self.box, self.base, self.ring, self.zmin = box, base, ring, zmin
        self.buf = tf2_ros.Buffer()
        self.tfl = tf2_ros.TransformListener(self.buf, self)
        # 출처별 2.5 cm 격자 카운트 / per-source counts on a 2.5 cm body grid
        self.hits = {k: collections.Counter() for k in ('costmap', 'scan', 'depth')}
        self.frames = collections.Counter()
        self.create_subscription(OccupancyGrid, '/local_costmap/costmap', self.on_grid, 5)
        self.create_subscription(LaserScan, '/scan', self.on_scan, qos_profile_sensor_data)
        self.create_subscription(PointCloud2, depth_topic, self.on_depth, qos_profile_sensor_data)

    def to_body(self, frame):
        """Return (x, y, yaw) of frame in base, or None. 한글: frame → base 변환."""
        try:
            t = self.buf.lookup_transform(self.base, frame, rclpy.time.Time())
        except tf2_ros.TransformException:
            return None
        tr = t.transform.translation
        return tr.x, tr.y, yaw_of(t.transform.rotation)

    def add(self, key, x, y):
        if self.ring > 0:
            # 차체 사각형(±0.19×±0.14) 밖, ring 이내만 / only just outside the body rectangle
            out = abs(x) > 0.19 or abs(y) > 0.14
            near = abs(x) <= 0.19 + self.ring and abs(y) <= 0.14 + self.ring
            if not (out and near):
                return
            self.hits[key][(round(x / 0.025) * 0.025, round(y / 0.025) * 0.025)] += 1
            return
        if abs(x) <= self.box and abs(y) <= self.box:
            self.hits[key][(round(x / 0.025) * 0.025, round(y / 0.025) * 0.025)] += 1

    def put(self, key, frame, pts):
        tf = self.to_body(frame)
        if tf is None:
            return
        tx, ty, yaw = tf
        c, s = math.cos(yaw), math.sin(yaw)
        self.frames[key] += 1
        for x, y in pts:
            self.add(key, tx + c * x - s * y, ty + s * x + c * y)

    def on_grid(self, m):
        r, o, w = m.info.resolution, m.info.origin.position, m.info.width
        pts = [(o.x + (i % w + 0.5) * r, o.y + (i // w + 0.5) * r)
               for i, v in enumerate(m.data) if v >= 100]
        self.put('costmap', m.header.frame_id, pts)

    def on_scan(self, m):
        pts = []
        for i, d in enumerate(m.ranges):
            if math.isfinite(d) and m.range_min <= d <= min(m.range_max, 1.0):
                a = m.angle_min + i * m.angle_increment
                pts.append((d * math.cos(a), d * math.sin(a)))
        self.put('scan', m.header.frame_id, pts)

    def on_depth(self, m):
        # 2D만 본다(높이 무시) / planar only; the voxel layer marks any height in its band
        pts = []
        # z는 base 기준이 아니라 센서 frame 기준이므로, frame이 base와 평행할 때만 의미가 있다.
        # zmin filters in the cloud's own frame (sparse_point_cloud publishes in base_footprint).
        for p in point_cloud2.read_points(m, field_names=('x', 'y', 'z'), skip_nans=True):
            if float(p[2]) >= self.zmin:
                pts.append((float(p[0]), float(p[1])))
        self.frames['depth_frame:' + m.header.frame_id] = 1
        self.put('depth', m.header.frame_id, pts[:5000])


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    ap.add_argument('--seconds', type=float, default=60.0)
    ap.add_argument('--box', type=float, default=0.40, help='half size of the body window, m')
    ap.add_argument('--base', default='base_footprint')
    ap.add_argument('--depth-topic', default='/depth_cam/depth/points_sparse')
    ap.add_argument('--top', type=int, default=15)
    ap.add_argument('--ring', type=float, default=0.0,
                    help='>0: count only hits outside the ±0.19x±0.14 body and within this ring')
    ap.add_argument('--zmin', type=float, default=0.09, help='depth points below this z ignored')
    a = ap.parse_args()
    rclpy.init()
    n = SelfCells(a.box, a.base, a.depth_topic, a.ring, a.zmin)
    end = time.monotonic() + a.seconds
    try:
        while time.monotonic() < end:
            rclpy.spin_once(n, timeout_sec=0.1)
    finally:
        print('frames:', dict(n.frames))
        for key, cnt in n.hits.items():
            print(f'== {key}: {n.frames[key]} frames, {sum(cnt.values())} hits in ±{a.box} m')
            for (x, y), k in cnt.most_common(a.top):
                print(f'   body ({x:+.3f}, {y:+.3f})  {k}')
        n.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
