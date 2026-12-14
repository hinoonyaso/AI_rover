#!/usr/bin/env python3
"""Local costmap interface and latency in the simulator (checklist 9.4a "Jazzy costmap/footprint 인터페이스와 지연").

Measures, with the robot standing still at the sim start pose:
  * /local_costmap/costmap: frame, resolution, size, publish period (sim and wall), header stamp age at
    receipt (sim clock now - stamp) — the inputs the precise-approach guard checks (sim_guard_max_ros_age_s
    1.5, sim_guard_max_wall_age_s 8.0);
  * /local_costmap/published_footprint: frame, vertices, rate;
  * marking / clearing latency: a test model (person_0 = LiDAR + depth, dyn_box = depth only) is teleported
    in front of the robot through /world/<world>/set_pose, then parked again. Latency = first costmap whose
    stamp is after the teleport with (marking) / without (clearing) a lethal cell within --radius of the target,
    in sim seconds (stamp - teleport time) and wall seconds (receipt - teleport).

Run inside tools/sim/sim_avoid_run.sh: RUNCMD='python3 tools/nav/costmap_latency.py' (ROS_DOMAIN_ID=31).
한글: 로봇을 출발 자세에 세운 채 local costmap의 주기·stamp 나이·footprint와, 시험 모델을 앞에 순간이동했을 때
lethal 셀이 생기기까지(표시)·치운 뒤 사라지기까지(지우기) 지연을 sim 시간과 벽시계로 잰다. 로봇은 움직이지 않는다.
"""
import argparse
import math
import statistics
import time

from geometry_msgs.msg import PolygonStamped
from nav_msgs.msg import OccupancyGrid
import rclpy
from rclpy.node import Node
import tf2_ros

PARK = {'person_0': (8.0, 8.0), 'dyn_box': (8.0, 8.6)}     # tools/sim/dyn_obstacles.py PARK


class Probe(Node):
    def __init__(self, world):
        super().__init__('costmap_latency', parameter_overrides=[
            rclpy.parameter.Parameter('use_sim_time', value=True)])
        from ros_gz_interfaces.srv import SetEntityPose
        self.srv_type = SetEntityPose
        self.cli = self.create_client(SetEntityPose, f'/world/{world}/set_pose')
        self.buf = tf2_ros.Buffer()
        self.tfl = tf2_ros.TransformListener(self.buf, self)
        self.grids = []          # (wall receipt, sim now, msg) / 수신 벽시계, sim 현재, 메시지
        self.footprints = []     # (wall receipt, msg)
        self.create_subscription(OccupancyGrid, '/local_costmap/costmap', self.on_grid, 10)
        self.create_subscription(PolygonStamped, '/local_costmap/published_footprint',
                                 lambda m: self.footprints.append((time.monotonic(), m)), 10)

    def on_grid(self, m):
        self.grids.append((time.monotonic(), self.now_s(), m))

    def now_s(self):
        return self.get_clock().now().nanoseconds * 1e-9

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

    def to_frame(self, frame, x, y):
        """Map-frame point into the costmap frame. / 지도 좌표를 costmap 좌표로."""
        t = self.buf.lookup_transform(frame, 'map', rclpy.time.Time())
        q = t.transform.rotation
        yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
        c, s = math.cos(yaw), math.sin(yaw)
        tr = t.transform.translation
        return tr.x + c * x - s * y, tr.y + s * x + c * y


def lethal_near(m, x, y, radius):
    r, o, w, h = m.info.resolution, m.info.origin.position, m.info.width, m.info.height
    i0, i1 = max(0, int((x - radius - o.x) / r)), min(w - 1, int((x + radius - o.x) / r))
    j0, j1 = max(0, int((y - radius - o.y) / r)), min(h - 1, int((y + radius - o.y) / r))
    for j in range(j0, j1 + 1):
        for i in range(i0, i1 + 1):
            if m.data[j * w + i] >= 100 and math.hypot(o.x + (i + 0.5) * r - x, o.y + (j + 0.5) * r - y) <= radius:
                return True
    return False


def stamp_s(m):
    return m.header.stamp.sec + m.header.stamp.nanosec * 1e-9


def wait_for(probe, start_index, t_sim, t_wall, target_map, radius, want, timeout):
    """First costmap after the teleport whose lethal state == want; (sim latency, wall latency) or None."""
    end = time.monotonic() + timeout
    i = start_index
    while time.monotonic() < end:
        rclpy.spin_once(probe, timeout_sec=0.02)
        while i < len(probe.grids):
            wall, _, m = probe.grids[i]
            i += 1
            if stamp_s(m) < t_sim:
                continue
            x, y = probe.to_frame(m.header.frame_id, *target_map)
            if lethal_near(m, x, y, radius) == want:
                return stamp_s(m) - t_sim, wall - t_wall
    return None


def summary(values):
    if not values:
        return 'n=0'
    return (f'n={len(values)} median {statistics.median(values):.3f} min {min(values):.3f} '
            f'max {max(values):.3f}')


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--world', default='jetrover_room')
    # (0.95, 1.03) 첫 시도는 정지 상자 object_0 모서리에서 0.17 m라 반경 안에 늘 lethal이 있어 무효(2026-12-14).
    # first try (0.95, 1.03) sat 0.17 m from the static box corner: always lethal, invalid
    ap.add_argument('--target', type=float, nargs=2, default=(0.80, 1.00),
                    help='map x y of the teleported model (0.6 m ahead, 0.3 m left of the S start; box 0.27 m)')
    ap.add_argument('--radius', type=float, default=0.12, help='lethal search radius around the target, m')
    ap.add_argument('--repeats', type=int, default=5)
    ap.add_argument('--models', nargs='+', default=['person_0', 'dyn_box'])
    ap.add_argument('--timeout', type=float, default=20.0, help='wall seconds per marking/clearing wait')
    a = ap.parse_args()
    rclpy.init()
    p = Probe(a.world)
    try:
        if not p.cli.wait_for_service(timeout_sec=20.0):
            print('set_pose service missing')
            return 1
        for name, (x, y) in PARK.items():
            p.set_pose(name, x, y)
        p.spin_for(20.0)            # steady state: 20 s of costmaps / 20초 정상 상태 수집
        g = list(p.grids)
        print('== interface')
        if not g:
            print('no /local_costmap/costmap received')
            return 1
        m = g[-1][2]
        print(f'costmap frame {m.header.frame_id} res {m.info.resolution:.3f} size {m.info.width}x{m.info.height}'
              f' origin rotation w {m.info.origin.orientation.w:.3f}')
        walls = [b[0] - a_[0] for a_, b in zip(g, g[1:])]
        sims = [stamp_s(b[2]) - stamp_s(a_[2]) for a_, b in zip(g, g[1:])]
        ages = [now - stamp_s(msg) for _, now, msg in g]
        print(f'publish period wall s: {summary(walls)}')
        print(f'publish period sim s (stamp diff): {summary(sims)}')
        print(f'stamp age at receipt, sim s: {summary(ages)}')
        if p.footprints:
            f = p.footprints[-1][1]
            pts = [(round(v.x, 3), round(v.y, 3)) for v in f.polygon.points]
            fw = [b[0] - a_[0] for a_, b in zip(p.footprints, p.footprints[1:])]
            print(f'published_footprint frame {f.header.frame_id} vertices {pts} period wall s: {summary(fw)}')
        else:
            print('published_footprint: none received')
        for model in a.models:
            mark_sim, mark_wall, clear_sim, clear_wall, misses = [], [], [], [], 0
            baseline_bad = 0
            for _ in range(a.repeats):
                # 기준: 순간이동 전 목표 주변에 lethal이 없어야 측정이 유효 / baseline must be free
                p.spin_for(1.0)
                last = p.grids[-1][2] if p.grids else None
                if last is None or lethal_near(last, *p.to_frame(last.header.frame_id, *a.target), a.radius):
                    baseline_bad += 1
                    continue
                idx, t_sim, t_wall = len(p.grids), p.now_s(), time.monotonic()
                p.set_pose(model, *a.target)
                got = wait_for(p, idx, t_sim, t_wall, a.target, a.radius, True, a.timeout)
                if got is None:
                    misses += 1
                else:
                    mark_sim.append(got[0])
                    mark_wall.append(got[1])
                p.spin_for(3.0)
                idx, t_sim, t_wall = len(p.grids), p.now_s(), time.monotonic()
                p.set_pose(model, *PARK[model])
                got = wait_for(p, idx, t_sim, t_wall, a.target, a.radius, False, a.timeout)
                if got is None:
                    misses += 1
                else:
                    clear_sim.append(got[0])
                    clear_wall.append(got[1])
                p.spin_for(3.0)
            print(f'== {model} (target {a.target}, radius {a.radius})')
            print(f'marking  sim s: {summary(mark_sim)} | wall s: {summary(mark_wall)}')
            print(f'clearing sim s: {summary(clear_sim)} | wall s: {summary(clear_wall)}')
            print(f'timeouts: {misses}, skipped (lethal before teleport): {baseline_bad}')
        return 0
    finally:
        p.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    raise SystemExit(main())
