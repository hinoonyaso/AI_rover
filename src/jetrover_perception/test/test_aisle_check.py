# 한글: 안전통로 판정 시험(합성 깊이, ROS 없이). 빈 통로·5 cm 상자·카메라 기울기 오차·관측 부족.
# Aisle check tests on synthetic depth (no ROS): empty aisle, 5 cm box, unknown camera tilt, poor coverage.
import os
import sys

import numpy as np
import pytest
import yaml

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts'))
from aisle_check import check_frame, depth_to_map, inside_polygon, read  # noqa: E402, I100
from inspection_synthetic import DEPTH_INTRINSICS, aisle_depth, camera_in_map  # noqa: E402

CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'config', 'inspection_stations.yaml')


@pytest.fixture(scope='module')
def station():
    with open(CONFIG) as f:
        st = next(s for s in yaml.safe_load(f)['stations'] if s['type'] == 'aisle')
    pose = (st['robot_pose']['x'], st['robot_pose']['y'], st['robot_pose']['yaw'])
    return st['aisle'], pose


def box_at(cfg, du=0.0, dv=0.0, size=0.10, height=0.05):
    """Box around the polygon centre shifted by (du, dv) m. / 통로 중심 기준 상자."""
    c = np.asarray(cfg['polygon']).mean(axis=0) + (du, dv)
    return (c[0] - size / 2, c[0] + size / 2, c[1] - size / 2, c[1] + size / 2, height)


def frame(pose, boxes, rng, tilt=(0.0, 0.0), judge_pose=None):
    depth = aisle_depth(pose, boxes, rng, true_tilt_deg=tilt)
    return depth_to_map(depth, DEPTH_INTRINSICS, camera_in_map(judge_pose or pose))


def test_inside_polygon():
    sq = [[0, 0], [1, 0], [1, 1], [0, 1]]
    assert inside_polygon(np.array([[0.5, 0.5], [1.5, 0.5], [0.5, -0.1]]), sq).tolist() == [True, False, False]


@pytest.mark.parametrize('tilt', [(0.0, 0.0), (3.0, -2.0), (-3.0, 2.0)])
def test_empty_aisle_is_clear_despite_camera_tilt(station, tilt):
    cfg, pose = station
    assert check_frame(frame(pose, [], np.random.default_rng(1), tilt), cfg)['state'] == 'clear'


@pytest.mark.parametrize('tilt', [(0.0, 0.0), (3.0, 2.0)])
def test_five_cm_box_is_found_where_it_is(station, tilt):
    cfg, pose = station
    box = box_at(cfg)
    r = check_frame(frame(pose, [box], np.random.default_rng(2), tilt), cfg)
    assert r['state'] == 'blocked' and len(r['objects']) == 1
    o = r['objects'][0]
    assert abs(o['x'] - (box[0] + box[1]) / 2) < 0.05 and abs(o['y'] - (box[2] + box[3]) / 2) < 0.05
    assert 0.04 <= o['height'] <= 0.08


def test_aisle_out_of_view_is_unknown(station):
    cfg, pose = station
    turned = (pose[0], pose[1], pose[2] + 1.2)          # robot facing away / 통로를 안 봄
    assert check_frame(frame(turned, [], np.random.default_rng(3)), cfg)['state'] == 'unknown'


def test_verdict_over_frames(station):
    cfg, pose = station
    rng = np.random.default_rng(4)
    assert read([frame(pose, [], rng) for _ in range(4)], cfg)['state'] == 'normal'
    blocked = read([frame(pose, [box_at(cfg, 0.05, 0.08, height=0.1)], rng) for _ in range(4)], cfg)
    assert blocked['state'] == 'abnormal' and blocked['objects']
    assert read([frame(pose, [], rng)] * 2, cfg)['state'] == 'unknown'


@pytest.mark.parametrize('tilt', [(7.0, 0.0), (-7.0, 2.0)])
def test_large_camera_pose_error_never_reports_a_box_clear(station, tilt):
    # I6 (2026-12-03): with the camera pose off (real robot TF ~7 deg, Gazebo robot tilted on an edge) the old
    # absolute floor window lost the floor and a 5 cm box came out CLEAR. 한글: 카메라 자세가 크게 틀어져도
    # 상자를 CLEAR로 보고하지 않는다(I6에서 실제로 났던 실패).
    cfg, pose = station
    rng = np.random.default_rng(6)
    box = box_at(cfg)
    lifted = camera_in_map(pose)
    lifted[2, 3] += 0.09                                     # camera 9 cm higher than the TF says / 9 cm 높게
    depth = aisle_depth(pose, [box], rng, true_tilt_deg=tilt)
    for judge in (camera_in_map(pose), lifted):
        r = check_frame(depth_to_map(depth, DEPTH_INTRINSICS, judge), cfg)
        assert r['state'] != 'clear', r
