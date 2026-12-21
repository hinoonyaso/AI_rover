"""Unit tests of fetch_action_servers (no ROS). Run: python3 tools/mission/test_fetch_action_servers.py"""
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_action_servers as F  # noqa: E402


class CommandTests(unittest.TestCase):
    def test_detect_sim(self):
        argv = F.skill_command('detect', 'red', python='py')
        self.assertEqual(argv[:4], ['py', '-u', str(F.PICK), 'red'])
        self.assertIn('--attach', argv)
        self.assertIn('--detect-only', argv)

    def test_pick_with_target_and_yaw(self):
        argv = F.skill_command('pick', 'blue', target=(0.21, -0.01, 0.015, 0.3), python='py')
        i = argv.index('--target')
        self.assertEqual(argv[i + 1:i + 4], ['0.2100', '-0.0100', '0.0150'])
        self.assertIn('--no-check', argv)
        self.assertEqual(argv[argv.index('--target-yaw') + 1], '0.3000')

    def test_pick_without_yaw(self):
        self.assertNotIn('--target-yaw', F.skill_command('pick', 'red', target=(0.2, 0, 0, None)))

    def test_place_default_and_param(self):
        argv = F.skill_command('place', 'green')
        i = argv.index('--place-at')
        self.assertEqual(argv[i + 1:i + 3], ['0.2200', '0.0000'])
        argv = F.skill_command('place', 'green', params={'place_at': [0.25, 0.05]})
        self.assertEqual(argv[argv.index('--place-at') + 1], '0.2500')

    def test_verify_and_place_stow_the_arm(self):
        self.assertIn('--stow', F.skill_command('verify', 'green'))
        self.assertIn('--stow', F.skill_command('place', 'green'))
        self.assertNotIn('--stow', F.skill_command('detect', 'green'))
        self.assertEqual(F.fail_reason('stow'), 'stow_failed')
        self.assertEqual(F.fail_reason('place check: cube still in the gripper (z 0.267 m)'), 'still_held')
        self.assertEqual(F.fail_reason('place check: cube 0.410 m from the place spot'), 'place_missed')
        self.assertEqual(F.fail_reason('carry check: cube not in the gripper'), 'dropped_in_transit')
        self.assertEqual(F.fail_reason('carry check: gz pose unavailable'), 'sim_pose_unavailable')

    def test_rejects(self):
        for args, code in ((('jump', 'red'), 'unknown_skill'), (('detect', 'pink'), 'unknown_colour'),
                           (('pick', 'red'), 'no_target')):
            with self.assertRaises(ValueError) as ctx:
                F.skill_command(*args)
            self.assertEqual(str(ctx.exception), code)

    def test_real_has_no_attach(self):
        argv = F.skill_command('verify', 'red', real=True)
        self.assertNotIn('--attach', argv)
        self.assertEqual(argv[argv.index('--gripper') + 1], 'real')

    def test_align(self):
        self.assertEqual(F.align_command('workstation', python='py')[3:],
                         ['--place', 'workstation', '--skip-nav', '--sim'])
        self.assertEqual(F.align_command('fetch_desk', places='/p.yaml', python='py')[-2:], ['--places', '/p.yaml'])


class ParseTests(unittest.TestCase):
    def test_detected(self):
        out = '  red cube at ...\nDETECTED {"frame": "base_footprint", "x": 0.21, "y": -0.01, "z": 0.015, "n": 10, "yaw": null}\n'
        ok, reason, det, details = F.parse_skill_output('detect', out, 0)
        self.assertTrue(ok)
        self.assertEqual(det['x'], 0.21)
        self.assertEqual(details['detected']['n'], 10)

    def test_fail_codes(self):
        cases = {'detect red (1 detections)': 'not_seen', 'IK grasp (err 9.0 mm, tilt 3 deg)': 'ik_failed',
                 'lift check: cube still on the floor at [0.2, 0.0] (5/9)': 'still_on_floor',
                 'down': 'motion_failed', 'look again': 'look_pose_failed',
                 'cube too close to the body: grasp target x 0.1 m < 0.21 m (move it back)': 'too_close'}
        for what, code in cases.items():
            ok, reason, _, details = F.parse_skill_output('pick', f'FAIL at: {what}; last move errors None\n', 1)
            self.assertFalse(ok)
            self.assertEqual(reason, code, what)
            self.assertEqual(details['fail_at'], what.split(';')[0])

    def test_crash_without_marker(self):
        ok, reason, _, details = F.parse_skill_output('place', 'Traceback ...\n', 1)
        self.assertEqual((ok, reason), (False, 'place_error'))
        self.assertIn('tail', details)

    def test_verify_ok(self):
        self.assertTrue(F.parse_skill_output('verify', 'VERIFIED red (not on the floor)\n', 0)[0])

    def test_align_parse(self):
        ok, reason, residual = F.parse_align_output(
            'TAG_ALIGN {"success": true, "reason": "", "residual": {"forward_m": 0.004}}\n', 0)
        self.assertEqual((ok, reason), (True, ''))
        self.assertIn('forward_m', residual)
        self.assertEqual(F.parse_align_output('TAG_ALIGN {"success": false, "reason": "TAG_NOT_SEEN"}\n', 1)[1],
                         'TAG_NOT_SEEN')
        self.assertEqual(F.parse_align_output('', 1)[1], 'ALIGN_ERROR')


class ChildTests(unittest.TestCase):
    def test_completes(self):
        rc, out, stopped, timed_out = F.run_child([sys.executable, '-c', 'print("PLACED red")'], lambda: False, 10)
        self.assertEqual((rc, stopped, timed_out), (0, False, False))
        self.assertIn('PLACED red', out)

    def test_stop_interrupts_quickly(self):
        t0 = time.monotonic()
        stop_at = t0 + 0.3
        rc, out, stopped, _ = F.run_child([sys.executable, '-c', 'import time; print("x", flush=True); time.sleep(30)'],
                                          lambda: time.monotonic() > stop_at, 60)
        self.assertTrue(stopped)
        self.assertLess(time.monotonic() - t0, 5.0)    # SIGINT ends a sleeping python child / SIGINT로 종료
        self.assertIn('x', out)

    def test_on_stop_runs_before_the_child_ends(self):
        order = []
        code = 'import signal, sys, time\nsignal.signal(signal.SIGINT, lambda *a: sys.exit(3))\ntime.sleep(30)'
        stop_at = time.monotonic() + 0.3
        rc, _, stopped, _ = F.run_child([sys.executable, '-c', code], lambda: time.monotonic() > stop_at, 60,
                                        on_stop=lambda: order.append('on_stop'))
        order.append(f'rc {rc}')
        self.assertTrue(stopped)
        self.assertEqual(order, ['on_stop', 'rc 3'])

    def test_sigint_ignored_falls_back_to_term(self):
        code = 'import signal, time; signal.signal(signal.SIGINT, signal.SIG_IGN); time.sleep(30)'
        t0 = time.monotonic()
        _, _, _, timed_out = F.run_child([sys.executable, '-c', code], lambda: False, 0.3)
        self.assertTrue(timed_out)
        self.assertLess(time.monotonic() - t0, 8.0)

    def test_large_output_does_not_block(self):
        rc, out, _, timed_out = F.run_child([sys.executable, '-c', 'print("y" * 200000)'], lambda: False, 10)
        self.assertEqual((rc, timed_out), (0, False))
        self.assertGreater(len(out), 200000)


if __name__ == '__main__':
    unittest.main()
