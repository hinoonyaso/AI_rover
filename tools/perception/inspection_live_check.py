#!/usr/bin/env python3
# 한글: 실영상 점검 판정(읽기 전용, 로봇 동작 없음). 컬러 영상 몇 장을 받아 게이지·밸브 판정기를 돌리고 주석 영상을 남긴다.
#       인쇄물(make_inspection_printouts.py)을 홈 자세 카메라 앞 약 45 cm에 두고 쓴다. 판정기·등록값은 Gazebo와 같다.
"""Real-camera inspection check (read-only): run the gauge / valve judge on live colour frames.

  python3 tools/perception/inspection_live_check.py gauge_a [--frames 8] [--roi x y w h] [--save out.jpg]
  python3 tools/perception/inspection_live_check.py valve_a --image photo.png      # offline / 영상 파일

Station config (scale, normal range, ROI) comes from inspection_stations.yaml; --roi overrides the ROI
(the registered ROIs are Gazebo pixel regions). Prints the verdict JSON and saves an annotated frame.
"""
import argparse
import json
from pathlib import Path
import sys
import time

import cv2
import numpy as np

HERE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HERE / 'src/jetrover_perception/scripts'))
import gauge_reader  # noqa: E402
import inspection_stations  # noqa: E402
import valve_state  # noqa: E402


def live_frames(n, topic='/depth_cam/color/image_raw', timeout=10.0):
    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import Image
    rclpy.init()
    node = rclpy.create_node('inspection_live_check')
    msgs = []
    node.create_subscription(Image, topic, msgs.append, qos_profile_sensor_data)
    end = time.time() + timeout
    while len(msgs) < n and time.time() < end:
        rclpy.spin_once(node, timeout_sec=0.05)
    node.destroy_node()
    rclpy.try_shutdown()
    frames = []
    for m in msgs[:n]:
        a = np.frombuffer(m.data, np.uint8).reshape(m.height, m.width, -1)[:, :, :3]
        frames.append(np.ascontiguousarray(a[:, :, ::-1] if m.encoding == 'bgr8' else a))
    return frames


def judge(station, frames, roi):
    if station['type'] == 'gauge':
        return gauge_reader.read(frames, roi, station['gauge'])
    if station['type'] == 'valve':
        return valve_state.read(frames, roi, station['valve'])
    raise SystemExit(f"station type {station['type']} is not supported here / 지원 안 함")


def annotate(frame, roi, station, result):
    img = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
    x, y, w, h = roi
    cv2.rectangle(img, (x, y), (x + w, y + h), (0, 200, 255), 2)
    if station['type'] == 'gauge':
        one = gauge_reader.read_frame(frame, roi, station['gauge'])
        if 'dial' in one:
            cx, cy, r = one['dial']
            cv2.circle(img, (int(cx), int(cy)), int(r), (0, 255, 0), 2)
    text = f"{result['state']} {result.get('value', result.get('valve', result.get('reason', '')))}"
    cv2.putText(img, text, (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2, cv2.LINE_AA)
    return img


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument('station')
    ap.add_argument('--frames', type=int, default=8)
    ap.add_argument('--roi', type=int, nargs=4, default=None)
    ap.add_argument('--image', default=None, help='judge this image file instead of the camera')
    ap.add_argument('--save', default=None)
    args = ap.parse_args()
    station = inspection_stations.load()[args.station]
    if args.image:
        frame = cv2.cvtColor(cv2.imread(args.image), cv2.COLOR_BGR2RGB)
        frames = [frame] * max(3, args.frames)
    else:
        frames = live_frames(args.frames)
        if not frames:
            raise SystemExit('no colour frames / 컬러 영상 없음')
    roi = args.roi or station['roi']
    result = judge(station, frames, roi)
    result['roi'] = list(roi)
    print(json.dumps(result, ensure_ascii=False, indent=1, default=float))
    if args.save:
        cv2.imwrite(args.save, annotate(frames[-1], roi, station, result))
    return 0


if __name__ == '__main__':
    sys.exit(main())
