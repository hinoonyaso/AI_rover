#!/usr/bin/env python3
"""Why a model that left still marks the local costmap (troubleshooting/053, checklist 8.15/9.4a).

With the robot standing still at the sim start pose, a test model is teleported to --target, held for
--hold s, parked again, and after --settle s the probe reports what is left within --radius:
  * lethal cells of /local_costmap/costmap;
  * marked voxels of the depth VoxelLayer (nav2_msgs/VoxelGrid on /local_costmap/voxel_grid — needs
    publish_voxel_map: true in the params file; a voxel is marked when both its bits z and z+16 are set,
    as voxel_grid::getVoxel), with their height, and how many of the lethal cells they explain
    (the rest are from the LiDAR ObstacleLayer);
  * the camera origin, and for every stale voxel the closest approach of any clearing ray
    (camera -> each point of the last /depth_cam/depth/points_clear) and of any marking ray
    (camera -> each point of the last points_sparse) — a voxel no ray passes within half a voxel of
    cannot be cleared by Nav2's raytrace.
Run inside tools/sim/sim_avoid_run.sh with RUNCMD (ROS_DOMAIN_ID=31). The robot does not move.
한글: 로봇을 세운 채 시험 모델을 놓았다 치운 뒤, 목표 주변에 남은 lethal 칸·depth voxel(높이)·카메라 위치와
각 voxel에 가장 가까이 지나는 지우기 광선 거리를 기록한다. 반 칸 안으로 지나는 광선이 없으면 Nav2가 지울 수 없다.
"""
import argparse
import math
import time

import numpy as np
from nav2_msgs.msg import VoxelGrid
from nav_msgs.msg import OccupancyGrid
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import PointCloud2
from sensor_msgs_py import point_cloud2
import tf2_ros

PARK = {'person_0': (8.0, 8.0), 'dyn_box': (8.0, 8.6)}     # tools/sim/dyn_obstacles.py PARK


def quat_matrix(q):
    x, y, z, w = q.x, q.y, q.z, q.w
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def cloud_xyz(msg):
    pts = point_cloud2.read_points_numpy(msg, field_names=('x', 'y', 'z'), skip_nans=True)
    return np.asarray(pts, dtype=np.float64).reshape(-1, 3)


def seg_dist(p, a, b):
    """Distance from points p (N,3) to each segment a->b[i] (a (3,), b (M,3)); min over segments per p."""
    if not len(b) or not len(p):
        return np.full(len(p), np.inf)
    ab = b - a                                     # M,3
    ab2 = np.maximum((ab * ab).sum(1), 1e-12)      # M
    out = np.empty(len(p))
    for i, q in enumerate(p):
        t = np.clip(((q - a) @ ab.T) / ab2, 0.0, 1.0)            # M
        d = q - (a + t[:, None] * ab)
        out[i] = np.sqrt((d * d).sum(1)).min()
    return out


class Probe(Node):
    def __init__(self, world, voxel_topic):
        super().__init__('stale_mark_probe', parameter_overrides=[
            rclpy.parameter.Parameter('use_sim_time', value=True)])
        from ros_gz_interfaces.srv import SetEntityPose
        self.srv_type = SetEntityPose
        self.cli = self.create_client(SetEntityPose, f'/world/{world}/set_pose')
        self.buf = tf2_ros.Buffer()
        self.tfl = tf2_ros.TransformListener(self.buf, self)
        self.grid = self.voxels = self.clear = self.mark = self.endpoints = None
        self.create_subscription(OccupancyGrid, '/local_costmap/costmap', lambda m: setattr(self, 'grid', m), 10)
        self.create_subscription(VoxelGrid, voxel_topic, lambda m: setattr(self, 'voxels', m), 10)
        # Nav2's own clearing endpoints (after its range clipping) / Nav2가 실제로 쓴 지우기 끝점
        self.create_subscription(PointCloud2, voxel_topic.rsplit('/', 1)[0] + '/clearing_endpoints',
                                 lambda m: setattr(self, 'endpoints', m), 10)
        self.create_subscription(PointCloud2, '/depth_cam/depth/points_clear',
                                 lambda m: setattr(self, 'clear', m), qos_profile_sensor_data)
        self.create_subscription(PointCloud2, '/depth_cam/depth/points_sparse',
                                 lambda m: setattr(self, 'mark', m), qos_profile_sensor_data)

    def set_pose(self, model, x, y):
        req = self.srv_type.Request()
        req.entity.name, req.entity.type = model, 2
        req.pose.position.x, req.pose.position.y, req.pose.position.z = float(x), float(y), 0.002
        req.pose.orientation.w = 1.0
        fut = self.cli.call_async(req)
        rclpy.spin_until_future_complete(self, fut, timeout_sec=5.0)
        return fut.result() is not None and fut.result().success

    def spin_for(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            rclpy.spin_once(self, timeout_sec=0.02)

    def tf(self, target, source):
        t = self.buf.lookup_transform(target, source, rclpy.time.Time())
        tr = t.transform.translation
        return quat_matrix(t.transform.rotation), np.array([tr.x, tr.y, tr.z])

    def to_frame(self, frame, x, y):
        r, t = self.tf(frame, 'map')
        p = r @ np.array([x, y, 0.0]) + t
        return p[0], p[1]

    def cloud_in(self, msg, frame):
        r, t = self.tf(frame, msg.header.frame_id)
        return cloud_xyz(msg) @ r.T + t, t       # points, cloud-frame origin (the camera)


def marked_voxels(v):
    """Centres (N,3) of MARKED voxels of a nav2_msgs/VoxelGrid (both bits z and z+16 set)."""
    data = np.asarray(v.data, dtype=np.uint32)
    if not len(data):
        return np.zeros((0, 3))
    rx, ry, rz = v.resolutions.x, v.resolutions.y, v.resolutions.z
    out = []
    for z in range(v.size_z):
        mask = np.uint32((1 << z) | (1 << (z + 16)))
        idx = np.nonzero((data & mask) == mask)[0]
        if len(idx):
            xs, ys = idx % v.size_x, idx // v.size_x
            out.append(np.stack([v.origin.x + (xs + 0.5) * rx, v.origin.y + (ys + 0.5) * ry,
                                 np.full(len(idx), v.origin.z + (z + 0.5) * rz)], axis=1))
    return np.concatenate(out) if out else np.zeros((0, 3))


def lethal_cells(m, x, y, radius):
    r, o, w, h = m.info.resolution, m.info.origin.position, m.info.width, m.info.height
    out = []
    for j in range(max(0, int((y - radius - o.y) / r)), min(h - 1, int((y + radius - o.y) / r)) + 1):
        for i in range(max(0, int((x - radius - o.x) / r)), min(w - 1, int((x + radius - o.x) / r)) + 1):
            cx, cy = o.x + (i + 0.5) * r, o.y + (j + 0.5) * r
            if m.data[j * w + i] >= 100 and math.hypot(cx - x, cy - y) <= radius:
                out.append((cx, cy))
    return out


def report(p, tag, target, radius, res_xy, res_z):
    m = p.grid
    if m is None:
        print(f'[{tag}] no costmap')
        return
    frame = m.header.frame_id
    tx, ty = p.to_frame(frame, *target)
    cells = lethal_cells(m, tx, ty, radius)
    print(f'[{tag}] lethal cells within {radius} m of target: {len(cells)}')
    if p.voxels is None:
        print(f'[{tag}] no voxel cloud (publish_voxel_map false?)')
        return
    vox = marked_voxels(p.voxels)
    if len(vox) and p.voxels.header.frame_id != frame:
        r, t = p.tf(frame, p.voxels.header.frame_id)
        vox = vox @ r.T + t
    near = vox[np.hypot(vox[:, 0] - tx, vox[:, 1] - ty) <= radius + res_xy] if len(vox) else vox
    explained = sum(1 for cx, cy in cells
                    if len(near) and (np.maximum(abs(near[:, 0] - cx), abs(near[:, 1] - cy)) <= res_xy / 2 + 1e-3).any())
    print(f'[{tag}] marked voxels near target: {len(near)}; lethal cells with a voxel: {explained}/{len(cells)}'
          f' (rest = LiDAR layer)')
    if not len(near):
        return
    zs = np.round(near[:, 2], 3)
    print(f'[{tag}] voxel heights: ' + ', '.join(f'{z:.3f}:{int((zs == z).sum())}' for z in sorted(set(zs))))
    cam = None
    for name, msg in (('clearing', p.clear), ('marking', p.mark), ('nav2 clearing endpoints', p.endpoints)):
        if msg is None:
            print(f'[{tag}] no {name} cloud')
            continue
        pts, origin = p.cloud_in(msg, frame)
        if name != 'nav2 clearing endpoints':
            cam = origin
        elif cam is None:
            continue
        d = seg_dist(near, cam, pts)
        hit = (d <= max(res_xy, res_z) / 2).sum()
        print(f'[{tag}] {name} cloud {len(pts)} pts; voxels with a ray within half a voxel: {hit}/{len(near)};'
              f' closest-ray distance median {np.median(d):.3f} max {d.max():.3f} m')
        if name == 'clearing' and len(pts):
            reach = np.hypot(pts[:, 0] - cam[0], pts[:, 1] - cam[1])
            print(f'[{tag}] clearing points: horizontal reach from camera {reach.min():.2f}..{reach.max():.2f} m,'
                  f' z {pts[:, 2].min():.2f}..{pts[:, 2].max():.2f}')
    if cam is not None:
        dist = np.hypot(near[:, 0] - cam[0], near[:, 1] - cam[1])
        print(f'[{tag}] camera at ({cam[0]:.2f}, {cam[1]:.2f}, z {cam[2]:.3f}); stale voxels {dist.min():.2f}..{dist.max():.2f} m'
              f' horizontally from it')
        for v, dd in list(zip(near, seg_dist(near, cam, cloud_in_or_empty(p, frame))))[:12]:
            print(f'    voxel ({v[0]:.3f}, {v[1]:.3f}, z {v[2]:.3f}) closest clearing ray {dd:.3f} m')


def cloud_in_or_empty(p, frame):
    if p.clear is None:
        return np.zeros((0, 3))
    return p.cloud_in(p.clear, frame)[0]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--world', default='jetrover_room')
    ap.add_argument('--target', type=float, nargs=2, action='append',
                    help='map x y (repeatable); default (0.80, 1.00) = costmap_latency target')
    ap.add_argument('--radius', type=float, default=0.15)
    ap.add_argument('--models', nargs='+', default=['person_0', 'dyn_box'])
    ap.add_argument('--hold', type=float, default=4.0, help='wall s the model stays at the target')
    ap.add_argument('--settle', type=float, default=15.0, help='wall s after parking before the report')
    ap.add_argument('--voxel-topic', default='/local_costmap/voxel_grid')
    ap.add_argument('--res-xy', type=float, default=0.025)
    ap.add_argument('--res-z', type=float, default=0.05)
    a = ap.parse_args()
    targets = a.target or [(0.80, 1.00)]
    rclpy.init()
    p = Probe(a.world, a.voxel_topic)
    try:
        if not p.cli.wait_for_service(timeout_sec=20.0):
            print('set_pose service missing')
            return 1
        for name, (x, y) in PARK.items():
            p.set_pose(name, x, y)
        p.spin_for(15.0)
        for target in targets:
            for model in a.models:
                tag = f'{model}@{target[0]:.2f},{target[1]:.2f}'
                report(p, tag + ' before', target, a.radius, a.res_xy, a.res_z)
                p.set_pose(model, *target)
                p.spin_for(a.hold)
                report(p, tag + ' present', target, a.radius, a.res_xy, a.res_z)
                p.set_pose(model, *PARK[model])
                p.spin_for(a.settle)
                report(p, tag + ' after', target, a.radius, a.res_xy, a.res_z)
        return 0
    finally:
        p.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    raise SystemExit(main())
