"""Verify isolated knowledge indexing and failure recovery. / 격리 색인 및 실패 복구를 검증한다."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / 'backend'))
import knowledge


class Embedder:
    """Small deterministic test encoder. / 결정적인 시험용 임베딩 인코더."""
    def embed(self, texts, **kwargs):
        import numpy as np
        for text in texts:
            v = np.zeros(384, dtype='float32'); v[0] = 1
            yield v
    def query_embed(self, text):
        return self.embed([text])


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / 'safe.md').write_text('라이다 센서 연결 점검')
        (self.root / '.env').write_text('SECRET=do-not-index')
        (self.root / 'link.md').symlink_to(self.root / '.env')
        self.sources = patch.dict(knowledge.SOURCES, {'safe.md': '시험', 'link.md': '시험'}, clear=True)
        self.sources.start()
        self.db = knowledge.Knowledge(self.root / 'data', self.root, Embedder())

    def tearDown(self):
        self.db.client.close(); self.sources.stop(); self.tmp.cleanup()

    def test_index_search_and_exclude_links(self):
        self.db.rebuild()
        self.assertEqual(self.db.status()['chunks'], 1)
        self.assertEqual(self.db.search('라이다')[0]['source'], 'safe.md')
        self.assertNotIn('SECRET', str(self.db.browse()))

    def test_concurrent_searches_queue_but_rebuild_still_blocks(self):
        """Searches wait briefly for each other; a held lock past the wait still fails (offline plan 2 V)."""
        import threading
        self.db.rebuild()
        results, errors = [], []

        def worker():
            for _ in range(5):
                try:
                    results.append(self.db.search('라이다')[0]['source'])
                except RuntimeError as exc:
                    errors.append(str(exc))
        threads = [threading.Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual((len(results), errors), (20, []))
        self.db.lock.acquire()   # e.g. a rebuild in progress / 재색인 중과 같은 상태
        try:
            with patch.object(knowledge, 'SEARCH_WAIT_S', 0.2), self.assertRaises(RuntimeError):
                self.db.search('라이다')
        finally:
            self.db.lock.release()

    def test_failed_rebuild_preserves_active_generation(self):
        self.db.rebuild(); original = self.db.active()
        with patch.object(self.db, 'documents', side_effect=ValueError('failure')):
            with self.assertRaises(ValueError): self.db.rebuild()
        self.assertEqual(self.db.active(), original)
        self.assertEqual(len(self.db.search('라이다')), 1)
        self.assertEqual(self.db.status()['error'], 'failure')

    def test_no_evidence_answer(self):
        self.assertIn('근거를 찾지 못', self.db.answer('질문', []))

    def test_neighbor_context_uses_indexed_revision(self):
        original = '시작내용' + '가' * 310 + '라이다수신문제 ' + '나' * 310 + '필요한인접근거' + '다' * 310
        (self.root / 'safe.md').write_text(original)
        self.db.rebuild()
        (self.root / 'safe.md').write_text('색인후비공개변경')
        results = self.db.search('라이다수신문제')
        self.assertTrue(results)
        self.assertIn('필요한인접근거', results[0]['text'])
        self.assertNotIn('색인후비공개변경', results[0]['text'])

    def test_additional_passage_is_same_revision_and_reaches_prompt(self):
        from types import SimpleNamespace
        self.db.rebuild()
        def item(offset, digest, text, score):
            return SimpleNamespace(score=score, payload={'source':'safe.md', 'classification':'시험',
                'modified':0, 'offset':offset, 'text':text, 'sha256':digest})
        primary = item(0, 'revision-a', '라이다 센서 연결 기본 확인', 0.9)
        secondary = item(1280, 'revision-a', '라이다 센서 다른 위치의 추가 근거', 0.8)
        old = item(2560, 'revision-b', '라이다 센서 오래된 비공개 내용', 0.9)
        with patch.object(self.db.client, 'query_points', return_value=SimpleNamespace(points=[primary, secondary, old])):
            rows = self.db.search('라이다 센서')
        self.assertEqual(rows[0]['additional_offset'], 1280)
        self.assertIn('추가 근거', rows[0]['text'])
        self.assertIn('추가 근거', knowledge.prompt_excerpt(rows[0]))
        self.assertNotIn('오래된 비공개', rows[0]['text'])

    def test_semantic_only_unrelated_results_are_not_presented_as_evidence(self):
        self.db.rebuild()
        # The test embedder returns identical vectors for any text.
        # 한글: 시험 임베더는 모든 입력에 같은 벡터를 반환한다.
        self.assertEqual(self.db.search('바코드 프린터 모델명'), [])

    def test_current_readings_are_not_answered_from_documents(self):
        self.db.rebuild()
        for question in ('현재 배터리 전압은?', '지금 로봇 위치는?', '지금 로봇의 LiDAR 데이터는 몇 Hz야?', '방금 로봇이 어디로 움직였어?', '현재 로봇의 충전량은 얼마야?', 'What is the current lidar frequency?', 'battery voltage now?'):
            self.assertEqual(self.db.search(question), [])
            self.assertIn('실시간 상태', self.db.answer(question, []))

    def test_default_answer_quotes_only_indexed_text(self):
        self.db.rebuild()
        results = self.db.search('라이다')
        answer = self.db.answer('라이다', results)
        self.assertIn(results[0]['text'], answer)
        self.assertIn(results[0]['source'], answer)

if __name__ == '__main__': unittest.main()

class KnowledgeApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_access_and_search(self):
        import httpx
        from fastapi import FastAPI
        from access_control import access_guard
        import knowledge_routes
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        (root / 'safe.md').write_text('라이다 수신을 확인하세요')
        with patch.dict(knowledge.SOURCES, {'safe.md': '시험'}, clear=True):
            db = knowledge.Knowledge(root / 'data', root, Embedder())
            db.rebuild()
            app = FastAPI(); app.middleware('http')(access_guard); app.include_router(knowledge_routes.router)
            with patch.object(knowledge_routes, '_instance', db), patch('access_control.request_allowed', return_value=True), patch('access_control.same_origin', return_value=True):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                    with patch('access_control.session_role', return_value=None):
                        self.assertEqual((await client.get('/api/knowledge/status')).status_code, 401)
                    with patch('access_control.session_role', return_value='viewer'):
                        self.assertEqual((await client.post('/api/knowledge/rebuild')).status_code, 403)
                        self.assertEqual((await client.post('/api/knowledge/backup')).status_code, 403)
                        response = await client.get('/api/knowledge/search', params={'q': '라이다'})
                        self.assertEqual(response.status_code, 200)
                        self.assertEqual(response.json()['results'][0]['source'], 'safe.md')
                        answer = await client.get('/api/knowledge/answer', params={'q': '라이다'})
                        self.assertEqual(answer.json()['mode'], 'evidence')
                        self.assertIn('라이다 수신을 확인하세요', answer.json()['answer'])
                        invalid = await client.get('/api/knowledge/answer', params={'q': '라이다', 'mode': 'invalid'})
                        self.assertEqual(invalid.status_code, 422)
                    with patch('access_control.session_role', return_value='operator'), patch.object(knowledge_routes, 'BACKUP_DIR', root / 'backups'):
                        saved = await client.post('/api/knowledge/backup')
                        self.assertEqual(saved.status_code, 200)
                        self.assertEqual(saved.json()['points'], 1)
                        self.assertTrue((root / 'backups' / saved.json()['backup']).is_file())
            db.client.close()
        tmp.cleanup()

class KnowledgeArchiveTests(KnowledgeTests):
    def test_archive_roundtrip_and_corruption(self):
        import json
        from knowledge_archive import export_index, restore_index
        self.db.rebuild()
        archive = self.root / 'backup.json'
        original = self.db.search('라이다')
        self.assertEqual(export_index(self.db, archive)['points'], 1)
        with self.assertRaises(FileExistsError):
            export_index(self.db, archive)
        target = self.root / 'restored'
        restore_index(archive, target)
        clone = knowledge.Knowledge(target, self.root, Embedder())
        try:
            self.assertEqual(clone.status()['chunks'], 1)
            self.assertEqual(clone.search('라이다')[0]['text'], original[0]['text'])
        finally:
            clone.client.close()
        with self.assertRaises(FileExistsError):
            restore_index(archive, target)
        data = json.loads(archive.read_text())
        data['data']['points'][0]['payload']['text'] = 'tampered'
        archive.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, '무결성'):
            restore_index(archive, self.root / 'bad')
        self.assertFalse((self.root / 'bad').exists())
