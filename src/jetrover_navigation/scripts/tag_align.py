#!/usr/bin/env python3
# 한글: AprilTag 정밀 정렬(prd/apriltag-alignment.md 10.5). Nav2로 장소 근처(approach)까지 → 태그 TF(apriltag_detector)를
#       몇 장 모아 평균 → 태그 앞 정차 자세 계산 → 기존 정밀 접근(precise_approach)에 넘김 → 다시 보고 허용오차 밖이면 반복.
#       새 제어기를 만들지 않는다(PRD 기본안). 지도/AMCL 오차는 태그를 같은 지도 좌표로 보고 계산하므로 대부분 상쇄된다.
"""AprilTag fine alignment: Nav2 coarse approach -> tag pose -> precise_approach to the tag standoff pose.

  ros2 run jetrover_navigation tag_align.py --place workstation [--skip-nav] [--approach x,y,yaw] [--sim]

Prints one line `TAG_ALIGN {json}` with success, reason (TAG_NOT_SEEN / NAV_FAILED / APPROACH_FAILED /
NOT_CONVERGED), iterations and the last tag-relative residual. Needs apriltag_detector (TF map -> tag_<id>),
Nav2 (navigate_to_pose) and precise_approach running. Exit code 0 on success.
"""
import argparse
import json
import math
import os
import sys
import time

import numpy as np
import yaml


def wrap(a):
    return math.atan2(math.sin(a), math.cos(a))


def load_places(path):
    """{name: place dict} with defaults filled; raises ValueError on a bad entry. / 장소 표 읽기·검사."""
    with open(path) as f:
        data = yaml.safe_load(f) or {}
    out = {}
    for name, p in (data.get('places') or {}).items():
        place = {'tag_id': int(p['tag_id']), 'tag_size_m': float(p.get('tag_size_m', 0.10)),
                 'standoff_m': float(p['standoff_m']), 'lateral_m': float(p.get('lateral_m', 0.0)),
                 'approach': None}
        if p.get('approach'):
            a = p['approach']
            place['approach'] = (float(a['x']), float(a['y']), float(a['yaw']))
        if not 0.2 <= place['standoff_m'] <= 1.5:
            raise ValueError(f'{name}: standoff_m {place["standoff_m"]} outside 0.2..1.5 m')
        out[name] = place
    return out


def tag_normal_xy(R):
    """Unit floor-plane direction of the tag z axis (out of the face). None if the tag faces up/down."""
    n = np.array([R[0, 2], R[1, 2]])
    norm = np.linalg.norm(n)
    return None if norm < 0.5 else n / norm


def standoff_goal(tag_pos, tag_R, standoff, lateral=0.0):
    """(x, y, yaw) in front of the tag: `standoff` m along its face normal, facing it; lateral + = robot's left.

    한글: 태그면 법선 방향으로 standoff 앞, 태그를 정면으로 바라보는 자세. lateral은 로봇 기준 왼쪽(+).
    """
    n = tag_normal_xy(tag_R)
    if n is None:
        return None
    yaw = math.atan2(-n[1], -n[0])
    left = np.array([-math.sin(yaw), math.cos(yaw)])
    p = np.asarray(tag_pos[:2]) + standoff * n + lateral * left
    return float(p[0]), float(p[1]), yaw


def mean_tag(observations):
    """Average of [(pos 3, R 3x3)]: mean position, rotation whose z is the mean face normal (floor plane).

    Only the position and the normal are used downstream, so the average keeps just those.
    한글: 위치 평균과 면 법선 평균만 쓴다(정차 자세 계산에 필요한 것만).
    """
    pos = np.mean([p for p, _ in observations], axis=0)
    normals = [tag_normal_xy(R) for _, R in observations]
    normals = [n for n in normals if n is not None]
    if not normals:
        return None
    n = np.mean(normals, axis=0)
    n /= np.linalg.norm(n)
    z = np.array([n[0], n[1], 0.0])
    up = np.array([0.0, 0.0, 1.0])
    x = np.cross(up, z)
    return pos, np.column_stack([x, up, z])


def spread(observations):
    """(max position distance from the mean m, max normal angle from the mean deg). / 관측 흩어짐."""
    m = mean_tag(observations)
    if m is None:
        return float('inf'), float('inf')
    pos, R = m
    nm = R[:2, 2]
    dp = max(np.linalg.norm(p - pos) for p, _ in observations)
    da = 0.0
    for _, Ri in observations:
        n = tag_normal_xy(Ri)
        if n is not None:
            da = max(da, math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(n, nm)))))))
    return dp, da


def goal_error(robot, goal):
    """Robot pose minus goal in the goal frame: (forward m, left m, yaw rad). / 목표 기준 오차."""
    dx, dy = robot[0] - goal[0], robot[1] - goal[1]
    c, s = math.cos(goal[2]), math.sin(goal[2])
    return c * dx + s * dy, -s * dx + c * dy, wrap(robot[2] - goal[2])


def quat_to_R(q):
    x, y, z, w = q.x, q.y, q.z, q.w
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def default_places_file():
    try:
        from ament_index_python.packages import get_package_share_directory
        return os.path.join(get_package_share_directory('jetrover_navigation'), 'config', 'tag_places.yaml')
    except Exception:  # noqa: BLE001 - source checkout / 소스 트리에서 실행
        return os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'config', 'tag_places.yaml')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--place', required=True)
    ap.add_argument('--places', default=None, help='tag_places.yaml (default: package config)')
    ap.add_argument('--approach', default=None, help='x,y,yaw override of the Nav2 coarse goal (rad)')
    ap.add_argument('--skip-nav', action='store_true', help='no Nav2 leg: the tag must already be in view')
    ap.add_argument('--sim', action='store_true', help='use_sim_time')
    # 1 cm / 1 deg with the fine precise-approach action (2026-12-20 user decision; sim B 8/8 <= 0.98 cm).
    # 한글: 정렬 전용 정밀 접근 액션(1 cm·1°)과 같은 허용오차.
    ap.add_argument('--pos-tol', type=float, default=0.01)
    ap.add_argument('--yaw-tol-deg', type=float, default=1.0)
    ap.add_argument('--precise-action', default='precise_approach_fine',
                    help='precise approach action (precise_approach = the 2 cm / 2 deg one)')
    ap.add_argument('--max-iter', type=int, default=3)
    ap.add_argument('--samples', type=int, default=8)
    ap.add_argument('--nav-timeout', type=float, default=180.0, help='wall-clock s')
    ap.add_argument('--nav-retries', type=int, default=1,
                    help='extra Nav2 attempts (planner TIMEOUT 208 seen once right after a sim teleport)')
    ap.add_argument('--approach-timeout', type=float, default=120.0, help='wall-clock s per precise approach')
    args, _ = ap.parse_known_args()

    places = load_places(args.places or default_places_file())
    if args.place not in places:
        print('TAG_ALIGN ' + json.dumps({'place': args.place, 'success': False, 'reason': 'UNKNOWN_PLACE'}))
        return 2
    place = places[args.place]
    if args.approach:
        place['approach'] = tuple(float(v) for v in args.approach.split(','))

    import rclpy
    from rclpy.action import ActionClient
    from rclpy.node import Node
    from rclpy.parameter import Parameter
    from nav2_msgs.action import NavigateToPose
    import tf2_ros

    class Aligner(Node):
        def __init__(self):
            super().__init__('tag_align', parameter_overrides=[Parameter('use_sim_time', value=args.sim)])
            self.buf = tf2_ros.Buffer()
            self.tfl = tf2_ros.TransformListener(self.buf, self)
            self.nav = ActionClient(self, NavigateToPose, 'navigate_to_pose')
            self.precise = ActionClient(self, NavigateToPose, args.precise_action)

        def now(self):
            return self.get_clock().now().nanoseconds * 1e-9

        def spin(self, secs):
            t0 = time.time()
            while time.time() - t0 < secs:
                rclpy.spin_once(self, timeout_sec=0.02)

        def robot(self):
            try:
                t = self.buf.lookup_transform('map', 'base_footprint', rclpy.time.Time())
            except Exception:  # noqa: BLE001
                return None
            q = t.transform.rotation
            return (t.transform.translation.x, t.transform.translation.y,
                    math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z)))

        def observe(self, tag_id, n, timeout=8.0, max_age=1.0):
            """[(pos, R)] of map -> tag_<id> from n distinct fresh detections. / 서로 다른 신선한 관측 n개."""
            obs, stamps, t0 = [], set(), time.time()
            frame = f'tag_{tag_id}'
            while len(obs) < n and time.time() - t0 < timeout:
                self.spin(0.05)
                try:
                    t = self.buf.lookup_transform('map', frame, rclpy.time.Time())
                except Exception:  # noqa: BLE001
                    continue
                st = t.header.stamp.sec + t.header.stamp.nanosec * 1e-9
                if st in stamps or self.now() - st > max_age:
                    continue
                stamps.add(st)
                tr = t.transform.translation
                obs.append((np.array([tr.x, tr.y, tr.z]), quat_to_R(t.transform.rotation)))
            return obs

        def send(self, client, pose, timeout):
            """Run a NavigateToPose goal; (ok, error text). / 목표를 보내고 결과를 기다린다."""
            if not client.wait_for_server(timeout_sec=10.0):
                return False, 'action server not available'
            g = NavigateToPose.Goal()
            g.pose.header.frame_id = 'map'
            g.pose.header.stamp = self.get_clock().now().to_msg()
            g.pose.pose.position.x, g.pose.pose.position.y = pose[0], pose[1]
            g.pose.pose.orientation.z, g.pose.pose.orientation.w = math.sin(pose[2] / 2), math.cos(pose[2] / 2)
            fut = client.send_goal_async(g)
            rclpy.spin_until_future_complete(self, fut, timeout_sec=10.0)
            handle = fut.result()
            if handle is None or not handle.accepted:
                return False, 'goal rejected'
            res = handle.get_result_async()
            t0 = time.time()
            while not res.done() and time.time() - t0 < timeout:
                rclpy.spin_once(self, timeout_sec=0.05)
            if not res.done():
                handle.cancel_goal_async()
                self.spin(1.0)
                return False, 'timeout'
            r = res.result()
            # status 4 = SUCCEEDED
            if r.status != 4:
                return False, f'status {r.status} code {r.result.error_code} {r.result.error_msg}'
            return True, ''

    rclpy.init()
    node = Aligner()
    out = {'place': args.place, 'tag_id': place['tag_id'], 'success': False, 'reason': '', 'iterations': 0}
    try:
        node.spin(1.0)
        if place['approach'] and not args.skip_nav:
            # 한글: Nav2 접근 실패 시 재시도(텔레포트 직후 플래너 TIMEOUT 208이 한 번 있었다).
            for attempt in range(args.nav_retries + 1):
                ok, err = node.send(node.nav, place['approach'], args.nav_timeout)
                if ok:
                    break
                node.get_logger().warn(f'Nav2 approach failed ({err}), attempt {attempt + 1}')
                node.spin(2.0)
            if not ok:
                out.update(reason='NAV_FAILED', detail=err)
                return 1
        # Observe -> check -> approach; the last observation only checks. it = approaches done so far.
        # 한글: 관측 → 판정 → 접근. 마지막 관측은 판정만(it = 지금까지 한 접근 횟수).
        squared = False
        for it in range(args.max_iter + 1):
            node.spin(1.0)  # settle after motion / 정지 뒤 흔들림 가라앉힘
            obs = node.observe(place['tag_id'], args.samples)
            if (len(obs) < max(3, args.samples // 2) and it == 0 and not squared and place['approach']
                    and not args.skip_nav):
                # Nav2 stops loosely (xy 0.10 m, yaw 0.4 rad): 26 deg off, the tag left the view in sim. Square up on the
                # approach pose with the precise approach once and look again.
                # 한글: Nav2 도착이 느슨해(yaw 0.4 rad) 태그가 시야 밖일 수 있다 → 접근 자세로 정밀 접근 한 번 후 다시 본다.
                squared = True
                ok, err = node.send(node.precise, place['approach'], args.approach_timeout)
                if not ok:
                    out.update(reason='APPROACH_FAILED', detail=f'squaring on the approach pose: {err}')
                    return 1
                node.spin(1.0)
                obs = node.observe(place['tag_id'], args.samples)
            if len(obs) < max(3, args.samples // 2):
                out.update(reason='TAG_NOT_SEEN', detail=f'{len(obs)} fresh detections')
                return 1
            m = mean_tag(obs)
            goal = None if m is None else standoff_goal(m[0], m[1], place['standoff_m'], place['lateral_m'])
            robot = node.robot()
            if goal is None or robot is None:
                out.update(reason='TAG_NOT_SEEN', detail='tag not vertical or no robot pose')
                return 1
            ex, ey, eyaw = goal_error(robot, goal)
            dp, da = spread(obs)
            out.update(iterations=it, squared=squared, goal=[round(v, 4) for v in goal],
                       residual={'forward_m': round(ex, 4), 'left_m': round(ey, 4),
                                 'yaw_deg': round(math.degrees(eyaw), 2)},
                       tag_spread={'pos_m': round(dp, 4), 'normal_deg': round(da, 2)}, samples=len(obs))
            if math.hypot(ex, ey) <= args.pos_tol and abs(math.degrees(eyaw)) <= args.yaw_tol_deg:
                out.update(success=True, reason='')
                return 0
            if it == args.max_iter:
                break
            ok, err = node.send(node.precise, goal, args.approach_timeout)
            if not ok:
                out.update(reason='APPROACH_FAILED', detail=err)
                return 1
        out.update(reason='NOT_CONVERGED')
        return 1
    finally:
        print('TAG_ALIGN ' + json.dumps(out), flush=True)
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    sys.exit(main())
