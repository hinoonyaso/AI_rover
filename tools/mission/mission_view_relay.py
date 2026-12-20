#!/usr/bin/python3
"""Relay the Nav2 global path (and optionally the map pose) as MISSION_* lines for the dashboard.

checklist 19 "Global path". The managed Gazebo session starts this next to the trial; its stdout is the
session's stdout, so the lines reach the dashboard worker over SSH like MISSION_POSE does.
  MISSION_PATH {"points": [[x, y], ...]}   at most once a second, only when /plan changed
  MISSION_POSE {"x":..,"y":..,"yaw":..}    every second with --pose (the BT runner prints no pose)
Each line stays below PIPE_BUF (4096 B) so it cannot interleave with the session's own prints.

한글: Nav2 전역 경로(선택적으로 지도 위치)를 MISSION_* 줄로 중계한다(체크리스트 19 전역 경로). 관리 세션이
시험 옆에 띄우며, 표준 출력이 세션 출력이라 MISSION_POSE처럼 SSH로 대시보드 worker에 간다. 한 줄은 4096 B
미만이라 세션 자신의 출력과 섞이지 않는다.
"""
import argparse
import json
import math
import sys

MAX_POINTS = 60          # 60 × "[-12.34, -12.34], " ≈ 1.1 KB / 약 1.1 KB


def downsample(points, max_points=MAX_POINTS):
    """Keep the first and last point and evenly spaced ones between. / 처음·끝과 고른 간격의 점만 남긴다."""
    points = [(x, y) for x, y in points if math.isfinite(x) and math.isfinite(y)]
    if len(points) <= max_points:
        return points
    step = (len(points) - 1) / (max_points - 1)
    return [points[round(i * step)] for i in range(max_points)]


def path_line(points):
    """MISSION_PATH line for map-frame points. / 지도 좌표 점들의 MISSION_PATH 줄."""
    kept = downsample(points)
    return 'MISSION_PATH ' + json.dumps({'points': [[round(x, 2), round(y, 2)] for x, y in kept]},
                                        separators=(',', ':'))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--pose', action='store_true', help='also print MISSION_POSE every second')
    args, ros_args = parser.parse_known_args()
    import rclpy
    from nav_msgs.msg import Path
    from rclpy.node import Node
    from rclpy.parameter import Parameter
    from tf2_ros import Buffer, TransformException, TransformListener

    rclpy.init(args=[sys.argv[0], *ros_args])
    node = Node('jetinspect_mission_view_relay', parameter_overrides=[Parameter('use_sim_time', value=True)])
    buffer = Buffer(node=node)
    TransformListener(buffer, node)
    latest = {'points': None, 'sent': None}

    def on_plan(msg):
        # Nav2 plans in the global frame (map). Other frames are skipped rather than drawn wrong.
        # 한글: 전역 좌표(map) 경로만 쓴다. 다른 좌표계는 잘못 그리지 않도록 버린다.
        if msg.header.frame_id in ('map', ''):
            latest['points'] = [(p.pose.position.x, p.pose.position.y) for p in msg.poses]

    node.create_subscription(Path, '/plan', on_plan, 10)

    def tick():
        if latest['points'] is not None and latest['points'] is not latest['sent']:
            latest['sent'] = latest['points']
            print(path_line(latest['points']), flush=True)
        if args.pose:
            try:
                tf = buffer.lookup_transform('map', 'base_footprint', rclpy.time.Time()).transform
                q = tf.rotation
                print('MISSION_POSE ' + json.dumps({
                    'x': round(tf.translation.x, 3), 'y': round(tf.translation.y, 3),
                    'yaw': round(math.atan2(2 * q.w * q.z, 1 - 2 * q.z * q.z), 3)}), flush=True)
            except TransformException:
                pass

    node.create_timer(1.0, tick)
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
