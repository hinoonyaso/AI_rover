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


def fake_child(result, extra=''):
    """argv of a child that prints a stage line and one MISSION_RESULT. / 결과 한 줄을 출력하는 가짜 하위 실행."""
    import json
    import sys
    return [sys.executable, '-c', f'print("MISSION_STAGE x{extra}"); import json; '
                                  f'print("MISSION_RESULT " + json.dumps({json.loads(json.dumps(result))!r}))']


STATIONS = {'stations': [{'station': 'valve_t', 'state': 'normal', 'reason': '', 'inspection': None}],
            'judged': 1, 'failed': 0}
FETCH = {'colour': 'green', 'steps': []}


class InspectAndFetchTests(unittest.TestCase):
    """run_inspect_and_fetch with fake children (prd/sim-one-world-fetch.md W3). / 가짜 하위 실행으로 연결 시험."""

    def run_chain(self, tour, fetch, back):
        read, write = os.pipe()          # a stdin that never has input / 입력이 없는 stdin
        procs = []
        try:
            with open(read) as stdin, patch.object(session.sys, 'stdin', stdin), redirect_stdout(io.StringIO()) as out:
                result = session.run_inspect_and_fetch(fake_child(tour), fake_child(fetch), fake_child(back),
                                                       os.environ.copy(), procs)
        finally:
            os.close(write)
            for proc in procs:          # the session normally stops them / 세션이 보통 정리한다
                proc.wait(timeout=10)
                proc.stdin.close()
                proc.stdout.close()
        return result, procs, out.getvalue()

    def test_all_legs_succeed(self):
        result, procs, out = self.run_chain({'state': 'succeeded', 'reason': 'tour_completed', **STATIONS},
                                            {'state': 'succeeded', 'reason': 'fetch_completed', 'fetch': FETCH},
                                            {'state': 'succeeded', 'reason': 'returned_to_start'})
        self.assertEqual(result, {'state': 'succeeded', 'reason': 'inspect_fetch_completed', **STATIONS, 'fetch': FETCH})
        self.assertEqual(len(procs), 3)
        self.assertEqual(out.count('MISSION_STAGE x'), 3)
        self.assertNotIn('MISSION_RESULT', out)

    def test_tour_failure_stops_before_fetch(self):
        result, procs, _ = self.run_chain({'state': 'aborted', 'reason': 'emergency_abort', **STATIONS},
                                          {'state': 'succeeded', 'reason': 'fetch_completed', 'fetch': FETCH},
                                          {'state': 'succeeded', 'reason': 'returned_to_start'})
        self.assertEqual(result, {'state': 'failed', 'reason': 'emergency_abort', **STATIONS})
        self.assertEqual(len(procs), 1)

    def test_fetch_and_return_failures_keep_parts(self):
        result, procs, _ = self.run_chain({'state': 'succeeded', 'reason': 'tour_completed', **STATIONS},
                                          {'state': 'failed', 'reason': 'fetch_place_unconfirmed', 'fetch': FETCH},
                                          {'state': 'succeeded', 'reason': 'returned_to_start'})
        self.assertEqual(result, {'state': 'failed', 'reason': 'fetch_place_unconfirmed', **STATIONS, 'fetch': FETCH})
        self.assertEqual(len(procs), 2)
        result, _, _ = self.run_chain({'state': 'succeeded', 'reason': 'tour_completed', **STATIONS},
                                      {'state': 'succeeded', 'reason': 'fetch_completed', 'fetch': FETCH},
                                      {'state': 'failed', 'reason': 'nav2_aborted'})
        self.assertEqual(result, {'state': 'failed', 'reason': 'nav2_aborted', **STATIONS, 'fetch': FETCH})

    def test_child_without_result_is_unconfirmed(self):
        read, write = os.pipe()
        try:
            with open(read) as stdin, patch.object(session.sys, 'stdin', stdin), redirect_stdout(io.StringIO()):
                with self.assertRaises(RuntimeError):
                    session.run_inspect_and_fetch([session.sys.executable, '-c', 'pass'], [], [], os.environ.copy(), [])
        finally:
            os.close(write)



class WatchdogTests(unittest.TestCase):
    def test_killed_session_leftovers_are_unwound(self):
        """A SIGKILLed session's tagged processes are stopped, also one ignoring SIGINT/SIGTERM (R, 076)."""
        import signal
        import subprocess
        import sys
        import time
        import uuid
        token = uuid.uuid4().hex
        env = dict(os.environ, **{session.SESSION_TOKEN_ENV: token})
        fake_session = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])
        plain = subprocess.Popen(['sleep', '120'], env=env, start_new_session=True)
        stubborn = subprocess.Popen([sys.executable, '-c', 'import signal, time; signal.signal(signal.SIGINT, signal.SIG_IGN); '
                                     'signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(120)'],
                                    env=env, start_new_session=True)
        clean = {k: v for k, v in env.items() if k != session.SESSION_TOKEN_ENV}
        dog = subprocess.Popen([sys.executable, session.__file__, '--watchdog', str(fake_session.pid), token],
                               env=clean, start_new_session=True)
        try:
            time.sleep(1.5)
            self.assertIsNone(plain.poll())   # session alive -> nothing touched / 세션이 살아 있으면 건드리지 않음
            self.assertEqual(set(session.session_processes(token)), {plain.pid, stubborn.pid})
            fake_session.send_signal(signal.SIGKILL)
            fake_session.wait()
            dog.wait(timeout=30)
            self.assertEqual(plain.wait(timeout=1), -signal.SIGINT)
            self.assertEqual(stubborn.wait(timeout=1), -signal.SIGKILL)
            self.assertEqual(session.session_processes(token), {})
        finally:
            for process in (fake_session, plain, stubborn, dog):
                if process.poll() is None:
                    process.kill()
                    process.wait()


if __name__ == '__main__':
    unittest.main()
