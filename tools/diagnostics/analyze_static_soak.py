#!/usr/bin/env python3
# 한글: static_soak.py 기록 분석(로봇 동작 없음). IMU 자이로·가속도의 잔여 bias·bias 변화·Allan deviation
#       (ARW, bias instability), 온도와 bias 상관, LiDAR 수신 공백·장치 재연결, 배터리 전압을 요약한다.
"""Analyse a static_soak.py recording (read-only, no robot motion).

  python3 tools/diagnostics/analyze_static_soak.py Log/static_soak_20261206 [--exclude 600-660 ...]
        [--json out.json] [--plot out.png]

IMU (from imu_*.npz, columns t, gyro xyz rad/s, accel xyz m/s^2):
  - residual gyro bias per axis (deg/s; /imu/data_raw already has base.yaml gyro_bias removed) and its
    drift (range of 10-minute means), accel mean / norm / tilt;
  - overlapping Allan deviation; angle random walk (ADEV at tau = 1 s on the -1/2 slope, deg/sqrt(h)) and
    bias instability (min ADEV / 0.664, deg/h);
  - correlation of the per-minute gyro mean with the Jetson junction temperature.
LiDAR (scan.csv): scan rate, worst gap, device path changes (USB reconnects). Battery and temperatures
(status.csv): start / end / min. Windows given with --exclude (seconds from start, e.g. an arm move) are
dropped from the IMU statistics. Allan variance assumes a uniform sample period (median dt); gaps longer
than 5 x dt are reported. 한글: 균일 샘플 간격 가정(중앙값), 긴 공백은 따로 보고한다.
"""
import argparse
import csv
import glob
import json
import math
from pathlib import Path
import sys

import numpy as np

DEG = 180.0 / math.pi


def load_imu(folder):
    """(N, 7) array sorted by time; empty (0, 7) if there is no chunk. / IMU 묶음 읽기."""
    files = sorted(glob.glob(str(Path(folder) / 'imu_*.npz')))
    if not files:
        return np.zeros((0, 7))
    data = np.concatenate([np.load(f)['data'] for f in files])
    return data[np.argsort(data[:, 0])]


def drop_windows(data, t0, windows):
    """Remove rows whose time (s from t0) falls in any (start, end) window. / 제외 구간 삭제."""
    keep = np.ones(len(data), bool)
    for a, b in windows:
        rel = data[:, 0] - t0
        keep &= ~((rel >= a) & (rel <= b))
    return data[keep]


def allan_deviation(x, dt, taus=None):
    """Overlapping Allan deviation of a rate signal x (uniform period dt). -> (taus, adev).

    한글: 겹침 Allan 편차. 각(적분)으로 바꾼 뒤 theta[k+2m] - 2 theta[k+m] + theta[k]로 계산.
    """
    x = np.asarray(x, float)
    n = len(x)
    theta = np.concatenate([[0.0], np.cumsum(x) * dt])
    if taus is None:
        ms = np.unique(np.logspace(0, math.log10(max(1, (n - 1) // 3)), 60).astype(int))
    else:
        ms = np.unique(np.maximum(1, np.round(np.asarray(taus) / dt).astype(int)))
    out_t, out_a = [], []
    for m in ms:
        if 2 * m >= len(theta):
            break
        d = theta[2 * m:] - 2 * theta[m:-m] + theta[:-2 * m]
        out_t.append(m * dt)
        out_a.append(math.sqrt(np.mean(d * d) / (2.0 * (m * dt) ** 2)))
    return np.array(out_t), np.array(out_a)


def noise_params(taus, adev):
    """ARW (units x sqrt(s)) from the -1/2 slope at tau=1 s, bias instability = min adev / 0.664.

    한글: ARW는 기울기 −1/2 구간을 tau=1 s로 외삽, bias instability는 최소 ADEV / 0.664.
    """
    if len(taus) < 3:
        return float('nan'), float('nan'), float('nan')
    short = taus <= max(10.0, taus[0] * 4)
    arw = float(np.exp(np.mean(np.log(adev[short]) + 0.5 * np.log(taus[short]))))   # adev*sqrt(tau)
    k = int(np.argmin(adev))
    return arw, float(adev[k] / 0.664), float(taus[k])


def block_means(t, x, block_s):
    """Means of x over consecutive block_s windows. / 구간 평균."""
    if len(t) == 0:
        return np.zeros((0,))
    idx = ((t - t[0]) // block_s).astype(int)
    return np.array([x[idx == i].mean(axis=0) for i in np.unique(idx)])


def read_csv(path):
    if not Path(path).exists():
        return []
    with open(path) as f:
        return list(csv.DictReader(f))


def analyse(folder, windows=()):
    data = load_imu(folder)
    out = {'folder': str(folder), 'excluded_windows_s': [list(w) for w in windows]}
    if len(data) >= 100:
        t0 = data[0, 0]
        raw_dt = np.diff(data[:, 0])
        dt = float(np.median(raw_dt))
        data = drop_windows(data, t0, windows)
        t = data[:, 0]
        gyro, acc = data[:, 1:4], data[:, 4:7]
        gaps = raw_dt[raw_dt > 5 * dt]
        imu = {'samples': int(len(data)), 'duration_s': round(float(t[-1] - t[0]), 1),
               'rate_hz': round(1.0 / dt, 2), 'gaps_over_5dt': int(len(gaps)),
               'max_gap_s': round(float(raw_dt.max()), 3)}
        means10 = block_means(t, gyro, 600.0) * DEG
        for i, ax in enumerate('xyz'):
            taus, adev = allan_deviation(gyro[:, i], dt)
            arw, bi, bi_tau = noise_params(taus, adev)
            imu[f'gyro_{ax}'] = {
                'bias_deg_s': round(float(gyro[:, i].mean() * DEG), 5),
                'std_deg_s': round(float(gyro[:, i].std() * DEG), 4),
                'bias_drift_10min_range_deg_s': round(float(np.ptp(means10[:, i])), 5) if len(means10) > 1 else None,
                'arw_deg_sqrt_h': round(arw * DEG * 60.0, 4),        # deg/s*sqrt(s) -> deg/sqrt(h)
                'bias_instability_deg_h': round(bi * DEG * 3600.0, 3),
                'bias_instability_tau_s': round(bi_tau, 1),
                'allan': {'tau_s': [round(float(v), 3) for v in taus], 'adev_deg_s': [float(v * DEG) for v in adev]}}
        am = acc.mean(axis=0)
        g = float(np.linalg.norm(am))
        imu['accel'] = {'mean_m_s2': [round(float(v), 4) for v in am], 'norm_m_s2': round(g, 4),
                        'norm_error_pct': round((g / 9.80665 - 1) * 100, 2),
                        'std_m_s2': [round(float(v), 4) for v in acc.std(axis=0)],
                        'tilt_pitch_deg': round(math.degrees(math.atan2(-am[0], math.hypot(am[1], am[2]))), 2),
                        'tilt_roll_deg': round(math.degrees(math.atan2(am[1], am[2])), 2),
                        'note': 'uncalibrated accel (troubleshooting/068) / 미보정 가속도'}
        out['imu'] = imu
    else:
        out['imu'] = {'samples': int(len(data)), 'note': 'too few samples / 표본 부족'}

    status = read_csv(Path(folder) / 'status.csv')
    if status:
        volts = [float(r['battery_v']) for r in status if r['battery_v'] not in ('', 'nan')]
        temp_key = 'tj-thermal' if 'tj-thermal' in status[0] else next((k for k in status[0] if 'thermal' in k), None)
        temps = [float(r[temp_key]) for r in status] if temp_key else []
        out['battery'] = {'start_v': volts[0], 'end_v': volts[-1], 'min_v': min(volts)} if volts else None
        out['temperature'] = ({'sensor': temp_key, 'start_c': temps[0], 'end_c': temps[-1], 'max_c': max(temps)}
                              if temps else None)
        # Per-minute gyro means vs temperature. / 분당 자이로 평균과 온도 상관.
        if temps and len(data) >= 100 and len(status) >= 5:
            tm = np.array([float(r['t_s']) for r in status])
            rel = data[:, 0] - data[0, 0]
            rows = []
            for k, te in enumerate(tm):
                sel = (rel > te - 60) & (rel <= te)
                if sel.sum() > 100:
                    rows.append((temps[k], *(data[sel, 1:4].mean(axis=0) * DEG)))
            if len(rows) >= 5:
                r = np.array(rows)
                corr = {}
                for i, ax in enumerate('xyz'):
                    c = np.corrcoef(r[:, 0], r[:, 1 + i])[0, 1] if np.ptp(r[:, 0]) > 0 else float('nan')
                    slope = np.polyfit(r[:, 0], r[:, 1 + i], 1)[0] if np.ptp(r[:, 0]) > 0 else float('nan')
                    corr[ax] = {'r': round(float(c), 3), 'slope_deg_s_per_c': round(float(slope), 6)}
                out['gyro_vs_temperature'] = corr

    scans = read_csv(Path(folder) / 'scan.csv')
    if scans:
        rates = [float(r['rate_hz']) for r in scans]
        devices = [r['device'] for r in scans]
        changes = sum(1 for a, b in zip(devices, devices[1:]) if a != b)
        out['lidar'] = {'minutes': len(scans), 'rate_hz_min': min(rates), 'rate_hz_mean': round(float(np.mean(rates)), 2),
                        'max_gap_s': max(float(r['max_gap_s']) for r in scans),
                        'valid_fraction_min': min(float(r['valid_fraction']) for r in scans),
                        'device_changes': changes, 'missing_minutes': devices.count('missing'),
                        'max_since_last_s': max(float(r['since_last_s']) for r in scans)}
    return out


def summary_text(res):
    lines = [f"정지 소크 분석: {res['folder']}"]
    imu = res.get('imu', {})
    if 'gyro_x' in imu:
        lines.append(f"IMU {imu['samples']} 표본, {imu['duration_s'] / 60:.1f}분, {imu['rate_hz']} Hz, "
                     f"5dt 초과 공백 {imu['gaps_over_5dt']}회(최대 {imu['max_gap_s']} s)")
        for ax in 'xyz':
            g = imu[f'gyro_{ax}']
            lines.append(f"  자이로 {ax}: 잔여 bias {g['bias_deg_s']:+.4f} °/s, 10분 평균 변화 {g['bias_drift_10min_range_deg_s']} °/s, "
                         f"ARW {g['arw_deg_sqrt_h']} °/√h, bias instability {g['bias_instability_deg_h']} °/h "
                         f"(τ {g['bias_instability_tau_s']} s)")
        a = imu['accel']
        lines.append(f"  가속도 크기 {a['norm_m_s2']} m/s² ({a['norm_error_pct']:+.2f} %), 기울기 pitch {a['tilt_pitch_deg']}° "
                     f"roll {a['tilt_roll_deg']}° (미보정)")
    for key, label in (('gyro_vs_temperature', '자이로-온도 상관'), ('battery', '배터리'),
                       ('temperature', '온도'), ('lidar', 'LiDAR')):
        if res.get(key):
            lines.append(f'{label}: {json.dumps(res[key], ensure_ascii=False)}')
    return '\n'.join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument('folder')
    ap.add_argument('--exclude', nargs='*', default=[], help='start-end seconds from the first IMU sample')
    ap.add_argument('--json', default=None)
    ap.add_argument('--plot', default=None)
    args = ap.parse_args()
    windows = [tuple(float(v) for v in w.split('-')) for w in args.exclude]
    res = analyse(args.folder, windows)
    print(summary_text(res))
    if args.json:
        with open(args.json, 'w') as f:
            json.dump(res, f, indent=1, ensure_ascii=False)
    if args.plot and 'gyro_x' in res.get('imu', {}):
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(6, 4))
        for a in 'xyz':
            g = res['imu'][f'gyro_{a}']['allan']
            ax.loglog(g['tau_s'], g['adev_deg_s'], label=f'gyro {a}')
        ax.set_xlabel('tau (s)')
        ax.set_ylabel('Allan deviation (deg/s)')
        ax.grid(True, which='both', alpha=0.3)
        ax.legend()
        fig.tight_layout()
        fig.savefig(args.plot, dpi=120)
    return 0


if __name__ == '__main__':
    sys.exit(main())
