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


if __name__ == '__main__':
    unittest.main()
