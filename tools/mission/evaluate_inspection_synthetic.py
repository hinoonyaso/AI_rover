#!/usr/bin/env python3
# 한글: 설비 점검 판정기의 합성 영상 평가(prd/equipment-inspection-test-plan.md I2~I4). 종류별로 정해진 수의 영상을
#       만들어 판정하고, 조건별 오차·판정 불가 수를 JSON으로 남긴다. 시뮬레이션·합성 결과이며 실기 성능이 아니다.
"""Synthetic evaluation of the inspection judges (test plan I2-I4). Not real-equipment performance.

Usage: python3 tools/mission/evaluate_inspection_synthetic.py gauge|valve --count 600 [--seed 0] [--json out.json]
"""
import argparse
import json
from pathlib import Path
import sys

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src/jetrover_perception/scripts'))
from gauge_reader import read_frame  # noqa: E402
from inspection_synthetic import gauge_image, valve_image  # noqa: E402
from valve_state import read_frame as read_valve  # noqa: E402

CONFIG = ROOT / 'src/jetrover_perception/config/inspection_stations.yaml'


def station(kind):
    return next(s for s in yaml.safe_load(CONFIG.read_text())['stations'] if s['type'] == kind)


def evaluate_gauge(count, rng):
    """Test plan I2: values uniform over the scale, lighting 0.5-1.5, blur, perspective 0-20 deg, noise."""
    st = station('gauge')
    cfg, roi = st['gauge'], tuple(st['roi'])
    full = cfg['max_value'] - cfg['min_value']
    rows = []
    for _ in range(count):
        cond = {'light': float(rng.uniform(0.5, 1.5)), 'blur': float(rng.uniform(0, 1.5)),
                'noise': float(rng.uniform(2, 8)), 'tilt_deg': float(rng.uniform(0, 20))}
        value = float(rng.uniform(cfg['min_value'], cfg['max_value']))
        img, _ = gauge_image(value, cfg, rng, roi=roi, **cond)
        r = read_frame(img, roi, cfg)
        rows.append({**cond, 'truth': value, 'state': r['state'],
                     'error_fs': abs(r['value'] - value) / full if r['state'] == 'read' else None})
    errors = np.array([r['error_fs'] for r in rows if r['error_fs'] is not None])
    by_tilt = {}
    for lo, hi in ((0, 10), (10, 15), (15, 20.01)):
        e = np.array([r['error_fs'] for r in rows if r['error_fs'] is not None and lo <= r['tilt_deg'] < hi])
        by_tilt[f'tilt {lo}-{int(hi)} deg'] = {'n': int(len(e)), 'p95_pct': round(100 * float(np.percentile(e, 95)), 2),
                                               'within_2pct': round(float(np.mean(e <= 0.02)), 3)}
    summary = {'kind': 'gauge', 'count': count, 'unknown': sum(r['state'] != 'read' for r in rows),
               'median_pct': round(100 * float(np.median(errors)), 2),
               'p95_pct': round(100 * float(np.percentile(errors, 95)), 2),
               'max_pct': round(100 * float(errors.max()), 2),
               'within_2pct': round(float(np.mean(errors <= 0.02)), 3), 'by_tilt': by_tilt,
               'pass': bool(np.mean(errors <= 0.02) >= 0.95 and errors.max() <= 0.05)}
    return summary, rows


def evaluate_valve(count, rng):
    """Test plan I3: OPEN 0+-10 deg and CLOSED 90+-10 deg (40 % each), partly open 30-60 deg (20 %)."""
    st = station('valve')
    cfg, roi = st['valve'], tuple(st['roi'])
    rows = []
    for i in range(count):
        kind = ('open', 'closed', 'partial')[0 if i % 5 < 2 else 1 if i % 5 < 4 else 2]
        lo, hi = {'open': (-10, 10), 'closed': (80, 100), 'partial': (30, 60)}[kind]
        angle = float(rng.uniform(lo, hi))
        cond = {'light': float(rng.uniform(0.5, 1.5)), 'blur': float(rng.uniform(0, 1.5)),
                'noise': float(rng.uniform(2, 8)), 'tilt_deg': float(rng.uniform(0, 20)),
                'roll_deg': float(rng.uniform(-3, 3))}
        img, _ = valve_image(angle, cfg, rng, roi=roi, **cond)
        r = read_valve(img, roi, cfg)
        rows.append({**cond, 'truth': kind, 'angle': angle, 'state': r['state'], 'reason': r.get('reason')})
    decided = [r for r in rows if r['state'] in ('open', 'closed')]
    wrong = [r for r in decided if r['state'] != r['truth']]
    reasons = {}
    for r in rows:
        if r['state'] == 'unknown':
            reasons[r['reason']] = reasons.get(r['reason'], 0) + 1
    binary = [r for r in rows if r['truth'] != 'partial']
    summary = {'kind': 'valve', 'count': count, 'decided': len(decided), 'wrong': len(wrong),
               'accuracy_decided': round(1 - len(wrong) / max(len(decided), 1), 4),
               'partial_decided': sum(r['truth'] == 'partial' for r in decided),
               'unknown_rate_open_closed': round(sum(r['state'] == 'unknown' for r in binary) / len(binary), 3),
               'unknown_reasons': reasons}
    summary['pass'] = bool(summary['accuracy_decided'] >= 0.98 and summary['partial_decided'] == 0
                           and summary['unknown_rate_open_closed'] <= 0.10)
    return summary, rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument('kind', choices=['gauge', 'valve'])
    ap.add_argument('--count', type=int, default=600)
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--json', default=None)
    args = ap.parse_args()
    summary, rows = {'gauge': evaluate_gauge, 'valve': evaluate_valve}[args.kind](args.count, np.random.default_rng(args.seed))
    summary['seed'] = args.seed
    print(json.dumps(summary, indent=1, ensure_ascii=False))
    if args.json:
        Path(args.json).write_text(json.dumps({'summary': summary, 'rows': rows}, ensure_ascii=False))
    return 0 if summary['pass'] else 1


if __name__ == '__main__':
    sys.exit(main())
