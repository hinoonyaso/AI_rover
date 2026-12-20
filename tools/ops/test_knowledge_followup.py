"""Unit tests for knowledge_followup (no model). / 후속 질문 규칙 단위 시험(모델 없음)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parent / 'backend'))
from knowledge_followup import contextual_query, is_followup, topic_terms  # noqa: E402


class FollowupTests(unittest.TestCase):
    def test_topic_terms_strip_particles_and_question_words(self):
        self.assertEqual(topic_terms('라이다가 연결됐는데 Driver none이면 무엇을 확인해?'),
                         ['라이다', '연결됐는데', 'Driver', 'none'])
        self.assertEqual(topic_terms('그럼 그건 어떻게 확인해?'), [])

    def test_followup_detection(self):
        for q in ('그럼 그건 어떻게 확인해?', '왜 그래?', '재부팅하면?', '그 다음엔 뭐 해?', '이건 언제 생겼어?'):
            self.assertTrue(is_followup(q), q)
        for q in ('CH341 커널 모듈이 없어서 USB 라이다를 못 찾으면?', '카메라 내부 보정은 어떻게 해?'):
            self.assertFalse(is_followup(q), q)

    def test_contextual_query(self):
        prev = 'LiDAR ttyUSB 번호가 재부팅하면 바뀌는 이유는?'
        query, used = contextual_query('그럼 대책은?', prev)
        self.assertTrue(used)
        self.assertEqual(query, 'LiDAR ttyUSB 번호 재부팅하면 바뀌 그럼 대책은?')
        self.assertTrue(query.endswith('그럼 대책은?'))
        # A full new question ignores the previous one. / 새 질문은 이전 질문을 쓰지 않는다.
        self.assertEqual(contextual_query('카메라 내부 보정은 어떻게 해?', prev), ('카메라 내부 보정은 어떻게 해?', False))
        self.assertEqual(contextual_query('그럼 대책은?', None), ('그럼 대책은?', False))
        self.assertEqual(contextual_query('그럼 대책은?', '  '), ('그럼 대책은?', False))

    def test_carried_terms_are_bounded_and_not_repeated(self):
        prev = '알파 베타 감마 델타 엡실론 제타 에타 세타'
        query, used = contextual_query('그럼 알파는?', prev)
        self.assertTrue(used)
        self.assertEqual(query, '베타 감마 델타 엡실론 제타 에타 그럼 알파는?')


if __name__ == '__main__':
    unittest.main()
