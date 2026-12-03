"""Station inspection missions (gauge / valve / aisle) without ROS or Gazebo (prd/equipment-inspection.md I7).

한글: 게이지·밸브·안전통로 점검 임무의 계약·저장·작업자 명령을 ROS·Gazebo 없이 시험한다.
"""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).parent / 'backend'))
from mission_contract import (ContractError, valid_station_diagnostics, valid_station_inspection,  # noqa: E402
                              validate_create_request)
from mission_simulator import SimulationManager  # noqa: E402
import gazebo_worker  # noqa: E402

GAUGE = {'station': 'gauge_a', 'type': 'gauge', 'state': 'normal', 'frames': 8, 'read_frames': 8,
         'value': 3.2, 'unit': 'bar', 'normal_range': [2.0, 4.0]}
VALVE = {'station': 'valve_a', 'type': 'valve', 'state': 'abnormal', 'frames': 8, 'read_frames': 8,
         'valve': 'closed', 'normal_state': 'open', 'angle_to_pipe_deg': 90.0}
AISLE = {'station': 'aisle_a', 'type': 'aisle', 'state': 'abnormal', 'frames': 8, 'read_frames': 8,
         'aisle': 'blocked', 'coverage': 0.95,
         'objects': [{'x': 0.8, 'y': 1.37, 'size_x': 0.15, 'size_y': 0.15, 'height': 0.05}]}
DIAG = {'station': 'gauge_a', 'type': 'gauge', 'reason': 'insufficient_readings', 'frame_reasons': ['dial_not_found'],
        'colour': 120, 'depth': 0, 'tf_missing': 0}


def request(kind, parameters=None):
    return {'request_id': str(uuid4()), 'mode': 'gazebo', 'kind': kind, 'parameters': parameters or {}}


class ContractTests(unittest.TestCase):
    def test_station_kinds_and_scenario(self):
        for kind in ('inspect_gauge', 'inspect_valve', 'inspect_aisle'):
            self.assertEqual(validate_create_request(request(kind))['parameters'], {})
            self.assertEqual(validate_create_request(request(kind, {'scenario': 'abnormal'}))['parameters'],
                             {'scenario': 'abnormal'})
        for bad in ({'scenario': 'weird'}, {'scenario': 'normal', 'x': 1}, {'value': 3}):
            with self.assertRaises(ContractError):
                validate_create_request(request('inspect_gauge', bad))
        with self.assertRaises(ContractError):          # scenario only for station kinds / 지점 임무만
            validate_create_request(request('inspect_stack_light', {'scenario': 'normal'}))

    def test_verdicts_must_be_decided_and_consistent(self):
        self.assertTrue(valid_station_inspection('inspect_gauge', GAUGE))
        self.assertTrue(valid_station_inspection('inspect_valve', VALVE))
        self.assertTrue(valid_station_inspection('inspect_aisle', AISLE))
        self.assertFalse(valid_station_inspection('inspect_gauge', {**GAUGE, 'state': 'unknown'}))
        self.assertFalse(valid_station_inspection('inspect_gauge', {**GAUGE, 'value': 7.5}))       # says normal
        self.assertFalse(valid_station_inspection('inspect_valve', {**VALVE, 'state': 'normal'}))
        self.assertFalse(valid_station_inspection('inspect_aisle', {**AISLE, 'objects': []}))       # blocked, none
        self.assertFalse(valid_station_inspection('inspect_valve', GAUGE))
        self.assertFalse(valid_station_inspection('inspect_gauge', {**GAUGE, 'extra': 1}))
        self.assertTrue(valid_station_diagnostics(DIAG))
        self.assertFalse(valid_station_diagnostics({**DIAG, 'image': 'x'}))


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir='/tmp')
        self.manager = SimulationManager(Path(self.tmp.name) / 'missions.db')

    def tearDown(self):
        self.manager.close()
        self.tmp.cleanup()

    def running(self, kind, parameters=None):
        row, _ = self.manager.create(request(kind, parameters))
        row = self.manager.start(row['id'])
        row = self.manager.begin_gazebo(row['id'], row['version'])
        self.manager.mark_gazebo_inspection(row['id'])
        self.assertEqual(self.manager.get(row['id'])['stage'], 'gazebo_inspection')
        return row['id']

    def test_decided_verdict_is_stored(self):
        mid = self.running('inspect_valve', {'scenario': 'abnormal'})
        row = self.manager.finish_gazebo(mid, 'succeeded', 'inspection_observed', inspection=VALVE)
        self.assertEqual(row['state'], 'succeeded')
        self.assertEqual(json.loads(row['result'])['inspection']['valve'], 'closed')

    def test_invalid_verdict_is_not_success(self):
        mid = self.running('inspect_gauge')
        row = self.manager.finish_gazebo(mid, 'succeeded', 'inspection_observed', inspection={**GAUGE, 'state': 'unknown'})
        self.assertEqual((row['state'], row['reason']), ('interrupted', 'inspection_result_unconfirmed'))

    def test_unconfirmed_keeps_diagnostics(self):
        mid = self.running('inspect_gauge')
        row = self.manager.finish_gazebo(mid, 'failed', 'inspection_unconfirmed', diagnostics=DIAG)
        self.assertEqual(row['state'], 'failed')
        self.assertEqual(json.loads(row['result'])['diagnostics']['reason'], 'insufficient_readings')


class WorkerTests(unittest.TestCase):
    def test_remote_command_carries_scenario(self):
        remote = gazebo_worker.remote_command('inspect_aisle', 'abnormal')[-1]
        self.assertIn('gazebo_managed_session.py inspect_aisle abnormal', remote)
        self.assertIn('gazebo_managed_session.py inspect_gauge\'', gazebo_worker.remote_command('inspect_gauge')[-1])
        for kind, scenario in (('inspect_stack_light', 'normal'), ('inspect_gauge', 'rm -rf /')):
            with self.assertRaises(ValueError):
                gazebo_worker.remote_command(kind, scenario)


if __name__ == '__main__':
    unittest.main()
