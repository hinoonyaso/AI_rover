# 한글: 게이지 판독 시험(합성 영상, ROS 없이). 정확도와 "판정 불가는 정상으로 보고하지 않는다"를 확인한다.
# Gauge reader tests on synthetic images (no ROS): accuracy, and unknown is never reported as normal.
import os
import sys

import numpy as np
import pytest
import yaml

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts'))
from gauge_reader import angle_to_value, needle_angle_for_value, read, read_frame  # noqa: E402, I100
from inspection_synthetic import gauge_image  # noqa: E402

CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'config', 'inspection_stations.yaml')


with open(CONFIG) as _f:
    _GAUGE = next(s for s in yaml.safe_load(_f)['stations'] if s['type'] == 'gauge')
ROI = tuple(_GAUGE['roi'])


@pytest.fixture(scope='module')
def cfg():
    return _GAUGE['gauge']


def test_angle_value_round_trip_and_scale_ends(cfg):
    for v in (0.0, 2.37, 5.0, 9.99):
        assert angle_to_value(needle_angle_for_value(v, cfg), cfg) == pytest.approx(v, abs=1e-6)
    assert angle_to_value(270.0, cfg) is None             # straight down: outside a 270 deg dial / 눈금 밖
    assert angle_to_value(227.0, cfg) == 0.0              # 2 deg below the min mark clamps to min / 최소 바로 아래


def test_mixed_conditions_accuracy(cfg):
    rng = np.random.default_rng(7)
    errors = []
    for _ in range(60):
        v = rng.uniform(0, 10)
        img, _ = gauge_image(v, cfg, rng, roi=ROI, light=rng.uniform(0.5, 1.5), blur=rng.uniform(0, 1.5),
                             noise=rng.uniform(2, 8), tilt_deg=rng.uniform(0, 20))
        r = read_frame(img, ROI, cfg)
        assert r['state'] == 'read'
        errors.append(abs(r['value'] - v) / 10)
    assert np.mean(np.array(errors) <= 0.02) >= 0.95
    assert max(errors) <= 0.05


def test_verdict_over_frames_normal_and_abnormal(cfg):
    rng = np.random.default_rng(3)
    normal = read([gauge_image(3.0, cfg, rng, roi=ROI)[0] for _ in range(5)], ROI, cfg)
    assert normal['state'] == 'normal' and normal['value'] == pytest.approx(3.0, abs=0.2)
    high = read([gauge_image(7.5, cfg, rng, roi=ROI)[0] for _ in range(5)], ROI, cfg)
    assert high['state'] == 'abnormal'


def test_unobservable_is_unknown_never_normal(cfg):
    rng = np.random.default_rng(5)
    empty = np.full((360, 640, 3), 120, np.uint8)
    assert read([empty] * 5, ROI, cfg)['state'] == 'unknown'                       # no dial / 눈금판 없음
    no_needle = [gauge_image(3.0, cfg, rng, roi=ROI, needle=False)[0] for _ in range(5)]
    assert read(no_needle, ROI, cfg)['state'] == 'unknown'                         # needle hidden / 바늘 없음
    assert read([gauge_image(3.0, cfg, rng, roi=ROI)[0]] * 2, ROI, cfg)['state'] == 'unknown'   # too few frames
    mixed = [gauge_image(v, cfg, rng, roi=ROI)[0] for v in (2.5, 3.5, 2.5, 3.5, 2.6)]
    assert read(mixed, ROI, cfg)['reason'] == 'unstable_reading'                   # jumping needle / 흔들림
