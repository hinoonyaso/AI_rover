#!/usr/bin/env python3
# 한글: 로봇 정지 상태 장시간 기록(읽기 전용). IMU 원시값(Allan variance·bias 변화), LiDAR 수신 간격·장치 경로(USB 재연결),
#       배터리 전압, Jetson 온도를 함께 남긴다. 로봇을 움직이지 않는다. 분석은 tools/diagnostics/analyze_static_soak.py.
"""Stationary long recording (read-only): IMU raw, LiDAR gaps and device path, battery, Jetson temperatures.

  python3 tools/diagnostics/static_soak.py --hours 2 --out Log/static_soak_20261206

Writes imu_*.npz chunks (t, gyro xyz rad/s, accel xyz m/s^2), scan.csv (per-minute rate, max gap, valid
fraction, device path), status.csv (battery V, Jetson temperatures). Never commands the robot.
"""
import argparse
import csv
import glob
import os
from pathlib import Path
import sys
import time

import numpy as np

LIDAR_PATH = '/dev/serial/by-path/platform-3610000.usb-usb-0:2.1.4:1.0-port0'


def jetson_temps():
    out = {}
    for zone in sorted(glob.glob('/sys/class/thermal/thermal_zone*')):
        try:
            name = Path(zone, 'type').read_text().strip()
            out[name] = int(Path(zone, 'temp').read_text()) / 1000.0
        except (OSError, ValueError):
            pass
    return out


def lidar_device():
    try:
        return os.path.realpath(LIDAR_PATH) if os.path.exists(LIDAR_PATH) else 'missing'
    except OSError:
        return 'error'


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument('--hours', type=float, default=2.0)
    ap.add_argument('--out', required=True)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import BatteryState, Imu, LaserScan

    rclpy.init()
    node = rclpy.create_node('static_soak')
    imu = []
    scan = {'count': 0, 'last': None, 'max_gap': 0.0, 'valid': []}
    battery = {'v': float('nan')}

    def on_imu(m):
        imu.append((time.monotonic(), m.angular_velocity.x, m.angular_velocity.y, m.angular_velocity.z,
                    m.linear_acceleration.x, m.linear_acceleration.y, m.linear_acceleration.z))

    def on_scan(m):
        now = time.monotonic()
        if scan['last'] is not None:
            scan['max_gap'] = max(scan['max_gap'], now - scan['last'])
        scan['last'] = now
        scan['count'] += 1
        r = np.asarray(m.ranges)
        scan['valid'].append(float(np.mean(np.isfinite(r) & (r > m.range_min))))

    node.create_subscription(Imu, '/imu/data_raw', on_imu, qos_profile_sensor_data)
    node.create_subscription(LaserScan, '/scan', on_scan, qos_profile_sensor_data)
    node.create_subscription(BatteryState, '/battery_state', lambda m: battery.update(v=m.voltage), 10)

    start = time.monotonic()
    end = start + args.hours * 3600
    chunk, minute = 0, start
    scan_f = (out / 'scan.csv').open('w', newline='')
    status_f = (out / 'status.csv').open('w', newline='')
    scan_w, status_w = csv.writer(scan_f), csv.writer(status_f)
    scan_w.writerow(['t_s', 'scans', 'rate_hz', 'max_gap_s', 'valid_fraction', 'device', 'since_last_s'])
    temps0 = jetson_temps()
    status_w.writerow(['t_s', 'battery_v', 'imu_samples', *temps0.keys()])
    print(f'static soak {args.hours} h -> {out} (read-only)', flush=True)
    try:
        while time.monotonic() < end:
            rclpy.spin_once(node, timeout_sec=0.05)
            now = time.monotonic()
            if now - minute >= 60:
                since = now - scan['last'] if scan['last'] else float('inf')
                scan_w.writerow([round(now - start, 1), scan['count'], round(scan['count'] / (now - minute), 2),
                                 round(scan['max_gap'], 3), round(float(np.mean(scan['valid'])), 3) if scan['valid'] else 0,
                                 lidar_device(), round(since, 2)])
                temps = jetson_temps()
                status_w.writerow([round(now - start, 1), round(battery['v'], 3), len(imu),
                                   *[temps.get(k, float('nan')) for k in temps0]])
                scan_f.flush()
                status_f.flush()
                if imu:
                    np.savez_compressed(out / f'imu_{chunk:04d}.npz', data=np.array(imu))
                    chunk += 1
                    imu.clear()
                print(f't={int(now - start)}s scans/min={scan["count"]} gap={scan["max_gap"]:.2f}s '
                      f'batt={battery["v"]:.2f}V lidar={lidar_device()}', flush=True)
                scan.update(count=0, max_gap=0.0, valid=[])
                minute = now
                if battery['v'] < 10.0:
                    print('battery below 10 V: stopping (charge needed)', flush=True)
                    break
    except KeyboardInterrupt:
        pass
    finally:
        if imu:
            np.savez_compressed(out / f'imu_{chunk:04d}.npz', data=np.array(imu))
        scan_f.close()
        status_f.close()
        node.destroy_node()
        rclpy.try_shutdown()
    return 0


if __name__ == '__main__':
    sys.exit(main())
