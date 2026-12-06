#!/usr/bin/env python3
# 한글: 점검 지점(게이지·밸브·안전통로) 관측기(prd/equipment-inspection.md I7). Gazebo 임무가 점검 자세에 도착한 뒤
#       로봇 카메라 영상(통로는 깊이 + TF)을 모아 등록 파일의 판정기로 판정한다. 판정 불가면 확인 불가로 끝내고
#       정상으로 보고하지 않는다.
"""Station observer for gauge / valve / aisle missions (prd/equipment-inspection.md I7).

After the robot reaches the station pose, collect robot camera frames (the aisle also needs depth, camera
info and TF map -> camera) and judge them with the registry settings. Until the verdict is known it keeps
collecting; on timeout it returns 'unavailable' with diagnostics. Never reports unknown as normal.
"""
import json
import os
from pathlib import Path
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src/jetrover_perception/scripts'))
import aisle_check  # noqa: E402
import gauge_reader  # noqa: E402
import inspection_stations  # noqa: E402
import valve_state  # noqa: E402

KINDS = ('gauge', 'valve', 'aisle')
WINDOW = 8                     # frames judged together / 함께 판정하는 프레임 수
MIN_GAP_S = 0.2                # spacing between kept frames (sim time) / 프레임 간격


def station_for(kind, registry=None):
    """First registered station of this type. / 해당 종류의 첫 등록 지점."""
    stations = registry or inspection_stations.load(ROOT / 'src/jetrover_perception/config/inspection_stations.yaml')
    return next(s for s in stations.values() if s['type'] == kind)


def summarize(kind, station, verdict):
    """Compact, validated-shape result for the mission record. / 임무 기록용 요약."""
    out = {'station': station['id'], 'type': kind, 'state': verdict['state'],
           'frames': verdict.get('frames'), 'read_frames': verdict.get('read_frames')}
    if kind == 'gauge':
        out.update(value=verdict['value'], unit=verdict['unit'], normal_range=verdict['normal_range'])
    elif kind == 'valve':
        out.update(valve=verdict['valve'], normal_state=verdict['normal_state'],
                   angle_to_pipe_deg=verdict['angle_to_pipe_deg'])
    else:
        out.update(aisle=verdict['aisle'], coverage=verdict['coverage'],
                   objects=[{k: o[k] for k in ('x', 'y', 'size_x', 'size_y', 'height')} for o in verdict['objects']])
    return out


def judge(kind, station, colour, depth_frames):
    if kind == 'gauge':
        return gauge_reader.read(colour, tuple(station['roi']), station['gauge'])
    if kind == 'valve':
        return valve_state.read(colour, tuple(station['roi']), station['valve'])
    return aisle_check.read(depth_frames, station['aisle'])


def dump_debug(buf, colour, diagnostics, joints=None):
    """Save the last frame and the TF robot pose when a verdict is unconfirmed (simulation diagnosis only).

    Enabled by JETINSPECT_INSPECTION_DEBUG_DIR; nothing is written otherwise (no images in the mission DB).
    한글: 시뮬레이션 진단용. 환경 변수를 준 경우에만 확인 불가 때 마지막 영상과 TF 로봇 자세를 남긴다.
    """
    folder = os.environ.get('JETINSPECT_INSPECTION_DEBUG_DIR')
    if not folder:
        return
    import math
    import rclpy
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime('%Y%m%d_%H%M%S')
    record = dict(diagnostics)
    try:
        t = buf.lookup_transform('map', 'base_footprint', rclpy.time.Time()).transform
        q = t.rotation
        record['robot_pose'] = {'x': round(t.translation.x, 3), 'y': round(t.translation.y, 3),
                                'yaw': round(math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z)), 3)}
    except Exception as exc:  # noqa: BLE001 - diagnosis only / 진단용
        record['robot_pose'] = str(exc)[:120]
    record['arm_joints'] = {k: round(v, 3) for k, v in (joints or {}).items() if k.startswith('joint')}
    (out / f'{stamp}_{diagnostics["station"]}.json').write_text(json.dumps(record))
    if colour:
        import cv2
        cv2.imwrite(str(out / f'{stamp}_{diagnostics["station"]}.png'), cv2.cvtColor(colour[-1], cv2.COLOR_RGB2BGR))


def observe(node, kind, stop_requested, timeout=30.0, station=None):
    """{'status': 'observed', 'inspection': {...}} / {'status': 'canceled'} / {'status': 'unavailable', ...}.

    station: a registry entry to judge (inspection tour, prd/mission-bt.md B5); default the first of this kind.
    한글: station을 주면 그 등록 지점으로 판정(점검 순회), 없으면 해당 종류의 첫 지점.
    """
    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import CameraInfo, Image, JointState
    from tf2_ros import Buffer, TransformException, TransformListener

    station = station or station_for(kind)
    colour, depth, info = [], [], []
    last = {'colour': -1e9, 'depth': -1e9}
    counts = {'colour': 0, 'depth': 0, 'tf_missing': 0}
    buf = Buffer()
    listener = TransformListener(buf, node)

    def now_s():
        return node.get_clock().now().nanoseconds / 1e9

    def on_colour(m):
        counts['colour'] += 1
        if m.encoding != 'rgb8' or now_s() - last['colour'] < MIN_GAP_S:
            return
        last['colour'] = now_s()
        colour.append(np.frombuffer(m.data, np.uint8).reshape(m.height, m.width, 3).copy())
        del colour[:-WINDOW]

    def on_depth(m):
        counts['depth'] += 1
        if m.encoding != '32FC1' or not info or now_s() - last['depth'] < MIN_GAP_S:
            return
        try:
            t = buf.lookup_transform('map', m.header.frame_id, rclpy.time.Time())
        except TransformException:
            counts['tf_missing'] += 1
            return
        last['depth'] = now_s()
        q, p = t.transform.rotation, t.transform.translation
        x, y, z, w = q.x, q.y, q.z, q.w
        tf = np.eye(4)
        tf[:3, :3] = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                      [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                      [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
        tf[:3, 3] = [p.x, p.y, p.z]
        d = np.frombuffer(m.data, np.float32).reshape(m.height, m.width)
        mm = np.nan_to_num(d * 1000.0, nan=0, posinf=0, neginf=0).clip(0, 65535).astype(np.uint16)
        k = info[-1].k
        depth.append(aisle_check.depth_to_map(mm, (k[0], k[4], k[2], k[5]), tf))
        del depth[:-WINDOW]

    joints = {}
    subs = [node.create_subscription(Image, '/depth_cam/color/image_raw', on_colour, qos_profile_sensor_data),
            node.create_subscription(JointState, '/joint_states', lambda m: joints.update(zip(m.name, m.position)), 10)]
    if kind == 'aisle':
        subs += [node.create_subscription(Image, '/depth_cam/sim/depth_float', on_depth, qos_profile_sensor_data),
                 node.create_subscription(CameraInfo, '/depth_cam/sim/camera_info', info.append, qos_profile_sensor_data)]
    verdict = {'state': 'unknown', 'reason': 'no_frames'}
    try:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if stop_requested():
                return {'status': 'canceled', 'reason': 'inspection_canceled'}
            rclpy.spin_once(node, timeout_sec=0.1)
            frames = depth if kind == 'aisle' else colour
            if len(frames) >= WINDOW:
                verdict = judge(kind, station, colour, depth)
                if verdict['state'] != 'unknown':
                    return {'status': 'observed', 'inspection': summarize(kind, station, verdict)}
                frames.clear()            # judge a fresh window next / 새 창으로 다시 판정
        diagnostics = {'station': station['id'], 'type': kind, 'reason': verdict.get('reason', 'no_frames'),
                       'frame_reasons': verdict.get('frame_reasons', []), **counts}
        dump_debug(buf, colour, diagnostics, joints)
        print(f'INSPECTION_DIAGNOSTIC {diagnostics}', flush=True)
        return {'status': 'unavailable', 'reason': 'inspection_unconfirmed', 'diagnostics': diagnostics}
    finally:
        for s in subs:
            node.destroy_subscription(s)
        del listener
