#!/usr/bin/env python3
# 한글: 점검 액션 서버 단위시험(prd/mission-bt.md B4) — 결과 변환, 모르는 지점, 취소, 실제 액션 왕복(가짜 판정기).
"""Unit tests of the inspection action server (prd/mission-bt.md B4).

  python3 tools/mission/test_inspection_action_server.py -v     (source install/setup.bash first)
"""
import json
from pathlib import Path
import sys
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import inspection_action_server as server  # noqa: E402

GAUGE = {'station': 'gauge_a', 'type': 'gauge', 'state': 'abnormal', 'value': 7.4}
COLOURS = {c: {'state': 'on', 'reason': None, 'samples': 6, 'duration_s': 2.1} for c in ('red', 'yellow', 'green')}


class ToResult(unittest.TestCase):
    def test_station_verdict(self):
        state, reason, text = server.to_result('gauge', {'status': 'observed', 'inspection': GAUGE})
        self.assertEqual((state, reason), ('abnormal', ''))
        self.assertEqual(json.loads(text)['value'], 7.4)

    def test_stack_light_is_observed(self):
        state, _, text = server.to_result('stack_light', {'status': 'observed', 'colors': COLOURS})
        self.assertEqual(state, 'observed')
        self.assertEqual(json.loads(text)['colors']['red']['state'], 'on')

    def test_unavailable_never_normal(self):
        state, reason, text = server.to_result('valve', {'status': 'unavailable', 'reason': 'inspection_unconfirmed',
                                                         'diagnostics': {'colour': 3}})
        self.assertEqual((state, reason), ('unavailable', 'inspection_unconfirmed'))
        self.assertEqual(json.loads(text)['diagnostics']['colour'], 3)
        bad = dict(GAUGE, state='unknown')
        self.assertEqual(server.to_result('gauge', {'status': 'observed', 'inspection': bad})[0], 'unavailable')

    def test_canceled(self):
        self.assertEqual(server.to_result('aisle', {'status': 'canceled', 'reason': 'inspection_canceled'})[0],
                         'canceled')


class ActionRoundTrip(unittest.TestCase):
    """Real rclpy action server with a fake observer. / 가짜 판정기로 실제 액션 왕복."""

    @classmethod
    def setUpClass(cls):
        import rclpy
        from rclpy.action import ActionClient
        from rclpy.executors import MultiThreadedExecutor
        from jetrover_interfaces.action import InspectStation
        rclpy.init()
        cls.rclpy = rclpy
        cls.calls = []

        def fake_observer(node, station, stop_requested, timeout):
            cls.calls.append((station['id'], timeout, node.get_name()))
            if station['id'] == 'slow':
                end = time.monotonic() + 5
                while time.monotonic() < end:
                    if stop_requested():
                        return {'status': 'canceled', 'reason': 'inspection_canceled'}
                    time.sleep(.02)
                return {'status': 'unavailable', 'reason': 'inspection_unconfirmed'}
            if station['id'] == 'broken':
                raise ValueError('boom')
            if station['type'] == 'stack_light':
                return {'status': 'observed', 'colors': COLOURS}
            return {'status': 'observed', 'inspection': GAUGE}

        registry = {'gauge_a': {'id': 'gauge_a', 'type': 'gauge'},
                    'light': {'id': 'light', 'type': 'stack_light'},
                    'slow': {'id': 'slow', 'type': 'valve'},
                    'broken': {'id': 'broken', 'type': 'aisle'}}
        cls.node = rclpy.create_node('test_inspection_action_server')
        cls.server = server.InspectionActionServer(cls.node, registry, fake_observer, 'test_inspect_station')
        cls.client = ActionClient(cls.node, InspectStation, 'test_inspect_station')
        cls.Goal = InspectStation.Goal
        cls.executor = MultiThreadedExecutor(num_threads=3)
        cls.executor.add_node(cls.node)
        cls.spin = threading.Thread(target=cls.executor.spin, daemon=True)
        cls.spin.start()
        assert cls.client.wait_for_server(timeout_sec=5)

    @classmethod
    def tearDownClass(cls):
        cls.executor.shutdown()
        cls.node.destroy_node()
        cls.rclpy.shutdown()

    def wait(self, future, timeout=10):
        end = time.monotonic() + timeout
        while not future.done() and time.monotonic() < end:
            time.sleep(.01)
        self.assertTrue(future.done())
        return future.result()

    def send(self, station_id, timeout_s=0.0):
        goal = self.Goal(station_id=station_id, timeout_s=timeout_s)
        handle = self.wait(self.client.send_goal_async(goal))
        self.assertTrue(handle.accepted)
        return handle

    def test_gauge_verdict_and_default_timeout(self):
        result = self.wait(self.send('gauge_a').get_result_async()).result
        self.assertEqual(result.state, 'abnormal')
        self.assertEqual(json.loads(result.inspection_json)['station'], 'gauge_a')
        self.assertEqual(self.calls[-1][1], server.DEFAULT_TIMEOUT_S['gauge'])
        self.assertTrue(self.calls[-1][2].startswith('inspection_observer_'))   # own node / 별도 노드

    def test_stack_light_and_goal_timeout(self):
        result = self.wait(self.send('light', 12.5).get_result_async()).result
        self.assertEqual(result.state, 'observed')
        self.assertEqual(self.calls[-1][1], 12.5)

    def test_unknown_station_aborts(self):
        from action_msgs.msg import GoalStatus
        response = self.wait(self.send('nope').get_result_async())
        self.assertEqual(response.status, GoalStatus.STATUS_ABORTED)
        self.assertEqual(response.result.reason, 'unknown_station')

    def test_judge_error_aborts(self):
        response = self.wait(self.send('broken').get_result_async())
        self.assertEqual(response.result.state, 'failed')
        self.assertIn('ValueError', response.result.reason)

    def test_cancel_stops_observation(self):
        from action_msgs.msg import GoalStatus
        handle = self.send('slow')
        time.sleep(.3)
        start = time.monotonic()
        self.wait(handle.cancel_goal_async())
        response = self.wait(handle.get_result_async())
        self.assertLess(time.monotonic() - start, 1.0)
        self.assertEqual(response.status, GoalStatus.STATUS_CANCELED)
        self.assertEqual(response.result.state, 'canceled')


if __name__ == '__main__':
    unittest.main()
