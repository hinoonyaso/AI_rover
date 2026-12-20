"""Knowledge index metadata in the ops DB: documents and document_chunks (checklist 21, plan F).

The vectors stay in Qdrant; these tables record which documents and chunks the active index generation holds, so
the DB can be queried and checked against Qdrant (sync after a rebuild, check any time). Plain SQL through
SQLAlchemy that runs on SQLite (tests), MySQL (operation) and PostgreSQL (planned, decision 3); only DDL differs.
Points are (point_id, payload) with the payload written by Knowledge.rebuild:
{source, classification, modified, offset, text, sha256 (of the whole document)}.

한글: 지식 색인 메타데이터(문서·청크 표). 벡터는 Qdrant에 두고, 활성 색인 세대가 가진 문서·청크를 DB에 기록해
조회와 일치 검사를 한다. SQLite·MySQL·PostgreSQL 공용 SQL이며 DDL만 다르다.
"""
import hashlib

from sqlalchemy import text


def _ddl(dialect):
    ts, now = ('TIMESTAMP', 'CURRENT_TIMESTAMP') if dialect == 'sqlite' else ('TIMESTAMP(3)', 'CURRENT_TIMESTAMP(3)')
    real = 'DOUBLE PRECISION' if dialect == 'postgresql' else 'DOUBLE'
    return [
        f'''CREATE TABLE IF NOT EXISTS documents (
            source VARCHAR(255) PRIMARY KEY, classification VARCHAR(32) NOT NULL, sha256 VARCHAR(64) NOT NULL,
            modified {real} NOT NULL, chunk_count INTEGER NOT NULL, generation VARCHAR(64) NOT NULL,
            synced_at {ts} NOT NULL DEFAULT {now})''',
        '''CREATE TABLE IF NOT EXISTS document_chunks (
            point_id VARCHAR(64) PRIMARY KEY, generation VARCHAR(64) NOT NULL, source VARCHAR(255) NOT NULL,
            chunk_offset INTEGER NOT NULL, text_sha256 VARCHAR(64) NOT NULL, length INTEGER NOT NULL)''',
    ]


def ensure_schema(engine):
    """Create the two tables if missing (non-destructive). / 없는 표만 만든다."""
    with engine.begin() as conn:
        for ddl in _ddl(engine.dialect.name):
            conn.execute(text(ddl))


def rows_from_points(points):
    """(documents rows, chunk rows) from Qdrant points. / Qdrant 점에서 문서·청크 행을 만든다."""
    docs, chunks = {}, []
    for point_id, p in points:
        doc = docs.setdefault(p['source'], {'source': p['source'], 'classification': p['classification'],
                                            'sha256': p['sha256'], 'modified': float(p['modified']), 'chunk_count': 0})
        doc['chunk_count'] += 1
        chunks.append({'point_id': str(point_id), 'source': p['source'], 'chunk_offset': int(p['offset']),
                       'text_sha256': hashlib.sha256(p['text'].encode()).hexdigest(), 'length': len(p['text'])})
    return sorted(docs.values(), key=lambda d: d['source']), chunks


def sync(engine, generation, points):
    """Replace the metadata with this generation in one transaction. / 한 트랜잭션으로 이 세대의 메타데이터로 바꾼다."""
    docs, chunks = rows_from_points(points)
    with engine.begin() as conn:
        conn.execute(text('DELETE FROM document_chunks'))
        conn.execute(text('DELETE FROM documents'))
        if docs:
            conn.execute(text('INSERT INTO documents (source, classification, sha256, modified, chunk_count, generation) '
                              'VALUES (:source, :classification, :sha256, :modified, :chunk_count, :g)'),
                         [{**d, 'g': generation} for d in docs])
        if chunks:
            conn.execute(text('INSERT INTO document_chunks (point_id, generation, source, chunk_offset, text_sha256, '
                              'length) VALUES (:point_id, :g, :source, :chunk_offset, :text_sha256, :length)'),
                         [{**c, 'g': generation} for c in chunks])
    return {'documents': len(docs), 'chunks': len(chunks)}


def check(engine, generation, points):
    """Compare the DB with the index. Returns counts and up to 20 example ids per difference.

    한글: DB와 색인을 비교한다. 차이별 개수와 예시(최대 20개)를 돌려준다.
    """
    docs, chunks = rows_from_points(points)
    with engine.connect() as conn:
        db_chunks = {r['point_id']: dict(r) for r in conn.execute(text(
            'SELECT point_id, generation, source, chunk_offset, text_sha256, length FROM document_chunks')).mappings()}
        db_docs = {r['source']: dict(r) for r in conn.execute(text(
            'SELECT source, sha256, chunk_count, generation FROM documents')).mappings()}
    index_chunks = {c['point_id']: c for c in chunks}
    missing_db = sorted(set(index_chunks) - set(db_chunks))
    missing_index = sorted(set(db_chunks) - set(index_chunks))
    changed = sorted(i for i in set(index_chunks) & set(db_chunks)
                     if any(index_chunks[i][k] != db_chunks[i][k] for k in ('source', 'chunk_offset', 'text_sha256',
                                                                            'length')))
    doc_diff = sorted(d['source'] for d in docs
                      if d['source'] not in db_docs or db_docs[d['source']]['sha256'] != d['sha256']
                      or db_docs[d['source']]['chunk_count'] != d['chunk_count'])
    doc_diff += sorted(set(db_docs) - {d['source'] for d in docs})
    generations = {r['generation'] for r in db_chunks.values()} | {r['generation'] for r in db_docs.values()}
    ok = not (missing_db or missing_index or changed or doc_diff) and generations <= {generation}
    return {'ok': ok, 'generation': generation, 'db_generations': sorted(generations),
            'index_chunks': len(index_chunks), 'db_chunks': len(db_chunks),
            'missing_in_db': len(missing_db), 'missing_in_index': len(missing_index), 'changed': len(changed),
            'document_differences': len(doc_diff),
            'examples': {'missing_in_db': missing_db[:20], 'missing_in_index': missing_index[:20],
                         'changed': changed[:20], 'documents': doc_diff[:20]}}
