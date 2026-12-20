#!/usr/bin/env python3
# 한글: 여러 토픽 수신율을 주기마다 JSON 한 줄로 기록(부하 시험용). 영상은 camera_info로 잰다(영상 구독은 역직렬화 부하가 큼).
"""Receive rates of several topics, one JSON line per period (load test, checklist 30.3).

Images are measured through their camera_info (subscribing to images adds deserialisation load).
"""
import argparse
import json
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data

TOPICS = {
    '/imu/data_raw': ('sensor_msgs/msg/Imu', True),
    '/scan': ('sensor_msgs/msg/LaserScan', True),
    '/depth_cam/color/camera_info': ('sensor_msgs/msg/CameraInfo', True),
    '/depth_cam/depth/camera_info': ('sensor_msgs/msg/CameraInfo', True),
    '/detections': ('vision_msgs/msg/Detection2DArray', False),
    '/odom': ('nav_msgs/msg/Odometry', False),
    '/diagnostics': ('diagnostic_msgs/msg/DiagnosticArray', False),
}


def load(type_name):
    pkg, _, name = type_name.split('/')
    return getattr(__import__(f'{pkg}.msg', fromlist=[name]), name)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--period', type=float, default=10.0)
    args = ap.parse_args()
    rclpy.init()
    node = Node('topic_rates')
    counts = {t: 0 for t in TOPICS}

    def counter(t):
        def cb(_):
            counts[t] += 1
        return cb
    for t, (ty, sensor) in TOPICS.items():
        node.create_subscription(load(ty), t, counter(t), qos_profile_sensor_data if sensor else 10)
    f = open(args.out, 'a')
    t0 = time.time()
    try:
        while rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.05)
            if time.time() - t0 >= args.period:
                dt = time.time() - t0
                f.write(json.dumps({'t': round(time.time(), 1),
                                    **{k: round(v / dt, 2) for k, v in counts.items()}}) + '\n')
                f.flush()
                for k in counts:
                    counts[k] = 0
                t0 = time.time()
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
