"""Inspection tour mission (prd/mission-bt.md B7) without ROS or Gazebo: contract, store, memory, worker stages.

한글: 점검 순회 임무의 계약·저장·기억·작업자 단계를 ROS·Gazebo 없이 시험한다.
"""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).parent / 'backend'))
from mission_contract import ContractError, valid_tour_result, validate_create_request  # noqa: E402
from mission_simulator import SimulationManager  # noqa: E402
import gazebo_worker  # noqa: E402

COLOURS = {c: {'state': 'on' if c == 'green' else 'off', 'reason': None, 'samples': 6, 'duration_s': 2.4}
           for c in ('red', 'yellow', 'green')}
GAUGE_T = {'station': 'gauge_t', 'type': 'gauge', 'state': 'abnormal', 'frames': 8, 'read_frames': 8,
           'value': 7.5, 'unit': 'bar', 'normal_range': [2.0, 4.0]}
VALVE_T = {'station': 'valve_t', 'type': 'valve', 'state': 'normal', 'frames': 8, 'read_frames': 8,
           'valve': 'open', 'normal_state': 'open', 'angle_to_pipe_deg': 2.0}


def tour(*stations):
    failed = sum(1 for s in stations if s['state'] == 'failed')
    return {'stations': list(stations), 'judged': len(stations) - failed, 'failed': failed}


LIGHT = {'station': 'stack_light_a', 'state': 'observed', 'reason': '',
         'inspection': {'type': 'stack_light', 'colors': COLOURS}}
BLOCKED = {'station': 'blocked_t', 'state': 'failed', 'reason': 'nav2_aborted', 'inspection': None}
GAUGE = {'station': 'gauge_t', 'state': 'abnormal', 'reason': '', 'inspection': GAUGE_T}
VALVE = {'station': 'valve_t', 'state': 'normal', 'reason': '', 'inspection': VALVE_T}


def request(kind, parameters=None):
    return {'request_id': str(uuid4()), 'mode': 'gazebo', 'kind': kind, 'parameters': parameters or {}}


class ContractTests(unittest.TestCase):
    def test_kind_and_presets(self):
        for scenario in ('normal', 'abnormal', 'unreachable'):
            self.assertEqual(validate_create_request(request('inspect_tour', {'scenario': scenario}))['parameters'],
                             {'scenario': scenario})
        self.assertEqual(validate_create_request(request('inspect_tour'))['parameters'], {})
        with self.assertRaises(ContractError):
            validate_create_request(request('inspect_tour', {'scenario': 'weird'}))
        with self.assertRaises(ContractError):          # tour preset only for the tour / 순회만
            validate_create_request(request('inspect_gauge', {'scenario': 'unreachable'}))

    def test_tour_result(self):
        self.assertTrue(valid_tour_result(tour(LIGHT, BLOCKED, GAUGE, VALVE)))
        self.assertFalse(valid_tour_result({**tour(LIGHT, GAUGE), 'failed': 1}))              # counts / 개수
        self.assertFalse(valid_tour_result(tour({**GAUGE, 'state': 'normal'})))                 # verdict mismatch
        self.assertFalse(valid_tour_result(tour({**GAUGE, 'station': 'valve_t'})))             # other station
        self.assertFalse(valid_tour_result(tour({**GAUGE, 'state': 'unknown'})))                # never a result
        self.assertFalse(valid_tour_result(tour({**BLOCKED, 'reason': ''})))                    # failure needs why
        self.assertFalse(valid_tour_result(tour({**BLOCKED, 'inspection': GAUGE_T})))
        self.assertFalse(valid_tour_result(tour({**LIGHT, 'inspection': {'type': 'stack_light', 'colors': {}}})))
        self.assertFalse(valid_tour_result(tour()))


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir='/tmp')
        self.manager = SimulationManager(Path(self.tmp.name) / 'missions.db')

    def tearDown(self):
        self.manager.close()
        self.tmp.cleanup()

    def running(self):
        row, _ = self.manager.create(request('inspect_tour', {'scenario': 'unreachable'}))
        row = self.manager.start(row['id'])
        row = self.manager.begin_gazebo(row['id'], row['version'])
        self.manager.mark_gazebo_navigation(row['id'])
        return row['id']

    def test_stages_cycle_between_driving_and_inspection(self):
        mid = self.running()
        for _ in range(2):
            self.manager.mark_gazebo_inspection(mid)
            self.assertEqual(self.manager.get(mid)['stage'], 'gazebo_inspection')
            self.manager.mark_gazebo_motion(mid, 'gazebo_navigation')
            self.assertEqual(self.manager.get(mid)['stage'], 'gazebo_navigation')

    def test_completed_tour_and_memory(self):
        mid = self.running()
        row = self.manager.finish_gazebo(mid, 'succeeded', 'tour_completed', tour=tour(LIGHT, BLOCKED, GAUGE))
        self.assertEqual(row['state'], 'succeeded')
        self.assertEqual(json.loads(row['result'])['tour']['failed'], 1)
        rows = {(r['kind'], r['subject']): r for r in self.manager.memory()}
        self.assertEqual(rows[('inspection', 'gauge_t')]['state'], 'abnormal')
        self.assertEqual(rows[('inspection', 'stack_light_a')]['state'], 'observed')
        self.assertIn('nav2_aborted', rows[('failure', 'blocked_t')]['summary'])
        self.assertEqual(rows[('mission', 'inspect_tour')]['state'], 'succeeded')

    def test_invalid_result_is_not_success(self):
        mid = self.running()
        row = self.manager.finish_gazebo(mid, 'succeeded', 'tour_completed', tour=tour({**GAUGE, 'state': 'normal'}))
        self.assertEqual((row['state'], row['reason']), ('interrupted', 'tour_result_unconfirmed'))

    def test_aborted_tour_keeps_stations_done(self):
        mid = self.running()
        row = self.manager.finish_gazebo(mid, 'failed', 'emergency_abort', tour=tour(VALVE))
        self.assertEqual(row['state'], 'failed')
        self.assertEqual(json.loads(row['result'])['tour']['stations'][0]['station'], 'valve_t')


class WorkerTests(unittest.TestCase):
    def test_remote_command(self):
        self.assertIn('gazebo_managed_session.py inspect_tour unreachable',
                      gazebo_worker.remote_command('inspect_tour', 'unreachable')[-1])
        for kind, scenario in (('inspect_gauge', 'unreachable'), ('inspect_tour', 'x; rm -rf /')):
            with self.assertRaises(ValueError):
                gazebo_worker.remote_command(kind, scenario)


if __name__ == '__main__':
    unittest.main()
