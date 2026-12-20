"""/diagnostics in the dashboard: snapshot, freshness and level-change events (prd/diagnostics.md D4).

The ROS monitor merges every /diagnostics publisher's items by name into its status snapshot; the app checks they are
fresh and turns level changes of the jetrover/ items into robot_events rows. Pure functions, no ROS or DB here.
한글: 대시보드의 진단 처리. 모니터가 /diagnostics 항목을 이름별로 합쳐 스냅샷에 넣고, 앱이 신선도를 확인해 상태 변화를 이벤트로 만든다.
"""
import math

LEVELS = {0: 'OK', 1: 'WARN', 2: 'ERROR', 3: 'STALE'}
FRESH_SECONDS = 5.0   # node publishes at 1 Hz / 진단 노드는 1 Hz
# Only jetrover_diagnostics items become events; EKF/controller_manager/Nav2 items are displayed only.
# 한글: 이벤트는 jetrover_diagnostics 항목만. 다른 노드 항목은 화면 표시만 한다.
EVENT_PREFIX = 'jetrover/'


def merge_diagnostics(store, statuses, now):
    """Merge one DiagnosticArray into store (name -> item). Several nodes publish /diagnostics (jetrover_diagnostics,
    EKF, controller_manager, Nav2 lifecycle managers), each with its own array, so items are kept per name.
    한글: /diagnostics는 여러 노드가 각자 배열로 보내므로 항목 이름별로 합친다.
    """
    for s in statuses:
        level = s.level[0] if isinstance(s.level, (bytes, bytearray)) else int(s.level)
        store[str(s.name)] = {'name': str(s.name), 'level': LEVELS.get(level, 'STALE'),
                              'message': str(s.message)[:200], 'at': now}
    return store


def diagnostics_snapshot(store, now):
    """JSON-safe snapshot of the items updated within FRESH_SECONDS (older publishers are dropped), or None."""
    for name in [n for n, i in store.items() if not 0 <= now - i['at'] < FRESH_SECONDS]:
        del store[name]
    if not store:
        return None
    items = sorted(({k: v for k, v in i.items() if k != 'at'} for i in store.values()), key=lambda i: i['name'])
    return {'received_at': max(i['at'] for i in store.values()), 'items': items}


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
        # [(name, level, message)] level changes of the last update, for the alerts table (P1).
        # 한글: 마지막 update의 수준 변화 목록(경보 테이블용).
        self.transitions = []

    def update(self, diagnostics):
        events = []
        self.transitions = []
        if diagnostics is None:
            if self.online:
                events.append(('warning', 'diagnostics', 'diagnostics node silent (no /diagnostics for 5 s)'))
                self.transitions.append(('diagnostics/node', 'WARN', 'no /diagnostics for 5 s'))
            self.online = False if self.online is not None else self.online
            return events
        if self.online is False:
            events.append(('info', 'diagnostics', 'diagnostics node back'))
            self.transitions.append(('diagnostics/node', 'OK', 'back'))
        self.online = True
        for item in diagnostics['items']:
            name, level, message = item['name'], item['level'], item.get('message', '')
            if not name.startswith(EVENT_PREFIX):
                continue   # other nodes' items are shown, not logged / 다른 노드 항목은 표시만
            prev = self.levels.get(name)
            self.levels[name] = level
            if prev == level:
                continue
            self.transitions.append((name, level, message))
            if level in self.SEVERITY:
                events.append((self.SEVERITY[level], 'diagnostics', f'{name} {level}: {message}'))
            elif prev in self.SEVERITY:
                events.append(('info', 'diagnostics', f'{name} recovered ({prev} -> {level}): {message}'))
        return events
