# 한글: 밸브 상태 판정 시험(합성 영상, ROS 없이). 열림/닫힘 정확도, 부분 열림·모호함은 unknown.
# Valve state tests on synthetic images (no ROS): open/closed accuracy, partial and ambiguous -> unknown.
import os
import sys

import cv2
import numpy as np
import pytest
import yaml

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts'))
from inspection_synthetic import valve_image  # noqa: E402, I100
from valve_state import angle_to_pipe, read, read_frame  # noqa: E402

CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'config', 'inspection_stations.yaml')


@pytest.fixture(scope='module')
def station():
    with open(CONFIG) as f:
        st = next(s for s in yaml.safe_load(f)['stations'] if s['type'] == 'valve')
    return st['valve'], tuple(st['roi'])


def test_angle_to_pipe_is_undirected():
    assert angle_to_pipe(178.0, 0.0) == pytest.approx(2.0)
    assert angle_to_pipe(95.0, 0.0) == pytest.approx(85.0)


def test_open_closed_partial(station):
    cfg, roi = station
    rng = np.random.default_rng(11)
    wrong = decided = 0
    for lo, hi, want in ((-10, 10, 'open'), (80, 100, 'closed'), (30, 60, None)):
        for _ in range(30):
            img, _ = valve_image(rng.uniform(lo, hi), cfg, rng, light=rng.uniform(0.5, 1.5), blur=rng.uniform(0, 1.5),
                                 noise=rng.uniform(2, 8), tilt_deg=rng.uniform(0, 20), roll_deg=rng.uniform(-3, 3),
                                 roi=roi)
            r = read_frame(img, roi, cfg)
            if r['state'] in ('open', 'closed'):
                decided += 1
                wrong += r['state'] != want          # partial must never be decided / 부분 열림은 판정 금지
    assert wrong == 0
    assert decided >= 0.85 * 60


def test_red_box_next_to_the_lever_is_ambiguous(station):
    cfg, roi = station
    img, t = valve_image(0.0, cfg, np.random.default_rng(2), jitter=0, roi=roi)
    cx, cy = (int(v) for v in t['center'])
    cv2.line(img, (cx - 60, cy + 45), (cx + 30, cy + 45), (200, 25, 25), 12)   # second red lever-like bar
    assert read_frame(img, roi, cfg)['reason'] == 'ambiguous_handle'


def test_verdict_normal_abnormal_and_unknown(station):
    cfg, roi = station
    rng = np.random.default_rng(4)
    assert read([valve_image(0, cfg, rng, roi=roi)[0] for _ in range(5)], roi, cfg)['state'] == 'normal'      # open = normal
    closed = read([valve_image(90, cfg, rng, roi=roi)[0] for _ in range(5)], roi, cfg)
    assert closed['state'] == 'abnormal' and closed['valve'] == 'closed'
    no_handle = [valve_image(0, cfg, rng, handle=False, roi=roi)[0] for _ in range(5)]
    assert read(no_handle, roi, cfg)['state'] == 'unknown'
    flip = [valve_image(a, cfg, rng, roi=roi)[0] for a in (0, 90, 0, 90, 0)]
    assert read(flip, roi, cfg)['reason'] == 'inconsistent_readings'
