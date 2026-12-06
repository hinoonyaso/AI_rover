#!/usr/bin/env python3
# 한글: 카메라 TF 검증(읽기 전용, 로봇 정지). 깊이로 본 바닥 평면(카메라 좌표)과 TF(URDF+관절)가 예측하는 바닥을 비교해
#       카메라 기울기·높이 오차를 잰다(troubleshooting/061의 약 7° 문제). 팔을 움직이지 않는다 — 현재 자세에서 잰다.
"""Camera TF check against the floor (read-only, robot stationary, arm wherever it is).

  python3 tools/perception/camera_floor_check.py [--frames 15] [--json out.json]

Fits the floor plane in the depth camera's optical frame (RANSAC on the lower image), then compares it
with the floor predicted by TF base_footprint -> optical frame (URDF + joint readings):
  - tilt error: angle between the measured floor normal and the TF-predicted one, split into the pitch
    (about the camera's x axis, the arm's bending axis) and roll components;
  - height error: measured camera height above the floor vs the TF translation.
Arm joint readings are printed so measurements at several poses can separate joint zero offsets from the
camera mount angle. Never commands motion. 한글: 여러 자세에서 재면 관절 영점과 장착각 오차를 나눌 수 있다.
"""
import argparse
import json
import math
import sys
import time

import numpy as np


def quat_matrix(q):
    x, y, z, w = q.x, q.y, q.z, q.w
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def ransac_plane(points, iterations=300, tol=0.008, rng=None, prior=None, max_angle_deg=30.0):
    """Plane n.p + d = 0 (unit n) with the most inliers, refit by least squares. / RANSAC 평면.

    prior: expected normal (e.g. the TF floor normal); candidates more than max_angle_deg away are skipped,
    so a wall or box filling the lower image is not taken as the floor (2026-12-06, joint3 -0.2 pose).
    한글: 예상 법선에서 너무 먼 후보(벽·상자)는 버린다.
    """
    rng = rng or np.random.default_rng(0)
    cos_min = math.cos(math.radians(max_angle_deg))
    best, best_count = None, 0
    for _ in range(iterations):
        a, b, c = points[rng.choice(len(points), 3, replace=False)]
        n = np.cross(b - a, c - a)
        if np.linalg.norm(n) < 1e-9:
            continue
        n /= np.linalg.norm(n)
        if prior is not None and abs(n @ prior) < cos_min:
            continue
        d = -n @ a
        count = int(np.sum(np.abs(points @ n + d) < tol))
        if count > best_count:
            best, best_count = (n, d), count
    n, d = best
    inl = points[np.abs(points @ n + d) < tol]
    centre = inl.mean(axis=0)
    # full_matrices=False is required: the default builds an N x N U (~30k inliers -> ~7 GB), which OOM-killed
    # and then rebooted the Jetson twice on 2026-12-06 (troubleshooting/069).
    # 한글: 기본값은 N×N 행렬을 만들어 메모리 부족으로 Jetson이 두 번 재부팅됐다 — 반드시 False.
    _, _, vt = np.linalg.svd(inl - centre, full_matrices=False)
    n = vt[2]
    d = -n @ centre
    if d < 0:                       # normal points towards the camera (floor below) / 카메라 쪽 법선
        n, d = -n, -d
    return n, d, len(inl) / len(points)


def evaluate(depth_msgs, info_msg, tf, joints):
    """Depth frames + camera info + TF (base_footprint <- optical) -> result dict. / 측정 계산(재사용용)."""
    frame = depth_msgs[-1].header.frame_id
    stack = np.stack([np.frombuffer(m.data, np.uint16).reshape(m.height, m.width) for m in depth_msgs])
    depth = np.median(np.where(stack > 0, stack, np.nan), axis=0)       # mm, NaN where never valid
    k = info_msg.k
    fx, fy, cx, cy = k[0], k[4], k[2], k[5]
    vs, us = np.indices(depth.shape)
    lower = (vs > depth.shape[0] * 0.45) & np.isfinite(depth) & (depth > 150) & (depth < 2000)
    z = depth[lower] / 1000.0
    pts = np.stack([(us[lower] - cx) * z / fx, (vs[lower] - cy) * z / fy, z], axis=1)[::4]
    r = quat_matrix(tf.transform.rotation)            # optical -> base_footprint / 광학 -> base_footprint
    t = np.array([tf.transform.translation.x, tf.transform.translation.y, tf.transform.translation.z])
    n_tf = r.T @ np.array([0.0, 0.0, 1.0])            # floor normal (base z) in the optical frame / 광학 좌표의 바닥 법선
    n_meas, d_meas, inlier = ransac_plane(pts, prior=n_tf)
    h_tf = t[2]
    angle = math.degrees(math.acos(max(-1.0, min(1.0, float(n_meas @ n_tf)))))
    # Pitch: rotation about the optical x axis (camera nods up/down); roll: about the optical z axis.
    # 한글: pitch = 광학 x축 회전(끄덕임), roll = 광학 z축 회전.
    pitch = math.degrees(math.atan2(n_meas[2], n_meas[1]) - math.atan2(n_tf[2], n_tf[1]))
    roll = math.degrees(math.atan2(n_meas[0], n_meas[1]) - math.atan2(n_tf[0], n_tf[1]))
    pitch, roll = [(v + 180.0) % 360.0 - 180.0 for v in (pitch, roll)]   # wrap to [-180, 180) / 각도 감싸기
    return {'frame': frame, 'frames': len(depth_msgs), 'inlier_fraction': round(inlier, 3),
            'camera_height_measured_m': round(float(d_meas), 4), 'camera_height_tf_m': round(float(h_tf), 4),
            'height_error_m': round(float(d_meas - h_tf), 4), 'tilt_error_deg': round(angle, 2),
            'pitch_error_deg': round(pitch, 2), 'roll_error_deg': round(roll, 2),
            'arm_joints': {k: round(v, 4) for k, v in sorted(joints.items()) if k.startswith('joint')},
            'camera_xyz_tf_m': [round(float(v), 4) for v in t],
            'normal_measured': [round(float(v), 5) for v in n_meas], 'normal_tf': [round(float(v), 5) for v in n_tf]}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument('--frames', type=int, default=15)
    ap.add_argument('--json', default=None)
    args = ap.parse_args()

    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import CameraInfo, Image, JointState
    import tf2_ros

    rclpy.init()
    node = rclpy.create_node('camera_floor_check')
    buf = tf2_ros.Buffer()
    tf2_ros.TransformListener(buf, node)
    depths, info, joints = [], [], {}
    node.create_subscription(Image, '/depth_cam/depth/image_raw', lambda m: depths.append(m), qos_profile_sensor_data)
    node.create_subscription(CameraInfo, '/depth_cam/depth/camera_info', info.append, qos_profile_sensor_data)
    node.create_subscription(JointState, '/joint_states', lambda m: joints.update(zip(m.name, m.position)), 10)
    end = time.time() + 30
    while time.time() < end and (len(depths) < args.frames or not info):
        rclpy.spin_once(node, timeout_sec=0.05)
    frame = depths[-1].header.frame_id
    # Spin until TF is available: lookup_transform(timeout) does not spin this node, so a late /tf_static
    # made it fail intermittently (2026-12-06). 한글: TF가 올 때까지 spin한 뒤 조회.
    end = time.time() + 10
    while not buf.can_transform('base_footprint', frame, rclpy.time.Time()) and time.time() < end:
        rclpy.spin_once(node, timeout_sec=0.05)
    tf = buf.lookup_transform('base_footprint', frame, rclpy.time.Time())
    result = evaluate(depths[-args.frames:], info[-1], tf, joints)
    print(json.dumps(result, indent=1))
    if args.json:
        with open(args.json, 'w') as f:
            json.dump(result, f, indent=1)
    node.destroy_node()
    rclpy.try_shutdown()
    return 0


if __name__ == '__main__':
    sys.exit(main())
