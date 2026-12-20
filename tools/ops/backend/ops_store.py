"""Operations data store: alerts, locations, detections and event search (prd/ops-data-completion.md P1-P5).

Works on MySQL (operation), SQLite (tests) and PostgreSQL (compatibility, plan F) through SQLAlchemy; only the DDL
and the new-row id differ. No ROS here.
한글: 운영 데이터 저장소 — 경보·장소·검출 테이블과 이벤트 검색. MySQL(운영)과 SQLite(시험) 공용, DDL만 다르다.
"""
import hashlib
import json
import re

from sqlalchemy import text

ALERT_LEVELS = {'WARN': 'warning', 'ERROR': 'error'}
SEVERITY_RANK = {'info': 0, 'warning': 1, 'error': 2}
MAX_LIMIT = 200


def _ddl(dialect):
    if dialect == 'sqlite':
        pk, ts, now = 'INTEGER PRIMARY KEY AUTOINCREMENT', 'TIMESTAMP', 'CURRENT_TIMESTAMP'
    elif dialect == 'postgresql':   # plan F decision 3 (not in operation yet) / PostgreSQL 호환(운영 전환 전)
        pk, ts, now = 'BIGSERIAL PRIMARY KEY', 'TIMESTAMP(3)', 'CURRENT_TIMESTAMP(3)'
    else:
        pk, ts, now = 'BIGINT AUTO_INCREMENT PRIMARY KEY', 'TIMESTAMP(3)', 'CURRENT_TIMESTAMP(3)'
    real = 'DOUBLE PRECISION' if dialect == 'postgresql' else 'DOUBLE'   # PostgreSQL has no DOUBLE / DOUBLE 없음
    return [
        f'''CREATE TABLE IF NOT EXISTS alerts (
            id {pk}, raised_at {ts} NOT NULL DEFAULT {now}, updated_at {ts} NULL, cleared_at {ts} NULL,
            name VARCHAR(128) NOT NULL, severity VARCHAR(16) NOT NULL, message TEXT NOT NULL,
            acknowledged_by VARCHAR(64) NULL, acknowledged_at {ts} NULL)''',
        f'''CREATE TABLE IF NOT EXISTS locations (
            name VARCHAR(64) PRIMARY KEY, x {real} NOT NULL, y {real} NOT NULL, yaw {real} NOT NULL,
            type VARCHAR(32) NOT NULL, description TEXT NOT NULL, source_hash VARCHAR(64) NOT NULL,
            synced_at {ts} NOT NULL DEFAULT {now})''',
        f'''CREATE TABLE IF NOT EXISTS detections (
            id {pk}, recorded_at {ts} NOT NULL DEFAULT {now}, source VARCHAR(32) NOT NULL,
            label VARCHAR(64) NOT NULL, count INTEGER NOT NULL, max_score {real} NOT NULL,
            mission_id VARCHAR(64) NULL)''',
    ]


def ensure_schema(engine):
    """Create the three tables if missing (non-destructive). / 없는 테이블만 만든다."""
    with engine.begin() as conn:
        for ddl in _ddl(engine.dialect.name):
            conn.execute(text(ddl))


def _now_sql(engine):
    return 'CURRENT_TIMESTAMP' if engine.dialect.name == 'sqlite' else 'CURRENT_TIMESTAMP(3)'


# ---- P1 alerts / 경보 ----

def apply_transitions(engine, transitions):
    """Open, escalate or clear alerts from [(name, level, message)] level changes. Returns ids touched.

    WARN/ERROR: open a new alert for the name, or update the open one (severity only goes up, message follows).
    Any other level (OK, STALE, ...): clear the open alert. One open alert per name at a time.
    한글: WARN/ERROR면 이름별로 열린 경보를 새로 열거나 갱신(심각도는 올라가기만), 그 밖의 수준이면 닫는다.
    """
    touched = []
    now = _now_sql(engine)
    with engine.begin() as conn:
        for name, level, message in transitions:
            row = conn.execute(text('SELECT id, severity FROM alerts WHERE name = :n AND cleared_at IS NULL '
                                    'ORDER BY id DESC LIMIT 1'), {'n': name}).mappings().first()
            if level in ALERT_LEVELS:
                severity = ALERT_LEVELS[level]
                if row is None:
                    # PostgreSQL drivers have no lastrowid: ask for the id. / PostgreSQL은 lastrowid가 없어 RETURNING
                    pg = engine.dialect.name == 'postgresql'
                    res = conn.execute(text('INSERT INTO alerts (name, severity, message) VALUES (:n, :s, :m)'
                                            + (' RETURNING id' if pg else '')),
                                       {'n': name, 's': severity, 'm': message})
                    touched.append(res.scalar() if pg else res.lastrowid)
                else:
                    if SEVERITY_RANK[severity] < SEVERITY_RANK.get(row['severity'], 0):
                        severity = row['severity']
                    conn.execute(text(f'UPDATE alerts SET severity = :s, message = :m, updated_at = {now} '
                                      'WHERE id = :i'), {'s': severity, 'm': message, 'i': row['id']})
                    touched.append(row['id'])
            elif row is not None:
                conn.execute(text(f'UPDATE alerts SET cleared_at = {now}, updated_at = {now} WHERE id = :i'),
                             {'i': row['id']})
                touched.append(row['id'])
    return touched


def list_alerts(engine, open_only=False, limit=50, before_id=None):
    """Newest first; open_only = not cleared. Returns (rows, next_before_id). / 최근 경보(커서)."""
    limit = max(1, min(int(limit), MAX_LIMIT))
    where, params = [], {'l': limit + 1}
    if open_only:
        where.append('cleared_at IS NULL')
    if before_id is not None:
        where.append('id < :b')
        params['b'] = int(before_id)
    sql = ('SELECT id, raised_at, updated_at, cleared_at, name, severity, message, acknowledged_by, '
           'acknowledged_at FROM alerts' + (' WHERE ' + ' AND '.join(where) if where else '') +
           ' ORDER BY id DESC LIMIT :l')
    with engine.connect() as conn:
        rows = [dict(r) for r in conn.execute(text(sql), params).mappings()]
    nxt = rows[limit - 1]['id'] if len(rows) > limit else None
    return rows[:limit], nxt


def acknowledge(engine, alert_id, user):
    """Mark an alert acknowledged once; False if missing or already acknowledged. / 경보 확인."""
    with engine.begin() as conn:
        res = conn.execute(text(f'UPDATE alerts SET acknowledged_by = :u, acknowledged_at = {_now_sql(engine)} '
                                'WHERE id = :i AND acknowledged_by IS NULL'), {'u': str(user)[:64], 'i': int(alert_id)})
        return res.rowcount == 1


# ---- P2/P3 event history search / 이벤트 이력 검색 ----

_PARTICLES = re.compile(r'(은|는|이|가|을|를|에|에서|의|로|으로|도|만|좀|요|야|줘|했어|있어|났어|났었어)$')


def keywords(question):
    """Search words of a question: Korean particles stripped, short and stop words dropped. / 검색어 뽑기."""
    stop = {'언제', '뭐', '무슨', '어떤', '알려', '알려줘', '보여', '보여줘', '최근', '마지막', '있었어', '오류', '에러',
            '경보', '이벤트', '기록', '오늘', '어제', '이번', '주',
            # symptom words: the event text says ERROR/WARN, not these / 증상 낱말은 이벤트 문구에 없다
            '고장', '문제', '이상', '실패', '상태', '경고', '알람', '났어', '생겼어', '어때', '때'}
    out = []
    for w in re.findall(r'[0-9A-Za-z가-힣_/.-]+', question.lower()):
        w = _PARTICLES.sub('', w)
        if len(w) >= 2 and w not in stop:
            out.append(w)
    return out


# Korean words -> words used in event messages / 한국어 낱말 → 이벤트 문구의 낱말
SYNONYMS = {'라이다': 'lidar', '라이더': 'lidar', '카메라': 'camera', '배터리': 'battery', '진단': 'diagnostics',
            '임무': 'mission', '대시보드': 'dashboard', '젯슨': 'jetson', '메모리': 'ram', '온도': 'temp',
            '내비': 'nav2', '네비': 'nav2', '주행': 'nav2', '녹화': 'rosbag', '스냅샷': 'snapshot', 'imu': 'imu'}


def expand(words):
    return [SYNONYMS.get(w, w) for w in words]


def search_events(engine, q='', severity=None, source=None, since=None, until=None, limit=50, before_id=None,
                  any_word=False):
    """robot_events filtered by words (all must match, case-insensitive), severity, source, time; newest first.

    since/until are 'YYYY-MM-DD[ HH:MM[:SS]]' strings. Returns (rows, next_before_id).
    한글: 검색어(모두 포함)·심각도·출처·기간으로 robot_events를 찾는다. 최근 것부터, 커서 페이지.
    """
    limit = max(1, min(int(limit), MAX_LIMIT))
    where, params = [], {'l': limit + 1}
    # all words must match, or any one with any_word (the memory fallback). / 모두 일치, any_word면 하나라도
    words = []
    for i, w in enumerate(expand(keywords(q)) if q else []):
        words.append(f'LOWER(message) LIKE :w{i}')
        params[f'w{i}'] = f'%{w}%'
    if words:
        where.append('(' + (' OR ' if any_word else ' AND ').join(words) + ')')
    if severity:
        where.append('severity = :sev')
        params['sev'] = severity
    if source:
        where.append('source = :src')
        params['src'] = source
    if since:
        where.append('recorded_at >= :since')
        params['since'] = since
    if until:
        where.append('recorded_at < :until')
        params['until'] = until
    if before_id is not None:
        where.append('id < :b')
        params['b'] = int(before_id)
    sql = ('SELECT id, recorded_at, severity, source, message FROM robot_events' +
           (' WHERE ' + ' AND '.join(where) if where else '') + ' ORDER BY id DESC LIMIT :l')
    with engine.connect() as conn:
        rows = [dict(r) for r in conn.execute(text(sql), params).mappings()]
    nxt = rows[limit - 1]['id'] if len(rows) > limit else None
    return rows[:limit], nxt


# ---- P4 locations / 장소 ----

def places_hash(places):
    return hashlib.sha256(json.dumps(places, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def sync_locations(engine, places):
    """Mirror the semantic map (list of dicts name, x, y, yaw, type, description) into `locations`.

    Skips the write when the source hash is unchanged; removes names no longer in the map. Returns True if written.
    한글: semantic_map.yaml(원본)을 locations 테이블로 맞춘다. 해시가 같으면 쓰지 않는다.
    """
    digest = places_hash(places)
    with engine.begin() as conn:
        cur = {r[0] for r in conn.execute(text('SELECT DISTINCT source_hash FROM locations'))}
        if cur == {digest}:
            return False
        conn.execute(text('DELETE FROM locations'))
        for p in places:
            conn.execute(text('INSERT INTO locations (name, x, y, yaw, type, description, source_hash) '
                              'VALUES (:n, :x, :y, :yaw, :t, :d, :h)'),
                         {'n': p['name'], 'x': float(p['x']), 'y': float(p['y']), 'yaw': float(p['yaw']),
                          't': p.get('type', ''), 'd': p.get('description', ''), 'h': digest})
    return True


def list_locations(engine):
    with engine.connect() as conn:
        return [dict(r) for r in conn.execute(text(
            'SELECT name, x, y, yaw, type, description, synced_at FROM locations ORDER BY name')).mappings()]


# ---- P5 detections / 검출 ----

class DetectionRecorder:
    """Decide which detection summaries to store: on change of the label set or count, at most once per
    `period_s` per (source, label). Summary = {source: {label: (count, max_score)}} with a monotonic time.

    한글: 검출 요약을 바뀔 때만, (출처, 라벨)마다 period_s에 한 번까지 기록하도록 고른다.
    """

    def __init__(self, period_s=5.0):
        self.period = period_s
        self.last = {}   # (source, label) -> (time, count)

    def rows(self, summary, now, mission_id=None):
        out = []
        for source, labels in (summary or {}).items():
            for label, (count, score) in labels.items():
                key = (source, label)
                prev = self.last.get(key)
                if prev is not None and (now - prev[0] < self.period or prev[1] == count and now - prev[0] < 60):
                    continue
                self.last[key] = (now, count)
                out.append({'source': source, 'label': label, 'count': int(count), 'max_score': float(score),
                            'mission_id': mission_id})
        return out


def record_detections(engine, rows):
    if not rows:
        return 0
    with engine.begin() as conn:
        for r in rows:
            conn.execute(text('INSERT INTO detections (source, label, count, max_score, mission_id) '
                              'VALUES (:source, :label, :count, :max_score, :mission_id)'), r)
    return len(rows)


def list_detections(engine, limit=50, label=None, before_id=None):
    limit = max(1, min(int(limit), MAX_LIMIT))
    where, params = [], {'l': limit + 1}
    if label:
        where.append('label = :lab')
        params['lab'] = label
    if before_id is not None:
        where.append('id < :b')
        params['b'] = int(before_id)
    sql = ('SELECT id, recorded_at, source, label, count, max_score, mission_id FROM detections' +
           (' WHERE ' + ' AND '.join(where) if where else '') + ' ORDER BY id DESC LIMIT :l')
    with engine.connect() as conn:
        rows = [dict(r) for r in conn.execute(text(sql), params).mappings()]
    nxt = rows[limit - 1]['id'] if len(rows) > limit else None
    return rows[:limit], nxt



# ---- P6 change heads for the WebSocket push / 변경 감지 ----

def heads(engine):
    """Small fingerprint of the ops tables; the dashboard refreshes when it changes. / 변경 감지용 요약."""
    with engine.connect() as conn:
        alert = conn.execute(text('SELECT COUNT(*), MAX(id), MAX(COALESCE(updated_at, raised_at)), MAX(acknowledged_at), '
                                  'SUM(CASE WHEN cleared_at IS NULL THEN 1 ELSE 0 END) FROM alerts')).first()
        event = conn.execute(text('SELECT MAX(id) FROM robot_events')).scalar()
        detection = conn.execute(text('SELECT MAX(id) FROM detections')).scalar()
    return {'alerts': [alert[0], alert[1], str(alert[2]), str(alert[3])], 'open_alerts': int(alert[4] or 0),
            'event': event, 'detection': detection}
