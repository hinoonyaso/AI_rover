"""Robot memory written by finished missions and answered from records only (no ROS).

한글: 끝난 임무가 쓰는 로봇 기억과, 기록으로만 하는 답을 시험한다(prd/semantic-map-memory.md M1·M2).
"""
from pathlib import Path
import sys
import tempfile
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).parent / 'backend'))
from mission_simulator import SimulationManager  # noqa: E402
import robot_memory  # noqa: E402
import semantic_map  # noqa: E402

GAUGE = {'station': 'gauge_a', 'type': 'gauge', 'state': 'abnormal', 'frames': 8, 'read_frames': 8,
         'value': 7.53, 'unit': 'bar', 'normal_range': [2.0, 4.0]}
AISLE = {'station': 'aisle_a', 'type': 'aisle', 'state': 'abnormal', 'frames': 8, 'read_frames': 8,
         'aisle': 'blocked', 'coverage': 0.95,
         'objects': [{'x': 0.72, 'y': 1.36, 'size_x': 0.15, 'size_y': 0.15, 'height': 0.05}]}
CLEAR = {**AISLE, 'state': 'normal', 'aisle': 'clear', 'objects': []}
DIAG = {'station': 'valve_a', 'type': 'valve', 'reason': 'insufficient_readings', 'frame_reasons': ['handle_not_found'],
        'colour': 120, 'depth': 0, 'tf_missing': 0}


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir='/tmp')
        self.m = SimulationManager(Path(self.tmp.name) / 'missions.db')
        self.map = semantic_map.load(check_clearance=False)

    def tearDown(self):
        self.m.close()
        self.tmp.cleanup()

    def finish(self, kind, outcome, reason, inspection=None, diagnostics=None, parameters=None):
        row, _ = self.m.create({'request_id': str(uuid4()), 'mode': 'gazebo', 'kind': kind,
                                'parameters': parameters or {}})
        row = self.m.start(row['id'])
        row = self.m.begin_gazebo(row['id'], row['version'])
        self.m.mark_gazebo_inspection(row['id'])
        return self.m.finish_gazebo(row['id'], outcome, reason, inspection=inspection, diagnostics=diagnostics)

    def ask(self, question):
        return robot_memory.answer(question, lambda s, k, st, n: self.m.memory(s, k, st, n), self.map)

    def test_finished_missions_write_memory(self):
        self.finish('inspect_gauge', 'succeeded', 'inspection_observed', inspection=GAUGE)
        self.finish('inspect_aisle', 'succeeded', 'inspection_observed', inspection=AISLE)
        self.finish('inspect_valve', 'failed', 'inspection_unconfirmed', diagnostics=DIAG)
        kinds = [(r['kind'], r['subject'], r['state']) for r in self.m.memory(limit=50)]
        for expected in (('inspection', 'gauge_a', 'abnormal'), ('inspection', 'aisle_a', 'abnormal'),
                         ('object', 'aisle_a', 'present'), ('failure', 'valve_a', 'failed'),
                         ('mission', 'inspect_gauge', 'succeeded')):
            self.assertIn(expected, kinds)
        obj = self.m.memory('aisle_a', 'object')[0]
        self.assertEqual((obj['x'], obj['y']), (0.72, 1.36))
        self.assertTrue(all(r['source'] == 'gazebo' for r in self.m.memory(limit=50)))

    def test_answers_come_from_records(self):
        self.assertIn('기록에 없습니다', self.ask('게이지 마지막 점검 결과 알려줘')['answer'])
        self.finish('inspect_gauge', 'succeeded', 'inspection_observed', inspection={**GAUGE, 'state': 'normal', 'value': 3.2})
        self.finish('inspect_gauge', 'succeeded', 'inspection_observed', inspection=GAUGE)
        latest = self.ask('게이지 마지막 점검 결과 알려줘')
        self.assertIn('7.53 bar 이상', latest['answer'])
        self.assertIn('Gazebo 시뮬레이션 기록', latest['answer'])
        self.assertEqual(len(latest['records']), 1)
        self.assertIn('2건', self.ask('게이지 점검 몇 번 했어')['answer'])
        self.assertIn('기록에 없습니다', self.ask('밸브 점검 결과는?')['answer'])

    def test_objects_and_failures(self):
        self.finish('inspect_aisle', 'succeeded', 'inspection_observed', inspection=AISLE)
        self.assertIn('높이 5 cm', self.ask('통로에 물체 있었어?')['answer'])
        # A later clear aisle check means no current object. / 나중 점검에서 비어 있으면 물체 없음.
        self.finish('inspect_aisle', 'succeeded', 'inspection_observed', inspection=CLEAR)
        latest_obj = self.ask('통로에 물체 있었어?')
        self.assertIn('높이 5 cm', latest_obj['answer'])       # objects are history, still reported with time
        self.finish('inspect_valve', 'failed', 'inspection_unconfirmed', diagnostics=DIAG)
        self.assertIn('insufficient_readings', self.ask('최근 실패한 점검은?')['answer'])

    def test_retention_limit(self):
        old = robot_memory.MAX_ROWS
        robot_memory.MAX_ROWS = 5
        try:
            for _ in range(4):
                self.finish('inspect_gauge', 'succeeded', 'inspection_observed', inspection=GAUGE)
            self.assertLessEqual(len(self.m.memory(limit=100)), 5)
        finally:
            robot_memory.MAX_ROWS = old


class QuestionSetTests(unittest.TestCase):
    """Fixed 20-question set (test plan M2): cited record kind/subject must match, no record -> no answer."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(dir='/tmp')
        cls.m = SimulationManager(Path(cls.tmp.name) / 'missions.db')
        cls.map = semantic_map.load(check_clearance=False)
        t = MemoryTests('test_retention_limit')
        t.m, t.map = cls.m, cls.map
        t.finish('inspect_gauge', 'succeeded', 'inspection_observed', inspection={**GAUGE, 'state': 'normal', 'value': 3.2})
        t.finish('inspect_gauge', 'succeeded', 'inspection_observed', inspection=GAUGE)
        t.finish('inspect_aisle', 'succeeded', 'inspection_observed', inspection=AISLE)
        t.finish('inspect_valve', 'failed', 'inspection_unconfirmed', diagnostics=DIAG)

    @classmethod
    def tearDownClass(cls):
        cls.m.close()
        cls.tmp.cleanup()

    def cited(self, question):
        result = robot_memory.answer(question, lambda s, k, st, n: self.m.memory(s, k, st, n), self.map)
        rows = {r['id']: r for r in self.m.memory(limit=100)}
        return result, [(rows[i]['kind'], rows[i]['subject']) for i in result['records']]

    def test_question_set(self):
        cases = [
            ('게이지 마지막 점검 결과 알려줘', ('inspection', 'gauge_a')),
            ('압력 게이지 값은?', ('inspection', 'gauge_a')),
            ('압력계 최근 결과', ('inspection', 'gauge_a')),
            ('게이지 이상 있었어?', ('inspection', 'gauge_a')),
            ('게이지 점검 몇 번 했어', ('inspection', 'gauge_a')),
            ('통로에 물체 있었어?', ('object', 'aisle_a')),
            ('안전통로 장애물 위치', ('object', 'aisle_a')),
            ('통로 막힌 곳 있어?', ('object', 'aisle_a')),
            ('안전통로 점검 결과', ('inspection', 'aisle_a')),
            ('통로 마지막 점검', ('inspection', 'aisle_a')),
            ('최근 실패한 점검은?', ('failure', None)),
            ('밸브 점검 실패 이유', ('failure', 'valve_a')),
            ('오류 난 임무 있어?', ('failure', None)),
            ('밸브 상태 어땠어?', None),            # no valve verdict recorded / 밸브 판정 기록 없음
            ('밸브 마지막 점검 결과', None),
            ('경광등 결과 알려줘', None),
            ('경광등 이상 있었어?', None),
            ('출발점 점검 결과', None),             # no station there / 점검 지점 아님
            ('게이지 실패 기록', None),             # gauge never failed / 게이지 실패 없음
            ('밸브 이상 몇 번이야', None),
        ]
        hits = 0
        for question, expected in cases:
            result, cited = self.cited(question)
            if expected is None:
                ok = not cited and '없습니다' in result['answer']
            else:
                ok = bool(cited) and all(k == expected[0] and (expected[1] is None or s == expected[1]) for k, s in cited)
            hits += ok
            if not ok:
                print('MISS', question, result['answer'], cited)
        self.assertGreaterEqual(hits / len(cases), 0.95)
        # No record -> never an invented value. / 기록이 없으면 값을 지어내지 않는다.
        none = [self.cited(q)[0]['answer'] for q, e in cases if e is None]
        self.assertTrue(all('bar' not in a and '열림' not in a for a in none))


class VoiceMemoryTests(unittest.TestCase):
    def test_memory_questions_route_to_memory(self):
        from voice_intent import classify
        for text in ('게이지 마지막 점검 결과 알려줘', '최근 실패한 점검은?', '통로에 물체 있었어?', '물체 어디 있었어?',
                     '밸브 상태 어땠어', '라이다 오류 언제 났어?', '카메라 에러 기록 보여줘', '최근 경보 있었어?'):
            self.assertEqual(classify(text)['intent'], 'memory_query', text)
        for text, intent in (('게이지 어디야', 'place_query'), ('임무 상태 알려줘', 'mission_status'),
                             ('라이다가 안 되면 어떻게 해?', 'knowledge'),
                             ('라이다 오류 원인이 뭐야?', 'knowledge'), ('출발점으로 돌아가', 'return_home')):
            self.assertEqual(classify(text)['intent'], intent, text)

    def test_robot_voice_answers_from_memory(self):
        from robot_voice import RobotVoice
        voice = RobotVoice(missions=lambda: None, status=lambda: {}, knowledge=lambda q: {}, transcribe=None,
                           memory=lambda q: {'answer': '압력 게이지 3.2 bar 정상'}, open_serial=lambda: None,
                           speak=lambda t: None, beep=lambda: None)
        self.assertIn('3.2 bar', voice.handle({'intent': 'memory_query', 'command': '게이지 결과'}))
        broken = RobotVoice(missions=lambda: None, status=lambda: {}, knowledge=lambda q: {}, transcribe=None,
                            memory=lambda q: 1 / 0, open_serial=lambda: None, speak=lambda t: None, beep=lambda: None)
        self.assertIn('읽지 못했습니다', broken.handle({'intent': 'memory_query', 'command': '게이지 결과'}))


if __name__ == '__main__':
    unittest.main()
