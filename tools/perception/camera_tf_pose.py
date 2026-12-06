#!/usr/bin/env python3
# THE ARM MOVES (user approval each time). 한글: 팔이 움직인다(매번 사용자 승인).
# 한글: 카메라 TF 자세별 측정 — 한 프로세스에서 관절을 한꺼번에 옮기고(움직일 관절만, 실제 판독 기준 0.25 rad 이하 단계)
#       바로 깊이 바닥 측정 3회. 예전 sweep(관절마다 프로세스, 측정마다 프로세스)은 자세당 약 30초였다(troubleshooting/068).
"""Move the arm to a named pose and measure the camera floor error, in one process (THE ARM MOVES).

  python3 tools/perception/camera_tf_pose.py POSE OUT_DIR [--repeats 3]
  POSE: home, j3m, j3p, j4p, j4m, j2p, j2m, j1p, j1m (home with one joint changed)
  j3p cannot be reached: joint3 home is at the arm_pulse_min 100 clamp. 한글: 관절3 홈이 펄스 하한이라 j3p 불가.

Needs base_node with arm_command_enabled:=true and nothing on cmd_vel. Writes OUT_DIR/pose_<POSE>_r<i>.json
(camera_floor_check.evaluate) and prints the TF camera height so a tape measurement can be compared.
"""
import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import camera_floor_check as cfc  # noqa: E402

HOME = {'joint1': 0.004, 'joint2': -0.658, 'joint3': 1.663, 'joint4': 1.454}
POSES = {'home': {}, 'j3p': {'joint3': 1.863}, 'j3m': {'joint3': 1.463}, 'j4p': {'joint4': 1.654}, 'j4m': {'joint4': 1.254},
         'j2p': {'joint2': -0.458}, 'j2m': {'joint2': -0.858}, 'j1p': {'joint1': 0.304}, 'j1m': {'joint1': -0.296}}
STEP = 0.25            # rad per command from the actual reading (base_node limit 0.35) / 단계당 최대
TOL = 0.02


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument('pose', choices=sorted(POSES))
    ap.add_argument('out')
    ap.add_argument('--repeats', type=int, default=3)
    ap.add_argument('--frames', type=int, default=15)
    args = ap.parse_args()
    target = dict(HOME, **POSES[args.pose])
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import CameraInfo, Image, JointState
    import tf2_ros

    rclpy.init()
    node = rclpy.create_node('camera_tf_pose')
    buf = tf2_ros.Buffer()
    tf2_ros.TransformListener(buf, node)
    depths, info, js = [], [], {}
    node.create_subscription(Image, '/depth_cam/depth/image_raw', depths.append, qos_profile_sensor_data)
    node.create_subscription(CameraInfo, '/depth_cam/depth/camera_info', info.append, qos_profile_sensor_data)
    node.create_subscription(JointState, '/joint_states', lambda m: js.update(zip(m.name, m.position)), 10)
    pub = node.create_publisher(JointState, 'arm/command', 10)

    def spin(seconds):
        end = time.time() + seconds
        while time.time() < end:
            rclpy.spin_once(node, timeout_sec=0.05)

    t0 = time.time()
    while (not all(j in js for j in target) or pub.get_subscription_count() == 0) and time.time() - t0 < 10:
        spin(0.1)
    if pub.get_subscription_count() == 0:
        sys.exit('base_node is not subscribed to arm/command (arm_command_enabled:=true?)')
    print('before:', {k: round(js[k], 3) for k in target}, flush=True)
    t_move = time.time()
    for _ in range(10):
        moving = {j: v for j, v in target.items() if abs(v - js[j]) > TOL}
        if not moving:
            break
        step = {j: js[j] + max(-STEP, min(STEP, v - js[j])) for j, v in moving.items()}
        msg = JointState(name=list(step), position=list(step.values()))
        msg.header.stamp = node.get_clock().now().to_msg()
        pub.publish(msg)
        spin(2.5)                       # 2 s move + 5 Hz round-robin refresh / 이동 2초 + 판독 갱신
    print(f'after:  {({k: round(js[k], 3) for k in target})}  move {time.time() - t_move:.1f} s', flush=True)
    off = {j: round(js[j] - v, 3) for j, v in target.items() if abs(js[j] - v) > 0.05}
    if off:
        print(f'WARNING: not reached {off}', flush=True)
    spin(1.0)                           # settle / 안정
    results = []
    for i in range(1, args.repeats + 1):
        depths.clear()
        end = time.time() + 10
        while len(depths) < args.frames and time.time() < end:
            rclpy.spin_once(node, timeout_sec=0.05)
        frame = depths[-1].header.frame_id
        end = time.time() + 10                       # spin until TF is there / TF 올 때까지 spin
        while not buf.can_transform('base_footprint', frame, rclpy.time.Time()) and time.time() < end:
            rclpy.spin_once(node, timeout_sec=0.05)
        tf = buf.lookup_transform('base_footprint', frame, rclpy.time.Time())
        r = cfc.evaluate(depths[-args.frames:], info[-1], tf, js)
        r['pose'] = args.pose
        (out / f'pose_{args.pose}_r{i}.json').write_text(json.dumps(r, indent=1))
        results.append(r)
        print(f"r{i}: 기울기 {r['tilt_error_deg']}° (pitch {r['pitch_error_deg']}, roll {r['roll_error_deg']}), "
              f"높이 깊이 {r['camera_height_measured_m']} / TF {r['camera_height_tf_m']} m, inlier {r['inlier_fraction']}",
              flush=True)
    print(f'total {time.time() - t0:.1f} s', flush=True)
    node.destroy_node()
    rclpy.try_shutdown()
    return 0


if __name__ == '__main__':
    sys.exit(main())
