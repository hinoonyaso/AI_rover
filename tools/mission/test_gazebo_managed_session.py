"""Check isolated startup guard behavior. / 격리 기동 보호 조건을 확인한다."""
from contextlib import redirect_stdout
import io
import os
from types import SimpleNamespace
import unittest
import tempfile
from pathlib import Path
import yaml
from unittest.mock import patch

import gazebo_managed_session as session


class ManagedSessionTests(unittest.TestCase):
    def test_inspection_uses_isolated_camera_pose_tolerance(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = session.inspection_nav_params(Path(tmp))
            config = yaml.safe_load(path.read_text())
            goal = config['controller_server']['ros__parameters']['general_goal_checker']
            self.assertEqual(goal['xy_goal_tolerance'], 0.03)
            self.assertEqual(goal['yaw_goal_tolerance'], 0.08)
            original = yaml.safe_load((session.ROOT / 'tools/nav/ab_params/nav2_params_mppi.yaml').read_text())
            original_goal = original['controller_server']['ros__parameters']['general_goal_checker']
            self.assertEqual(original_goal['xy_goal_tolerance'], 0.1)
            self.assertEqual(original_goal['yaw_goal_tolerance'], 0.4)

    def test_existing_simulator_is_not_started_or_stopped(self):
        output = io.StringIO()
        with patch.dict(os.environ, {'GZ_PARTITION': 'jetinspect_dashboard_test'}), \
                patch.object(session, 'require_simulation'), patch.object(session.signal, 'signal'), \
                patch.object(session.subprocess, 'run', return_value=SimpleNamespace(stdout='/controller_manager\n')), \
                patch.object(session.subprocess, 'Popen') as spawn, \
                patch.object(session.sys, 'argv', ['gazebo_managed_session.py', 'inspect_stack_light']), \
                redirect_stdout(output):
            session.main()
        spawn.assert_not_called()
        self.assertIn('gazebo_environment_busy', output.getvalue())


    def test_navigation_params_use_this_checkout(self):
        # Tracked sim variants hard-code /home/sang/jetrover_ws/install; a clone elsewhere must not
        # load another checkout's BT XML. 한글: 다른 위치 복제본도 자기 install의 BT XML을 쓴다.
        import tempfile, yaml
        config = {'bt_navigator': {'ros__parameters': {
            'default_nav_to_pose_bt_xml': '/home/sang/jetrover_ws/install/jetrover_navigation/share/x.xml',
            'other': 'keep', 'items': ['/home/other/jetrover_ws/install/a/b']}}}
        out = session.workspace_paths(config)['bt_navigator']['ros__parameters']
        self.assertEqual(out['default_nav_to_pose_bt_xml'], str(session.ROOT / 'install/jetrover_navigation/share/x.xml'))
        self.assertEqual(out['other'], 'keep')
        self.assertEqual(out['items'], [str(session.ROOT / 'install/a/b')])
        with tempfile.TemporaryDirectory() as folder:
            written = yaml.safe_load(session.navigation_nav_params(__import__('pathlib').Path(folder)).read_text())
        self.assertIn('controller_server', written)

    def test_tour_presets(self):
        """Tour presets use registered stations (blocked_t outside the room) and visit the aisle last (B6).

        한글: 순회 프리셋은 등록 지점만 쓰고(blocked_t는 방 밖), 통로는 마지막(상자가 경로에 걸리지 않게).
        """
        import sys as _sys
        _sys.path.insert(0, str(session.ROOT / 'tools/nav'))
        from goal_clearance import read_pgm
        grid = read_pgm(session.ROOT / 'maps/lap2_20261005.pgm')
        for scenario, (order, state) in session.TOUR_PRESETS.items():
            stations, registry = session.tour_stations(scenario)
            self.assertEqual([s[0] for s in stations], list(order))
            self.assertIn(state, ('normal', 'abnormal'))
            if 'aisle_a' in order:
                self.assertEqual(order[-1], 'aisle_a')
            for sid, x, y, _ in stations:
                col, row = int((x + 1.254) / 0.05), grid.shape[0] - 1 - int((y + 1.184) / 0.05)
                if sid in session.TOUR_EXTRA_POSES:
                    self.assertNotEqual(grid[row, col], 254, sid)      # not free space / 빈 공간 아님
                else:
                    self.assertIn(sid, registry)
                    self.assertEqual(grid[row, col], 254, sid)

    def test_nav2_ready_needs_both_managers_after_last_relaunch(self):
        """troubleshooting/067: a relaunch must not count lines from the previous launch. / 재실행 전 줄 무시."""
        loc = '[lifecycle_manager-3] [INFO] [1.0] [lifecycle_manager_localization]: Managed nodes are active\n'
        nav = '[lifecycle_manager-14] [INFO] [2.0] [lifecycle_manager_navigation]: Managed nodes are active\n'
        proc = SimpleNamespace(poll=lambda: None)
        with tempfile.TemporaryDirectory() as tmp, patch.object(session, 'check_cancel', lambda: None):
            path = Path(tmp) / 'nav.log'
            for content, ready in ((loc, False), (loc + nav, True),
                                   (loc + nav + session.RELAUNCH_MARK + ' 1 ====\n' + loc, False),
                                   (loc + session.RELAUNCH_MARK + ' 1 ====\n' + nav + loc, True)):
                path.write_text(content)
                if ready:
                    session.wait_log(path, 'nav2_ready', proc, 1)
                else:
                    with self.assertRaises(RuntimeError):
                        session.wait_log(path, 'nav2_ready', proc, 0.6)


if __name__ == '__main__':
    unittest.main()
