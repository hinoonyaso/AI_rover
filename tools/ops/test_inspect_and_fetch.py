"""Tour then fetch in one world (prd/sim-one-world-fetch.md W3) without ROS or Gazebo: contract, store, memory, worker.

한글: 한 월드 점검 후 물건 가져오기 임무의 계약·저장·기억·작업자를 ROS·Gazebo 없이 시험한다.
"""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).parent / 'backend'))
from mission_contract import ContractError, validate_create_request  # noqa: E402
from mission_simulator import SimulationManager  # noqa: E402
import gazebo_worker  # noqa: E402
from test_fetch_object_mission import DONE, DROPPED  # noqa: E402
from test_inspection_tour import GAUGE, LIGHT, VALVE, tour  # noqa: E402

TOUR = tour(LIGHT, VALVE, GAUGE)


def request(parameters=None):
    return {'request_id': str(uuid4()), 'mode': 'gazebo', 'kind': 'inspect_and_fetch', 'parameters': parameters or {}}


class ContractTests(unittest.TestCase):
    def test_kind_and_colour(self):
        for colour in ('red', 'green', 'blue'):
            self.assertEqual(validate_create_request(request({'colour': colour}))['parameters'], {'colour': colour})
        self.assertEqual(validate_create_request(request())['parameters'], {})
        for bad in ({'colour': 'yellow'}, {'scenario': 'normal'}):
            with self.assertRaises(ContractError):
                validate_create_request(request(bad))


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir='/tmp')
        self.manager = SimulationManager(Path(self.tmp.name) / 'missions.db')

    def tearDown(self):
        self.manager.close()
        self.tmp.cleanup()

    def running(self):
        row, _ = self.manager.create(request({'colour': 'green'}))
        row = self.manager.start(row['id'])
        row = self.manager.begin_gazebo(row['id'], row['version'])
        self.manager.mark_gazebo_navigation(row['id'])
        return row['id']

    def test_stages_inspection_then_arm_work(self):
        mid = self.running()
        self.manager.mark_gazebo_inspection(mid)
        self.assertEqual(self.manager.get(mid)['stage'], 'gazebo_inspection')
        self.manager.mark_gazebo_motion(mid, 'gazebo_navigation')
        self.manager.mark_gazebo_motion(mid, 'gazebo_manipulation')
        self.assertEqual(self.manager.get(mid)['stage'], 'gazebo_manipulation')
        self.manager.mark_gazebo_motion(mid, 'gazebo_returning')
        self.assertEqual(self.manager.get(mid)['stage'], 'gazebo_returning')

    def test_success_needs_both_results(self):
        mid = self.running()
        row = self.manager.finish_gazebo(mid, 'succeeded', 'inspect_fetch_completed', tour=TOUR, fetch=DONE)
        self.assertEqual(row['state'], 'succeeded')
        result = json.loads(row['result'])
        self.assertEqual(result['tour'], TOUR)
        self.assertEqual(result['fetch'], DONE)
        memory = self.manager.memory()
        subjects = {m['subject'] for m in memory}
        self.assertTrue({'stack_light_a', 'valve_t', 'gauge_t', 'cube_green', 'inspect_and_fetch'} <= subjects, subjects)
        for missing in ({'tour': TOUR, 'fetch': None}, {'tour': None, 'fetch': DONE}, {'tour': TOUR, 'fetch': DROPPED}):
            mid = self.running()
            row = self.manager.finish_gazebo(mid, 'succeeded', 'inspect_fetch_completed', **missing)
            self.assertEqual((row['state'], row['reason']), ('interrupted', 'inspect_fetch_result_unconfirmed'))

    def test_failure_keeps_valid_parts(self):
        mid = self.running()
        row = self.manager.finish_gazebo(mid, 'failed', 'fetch_place_unconfirmed', tour=TOUR, fetch=DROPPED)
        result = json.loads(row['result'])
        self.assertEqual((result['tour'], result['fetch']), (TOUR, DROPPED))
        mid = self.running()
        row = self.manager.finish_gazebo(mid, 'interrupted', 'gazebo_start_failed')
        self.assertIsNone(row['result'])


class WorkerTests(unittest.TestCase):
    def test_remote_command_takes_colour(self):
        command = gazebo_worker.remote_command('inspect_and_fetch', 'blue')
        self.assertIn('gazebo_managed_session.py inspect_and_fetch blue', command[-1])
        with self.assertRaises(ValueError):
            gazebo_worker.remote_command('inspect_and_fetch', 'normal')

    def test_needs_managed_session(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as folder:
            manager = SimulationManager(Path(folder) / 'm.db')
            row, _ = manager.create(request())
            manager.start(row['id'])
            worker = gazebo_worker.GazeboWorker(manager, auto_start=False)
            worker.tick()
            saved = manager.get(row['id'])
            manager.close()
        self.assertEqual((saved['state'], saved['reason']), ('interrupted', 'inspect_fetch_requires_managed_session'))


if __name__ == '__main__':
    unittest.main()
