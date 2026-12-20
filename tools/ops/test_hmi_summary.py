"""Unit tests for backend/hmi_summary.py (checklist 20). / 본체 화면 요약 단위 시험."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parent / 'backend'))
import hmi_summary as H  # noqa: E402

ROBOT = {'status': 'monitoring', 'battery_voltage': 11.8, 'battery_display_calibrated_v': 11.9,
         'diagnostics': {'age_seconds': 1.0, 'items': [{'name': 'jetrover/sensor/imu', 'level': 'OK'},
                                                       {'name': 'jetrover/sensor/lidar', 'level': 'WARN'}]}}


class HmiSummaryTests(unittest.TestCase):
    def test_battery_levels_and_unknown(self):
        self.assertEqual(H.battery(ROBOT), {'voltage': 11.9, 'level': 'ok'})
        self.assertEqual(H.battery({**ROBOT, 'battery_display_calibrated_v': None, 'battery_voltage': 10.4})['level'],
                         'caution')
        self.assertEqual(H.battery({**ROBOT, 'battery_display_calibrated_v': 9.8})['level'], 'charge')
        self.assertEqual(H.battery({'status': 'monitor_unavailable', 'battery_voltage': 12.0})['level'], 'unknown')
        self.assertEqual(H.battery(None)['level'], 'unknown')

    def test_robot_state_from_diagnostics(self):
        self.assertEqual(H.robot_state(ROBOT), {'level': 'warning', 'problems': ['jetrover/sensor/lidar']})
        err = {**ROBOT, 'diagnostics': {'items': [{'name': 'a', 'level': 'ERROR'}, {'name': 'b', 'level': 'WARN'}]}}
        self.assertEqual(H.robot_state(err), {'level': 'error', 'problems': ['a', 'b']})
        self.assertEqual(H.robot_state({**ROBOT, 'diagnostics': None})['level'], 'unknown')

    def test_mission_modes_and_motion(self):
        rows = [{'id': '2', 'kind': 'inspect_tour', 'state': 'running', 'stage': 'gazebo_navigation', 'mode': 'gazebo',
                 'created_at': 100.0},
                {'id': '1', 'kind': 'return_to_start', 'state': 'canceled', 'reason': 'canceled_by_operator'}]
        cur, done, mode, motion = H.mission_state(rows, 160.0)
        self.assertEqual((cur['name'], cur['elapsed_s'], mode, motion), ('점검 순회', 60.0, 'auto', 'none'))
        self.assertEqual(done['state'], 'canceled')
        self.assertEqual(H.mission_state(rows[1:], 0)[2:], ('idle', 'canceled'))
        iso = [{**rows[0], 'created_at': '2026-12-20T12:00:00+00:00', 'started_at': '2026-12-20T12:00:30+00:00'}]
        self.assertEqual(H.mission_state(iso, H._epoch('2026-12-20T12:01:00+00:00'))[0]['elapsed_s'], 30.0)
        self.assertEqual(H.mission_state([{**rows[0], 'stage': 'gazebo_returning'}], 0)[3], 'returning')
        self.assertEqual(H.mission_state([{**rows[0], 'stage': 'gazebo_paused'}], 0)[3], 'paused')
        self.assertEqual(H.mission_state([{**rows[0], 'state': 'cancel_requested'}], 0)[3], 'canceling')
        self.assertEqual(H.mission_state([{'kind': 'fetch_object', 'state': 'failed', 'reason': 'emergency_abort'}], 0)[3],
                         'aborted')

    def test_summary_unknowns_and_no_secrets(self):
        out = H.summary(None, None, None, 5.0)
        self.assertEqual((out['battery']['level'], out['robot']['level'], out['mode'], out['voice']['stage']),
                         ('unknown', 'unknown', 'unknown', 'unknown'))
        self.assertFalse(out['missions_available'])
        full = H.summary(ROBOT, [], {'stage': 'recording', 'running': True, 'history': ['비밀 대화'],
                                     'pending': {'text': 'x'}}, 5.0)
        self.assertEqual((full['voice'], full['mode'], full['manual']), ({'stage': 'recording', 'running': True}, 'idle',
                                                                          'unknown'))
        self.assertNotIn('비밀', json.dumps(full, ensure_ascii=False))
        self.assertEqual(H.summary(ROBOT, [], {'stage': 'hack'}, 0)['voice']['stage'], 'unknown')


if __name__ == '__main__':
    unittest.main()
