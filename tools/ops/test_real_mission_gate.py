"""V2 real-robot voice gate refusal tests (L0, no robot, nothing moves).

prd/voice-mission-control-test-plan.md "V2 게이트": with any gate unmet the request is refused and
nothing executes; a full pass only reaches a button-only confirmation, which also executes nothing
(the real execution path is a later approved step).
한글: V2 실기 게이트 거부 시험. 게이트 하나라도 미충족이면 거부·실행 0회, 전부 통과해도 버튼 확인 뒤 실행 0회.
"""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parent / 'backend'))
import real_mission_gate as gate  # noqa: E402
from robot_voice import RobotVoice  # noqa: E402
from test_robot_voice import FakeMissions  # noqa: E402

NOW = 1000.0


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def ready_status():
    joints = {name: {'position_rad': value, 'fresh': True} for name, value in gate.HOME_POSE_RAD.items()}
    return {'timestamp': NOW - 0.5, 'battery_voltage': 12.1,
            'streams': {'imu': {'age_seconds': 0.1}, 'scan': {'age_seconds': 0.2},
                        'depth_obstacles': {'age_seconds': 0.3}},
            'arm': {'joints': joints}}


def passing(**override):
    clock = Clock()
    switch = gate.ArmSwitch(clock=clock)
    switch.arm()
    kwargs = dict(switch=switch, status=ready_status(), missions=[], collision_monitor_active=lambda: True,
                  clearance=lambda x, y: 0.8, points={'저장된 출발점': (1.3, 0.4)}, issues=[], now=NOW)
    kwargs.update(override)
    return kwargs


def gates(result):
    return sorted({f['gate'] for f in result['failures']})


class GateTest(unittest.TestCase):
    def test_all_pass(self):
        result = gate.evaluate('return_to_start', **passing())
        self.assertEqual(result, {'ok': True, 'failures': []})

    def test_arm_switch_off_and_expiry(self):
        kw = passing()
        kw['switch'].disarm()
        self.assertEqual(gates(gate.evaluate('return_to_start', **kw)), ['arm'])
        clock = Clock()
        switch = gate.ArmSwitch(seconds=600, clock=clock)
        switch.arm()
        clock.t = 599.0
        self.assertTrue(switch.state()['armed'])
        clock.t = 600.5   # 10분 지나면 자동으로 꺼짐 / expires after 10 min
        self.assertEqual(gates(gate.evaluate('return_to_start', **passing(switch=switch))), ['arm'])
        clock.t = 0.0     # 시계를 되돌려도 다시 켜지지 않음 / stays off
        self.assertFalse(switch.state()['armed'])

    def test_ready_each_reason(self):
        cases = []
        s = ready_status()
        s['battery_voltage'] = 10.0
        cases.append(s)
        s = ready_status()
        del s['battery_voltage']
        cases.append(s)
        for stream in ('imu', 'scan', 'depth_obstacles'):
            s = ready_status()
            s['streams'][stream]['age_seconds'] = 2.5
            cases.append(s)
            s = ready_status()
            del s['streams'][stream]
            cases.append(s)
        s = ready_status()
        s['timestamp'] = NOW - 30
        cases.append(s)
        s = ready_status()
        s['arm']['joints']['joint2']['position_rad'] = -1.2   # 팔이 홈 자세가 아님 / not home
        cases.append(s)
        s = ready_status()
        s['arm']['joints']['joint3']['fresh'] = False
        cases.append(s)
        cases.append(None)
        for status in cases:
            result = gate.evaluate('return_to_start', **passing(status=status))
            self.assertEqual(gates(result), ['ready'], status)
        for cm in (lambda: False, lambda: 1 / 0):     # 비활성·조회 실패 / inactive or query error
            self.assertEqual(gates(gate.evaluate('return_to_start', **passing(collision_monitor_active=cm))),
                             ['ready'])
        for missions in (None, [{'state': 'running'}], [{'state': 'queued'}]):
            self.assertEqual(gates(gate.evaluate('return_to_start', **passing(missions=missions))), ['ready'])
        self.assertTrue(gate.evaluate('return_to_start', **passing(missions=[{'state': 'succeeded'}]))['ok'])

    def test_clearance(self):
        for kw in (dict(clearance=lambda x, y: 0.33), dict(clearance=lambda x, y: float('nan')),
                   dict(clearance=lambda x, y: 1 / 0), dict(points={}), dict(points={'저장된 출발점': None})):
            self.assertEqual(gates(gate.evaluate('return_to_start', **passing(**kw))), ['clearance'], kw)
        self.assertTrue(gate.evaluate('return_to_start', **passing(clearance=lambda x, y: 0.40))['ok'])
        self.assertTrue(gate.evaluate('return_to_start', **passing(clearance=lambda x, y: float('inf')))['ok'])

    def test_safety_issues(self):
        issue = {'id': '061', 'open': True, 'blocks': ['return_to_start'], 'title': 't'}
        self.assertEqual(gates(gate.evaluate('return_to_start', **passing(issues=[issue]))), ['safety_issue'])
        self.assertTrue(gate.evaluate('other_kind', **passing(issues=[issue]))['ok'])
        self.assertTrue(gate.evaluate('return_to_start', **passing(issues=[dict(issue, open=False)]))['ok'])
        star = {'id': 'x', 'open': True, 'blocks': ['*']}
        self.assertEqual(gates(gate.evaluate('anything', **passing(issues=[star]))), ['safety_issue'])

    def test_issue_file(self):
        # 저장소의 목록은 지금 061·056으로 실기 복귀를 막는다 / the committed list blocks real return now
        ids = {i['id'] for i in gate.load_issues() if i['open'] and 'return_to_start' in i['blocks']}
        self.assertEqual(ids, {'061', '056'})
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / 'x.json'
            bad.write_text('{not json')
            issues = gate.load_issues(bad)
            self.assertEqual(issues[0]['blocks'], ['*'])                     # 못 읽으면 전부 막음
            self.assertEqual(gate.load_issues(Path(d) / 'missing.json')[0]['blocks'], ['*'])
            bad.write_text(json.dumps({'issues': {}}))
            self.assertEqual(gate.load_issues(bad)[0]['blocks'], ['*'])

    def test_all_failures_reported_and_spoken(self):
        kw = passing(status=None, clearance=lambda x, y: 0.1, issues=[{'id': '061', 'blocks': ['*']}])
        kw['switch'].disarm()
        result = gate.evaluate('return_to_start', **kw)
        self.assertEqual(gates(result), ['arm', 'clearance', 'ready', 'safety_issue'])
        text = gate.spoken_refusal(result)
        self.assertTrue(text.startswith('실기 임무를 시작할 수 없습니다.'))
        self.assertIn('외', text)


class VoiceGateTest(unittest.TestCase):
    def make(self, result, armed=True):
        missions = FakeMissions()
        clock = Clock()
        switch = gate.ArmSwitch(clock=clock)
        if armed:
            switch.arm()
        calls = []

        def real_gate(kind):
            calls.append(kind)
            return result() if callable(result) else result
        voice = RobotVoice(missions=lambda: missions, status=lambda: {}, knowledge=lambda q: [],
                           transcribe=lambda w: '', speak=lambda t: None, beep=lambda: None,
                           real_switch=switch, real_gate=real_gate)
        return voice, missions, calls, switch

    def test_refused_gate_sets_no_pending_and_executes_nothing(self):
        refused = {'ok': False, 'failures': [{'gate': 'safety_issue', 'reason': '미해결 안전 이슈 061: t'}]}
        voice, missions, calls, _ = self.make(refused)
        reply = voice.handle({'intent': 'return_home'})
        self.assertIn('061', reply)
        self.assertEqual(calls, ['return_to_start'])
        self.assertIsNone(voice.snapshot()['pending'])
        self.assertEqual(voice.confirm(source='button'), '확인할 요청이 없습니다.')
        self.assertEqual(missions.calls, [])

    def test_gate_error_refuses(self):
        voice, missions, _, _ = self.make(lambda: 1 / 0)
        self.assertIn('거부', voice.handle({'intent': 'return_home'}))
        self.assertIsNone(voice.snapshot()['pending'])
        voice2 = RobotVoice(missions=lambda: missions, status=lambda: {}, knowledge=lambda q: [],
                            transcribe=lambda w: '', real_switch=gate.ArmSwitch(), real_gate=None)
        voice2.real_switch.arm()
        self.assertIn('거부', voice2.handle({'intent': 'return_home'}))
        self.assertEqual(missions.calls, [])

    def test_pass_is_button_only_and_executes_nothing(self):
        state = {'ok': True, 'failures': []}
        voice, missions, calls, _ = self.make(lambda: state)
        self.assertIn('확인 버튼', voice.handle({'intent': 'return_home'}))
        self.assertTrue(voice.snapshot()['pending']['button_only'])
        # 음성 확인은 거부하고 요청은 남긴다 / voice confirmation refused, request kept
        self.assertIn('음성으로 확인할 수 없습니다', voice.handle({'intent': 'confirm'}))
        self.assertIsNotNone(voice.snapshot()['pending'])
        # 버튼 확인: 게이트를 다시 검사하고, 통과해도 실행하지 않음 / re-check, still no execution
        reply = voice.confirm(source='button')
        self.assertIn('실행하지 않았습니다', reply)
        self.assertEqual(calls, ['return_to_start', 'return_to_start'])
        self.assertEqual(missions.calls, [])
        self.assertIsNone(voice.snapshot()['pending'])

    def test_recheck_at_confirm_refuses(self):
        results = [{'ok': True, 'failures': []},
                   {'ok': False, 'failures': [{'gate': 'arm', 'reason': '실기 허용 스위치가 꺼져 있음'}]}]
        voice, missions, _, _ = self.make(lambda: results.pop(0))
        voice.handle({'intent': 'return_home'})
        self.assertIn('스위치', voice.confirm(source='button'))
        self.assertEqual(missions.calls, [])

    def test_disarmed_keeps_gazebo_path(self):
        voice, missions, calls, _ = self.make({'ok': True, 'failures': []}, armed=False)
        reply = voice.handle({'intent': 'return_home'})
        self.assertIn('Gazebo', reply)
        self.assertEqual(calls, [])
        self.assertFalse(voice.snapshot()['pending'].get('button_only', False))
        # Gazebo 대기 요청은 음성 확인 그대로 / Gazebo request still confirmable by voice
        voice.handle({'intent': 'confirm'})
        self.assertEqual(missions.calls[0], ('create', 'gazebo', 'return_to_start'))


if __name__ == '__main__':
    unittest.main()
