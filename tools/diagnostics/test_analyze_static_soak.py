#!/usr/bin/env python3
# 한글: analyze_static_soak.py 단위 시험(합성 IMU·CSV).
"""Unit tests for analyze_static_soak.py (synthetic data). python3 -m pytest tools/diagnostics -q."""
import csv
import math
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze_static_soak as a  # noqa: E402


def test_allan_white_noise_matches_theory():
    # White rate noise sigma at period dt -> ADEV(tau) = sigma * sqrt(dt / tau). / 백색 잡음 이론값.
    rng = np.random.default_rng(0)
    dt, sigma = 0.02, 0.01
    x = rng.normal(0, sigma, 200000)
    taus, adev = a.allan_deviation(x, dt, taus=[0.1, 1.0, 10.0])
    expected = sigma * np.sqrt(dt / taus)
    assert np.all(np.abs(adev / expected - 1) < 0.1)
    arw, _, _ = a.noise_params(*a.allan_deviation(x, dt))
    assert abs(arw / (sigma * math.sqrt(dt)) - 1) < 0.1


def test_bias_and_exclusion_and_lidar(tmp_path):
    rng = np.random.default_rng(1)
    n, dt = 30000, 0.02
    t = 100 + np.arange(n) * dt
    gyro = rng.normal(0, 0.001, (n, 3)) + np.radians([0.05, -0.02, 0.0])
    gyro[10000:11000, 2] += 1.0                        # "arm move" spike in 200-220 s / 팔 이동 구간
    acc = np.tile([0.0, 0.0, 9.80665], (n, 1)) + rng.normal(0, 0.01, (n, 3))
    np.savez_compressed(tmp_path / 'imu_0000.npz', data=np.column_stack([t, gyro, acc]))
    with open(tmp_path / 'scan.csv', 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['t_s', 'scans', 'rate_hz', 'max_gap_s', 'valid_fraction', 'device', 'since_last_s'])
        for i, dev in enumerate(['/dev/ttyUSB1'] * 5 + ['/dev/ttyUSB0'] * 5):
            w.writerow([60 * (i + 1), 830, 13.8, 0.08 if i != 6 else 2.5, 0.7, dev, 0.05])
    with open(tmp_path / 'status.csv', 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['t_s', 'battery_v', 'imu_samples', 'tj-thermal'])
        for i in range(10):
            w.writerow([60 * (i + 1), 12.5 - 0.01 * i, 3000, 50 + i])
    res = a.analyse(tmp_path, windows=[(195, 225)])
    gx, gz = res['imu']['gyro_x'], res['imu']['gyro_z']
    assert abs(gx['bias_deg_s'] - 0.05) < 0.002
    assert abs(gz['bias_deg_s']) < 0.002                # spike excluded / 제외 구간 반영
    assert abs(res['imu']['accel']['norm_error_pct']) < 0.1
    assert res['lidar']['device_changes'] == 1 and res['lidar']['max_gap_s'] == 2.5
    assert res['battery']['min_v'] == 12.41
    assert 'gyro_vs_temperature' in res
