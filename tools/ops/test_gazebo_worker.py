"""Test Gazebo supervision with inert child processes. / 비활성 하위 프로세스로 Gazebo 감독을 시험한다."""
from pathlib import Path
import subprocess
import sqlite3
import json
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).parent / 'backend'))
import gazebo_worker
from gazebo_worker import GazeboWorker
from mission_contract import ContractError
from mission_simulator import SimulationManager


class GazeboWorkerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir='/tmp')
        self.manager = SimulationManager(Path(self.tmp.name) / 'test.db')
        self.worker = GazeboWorker(self.manager, auto_start=False)
        # Never touch the dashboard's real run folder. / 실제 대시보드 실행 폴더는 건드리지 않는다.
        self.live_patch = patch('gazebo_worker.LIVE_FILE', Path(self.tmp.name) / 'live.json')
        self.live_patch.start()

    def tearDown(self):
        self.worker.close()
        self.live_patch.stop()
        self.manager.close()
        self.tmp.cleanup()

    def create(self):
        return self.manager.create({'request_id': str(uuid4()), 'mode': 'gazebo', 'kind': 'navigate_demo', 'parameters': {}})[0]

    def test_launch_uses_isolated_udp_profile(self):
        with patch.dict(os.environ, {'ROS_STATIC_PEERS': '192.0.2.1',
                                     'FASTDDS_BUILTIN_TRANSPORTS': 'SHM'}), \
                patch('gazebo_worker.subprocess.Popen') as spawn:
            self.worker.kind = 'navigate_demo'
            self.worker._launch()
            env = spawn.call_args.kwargs['env']
            self.assertEqual(env['ROS_DOMAIN_ID'], '31')
            self.assertEqual(env['ROS_AUTOMATIC_DISCOVERY_RANGE'], 'SUBNET')
            self.assertEqual(env['GZ_IP'], '127.0.0.1')
            self.assertEqual(Path(env['FASTRTPS_DEFAULT_PROFILES_FILE']).name, 'fastdds-loopback.xml')
            self.assertNotIn('ROS_STATIC_PEERS', env)
            self.assertNotIn('FASTDDS_BUILTIN_TRANSPORTS', env)
            self.worker.output.close()
            self.worker.output = None
            self.worker.process = None

    def test_auto_launch_owns_unique_partition(self):
        self.worker.auto_start = True
        self.worker.kind = 'inspect_stack_light'
        with patch('gazebo_worker.GAZEBO_HOST', 'local'), patch('gazebo_worker.subprocess.Popen') as spawn:
            self.worker._launch()
            args = spawn.call_args.args[0]
            env = spawn.call_args.kwargs['env']
            self.assertTrue(env['GZ_PARTITION'].startswith('jetinspect_dashboard_'))
            self.assertTrue(args[-2].endswith('gazebo_managed_session.py'))
            self.assertEqual(args[-1], 'inspect_stack_light')
            self.worker.output.close()
            self.worker.output = None
            self.worker.process = None

    def test_remote_launch_runs_session_on_gazebo_host_over_ssh(self):
        # Default: Gazebo on the host PC (2026-11-23). 한글: 기본은 호스트 PC의 Gazebo.
        self.worker.auto_start = True
        self.worker.kind = 'return_to_start'
        with patch('gazebo_worker.GAZEBO_HOST', 'sang@host'), patch('gazebo_worker.subprocess.Popen') as spawn:
            self.worker._launch()
            args = spawn.call_args.args[0]
            self.assertEqual(args[0], 'ssh')
            self.assertIn('BatchMode=yes', args)
            self.assertIn('sang@host', args)
            remote = args[-1]
            for part in ('ROS_DOMAIN_ID=31', 'GZ_IP=127.0.0.1', 'GZ_PARTITION=jetinspect_dashboard_',
                         'gazebo_managed_session.py return_to_start', 'RMW_IMPLEMENTATION=rmw_cyclonedds_cpp',
                         'ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST', 'unset FASTRTPS_DEFAULT_PROFILES_FILE'):
                self.assertIn(part, remote)
            self.assertNotIn('fastdds-loopback.xml', remote)          # host sessions use Cyclone / 호스트는 Cyclone
            self.worker.output.close()
            self.worker.output = None
            self.worker.process = None
        with self.assertRaises(ValueError):
            gazebo_worker.remote_command('rm -rf /')

    def test_pose_lines_are_written_for_the_dashboard(self):
        with tempfile.TemporaryDirectory() as folder, patch('gazebo_worker.POSE_FILE', Path(folder) / 'pose.json'):
            gazebo_worker.write_pose(b'MISSION_POSE {"x": 1.3, "y": 0.4, "yaw": 1.45}')
            pose = json.loads((Path(folder) / 'pose.json').read_text())
            self.assertEqual((pose['source'], pose['frame'], pose['x'], pose['yaw']), ('gazebo', 'map', 1.3, 1.45))
            gazebo_worker.write_pose(b'MISSION_POSE {"x": NaN, "y": 0, "yaw": 0}')
            self.assertEqual(json.loads((Path(folder) / 'pose.json').read_text())['x'], 1.3, 'NaN ignored')

    def test_live_lines_are_parsed_and_validated(self):
        parse = gazebo_worker.parse_live
        self.assertEqual(parse(b'MISSION_PATH {"points":[[0.1,0.2],[1,2]]}'), ('path', [[0.1, 0.2], [1.0, 2.0]]))
        self.assertEqual(parse(b'MISSION_BT_NODE PickObject'), ('bt_node', 'PickObject'))
        for bad in (b'MISSION_PATH {"points":[[NaN,0]]}', b'MISSION_PATH {"points":[[1]]}', b'MISSION_PATH nope',
                    b'MISSION_PATH {"points":' + json.dumps([[0, 0]] * 201).encode() + b'}',
                    b'MISSION_BT_NODE <script>', b'MISSION_BT_NODE ', b'MISSION_POSE {}'):
            self.assertIsNone(parse(bad), bad)

    def test_live_view_follows_the_running_mission(self):
        mission = self.create()
        self.manager.start(mission['id'])
        live_file = gazebo_worker.LIVE_FILE
        with patch.object(self.worker, '_launch', lambda: self.launch_dummy(
                'MISSION_BT_NODE NavigateToStation\nMISSION_PATH {"points":[[0,0],[1,1]]}\nMISSION_BT_NODE bad!\n'
                'MISSION_RESULT {"state":"succeeded","reason":"done"}')):
            self.worker.tick()
            self.assertEqual(json.loads(live_file.read_text())['mission_id'], mission['id'], 'reset at launch')
            self.worker.process.wait(timeout=5)
            self.worker.tick()
        # The result tick consumed the lines first; the file is then removed when the result is stored.
        # 한글: 결과 처리 직전 줄이 반영되고, 결과 저장 시 파일이 지워진다.
        self.assertFalse(live_file.exists())

    def test_live_view_keeps_latest_values(self):
        self.worker.live = {'mission_id': 'm', 'path': None, 'path_at': None, 'bt_node': None, 'bt_node_at': None}
        self.worker.mission_id = 'm'
        self.launch_dummy('MISSION_BT_NODE AlignToTag\nMISSION_PATH {"points":[[0,0],[1,1]]}\nMISSION_BT_NODE bad!')
        self.worker.process.wait(timeout=5)
        with patch.object(self.manager, 'get', return_value={'state': 'running'}):
            # Read the lines without finishing: pretend the child still runs. / 아직 실행 중인 것으로 보고 줄만 읽는다.
            with patch.object(self.worker.process, 'poll', return_value=None):
                self.worker.tick()
        live = json.loads(gazebo_worker.LIVE_FILE.read_text())
        self.assertEqual((live['bt_node'], live['path']), ('AlignToTag', [[0.0, 0.0], [1.0, 1.0]]))
        self.worker.process = None
        self.worker.output.close()
        self.worker.output = None

    def launch_dummy(self, output):
        self.worker.output = tempfile.TemporaryFile(mode='w+t', encoding='utf-8')
        self.worker.process = subprocess.Popen([sys.executable, '-c', 'print(' + repr(output) + ')'], stdin=subprocess.PIPE, stdout=self.worker.output, stderr=subprocess.STDOUT, text=True)

    def finish(self):
        self.worker.process.wait(timeout=5)
        self.worker.tick()

    def test_inspection_diagnostic_is_retained_in_service_log(self):
        item = self.create()
        self.manager.start(item['id'])
        self.worker._launch = lambda: self.launch_dummy(
            'INSPECTION_DIAGNOSTIC received=0 invalid_format=0\n'
            'MISSION_RESULT {"state":"failed","reason":"inspection_unconfirmed"}')
        self.worker.tick()
        with patch('builtins.print') as log:
            self.finish()
        self.assertTrue(any(item['id'] in str(call) and 'received=0' in str(call) for call in log.call_args_list))
        self.assertEqual(self.manager.get(item['id'])['reason'], 'inspection_unconfirmed')

    def test_gazebo_not_advanced_by_mock_worker(self):
        item = self.create()
        queued = self.manager.start(item['id'])
        self.assertIsNone(self.manager.advance_active())
        self.assertEqual(self.manager.get(item['id'])['state'], 'queued')
        with self.assertRaises(ContractError):
            self.manager.step(item['id'], queued['version'])

    def test_auto_preparation_and_navigation_stages(self):
        self.worker.auto_start = True
        item = self.create()
        self.manager.start(item['id'])
        self.worker._launch = lambda: self.launch_dummy('MISSION_STAGE gazebo_navigation\nMISSION_RESULT {"state":"succeeded","reason":"nav2_succeeded"}')
        self.worker.tick()
        self.assertEqual(self.manager.get(item['id'])['stage'], 'gazebo_preparing')
        self.finish()
        stages = [event['stage'] for event in self.manager.events(item['id'])]
        self.assertIn('gazebo_preparing', stages)
        self.assertIn('gazebo_navigation', stages)
        self.assertEqual(self.manager.get(item['id'])['state'], 'succeeded')

    def test_mission_bag_path_is_stored(self):
        # prd/mission-rosbag.md R1: the session announces the bag path; only the location is stored.
        # 한글: 세션이 알린 bag 경로만 저장한다.
        self.worker.auto_start = True
        item = self.create()
        self.manager.start(item['id'])
        self.worker._launch = lambda: self.launch_dummy(
            'MISSION_INFO bag=/home/sang/AI_rover/Log/mission_bags/20261216_navigate_demo\n'
            'MISSION_STAGE gazebo_navigation\nMISSION_RESULT {"state":"succeeded","reason":"nav2_succeeded"}')
        self.worker.tick()
        self.finish()
        recs = self.manager.recordings(item['id'])
        self.assertEqual([(r['kind'], r['location']) for r in recs],
                         [('mission', f'{gazebo_worker.GAZEBO_HOST}:/home/sang/AI_rover/Log/mission_bags/20261216_navigate_demo')])

    def test_confirmed_success_and_missing_result(self):
        for output, state in [('MISSION_RESULT {"state":"succeeded","reason":"nav2_succeeded"}', 'succeeded'), ('unexpected exit', 'interrupted')]:
            item = self.create()
            self.manager.start(item['id'])
            self.worker._launch = lambda: self.launch_dummy(output)
            self.worker.tick()
            self.assertEqual(self.manager.get(item['id'])['state'], 'running')
            self.finish()
            self.assertEqual(self.manager.get(item['id'])['state'], state)

    def test_result_is_retained_until_database_recovers(self):
        item = self.create()
        self.manager.start(item['id'])
        self.worker._launch = lambda: self.launch_dummy('MISSION_RESULT {"state":"succeeded","reason":"nav2_succeeded"}')
        self.worker.tick()
        self.worker.process.wait(timeout=5)
        with patch.object(self.manager, 'finish_gazebo', side_effect=sqlite3.OperationalError('offline')):
            with self.assertRaises(sqlite3.OperationalError):
                self.worker.tick()
        self.assertIsNotNone(self.worker.pending_result)
        self.assertEqual(self.manager.get(item['id'])['state'], 'running')
        self.worker.tick()
        self.assertEqual(self.manager.get(item['id'])['state'], 'succeeded')
        self.assertIsNone(self.worker.pending_result)

    def test_canceled_before_launch(self):
        item = self.create()
        self.manager.start(item['id'])
        self.manager.cancel(item['id'])
        self.worker.tick()
        self.assertEqual(self.manager.get(item['id'])['state'], 'canceled')
        self.assertIsNone(self.worker.process)

    def test_running_cancel_waits_for_confirmed_child_result(self):
        item = self.create()
        self.manager.start(item['id'])
        def launch():
            self.worker.output = tempfile.TemporaryFile(mode='w+t', encoding='utf-8')
            code = 'import sys; sys.stdin.readline(); print(' + repr('MISSION_RESULT {"state":"canceled","reason":"cancel_confirmed"}') + ', flush=True)'
            self.worker.process = subprocess.Popen([sys.executable, '-c', code], stdin=subprocess.PIPE, stdout=self.worker.output, stderr=subprocess.STDOUT, text=True)
        self.worker._launch = launch
        self.worker.tick()
        pending = self.manager.cancel(item['id'])
        self.assertEqual(pending['state'], 'cancel_requested')
        self.worker.tick()
        self.worker.process.wait(timeout=5)
        self.worker.tick()
        self.assertEqual(self.manager.get(item['id'])['state'], 'canceled')

    def test_actual_robot_mode_remains_forbidden(self):
        with self.assertRaises(ContractError):
            self.manager.create({'request_id': str(uuid4()), 'mode': 'robot', 'kind': 'navigate_demo', 'parameters': {}})

    def test_inspection_success_requires_observed_colors(self):
        colors = {name: {'state': state, 'reason': None, 'samples': 7, 'duration_s': 2.2}
                  for name, state in [('red', 'on'), ('yellow', 'off'), ('green', 'blinking')]}
        for output, expected in [
                ({'state': 'succeeded', 'reason': 'nav2_succeeded'}, 'interrupted'),
                ({'state': 'succeeded', 'reason': 'inspection_observed', 'colors': colors}, 'succeeded'),
                ({'state': 'failed', 'reason': 'inspection_unconfirmed'}, 'failed')]:
            item = self.manager.create({'request_id': str(uuid4()), 'mode': 'gazebo',
                                        'kind': 'inspect_stack_light', 'parameters': {}})[0]
            self.manager.start(item['id'])
            self.worker._launch = lambda: self.launch_dummy('MISSION_RESULT ' + json.dumps(output))
            self.worker.tick()
            self.finish()
            item = self.manager.get(item['id'])
            self.assertEqual(item['state'], expected)
            if expected == 'succeeded':
                self.assertEqual(json.loads(item['result'])['colors'], colors)
            else:
                self.assertIsNone(item['result'])

    def test_unconfirmed_inspection_preserves_bounded_diagnostics(self):
        evidence = {'received': 7, 'invalid_time': 2, 'gap_resets': 1,
                    'invalid_format': 0, 'window_frames': 3,
                    'color_reasons': {'red': 'fixture_not_found'}}
        item = self.manager.create({'request_id': str(uuid4()), 'mode': 'gazebo',
                                    'kind': 'inspect_stack_light', 'parameters': {}})[0]
        self.manager.start(item['id'])
        output = {'state': 'failed', 'reason': 'inspection_unconfirmed', 'diagnostics': evidence}
        self.worker._launch = lambda: self.launch_dummy('MISSION_RESULT ' + json.dumps(output))
        self.worker.tick()
        self.finish()
        result = self.manager.get(item['id'])
        self.assertEqual(result['state'], 'failed')
        self.assertEqual(json.loads(result['result'])['diagnostics'], evidence)
        self.assertEqual(self.manager.events(item['id'])[-1]['reason'], 'inspection_unconfirmed')

    def test_invalid_inspection_diagnostics_are_not_persisted(self):
        item = self.manager.create({'request_id': str(uuid4()), 'mode': 'gazebo',
                                    'kind': 'inspect_stack_light', 'parameters': {}})[0]
        self.manager.start(item['id'])
        output = {'state': 'failed', 'reason': 'inspection_unconfirmed',
                  'diagnostics': {'received': '<untrusted>'}}
        self.worker._launch = lambda: self.launch_dummy('MISSION_RESULT ' + json.dumps(output))
        self.worker.tick()
        self.finish()
        result = self.manager.get(item['id'])
        self.assertEqual(result['state'], 'failed')
        self.assertIsNone(result['result'])

    def test_inspection_stage_is_persisted_before_terminal_result(self):
        item = self.manager.create({'request_id': str(uuid4()), 'mode': 'gazebo',
                                    'kind': 'inspect_stack_light', 'parameters': {}})[0]
        self.manager.start(item['id'])
        self.worker._launch = lambda: self.launch_dummy(
            'MISSION_STAGE gazebo_inspection\nMISSION_RESULT {"state":"failed","reason":"inspection_unconfirmed"}')
        self.worker.tick()
        self.finish()
        events = self.manager.events(item['id'])
        self.assertEqual([event['stage'] for event in events[-3:]],
                         ['gazebo_navigation', 'gazebo_inspection', 'gazebo_inspection'])
        self.assertEqual([event['state'] for event in events[-3:]], ['running', 'running', 'failed'])

    def test_return_mission_pause_resume_stages_and_forwarding(self):
        item = self.manager.create({'request_id': str(uuid4()), 'mode': 'gazebo',
                                    'kind': 'return_to_start', 'parameters': {}})[0]
        self.manager.start(item['id'])
        self.worker._launch = lambda: self.launch_dummy(
            'MISSION_STAGE gazebo_navigation\nMISSION_STAGE gazebo_paused\nMISSION_STAGE gazebo_navigation\n'
            'MISSION_STAGE gazebo_returning\nMISSION_RESULT {"state":"succeeded","reason":"returned_to_start"}')
        self.worker.tick()
        self.finish()
        stages = [event['stage'] for event in self.manager.events(item['id'])]
        self.assertEqual(stages[-5:], ['gazebo_navigation', 'gazebo_paused', 'gazebo_navigation',
                                       'gazebo_returning', 'gazebo_returning'])
        self.assertEqual(self.manager.get(item['id'])['state'], 'succeeded')
        self.assertFalse(self.worker.send_motion(item['id'], 'pause'), 'no process after finish')
        with self.assertRaises(ValueError):
            self.worker.send_motion(item['id'], 'drive')

    def test_send_motion_writes_command_to_running_child(self):
        item = self.manager.create({'request_id': str(uuid4()), 'mode': 'gazebo',
                                    'kind': 'return_to_start', 'parameters': {}})[0]
        self.worker.mission_id = item['id']
        self.worker.process = subprocess.Popen(['/bin/cat'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            self.assertTrue(self.worker.send_motion(item['id'], 'pause'))
            self.assertFalse(self.worker.send_motion('x' * 32, 'pause'), 'other mission')
            self.worker.process.stdin.close()
            self.assertEqual(self.worker.process.stdout.read(), 'pause\n')
        finally:
            self.worker.process.wait(5)
            self.worker.process = None

    def test_stage_does_not_reverse_cancel_request(self):
        item = self.manager.create({'request_id': str(uuid4()), 'mode': 'gazebo',
                                    'kind': 'inspect_stack_light', 'parameters': {}})[0]
        queued = self.manager.start(item['id'])
        self.manager.begin_gazebo(item['id'], queued['version'])
        self.manager.cancel(item['id'])
        self.manager.mark_gazebo_inspection(item['id'])
        self.assertEqual(self.manager.get(item['id'])['state'], 'cancel_requested')
        self.assertEqual(self.manager.get(item['id'])['stage'], None)

    def test_inspection_stage_is_retried_after_database_error(self):
        item = self.manager.create({'request_id': str(uuid4()), 'mode': 'gazebo',
                                    'kind': 'inspect_stack_light', 'parameters': {}})[0]
        self.manager.start(item['id'])
        self.worker._launch = lambda: self.launch_dummy(
            'MISSION_STAGE gazebo_inspection\nMISSION_RESULT {"state":"failed","reason":"inspection_unconfirmed"}')
        self.worker.tick()
        self.worker.process.wait(timeout=5)
        with patch.object(self.manager, 'mark_gazebo_inspection', side_effect=sqlite3.OperationalError('offline')):
            with self.assertRaises(sqlite3.OperationalError):
                self.worker.tick()
        self.worker.tick()
        self.assertIn('gazebo_inspection', [event['stage'] for event in self.manager.events(item['id'])])


if __name__ == '__main__':
    unittest.main()
