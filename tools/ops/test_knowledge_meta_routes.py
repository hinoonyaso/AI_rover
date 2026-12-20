"""API test of /api/knowledge/meta-sync and /meta-check on SQLite with a fake index (plan F).

한글: 가짜 색인과 SQLite로 메타 동기화·일치 검사 API를 시험한다.
"""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent / 'backend'))
import knowledge_routes  # noqa: E402


def point(pid, source, offset, body):
    return (pid, {'source': source, 'classification': '기록', 'modified': 1.0, 'offset': offset, 'text': body,
                  'sha256': 'f' * 64})


class MetaRoutes(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(knowledge_routes.router)
        app.state.ops_engine = create_engine('sqlite://', poolclass=StaticPool,
                                             connect_args={'check_same_thread': False})
        self.client = TestClient(app)
        self.store = Mock()
        self.store.points.return_value = ('knowledge_g1', [point('p1', 'a.md', 0, 'x'), point('p2', 'b.md', 0, 'y')])
        self.patch = patch.object(knowledge_routes, 'manager', return_value=self.store)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()

    def test_check_before_and_after_sync(self):
        before = self.client.get('/api/knowledge/meta-check').json()
        self.assertEqual((before['ok'], before['missing_in_db']), (False, 2))
        synced = self.client.post('/api/knowledge/meta-sync').json()
        self.assertEqual(synced, {'generation': 'knowledge_g1', 'documents': 2, 'chunks': 2})
        self.assertTrue(self.client.get('/api/knowledge/meta-check').json()['ok'])
        self.store.points.return_value = ('knowledge_g2', [point('p3', 'a.md', 0, 'x')])
        after = self.client.get('/api/knowledge/meta-check').json()
        self.assertEqual((after['ok'], after['missing_in_index'], after['missing_in_db']), (False, 2, 1))

    def test_no_index(self):
        self.store.points.return_value = (None, [])
        self.assertEqual(self.client.get('/api/knowledge/meta-check').status_code, 503)
        self.assertEqual(self.client.post('/api/knowledge/meta-sync').status_code, 503)


if __name__ == '__main__':
    unittest.main()
