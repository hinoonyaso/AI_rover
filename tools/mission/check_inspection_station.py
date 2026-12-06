#!/usr/bin/env python3
# 한글: Gazebo에서 점검 지점 모형을 띄우고 정지한 로봇 카메라로 판정한다(prd/equipment-inspection.md I5·I6).
#       시뮬레이션 전용 — 로봇은 움직이지 않는다. 결과 JSON과 마지막 영상을 남긴다.
"""Spawn an inspection fixture in Gazebo and judge it from the stationary robot camera (I5/I6). Sim only.

  python3 tools/mission/check_inspection_station.py gauge --value 3.2 [--save /tmp/view.png]
  python3 tools/mission/check_inspection_station.py valve --angle 90
  python3 tools/mission/check_inspection_station.py aisle [--box xmin,xmax,ymin,ymax,h ...]

Needs a running isolated Gazebo (tools/sim/inspection_station_run.sh) with the robot at the station's
robot_pose and the arm at home. Prints one JSON line: expected vs verdict.
"""
import argparse
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src/jetrover_perception/scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import aisle_check  # noqa: E402
import gauge_reader  # noqa: E402
from make_inspection_fixture import aisle_sdf, gauge_sdf, station, valve_sdf  # noqa: E402
import valve_state  # noqa: E402


def spawn(sdf_text, name, pose=(0, 0, 0, 0, 0, 0)):
    """Spawn at pose (x, y, z, roll, pitch, yaw): `create` ignores the pose inside the SDF and used the origin.

    한글: create는 SDF 안의 자세를 무시하고 원점에 놓았다 → 자세를 인자로 넘긴다.
    """
    with tempfile.NamedTemporaryFile('w', suffix='.sdf', delete=False) as f:
        f.write(sdf_text)
    x, y, z, roll, pitch, yaw = (f'{v:.5f}' for v in pose)
    subprocess.run(['ros2', 'run', 'ros_gz_sim', 'create', '-world', 'jetrover_room', '-file', f.name, '-name', name,
                    '-x', x, '-y', y, '-z', z, '-R', roll, '-P', pitch, '-Y', yaw],
                   check=True, capture_output=True, timeout=60)


def fixture_pose(fixture):
    """(x, y, z, roll, pitch, yaw) of a registry fixture. / 등록 모형 자세."""
    (px, py, pz), (qx, qy, qz, qw) = fixture['position'], fixture['orientation']
    roll = math.atan2(2 * (qw * qx + qy * qz), 1 - 2 * (qx * qx + qy * qy))
    pitch = math.asin(max(-1.0, min(1.0, 2 * (qw * qy - qz * qx))))
    yaw = math.atan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz))
    return px, py, pz, roll, pitch, yaw


def remove(name):
    subprocess.run(['gz', 'service', '-s', '/world/jetrover_room/remove', '--reqtype', 'gz.msgs.Entity',
                    '--reptype', 'gz.msgs.Boolean', '--timeout', '5000', '--req', f'name: "{name}" type: MODEL'],
                   capture_output=True, timeout=30)


def quat_matrix(q):
    x, y, z, w = q.x, q.y, q.z, q.w
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def collect(kind, count=8, settle=3.0, timeout=60.0):
    """Colour frames (and for the aisle: depth in mm, intrinsics, base->camera). / 영상 수집."""
    import rclpy
    from rclpy.parameter import Parameter
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import CameraInfo, Image
    import tf2_ros
    rclpy.init()
    node = rclpy.create_node('check_inspection_station', parameter_overrides=[Parameter('use_sim_time', value=True)])
    buf = tf2_ros.Buffer()
    tf2_ros.TransformListener(buf, node)
    colour, depth, info = [], [], []
    start = time.monotonic()

    def on_colour(m):
        if time.monotonic() - start > settle and m.encoding == 'rgb8':
            colour.append(np.frombuffer(m.data, np.uint8).reshape(m.height, m.width, 3).copy())

    def on_depth(m):
        if time.monotonic() - start > settle and m.encoding == '32FC1':
            d = np.frombuffer(m.data, np.float32).reshape(m.height, m.width)
            depth.append((m.header.frame_id, np.nan_to_num(d * 1000.0, nan=0, posinf=0).astype(np.uint16)))

    node.create_subscription(Image, '/depth_cam/color/image_raw', on_colour, qos_profile_sensor_data)
    node.create_subscription(Image, '/depth_cam/sim/depth_float', on_depth, qos_profile_sensor_data)
    node.create_subscription(CameraInfo, '/depth_cam/sim/camera_info', info.append, qos_profile_sensor_data)
    need_depth = kind == 'aisle'
    while time.monotonic() - start < timeout and (len(colour) < count or (need_depth and (len(depth) < count or not info))):
        rclpy.spin_once(node, timeout_sec=0.05)
    base_cam = None
    if need_depth and depth:
        t = buf.lookup_transform('base_footprint', depth[-1][0], rclpy.time.Time(), timeout=rclpy.duration.Duration(seconds=5))
        base_cam = np.eye(4)
        base_cam[:3, :3] = quat_matrix(t.transform.rotation)
        base_cam[:3, 3] = [t.transform.translation.x, t.transform.translation.y, t.transform.translation.z]
    k = info[-1].k if info else None
    node.destroy_node()
    rclpy.try_shutdown()
    return colour[-count:], [d for _, d in depth[-count:]], ((k[0], k[4], k[2], k[5]) if k is not None else None), base_cam


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument('kind', choices=['gauge', 'valve', 'aisle'])
    ap.add_argument('--value', type=float)
    ap.add_argument('--angle', type=float)
    ap.add_argument('--box', action='append', default=[])
    ap.add_argument('--save', default=None, help='save the last colour image (PNG)')
    ap.add_argument('--keep', action='store_true', help='leave the fixture in the world')
    ap.add_argument('--station', default=None, help='registry id (default: first of the kind), e.g. gauge_t')
    args = ap.parse_args()
    st = station(args.kind, args.station)
    boxes = [tuple(float(v) for v in b.split(',')) for b in args.box]
    if args.kind == 'gauge':
        sdf, name, expected = gauge_sdf(args.value, st), st['fixture']['name'], {'value': args.value}
    elif args.kind == 'valve':
        sdf, name = valve_sdf(args.angle, st), st['fixture']['name']
        d = abs(args.angle) % 180
        d = min(d, 180 - d)
        expected = {'valve': 'open' if d <= st['valve']['open_max_deg'] else 'closed' if d >= st['valve']['closed_min_deg']
                    else 'unknown'}
    else:
        sdf, name, expected = aisle_sdf(boxes), 'inspection_aisle_objects', {'aisle': 'blocked' if boxes else 'clear'}
    spawn(sdf, name, fixture_pose(st['fixture']) if args.kind != 'aisle' else (0, 0, 0, 0, 0, 0))
    try:
        colour, depth, intr, base_cam = collect(args.kind)
    finally:
        if not args.keep:
            remove(name)
    if args.save and colour:
        import cv2
        cv2.imwrite(args.save, cv2.cvtColor(colour[-1], cv2.COLOR_RGB2BGR))
    if args.kind == 'gauge':
        verdict = gauge_reader.read(colour, tuple(st['roi']), st['gauge'])
        frame = gauge_reader.read_frame(colour[-1], tuple(st['roi']), st['gauge']) if colour else {}
        verdict['dial'] = [round(v, 1) for v in frame.get('dial', ())]
        ok = verdict['state'] != 'unknown' and abs(verdict['value'] - args.value) <= 0.02 * (
            st['gauge']['max_value'] - st['gauge']['min_value'])
    elif args.kind == 'valve':
        verdict = valve_state.read(colour, tuple(st['roi']), st['valve'])
        ok = verdict.get('valve', 'unknown') == expected['valve']
    else:
        pose = st['robot_pose']
        c, s = math.cos(pose['yaw']), math.sin(pose['yaw'])
        map_base = np.array([[c, -s, 0, pose['x']], [s, c, 0, pose['y']], [0, 0, 1, 0], [0, 0, 0, 1]])
        frames = [aisle_check.depth_to_map(d, intr, map_base @ base_cam) for d in depth] if base_cam is not None else []
        verdict = aisle_check.read(frames, st['aisle']) if frames else {'state': 'unknown', 'reason': 'no_depth'}
        if frames:
            verdict['frame0'] = aisle_check.check_frame(frames[-1], st['aisle'])
        ok = verdict.get('aisle', 'unknown') == expected['aisle']
    print(json.dumps({'kind': args.kind, 'expected': expected, 'ok': ok, 'frames': len(colour), 'verdict': verdict},
                     default=float, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
