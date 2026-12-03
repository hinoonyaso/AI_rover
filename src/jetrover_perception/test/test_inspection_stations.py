# 한글: 점검 지점 등록 파일 검증 시험(ROS 없이).
# Unit tests for the inspection station registry validation (no ROS).
import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts'))
from inspection_stations import load, validate  # noqa: E402, I100

CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'config', 'inspection_stations.yaml')


@pytest.fixture()
def data():
    import yaml
    with open(CONFIG) as f:
        return yaml.safe_load(f)


def test_shipped_registry_is_valid():
    stations = load(CONFIG)
    assert {s['type'] for s in stations.values()} == {'stack_light', 'gauge', 'valve', 'aisle'}


def _broken(data, sid, mutate):
    d = copy.deepcopy(data)
    station = next(s for s in d['stations'] if s['id'] == sid)
    mutate(station)
    with pytest.raises(ValueError) as err:
        validate(d)
    return str(err.value)


def test_rejects_bad_gauge_scale(data):
    msg = _broken(data, 'gauge_a', lambda s: s['gauge'].update(normal_range=[5.0, 12.0]))
    assert 'normal_range' in msg
    msg = _broken(data, 'gauge_a', lambda s: s['gauge'].update(max_angle_deg=220.0))   # 5 deg sweep
    assert 'sweep' in msg


def test_rejects_roi_outside_image_and_missing_roi(data):
    assert 'outside' in _broken(data, 'gauge_a', lambda s: s.update(roi=[600, 300, 100, 100]))
    assert 'required' in _broken(data, 'valve_a', lambda s: s.update(roi=None))


def test_rejects_bad_valve_thresholds_and_aisle(data):
    assert 'closed_min_deg' in _broken(data, 'valve_a', lambda s: s['valve'].update(open_max_deg=70.0))
    assert 'polygon' in _broken(data, 'aisle_a', lambda s: s['aisle'].update(polygon=[[0, 0], [1, 1]]))
    assert 'min_height_m' in _broken(data, 'aisle_a', lambda s: s['aisle'].update(min_height_m=0.5))


def test_collects_every_problem_and_rejects_duplicates(data):
    d = copy.deepcopy(data)
    d['stations'].append(copy.deepcopy(d['stations'][1]))
    d['stations'][0]['robot_pose'] = {'x': 1.0}
    with pytest.raises(ValueError) as err:
        validate(d)
    assert 'duplicate' in str(err.value) and 'robot_pose' in str(err.value)
    with pytest.raises(ValueError):
        validate({'version': 2, 'stations': []})
