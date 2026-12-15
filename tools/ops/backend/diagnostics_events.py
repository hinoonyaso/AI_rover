"""/diagnostics in the dashboard: snapshot, freshness and level-change events (prd/diagnostics.md D4).

The ROS monitor stores the latest DiagnosticArray in its status snapshot; the app checks it is fresh and turns level
changes into robot_events rows. Pure functions, no ROS or DB here.
한글: 대시보드의 진단 처리. 모니터가 최신 /diagnostics를 스냅샷에 넣고, 앱이 신선도를 확인해 상태 변화를 이벤트로 만든다.
"""
import math

LEVELS = {0: 'OK', 1: 'WARN', 2: 'ERROR', 3: 'STALE'}
FRESH_SECONDS = 5.0   # node publishes at 1 Hz / 진단 노드는 1 Hz


def diagnostics_snapshot(statuses, now):
    """DiagnosticStatus list -> JSON-safe dict for the monitor snapshot."""
    items = []
    for s in statuses:
        level = s.level[0] if isinstance(s.level, (bytes, bytearray)) else int(s.level)
        items.append({'name': str(s.name), 'level': LEVELS.get(level, 'STALE'), 'message': str(s.message)[:200]})
    return {'received_at': now, 'items': items}


def fresh_diagnostics(data, now, snapshot_at):
    """Items from a snapshot's 'diagnostics' if received within FRESH_SECONDS, else None (node not running)."""
    diag = data.get('diagnostics') if isinstance(data, dict) else None
    if not isinstance(diag, dict):
        return None
    stamp = diag.get('received_at')
    if not isinstance(stamp, (int, float)) or not math.isfinite(stamp) or stamp > snapshot_at:
        return None
    if not 0 <= now - stamp < FRESH_SECONDS:
        return None
    items = [i for i in diag.get('items', []) if isinstance(i, dict) and i.get('level') in LEVELS.values()]
    return {'age_seconds': round(now - stamp, 1), 'items': items}


class DiagnosticsTracker:
    """Turn level changes into (severity, source, message) events.

    WARN/ERROR are recorded when entered (also on first sight); leaving them is recorded as a recovery. OK and STALE on
    first sight are quiet (STALE = optional source absent, e.g. Nav2 not running). The diagnostics node going silent
    is one event, not one per item.
    한글: WARN/ERROR 진입(처음 본 경우 포함)과 거기서 벗어남(복구)만 이벤트로 남긴다. 처음 본 OK·STALE은 조용히 둔다.
    진단 노드가 끊기면 항목별이 아니라 이벤트 하나만 남긴다.
    """

    SEVERITY = {'WARN': 'warning', 'ERROR': 'error'}

    def __init__(self):
        self.levels = {}
        self.online = None

    def update(self, diagnostics):
        events = []
        if diagnostics is None:
            if self.online:
                events.append(('warning', 'diagnostics', 'diagnostics node silent (no /diagnostics for 5 s)'))
            self.online = False if self.online is not None else self.online
            return events
        if self.online is False:
            events.append(('info', 'diagnostics', 'diagnostics node back'))
        self.online = True
        for item in diagnostics['items']:
            name, level, message = item['name'], item['level'], item.get('message', '')
            prev = self.levels.get(name)
            self.levels[name] = level
            if prev == level:
                continue
            if level in self.SEVERITY:
                events.append((self.SEVERITY[level], 'diagnostics', f'{name} {level}: {message}'))
            elif prev in self.SEVERITY:
                events.append(('info', 'diagnostics', f'{name} recovered ({prev} -> {level}): {message}'))
        return events
