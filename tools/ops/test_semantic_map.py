"""Semantic map loading, validation and name resolution (no ROS). / 의미 지도 검증·이름 해석 시험."""
import copy
from pathlib import Path
import sys
import tempfile
import unittest

import yaml

sys.path.insert(0, str(Path(__file__).parent / 'backend'))
import semantic_map as sm  # noqa: E402


class SemanticMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.map = sm.load()
        cls.raw = yaml.safe_load(sm.CONFIG.read_text())

    def broken(self, mutate, check_clearance=False):
        data = copy.deepcopy(self.raw)
        mutate(data)
        with tempfile.NamedTemporaryFile('w', suffix='.yaml', delete=False) as f:
            yaml.safe_dump(data, f, allow_unicode=True)
        with self.assertRaises(ValueError) as err:
            sm.load(f.name, check_clearance=check_clearance)
        return str(err.exception)

    def test_shipped_map_is_valid_with_clearance(self):
        ids = {p['id'] for p in self.map['places']}
        self.assertTrue({'start', 'gauge', 'valve', 'aisle', 'stack_light'} <= ids)
        self.assertTrue(all(p['clearance_m'] >= 0.40 for p in self.map['places']))

    def test_inspection_places_use_the_station_pose(self):
        stations = {s['id']: s for s in yaml.safe_load(sm.STATIONS.read_text())['stations']}
        for p in self.map['places']:
            if p['station']:
                self.assertEqual(p['pose'], stations[p['station']]['robot_pose'])

    def test_rejects_bad_places(self):
        self.assertIn('already used', self.broken(lambda d: d['places'][1]['aliases'].append('게이지')))
        self.assertIn('type', self.broken(lambda d: d['places'][0].update(type='desk')))
        self.assertIn('unknown inspection station', self.broken(lambda d: d['places'][3].update(station='nope')))
        self.assertIn('not both', self.broken(lambda d: d['places'][3].update(pose={'x': 1, 'y': 1, 'yaw': 0})))
        # A start point next to a wall fails the LiDAR clearance check (troubleshooting/065).
        msg = self.broken(lambda d: d['places'][0].update(pose={'x': 1.30, 'y': 0.0, 'yaw': 0.0}), check_clearance=True)
        self.assertIn('clearance', msg)

    def test_resolve_names_particles_and_aliases(self):
        cases = {'게이지 어디야?': 'gauge', '압력 게이지는 어디 있어': 'gauge', '압력계로': 'gauge',
                 '출발점으로 돌아가': 'start', '처음 위치': 'start', '볼밸브': 'valve', '통로에': 'aisle',
                 '스택 라이트': 'stack_light'}
        for question, pid in cases.items():
            self.assertEqual(sm.resolve(question, self.map)['place']['id'], pid, question)
        self.assertIsNone(sm.resolve('책상 어디야', self.map)['place'])
        self.assertEqual(sm.resolve('경광등이랑 밸브', self.map)['ambiguous'], ['stack_light', 'valve'])

    def test_describe_and_particle(self):
        self.assertEqual(sm.topic('게이지'), '게이지는')
        self.assertEqual(sm.topic('출발점'), '출발점은')
        self.assertIn('x 1.00, y 1.45', sm.describe(sm.resolve('게이지', self.map)['place']))



class VoicePlaceTests(unittest.TestCase):
    def test_where_questions_are_place_queries_not_motion(self):
        from voice_intent import classify
        for text in ('게이지 어디야', '출발점 어디 있어?', '밸브 위치 알려줘', '통로 위치는'):
            self.assertEqual(classify(text)['intent'], 'place_query', text)
        # Motion requests stay motion intents. / 이동 요청은 그대로 이동 의도.
        self.assertEqual(classify('출발점으로 돌아가')['intent'], 'return_home')
        self.assertEqual(classify('처음 위치로 복귀해')['intent'], 'return_home')

    def test_robot_voice_answers_from_the_semantic_map(self):
        from robot_voice import RobotVoice
        from places_routes import answer
        voice = RobotVoice(missions=lambda: None, status=lambda: {}, knowledge=lambda q: {}, transcribe=None,
                           places=answer, open_serial=lambda: None, speak=lambda t: None, beep=lambda: None)
        reply = voice.handle({'intent': 'place_query', 'command': '게이지 어디야'}) if hasattr(voice, 'handle') else None
        self.assertIsNotNone(reply)
        self.assertIn('x 1.00, y 1.45', reply)


if __name__ == '__main__':
    unittest.main()
