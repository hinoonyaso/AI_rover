"""FetchObject dashboard mission (prd/fetch-object.md F7) without ROS or Gazebo: contract, store, memory, worker.

한글: 물건 가져오기 임무의 계약·저장·기억·작업자를 ROS·Gazebo 없이 시험한다.
"""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).parent / 'backend'))
sys.path.insert(0, str(Path(__file__).parents[1] / 'sim'))
from mission_contract import ContractError, valid_fetch_result, validate_create_request  # noqa: E402
from mission_simulator import SimulationManager  # noqa: E402
import gazebo_worker  # noqa: E402

STEPS = [{'step': s, 'state': 'ok', 'reason': ''}
         for s in ('nav_desk', 'align', 'detect', 'pick', 'verify', 'nav_user', 'place')]
DONE = {'colour': 'green', 'failed_step': None, 'steps': STEPS, 'cube': [0.191, 0.649, 0.015],
        'drop_target': [0.18, 0.6], 'user': [0.4, 0.6], 'drop_err_cm': 5.01}
DROPPED = {**DONE, 'failed_step': 'place', 'cube': [0.574, 1.043, 0.015], 'drop_err_cm': 59.35,
           'steps': STEPS[:-1] + [{'step': 'place', 'state': 'failed', 'reason': 'dropped_in_transit'}]}


def request(parameters=None):
    return {'request_id': str(uuid4()), 'mode': 'gazebo', 'kind': 'fetch_object', 'parameters': parameters or {}}


class ContractTests(unittest.TestCase):
    def test_kind_and_colour(self):
        for colour in ('red', 'green', 'blue'):
            self.assertEqual(validate_create_request(request({'colour': colour}))['parameters'], {'colour': colour})
        self.assertEqual(validate_create_request(request())['parameters'], {})
        for bad in ({'colour': 'yellow'}, {'scenario': 'normal'}, {'colour': 'green', 'x': 1}):
            with self.assertRaises(ContractError):
                validate_create_request(request(bad))

    def test_fetch_result(self):
        self.assertTrue(valid_fetch_result(DONE, True))
        self.assertTrue(valid_fetch_result(DROPPED))
        self.assertFalse(valid_fetch_result(DROPPED, True))                         # failed last step / 마지막 실패
        self.assertFalse(valid_fetch_result({**DONE, 'drop_err_cm': 10.5}, True))   # over 10 cm / 기준 초과
        self.assertFalse(valid_fetch_result({**DONE, 'cube': [0.19, 0.65, 0.2]}, True))   # not on the floor
        self.assertFalse(valid_fetch_result({**DONE, 'cube': None}, True))
        self.assertFalse(valid_fetch_result({**DONE, 'colour': 'yellow'}))
        self.assertFalse(valid_fetch_result({**DONE, 'cube': [0.1, float('nan'), 0.0]}))
        self.assertFalse(valid_fetch_result({**DONE, 'steps': [{'step': 'pick', 'state': 'weird', 'reason': ''}]}))
        self.assertFalse(valid_fetch_result({k: v for k, v in DONE.items() if k != 'user'}))
        retried = {**DONE, 'steps': [STEPS[2], {'step': 'pick', 'state': 'failed', 'reason': 'pick_timeout'}, *STEPS[2:]]}
        self.assertTrue(valid_fetch_result(retried, True))                          # a retried pick still succeeds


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

    def test_stages_cycle_between_driving_and_arm_work(self):
        mid = self.running()
        for _ in range(2):
            self.manager.mark_gazebo_motion(mid, 'gazebo_manipulation')
            self.assertEqual(self.manager.get(mid)['stage'], 'gazebo_manipulation')
            self.manager.mark_gazebo_motion(mid, 'gazebo_navigation')
            self.assertEqual(self.manager.get(mid)['stage'], 'gazebo_navigation')

    def test_arm_stage_only_for_fetch(self):
        row, _ = self.manager.create({**request(), 'kind': 'navigate_demo'})
        row = self.manager.start(row['id'])
        row = self.manager.begin_gazebo(row['id'], row['version'])
        self.manager.mark_gazebo_navigation(row['id'])
        self.manager.mark_gazebo_motion(row['id'], 'gazebo_manipulation')
        self.assertEqual(self.manager.get(row['id'])['stage'], 'gazebo_navigation')

    def test_completed_fetch_and_memory(self):
        mid = self.running()
        row = self.manager.finish_gazebo(mid, 'succeeded', 'fetch_completed', fetch=DONE)
        self.assertEqual(row['state'], 'succeeded')
        self.assertEqual(json.loads(row['result'])['fetch']['drop_err_cm'], 5.01)
        rows = {(r['kind'], r['subject']): r for r in self.manager.memory()}
        cube = rows[('object', 'cube_green')]
        self.assertEqual((cube['state'], round(cube['x'], 3), round(cube['y'], 3)), ('succeeded', 0.191, 0.649))
        self.assertIn('사용자 지점에 내려놓음', cube['summary'])
        self.assertEqual(rows[('mission', 'fetch_object')]['state'], 'succeeded')

    def test_unconfirmed_success_is_not_success(self):
        for reason, fetch in (('fetch_completed', {**DONE, 'drop_err_cm': 12.0}), ('other', DONE),
                              ('fetch_completed', None)):
            mid = self.running()
            row = self.manager.finish_gazebo(mid, 'succeeded', reason, fetch=fetch)
            self.assertEqual((row['state'], row['reason']), ('interrupted', 'fetch_result_unconfirmed'))

    def test_failed_fetch_keeps_steps_and_cube(self):
        mid = self.running()
        row = self.manager.finish_gazebo(mid, 'failed', 'dropped_in_transit', fetch=DROPPED)
        self.assertEqual(row['state'], 'failed')
        self.assertEqual(json.loads(row['result'])['fetch']['failed_step'], 'place')
        rows = {(r['kind'], r['subject']): r for r in self.manager.memory()}
        self.assertIn('바닥', rows[('object', 'cube_green')]['summary'])


class WorkerTests(unittest.TestCase):
    def test_remote_command(self):
        self.assertIn('gazebo_managed_session.py fetch_object blue',
                      gazebo_worker.remote_command('fetch_object', 'blue')[-1])
        for scenario in ('normal', 'green; rm -rf /'):
            with self.assertRaises(ValueError):
                gazebo_worker.remote_command('fetch_object', scenario)


class ManagedResultTests(unittest.TestCase):
    """fetch_trials.managed_result: the Gazebo check decides a success. / Gazebo 확인이 성공을 정한다."""

    @classmethod
    def setUpClass(cls):
        try:
            import fetch_trials
        except ImportError as error:    # needs the ROS Python path (geometry_msgs) / ROS 경로 필요
            raise unittest.SkipTest(f'fetch_trials not importable: {error}')
        cls.F = fetch_trials

    def row(self, state, ok, err=5.0):
        steps = [{'step': 'pick', 'state': 'ok', 'reason': '', 'result': {'x': 1}}]
        return {'colour': 'green', 'result': {'state': state, 'reason': 'fetch_completed', 'failed_step': None,
                                              'steps': steps},
                'cube_end': [0.19, 0.65, 0.015], 'drop_err_cm': err, 'pass': ok}

    def test_states(self):
        user, drop = (0.4, 0.6, 3.1416), (0.18, 0.6)
        ok = self.F.managed_result(self.row('succeeded', True), user, drop)
        self.assertEqual(ok['state'], 'succeeded')
        self.assertTrue(valid_fetch_result(ok['fetch'], True))
        missed = self.F.managed_result(self.row('succeeded', False, 14.0), user, drop)
        self.assertEqual((missed['state'], missed['reason']), ('failed', 'fetch_place_unconfirmed'))
        aborted = self.F.managed_result(self.row('aborted', False), user, drop)
        self.assertEqual((aborted['state'], aborted['reason']), ('failed', 'emergency_abort'))
        self.assertEqual(self.F.managed_result({'result': {}}, user, drop)['state'], 'interrupted')


if __name__ == '__main__':
    unittest.main()
