import React, {useCallback, useEffect, useState} from 'react';

// Alerts, detections and event-history search (prd/ops-data-completion.md P1-P5). Read-only except alert ack.
// 한글: 경보(운영자만 확인 가능), 최근 검출, 오류·이벤트 이력 검색. 경보 확인 외에는 조회만 한다.
const SEVERITY = {info: '정보', warning: '주의', error: '오류'};
const PILL = {info: 'pill neutral', warning: 'pill diag-warn', error: 'pill diag-error'};
const stamp = value => (value ? String(value).replace('T', ' ').slice(0, 19) : '—');

async function getJson(path, options = {}) {
  const response = await fetch(path, {cache: 'no-store', signal: AbortSignal.timeout(4000), ...options});
  if (!response.ok) throw new Error(String(response.status));
  return response.json();
}

export function AlertsPanel({role, refreshKey}) {
  const [open, setOpen] = useState(true);
  const [state, setState] = useState({data: null, error: false});
  const [message, setMessage] = useState('');
  const load = useCallback(() => getJson(`/api/alerts?limit=20${open ? '&open=true' : ''}`)
    .then(data => setState({data, error: false})).catch(() => setState({data: null, error: true})), [open]);
  useEffect(() => { load(); }, [load, refreshKey]);
  const ack = async id => {
    setMessage('');
    try {
      await getJson(`/api/alerts/${id}/ack`, {method: 'POST'});
      setMessage('경보를 확인 처리했습니다.');
    } catch (err) {
      setMessage(err.message === '409' ? '이미 확인된 경보입니다.' : '확인 처리하지 못했습니다.');
    }
    load();
  };
  const alerts = state.data?.alerts || [];
  return <section className="panel alerts-panel" aria-label="경보">
    <div className="panel-head"><div><h3>경보</h3><p>진단 주의·오류 진입 시 열리고 정상 복귀 시 닫힙니다</p></div>
      <button type="button" className="db-button" aria-pressed={open} onClick={() => setOpen(!open)}>{open ? '전체 보기' : '열린 경보만'}</button></div>
    {state.error ? <p className="empty-state" role="status">경보를 가져오지 못했습니다.</p> : !state.data ? <p className="empty-state" role="status">확인 중</p> :
      !alerts.length ? <p className="empty-state">{open ? '열린 경보가 없습니다.' : '경보 기록이 없습니다.'}</p> :
      <div className="event-list">{alerts.map(a => <div className="event-row alert-row" key={a.id}>
        <span className={PILL[a.severity] || 'pill neutral'}>{SEVERITY[a.severity] || a.severity}</span>
        <div><b>{a.name}</b><p>{a.message}</p>
          <small>발생 {stamp(a.raised_at)}{a.cleared_at ? ` · 해제 ${stamp(a.cleared_at)}` : ' · 진행 중'}{a.acknowledged_by ? ` · 확인 ${a.acknowledged_by} ${stamp(a.acknowledged_at)}` : ''}</small></div>
        {role === 'operator' && !a.acknowledged_by && <button type="button" className="db-button" onClick={() => ack(a.id)}>확인</button>}
      </div>)}</div>}
    <p className="record-note" role="status">{message || (role === 'operator' ? '확인은 기록만 남기며 로봇을 제어하지 않습니다.' : '조회자는 경보를 확인 처리할 수 없습니다.')}</p>
  </section>;
}

export function DetectionsPanel({refreshKey}) {
  const [state, setState] = useState({data: null, error: false});
  useEffect(() => {
    getJson('/api/detections?limit=12').then(data => setState({data, error: false})).catch(() => setState({data: null, error: true}));
  }, [refreshKey]);
  const rows = state.data?.detections || [];
  return <section className="panel detections-panel" aria-label="최근 검출">
    <div className="panel-head"><div><h3>최근 검출</h3><p>YOLO·AprilTag 라벨별 요약 (바뀔 때, 라벨마다 5초에 한 번)</p></div><span className="panel-symbol" aria-hidden="true">◎</span></div>
    {state.error ? <p className="empty-state" role="status">검출 기록을 가져오지 못했습니다.</p> : !state.data ? <p className="empty-state" role="status">확인 중</p> :
      !rows.length ? <p className="empty-state">검출 기록이 없습니다. 검출 노드가 실행 중일 때 기록됩니다.</p> :
      <div className="table-wrap"><table><thead><tr><th>시각</th><th>출처</th><th>라벨</th><th>개수</th><th>최고 점수</th></tr></thead>
        <tbody>{rows.map(r => <tr key={r.id}><td>{stamp(r.recorded_at)}</td><td>{r.source}</td><td>{r.label}</td><td>{r.count}</td><td>{r.max_score.toFixed(2)}</td></tr>)}</tbody></table></div>}
  </section>;
}

export function EventSearch() {
  const [q, setQ] = useState('');
  const [severity, setSeverity] = useState('');
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const search = async (before = null) => {
    setBusy(true); setError('');
    const params = new URLSearchParams({q, limit: '20'});
    if (severity) params.set('severity', severity);
    if (before != null) params.set('before', String(before));
    try {
      const data = await getJson(`/api/memory/events?${params}`);
      setResult(previous => (before != null && previous ? {...data, events: [...previous.events, ...data.events]} : data));
    } catch {
      setError('이벤트를 검색하지 못했습니다.');
    }
    setBusy(false);
  };
  return <section className="panel event-search-panel" aria-label="이벤트 이력 검색">
    <div className="panel-head"><div><h3>오류·이벤트 이력 검색</h3><p>예: "라이다 오류", "카메라", "스냅샷" (한국어 장치 이름도 됩니다)</p></div><span className="panel-symbol" aria-hidden="true">⌕</span></div>
    <form className="event-search" onSubmit={event => { event.preventDefault(); search(); }}>
      <input type="search" aria-label="검색어" value={q} maxLength={200} placeholder="검색어" onChange={event => setQ(event.target.value)}/>
      <select aria-label="심각도" value={severity} onChange={event => setSeverity(event.target.value)}>
        <option value="">모든 심각도</option><option value="error">오류</option><option value="warning">주의</option><option value="info">정보</option></select>
      <button type="submit" className="db-button" disabled={busy}>검색</button></form>
    {error ? <p className="empty-state" role="alert">{error}</p> : !result ? <p className="empty-state">검색어를 넣고 검색하세요. 비우면 최근 이벤트를 보여 줍니다.</p> :
      !result.events.length ? <p className="empty-state" role="status">일치하는 이벤트가 없습니다.</p> :
      <><p className="record-note" role="status">검색어: {result.keywords.length ? result.keywords.join(', ') : '(없음)'} · {result.events.length}건 표시</p>
        <div className="event-list">{result.events.map(e => <div className="event-row" key={e.id}>
          <span className={PILL[e.severity] || 'pill neutral'}>{SEVERITY[e.severity] || e.severity}</span>
          <div><b>{e.source}</b><p>{e.message}</p><small>{stamp(e.recorded_at)}</small></div></div>)}</div>
        {result.next_before != null && <button type="button" className="db-button" disabled={busy} onClick={() => search(result.next_before)}>더 보기</button>}</>}
  </section>;
}

export default function OpsRecords({role}) {
  // /api/ws pushes a change fingerprint (P6); while it is down, poll every 5 s and reconnect after 3 s.
  // 한글: 변경 알림(WebSocket)이 오면 다시 읽고, 끊겨 있는 동안은 5초 조회 후 3초 뒤 재연결한다.
  const [refreshKey, setRefreshKey] = useState(0);
  const [live, setLive] = useState(false);
  useEffect(() => {
    let socket = null;
    let retry = null;
    let closed = false;
    const connect = () => {
      if (closed || typeof WebSocket === 'undefined') return;
      socket = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/ws`);
      socket.onopen = () => setLive(true);
      socket.onmessage = () => setRefreshKey(value => value + 1);
      socket.onclose = () => { setLive(false); if (!closed) retry = setTimeout(connect, 3000); };
    };
    connect();
    return () => { closed = true; clearTimeout(retry); if (socket) socket.close(); };
  }, []);
  useEffect(() => {
    if (live) return undefined;
    const id = setInterval(() => setRefreshKey(value => value + 1), 5000);
    return () => clearInterval(id);
  }, [live]);
  return <>
    <div className="section-title"><div><span className="section-kicker">03 / ALERTS</span><h2>경보 · 검출 · 이력</h2></div><span className="section-note">OPS DATA · {live ? '실시간 알림' : '5초 조회'}</span></div>
    <div className="records-grid"><AlertsPanel role={role} refreshKey={refreshKey}/><DetectionsPanel refreshKey={refreshKey}/></div>
    <EventSearch/>
  </>;
}
