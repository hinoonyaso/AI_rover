#!/usr/bin/env python3
# 한글: stress_run.sh 결과 요약 — tegrastats(RAM·GPU·온도·전력), 구성 요소별 RSS, 토픽 수신율, YOLO fps, 사건, 통과 판정.
"""Summarise a stress_run.sh output directory and judge the prd/jetson-stress.md criteria."""
import json
import re
import sys

import numpy as np


def main(out):
    ev = open(f'{out}/events.log').read()
    t = open(f'{out}/tegrastats.log').read()
    ram = [int(x) for x in re.findall(r'RAM (\d+)/', t)]
    cpu = [np.mean([int(c) for c in re.findall(r'(\d+)%@', blk)]) for blk in re.findall(r'CPU \[([^\]]*)\]', t)]
    gr = [int(x) for x in re.findall(r'GR3D_FREQ (\d+)%', t)]
    tj = [float(x) for x in re.findall(r'tj@([0-9.]+)C', t)]
    pw = [int(x) for x in re.findall(r'VDD_IN (\d+)mW', t)]
    rss = [dict(kv.split('=') for kv in line.split()[1:]) for line in open(f'{out}/rss.log') if '=' in line]
    avail = [int(r['avail']) for r in rss]
    per = {}
    for r in rss:
        for k, v in r.items():
            if k != 'avail':
                per.setdefault(k, []).append(int(v))
    rates = [json.loads(line) for line in open(f'{out}/rates.jsonl')] if rates_exist(out) else []
    fps = [float(x) for x in re.findall(r'fps ([0-9.]+)', open(f'{out}/yolo.log').read())][1:] if log_exists(out, 'yolo') else []
    died = re.findall(r'DIED (\w+)', ev)
    print(f'RAM used MiB: min {min(ram)} max {max(ram)}; MemAvailable min {min(avail) if avail else "?"} MiB')
    print(f'CPU mean of cores: mean {np.mean(cpu):.0f}% max {max(cpu):.0f}%; GR3D mean {np.mean(gr):.0f}% max {max(gr)}%')
    print(f'Tj max {max(tj):.1f} C; VDD_IN mean {np.mean(pw) / 1000:.2f} W max {max(pw) / 1000:.2f} W')
    print('RSS MiB per component (max): ' + ', '.join(f'{k} {max(v)}' for k, v in sorted(per.items())))
    med = {}
    if rates:
        for k in rates[0]:
            if k != 't':
                med[k] = float(np.median([r[k] for r in rates[1:] or rates]))
        print('topic Hz (median of windows): ' + ', '.join(f'{k} {v:.1f}' for k, v in med.items()))
    if fps:
        print(f'YOLO fps mean {np.mean(fps):.1f} min {min(fps):.1f}')
    print(f'died: {died or "none"}; abort: {"ABORT" in ev}')
    crit = {
        'no_crash': not died and 'ABORT' not in ev,
        'mem_avail_ge_500': bool(avail) and min(avail) >= 500,
        'tj_lt_85': max(tj) < 85.0,
        'yolo_ge_15': bool(fps) and np.mean(fps) >= 15.0,
        'imu_ge_45': med.get('/imu/data_raw', 0) >= 45.0,
        'camera_ge_20': med.get('/depth_cam/color/camera_info', 0) >= 20.0,
    }
    crit = {k: bool(v) for k, v in crit.items()}
    print('criteria: ' + json.dumps(crit))
    print('PASS' if all(crit.values()) else 'FAIL')


def rates_exist(out):
    try:
        open(f'{out}/rates.jsonl').close()
        return True
    except OSError:
        return False


def log_exists(out, name):
    try:
        open(f'{out}/{name}.log').close()
        return True
    except OSError:
        return False


if __name__ == '__main__':
    main(sys.argv[1])
