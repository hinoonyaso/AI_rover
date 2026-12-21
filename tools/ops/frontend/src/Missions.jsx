import React, {useEffect, useRef, useState} from 'react';

export const labels = {created: '생성됨', queued: '시작 대기', running: '모의 실행 중', cancel_requested: '취소 요청됨', succeeded: '모의 성공', failed: '모의 실패', canceled: '취소 완료', interrupted: '중단됨'};
export const missionLabel = (state, mode) => mode === 'gazebo' ? ({running: 'Gazebo 실행 중', succeeded: 'Gazebo 성공', failed: 'Gazebo 실패'}[state] || labels[state]) : labels[state];
const reasons = {inspect_fetch_completed: '점검 후 물건 가져오기 완료', inspect_fetch_result_unconfirmed: '점검·가져오기 결과를 확인할 수 없습니다.', inspect_fetch_requires_managed_session: '점검 후 물건 가져오기는 Gazebo 자동 준비 모드에서만 실행됩니다.', fetch_completed: '물건 가져오기 완료', fetch_result_unconfirmed: '가져오기 결과를 확인할 수 없습니다.', fetch_place_unconfirmed: '큐브가 내려놓을 지점에 없습니다.', fetch_requires_managed_session: '물건 가져오기는 Gazebo 자동 준비 모드에서만 실행됩니다.', tour_completed: '점검 순회 완료', tour_result_unconfirmed: '순회 결과를 확인할 수 없습니다.', tour_requires_managed_session: '점검 순회는 Gazebo 자동 준비 모드에서만 실행됩니다.', emergency_abort: '비상 중단', canceled_by_operator: '작업자 취소', nav2_succeeded: 'Gazebo 주행 성공', returned_to_start: '출발점 복귀 완료', pause_timeout: '2분 넘게 멈춰 있어 임무를 종료했습니다.', nav2_action_unavailable: 'Gazebo Nav2 주행 서버가 준비되지 않았습니다.', inspection_observed: '가상 점검 관측 완료', inspection_unconfirmed: '카메라 영상으로 점검 대상을 판정하지 못했습니다.', inspection_result_unconfirmed: '점검 결과를 확인하지 못했습니다.', inspection_canceled: '점검 취소가 확인되었습니다.', gazebo_start_pose_mismatch: 'Gazebo 로봇을 시작 위치로 초기화해야 합니다.', gazebo_pose_unavailable: 'Gazebo 위치를 확인할 수 없습니다.', gazebo_unavailable_or_unconfirmed: 'Gazebo 연결 또는 결과를 확인할 수 없습니다.', gazebo_result_unconfirmed: 'Gazebo 결과를 확인할 수 없습니다.', timeout_cancel_confirmed: '시간 초과로 Gazebo 주행이 취소되었습니다.', cancel_confirmed: 'Gazebo 주행 취소가 확인되었습니다.', manager_restarted: '관리자 재시작으로 중단되었습니다.'};
Object.assign(reasons, {gazebo_environment_busy: '다른 시뮬레이터가 실행 중입니다. 기존 시뮬레이터를 종료한 뒤 다시 시도하세요.', gazebo_start_failed: 'Gazebo 환경을 시작하지 못했습니다.', gazebo_start_timeout: 'Gazebo 환경 준비 시간이 초과됐습니다.', gazebo_fixture_unavailable: '가상 경광등 시험판을 준비하지 못했습니다.', gazebo_cleanup_unconfirmed: 'Gazebo 종료를 확인하지 못했습니다.', gazebo_preparation_canceled: 'Gazebo 환경 준비를 취소했습니다.', canceled_before_goal: '주행 목표 전송 전에 취소했습니다.'});
const errors = {mission_busy: '다른 모의 임무가 실행 중입니다.', invalid_transition: '현재 상태에서는 요청할 수 없습니다.', manager_unavailable: '모의 임무 관리자를 사용할 수 없습니다.', database_unavailable: '모의 임무 저장소를 사용할 수 없습니다.', origin_denied: '현재 접속 주소에서는 요청할 수 없습니다.'};
const kinds = {fetch: {mode: 'gazebo', kind: 'fetch_object'}, inspect_fetch: {mode: 'gazebo', kind: 'inspect_and_fetch'}, simulation: {mode: 'simulation', kind: 'inspection_demo'}, gazebo: {mode: 'gazebo', kind: 'navigate_demo'}, gazebo_inspection: {mode: 'gazebo', kind: 'inspect_stack_light'}, gazebo_return: {mode: 'gazebo', kind: 'return_to_start'}, station_gauge: {mode: 'gazebo', kind: 'inspect_gauge'}, station_valve: {mode: 'gazebo', kind: 'inspect_valve'}, station_aisle: {mode: 'gazebo', kind: 'inspect_aisle'}, tour: {mode: 'gazebo', kind: 'inspect_tour'}};
// Inspection tour (prd/mission-bt.md B7): BT visits several stations; failed stations are recorded and the tour goes on.
// 한글: 점검 순회 — BT가 여러 지점을 돌며, 실패한 지점은 기록하고 다음 지점으로.
const tourScenarioNames = {normal: '모두 정상 모형', abnormal: '모두 이상 모형', unreachable: '도달 불가 지점 포함'};
const tourReasons = {nav2_aborted: '주행 실패(경로 없음)', nav2_timeout: '주행 시간 초과', nav2_canceled: '주행 취소', nav2_action_unavailable: 'Nav2 준비 안 됨', inspection_unconfirmed: '판정 불가(정상으로 보고하지 않음)', inspection_unavailable: '점검 서버 없음', inspection_timeout: '점검 시간 초과', unknown_station: '등록되지 않은 지점'};
// Gauge / valve / aisle inspections (prd/equipment-inspection.md I7). / 게이지·밸브·안전통로 점검
const stationNames = {inspect_gauge: 'Gazebo 게이지 점검', inspect_valve: 'Gazebo 밸브 점검', inspect_aisle: 'Gazebo 안전통로 점검'};
const scenarioNames = {normal: '정상 상태 모형', abnormal: '이상 상태 모형'};
export const missionName = item => stationNames[item.kind] || (item.kind === 'inspect_and_fetch' ? 'Gazebo 점검 후 물건 가져오기' : item.kind === 'fetch_object' ? 'Gazebo 물건 가져오기' : item.kind === 'inspect_tour' ? 'Gazebo 점검 순회' : item.kind === 'inspect_stack_light' ? 'Gazebo 경광등 점검' : item.mode === 'gazebo' ? 'Gazebo 주행' : '모의 점검');
const colorNames = {red: '빨강', yellow: '노랑', green: '초록'};
const colorStates = {on: '켜짐', off: '꺼짐', blinking: '깜빡임', unknown: '미확인'};
export const stageLabel = stage => ({simulated_inspection: '모의 점검', gazebo_preparing: 'Gazebo 환경 준비 중', gazebo_navigation: 'Gazebo 주행', gazebo_returning: '출발점으로 복귀 중', gazebo_paused: '일시정지(목표 유지)', gazebo_inspection: '점검 중', gazebo_manipulation: '팔 작업 중(정렬·검출·집기·놓기)'}[stage] || '—');
// FetchObject (prd/fetch-object.md F7): cube colour, steps and the Gazebo drop check. / 물건 가져오기 결과
const cubeNames = {red: '빨강', green: '초록', blue: '파랑'};
const fetchSteps = {nav_desk: '작업대로 주행', align: '태그 정렬', detect: '큐브 검출', pick: '집기', verify: '쥠 확인', nav_user: '사용자 지점으로 주행', place: '내려놓기'};
const fetchReasons = {not_seen: '큐브가 안 보임', pick_timeout: '집기 시간 초과', dropped_in_transit: '운반 중 떨어짐', sim_pose_unavailable: 'Gazebo 위치를 읽지 못함', place_missed: '목표 지점에서 벗어남', still_held: '그리퍼에서 안 떨어짐', stow_failed: '팔 접기 실패', detect_error: '검출 오류'};
export function FetchResult({fetch, state}) {
  if (!fetch) return <p className="record-note">{state === 'running' ? '진행 중입니다. 끝나면 단계별 결과가 표시됩니다.' : '확인된 결과가 없습니다.'}</p>;
  const where = fetch.cube ? `(${fetch.cube[0].toFixed(2)}, ${fetch.cube[1].toFixed(2)}) m` : '미확인';
  return <><p data-testid="fetch-summary">{cubeNames[fetch.colour] || fetch.colour} 큐브 · 놓인 위치 {where} · 목표와 {fetch.drop_err_cm == null ? '미확인' : `${fetch.drop_err_cm.toFixed(1)} cm`} (기준 10 cm) · 시뮬레이션 결과</p>
    <div className="table-wrap"><table><thead><tr><th>순서</th><th>단계</th><th>결과</th><th>사유</th></tr></thead><tbody>{fetch.steps.map((item, index) => <tr key={index}><td>{index + 1}</td><td>{fetchSteps[item.step] || item.step}</td><td><span className={`pill ${item.state === 'ok' ? 'ok' : 'warn'}`}>{item.state === 'ok' ? '성공' : '실패'}</span></td><td>{item.reason ? (fetchReasons[item.reason] || item.reason) : ''}</td></tr>)}</tbody></table></div></>;
}

const diagnosticReasons = {insufficient_observation: '관측 시간이 부족합니다.', target_not_visible: '대상 색상 영역이 보이지 않습니다.', ambiguous_brightness: '밝기가 경계 범위에 있어 판정할 수 없습니다.', incomplete_cycle: '상태 변화가 한 번만 관측되어 깜빡임을 확인할 수 없습니다.', invalid_region: '판정 영역이 유효하지 않습니다.', fixture_not_found: '가상 경광등 시험판의 위치를 확인하지 못했습니다.'};

const stationReasons = {insufficient_readings: '판정할 수 있는 영상이 부족합니다.', unstable_reading: '프레임마다 값이 달라 판정하지 않았습니다.', inconsistent_readings: '프레임마다 결과가 달라 판정하지 않았습니다.', dial_not_found: '눈금판을 찾지 못했습니다.', needle_unclear: '바늘이 뚜렷하지 않습니다.', needle_outside_scale: '바늘이 눈금 밖에 있습니다.', handle_not_found: '밸브 손잡이를 찾지 못했습니다.', ambiguous_handle: '손잡이와 비슷한 물체가 있어 판정하지 않았습니다.', handle_not_elongated: '손잡이 방향을 알 수 없습니다.', partially_open: '밸브가 열림과 닫힘 사이에 있습니다.', floor_not_visible: '통로 바닥이 보이지 않습니다.', insufficient_coverage: '통로가 충분히 보이지 않아 비어 있다고 판정하지 않았습니다.', no_frames: '영상을 받지 못했습니다.'};

// Robot memory: recent records and record-only answers (prd/semantic-map-memory.md M3).
// 한글: 로봇 기억 — 최근 기록과 기록으로만 하는 답.
const memoryKinds = {inspection: '점검', object: '물체', mission: '임무', failure: '실패'};
export function MemoryList({rows}) {
  if (!rows) return <p className="empty-state">기억을 불러오는 중입니다.</p>;
  if (!rows.length) return <p className="empty-state">아직 기록이 없습니다. 임무가 끝나면 자동으로 쌓입니다.</p>;
  return <div className="table-wrap"><table><thead><tr><th>시각</th><th>종류</th><th>대상</th><th>내용</th><th>출처</th></tr></thead><tbody>{rows.map(row => <tr key={row.id}><td>{new Date(row.recorded_at).toLocaleString('ko-KR')}</td><td>{memoryKinds[row.kind] || row.kind}</td><td>{row.subject}</td><td>{row.summary}</td><td>{row.source_name}</td></tr>)}</tbody></table></div>;
}

export function MemoryPanel() {
  const [rows, setRows] = useState(null);
  const [question, setQuestion] = useState('');
  const [reply, setReply] = useState(null);
  const [error, setError] = useState('');
  async function load() {
    try { const r = await fetch('/api/memory?limit=30', {cache: 'no-store'}); if (!r.ok) throw new Error(); setRows((await r.json()).memory); setError(''); }
    catch { setError('기억을 불러오지 못했습니다.'); }
  }
  useEffect(() => { load(); const timer = setInterval(load, 5000); return () => clearInterval(timer); }, []);
  async function ask(event) {
    event.preventDefault();
    try { const r = await fetch('/api/memory/ask?q=' + encodeURIComponent(question)); if (!r.ok) throw new Error(); setReply(await r.json()); setError(''); }
    catch { setError('질문에 답하지 못했습니다.'); }
  }
  return <section className="panel" style={{marginTop: 20}}><div className="panel-head"><div><h3>로봇 기억</h3><p>임무가 끝날 때 자동으로 남는 점검 결과·물체 위치·실패 기록 · 기록에 있는 것만 답합니다</p></div></div>
    <form onSubmit={ask}><label htmlFor="memory-question">질문</label> <input id="memory-question" value={question} maxLength={200} onChange={e => setQuestion(e.target.value)} placeholder="예: 게이지 마지막 점검 결과는?"/> <button type="submit" disabled={question.trim().length < 2}>기억에서 찾기</button></form>
    {reply && <p className="record-note"><b>{reply.answer}</b>{reply.records.length > 0 && ` · 근거 기록 ${reply.records.join(', ')}`}</p>}
    {error && <p className="warning">{error}</p>}
    <MemoryList rows={rows}/></section>;
}

export function TourResult({tour, state}) {
  if (!tour) return <p className="record-note">{state === 'running' ? '순회 중입니다. 끝나면 지점별 결과가 표시됩니다.' : '확인된 순회 결과가 없습니다.'}</p>;
  const detail = item => {
    if (item.state === 'failed') return tourReasons[item.reason] || item.reason;
    const i = item.inspection;
    if (item.state === 'observed') return '경광등 ' + Object.entries(colorNames).map(([key, label]) => `${label} ${colorStates[i.colors[key]?.state] || '미확인'}`).join(', ');
    if (i.type === 'gauge') return `판독값 ${i.value} ${i.unit} (정상 ${i.normal_range[0]}~${i.normal_range[1]})`;
    if (i.type === 'valve') return `밸브 ${i.valve === 'open' ? '열림' : '닫힘'} (정상 ${i.normal_state === 'open' ? '열림' : '닫힘'})`;
    return `통로 ${i.aisle === 'clear' ? '비어 있음' : `막힘(물체 ${i.objects.length}개)`}`;
  };
  const pill = {normal: ['ok', '정상'], abnormal: ['warn', '이상'], observed: ['neutral', '관측'], failed: ['warn', '실패']};
  return <><p>판정 {tour.judged}곳 · 실패 {tour.failed}곳{state !== 'succeeded' ? ' (중단 전까지)' : ''} · 시뮬레이션 결과</p>
    <div className="table-wrap"><table><thead><tr><th>순서</th><th>지점</th><th>결과</th><th>내용</th></tr></thead><tbody>{tour.stations.map((item, index) => <tr key={item.station}><td>{index + 1}</td><td>{item.station}</td><td><span className={`pill ${(pill[item.state] || ['neutral'])[0]}`}>{(pill[item.state] || [null, item.state])[1]}</span></td><td>{detail(item)}</td></tr>)}</tbody></table></div></>;
}

export function StationResult({inspection}) {
  if (!inspection) return null;
  const normal = inspection.state === 'normal';
  let detail = null;
  if (inspection.type === 'gauge') detail = <p>판독값 <b>{inspection.value} {inspection.unit}</b> · 정상 범위 {inspection.normal_range[0]}~{inspection.normal_range[1]} {inspection.unit}</p>;
  if (inspection.type === 'valve') detail = <p>밸브 <b>{inspection.valve === 'open' ? '열림' : '닫힘'}</b> (배관과 {inspection.angle_to_pipe_deg}°) · 정상 상태 {inspection.normal_state === 'open' ? '열림' : '닫힘'}</p>;
  if (inspection.type === 'aisle') detail = <><p>통로 <b>{inspection.aisle === 'clear' ? '비어 있음' : '막힘'}</b> · 관측 비율 {Math.round(inspection.coverage * 100)}%</p>
    {inspection.objects.map((o, i) => <p key={i}>물체 {i + 1}: 위치 ({o.x}, {o.y}) m · 크기 {Math.round(o.size_x * 100)}×{Math.round(o.size_y * 100)} cm · 높이 {Math.round(o.height * 100)} cm</p>)}</>;
  return <div className="record-note"><b>점검 결과 · {inspection.station}: <span className={normal ? 'pill ok' : 'pill warn'}>{normal ? '정상' : '이상'}</span></b>{detail}<p>판정 프레임 {inspection.read_frames}/{inspection.frames} (시뮬레이션 결과)</p></div>;
}

export function StationDiagnostics({diagnostics}) {
  if (!diagnostics || !diagnostics.type) return null;
  return <div className="record-note"><b>점검 진단 · {diagnostics.station}</b><p>{stationReasons[diagnostics.reason] || diagnostics.reason}</p>
    {diagnostics.frame_reasons.length > 0 && <p>프레임별 사유: {diagnostics.frame_reasons.map(r => stationReasons[r] || r).join(' / ')}</p>}
    <p>수신 컬러 {diagnostics.colour}개 · 깊이 {diagnostics.depth}개{diagnostics.tf_missing ? ` · 위치 변환 없음 ${diagnostics.tf_missing}` : ''}</p></div>;
}

export function InspectionDiagnostics({diagnostics}) {
  if (!diagnostics) return null;
  const colorReasons = Object.entries(diagnostics.color_reasons || {});
  return <div className="record-note"><b>관측 진단</b>
    <p>수신 영상 {diagnostics.received}개 · 현재 유효 표본 {diagnostics.window_frames}개</p>
    <p>시각 오류 {diagnostics.invalid_time}개 · 영상 간격 초기화 {diagnostics.gap_resets}회 · 형식 오류 {diagnostics.invalid_format}개</p>
    {colorReasons.length ? colorReasons.map(([color, reason]) => <p key={color}>{colorNames[color] || color}: {diagnosticReasons[reason] || '원인을 확인할 수 없습니다.'}</p>) : <p>색상별 판정에 필요한 관측이 완료되지 않았습니다.</p>}
  </div>;
}

export function InspectionVideoReview({role}) {
  const [file, setFile] = useState(null), [url, setUrl] = useState('');
  const [regions, setRegions] = useState({red: '', yellow: '', green: ''});
  const [result, setResult] = useState(null), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!file) { setUrl(''); return undefined; }
    const next = URL.createObjectURL(file); setUrl(next);
    return () => URL.revokeObjectURL(next);
  }, [file]);
  async function review(event) {
    event.preventDefault(); setError(''); setResult(null);
    if (!file || file.size > 8 * 1024 * 1024) { setError('8MB 이하의 영상을 선택해 주세요.'); return; }
    if (!Object.values(regions).every(value => /^\d{1,4},\d{1,4},\d{1,4},\d{1,4}$/.test(value))) {
      setError('각 영역을 x,y,너비,높이 형식으로 입력해 주세요.'); return;
    }
    setBusy(true);
    try {
      const query = new URLSearchParams(regions);
      const response = await fetch('/api/inspection/video-review?' + query, {
        method: 'POST', headers: {'Content-Type': 'application/octet-stream'}, body: file,
        signal: AbortSignal.timeout(35000),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(({video_too_large: '영상이 8MB를 넘습니다.', review_busy: '다른 영상 검토가 진행 중입니다.', video_review_timeout: '영상 처리 시간이 초과됐습니다.', video_review_failed: '영상을 읽지 못했거나 지원하지 않는 형식입니다.'})[data.detail] || '영상 검토를 완료하지 못했습니다. 영역과 영상 형식을 확인해 주세요.');
      setResult(data);
    } catch (failure) { setError(failure.message || '영상 검토에 실패했습니다.'); }
    finally { setBusy(false); }
  }
  return <section className="panel" style={{marginBottom: 20}}><div className="panel-head"><div><h3>경광등 녹화 영상 시험</h3><p>영상의 처음 3초를 지정 영역으로 검토합니다.</p></div></div>
    <p className="record-note">가상 시험판용 판정 기준입니다. 실제 설비 판정으로 사용하지 마세요. 업로드 영상과 결과는 저장되지 않습니다.</p>
    {role !== 'operator' ? <p className="record-note">영상 검토는 운영자 계정이 필요합니다.</p> : <form onSubmit={review}>
      <label htmlFor="inspection-video">영상 파일 · 최대 8MB, 1280×720</label><input id="inspection-video" type="file" accept="video/*" onChange={event => {setFile(event.target.files?.[0] || null); setResult(null);}}/>
      {url && <video controls src={url} style={{display: 'block', maxWidth: '100%', maxHeight: 280, marginTop: 10}}/>}
      <p className="record-note">영상 원본 픽셀 기준으로 각 색상 영역을 x,y,너비,높이 형식으로 입력하세요.</p>
      {Object.entries(colorNames).map(([key, label]) => <label key={key} style={{display: 'inline-block', marginRight: 12}}>{label} <input aria-label={label + ' 영역'} placeholder="100,50,20,20" value={regions[key]} onChange={event => setRegions({...regions, [key]: event.target.value.replace(/\s/g, '')})}/></label>)}
      <button className="db-button" type="submit" disabled={busy || !file}>{busy ? '영상 분석 중…' : '영상 검토'}</button>
    </form>}
    {error && <p className="warning" role="alert">{error}</p>}
    {result && <div className="inspection-results"><h4>관측 결과 · 실제 성능 미검증</h4><p>표본 {result.frames_sampled}개 · 관측 {result.observed_duration_s}초</p>
      {Object.entries(colorNames).map(([key, label]) => <p key={key}>{label}: {colorStates[result.states?.[key]?.state] || '미확인'}{result.states?.[key]?.reason ? ` · ${diagnosticReasons[result.states[key].reason] || '판정 근거 부족'}` : ''}</p>)}
      {result.evidence_images?.map((image, index) => <img key={index} src={'data:image/png;base64,' + image} alt={index === 0 ? '첫 관측 표본과 판정 영역' : '마지막 관측 표본과 판정 영역'} style={{maxWidth: '48%', marginRight: '2%'}}/>)}
    </div>}
  </section>;
}

async function call(path, options = {}) {
  const response = await fetch(path, {cache: 'no-store', ...options});
  const data = await response.json();
  if (!response.ok) throw new Error(errors[data?.error?.code] || '요청을 처리하지 못했습니다.');
  return data;
}

export default function Missions({role = 'operator'}) {
  const [missions, setMissions] = useState(null);
  const [selected, setSelected] = useState(null);
  const [events, setEvents] = useState([]);
  const [recordings, setRecordings] = useState([]);
  const [error, setError] = useState('');
  const [refreshError, setRefreshError] = useState('');
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState('simulation');
  const [scenario, setScenario] = useState('normal');
  const [colour, setColour] = useState('green');
  const [pageNumber, setPageNumber] = useState(0);
  const [cursors, setCursors] = useState([null]);
  const [nextCursor, setNextCursor] = useState(null);
  const cursorRef = useRef(null);
  const selectedRef = useRef(null);
  const requestIds = useRef({simulation: null, gazebo: null, gazebo_inspection: null, gazebo_return: null});
  const generation = useRef(0);
  const [btNode, setBtNode] = useState(null);   // running BT action node (checklist 19) / 실행 중 BT 액션 노드
  useEffect(() => {
    if (!selected) { setBtNode(null); return undefined; }
    let stop = false;
    const poll = () => fetch('/api/gazebo/live', {cache: 'no-store'})
      .then(response => { if (!response.ok) throw new Error(); return response.json(); })
      .then(live => { if (!stop) setBtNode(live.mission_id === selected ? live.bt_node : null); })
      .catch(() => { if (!stop) setBtNode(null); });
    poll();
    const timer = setInterval(poll, 2000);
    return () => { stop = true; clearInterval(timer); };
  }, [selected]);
  async function refresh() {
    const current = ++generation.current;
    try {
      const query = new URLSearchParams({limit: '50'});
      if (cursorRef.current) query.set('cursor', cursorRef.current);
      const data = await call(`/api/missions?${query}`);
      const id = selectedRef.current;
      const detail = id ? await call(`/api/missions/${id}/events`) : {events: []};
      // Rosbag locations, paths only (prd/mission-rosbag.md R4); older servers lack the route. / 경로만, 없으면 빈 목록
      const bags = id ? await call(`/api/missions/${id}/recordings`).catch(() => ({recordings: []})) : {recordings: []};
      if (current !== generation.current) return;
      setMissions(data.missions); setNextCursor(data.next_cursor ?? null); setEvents(detail.events); setRecordings(bags.recordings || []); setRefreshError('');
    } catch (failure) { if (current === generation.current) setRefreshError(failure.message); }
  }
  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, 2000);
    return () => { generation.current++; clearInterval(timer); };
  }, []);
  function select(id) { selectedRef.current = id; setSelected(id); setEvents([]); refresh(); }
  function page(index, cursor) { cursorRef.current = cursor; setPageNumber(index); selectedRef.current = null; setSelected(null); setEvents([]); refresh(); }
  function nextPage() { if (nextCursor) { setCursors([...cursors.slice(0, pageNumber + 1), nextCursor]); page(pageNumber + 1, nextCursor); } }
  async function create() {
    setBusy(true); setError('');
    try {
      const withScenario = mode.startsWith('station_') || mode === 'tour';
      const key = withScenario ? `${mode}:${scenario}` : mode === 'fetch' || mode === 'inspect_fetch' ? `${mode}:${colour}` : mode;
      if (!requestIds.current[key]) requestIds.current[key] = crypto.randomUUID();
      const parameters = withScenario ? {scenario} : mode === 'fetch' || mode === 'inspect_fetch' ? {colour} : {};
      const data = await call('/api/missions', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({request_id: requestIds.current[key], ...kinds[mode], parameters})});
      requestIds.current[key] = null; cursorRef.current = null; setCursors([null]); setPageNumber(0); select(data.id);
    } catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  async function command(action) {
    if (!selected) return;
    setBusy(true); setError('');
    try { await call(`/api/missions/${selected}/${action}`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'}); await refresh(); }
    catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  const mission = missions?.find(item => item.id === selected);
  const inspectionColors = mission?.kind === 'inspect_stack_light' && mission.state === 'succeeded' ? mission.result?.colors : null;
  return <div className="content"><header className="page-header"><div><p className="eyebrow"><span/> MISSION CONTROL</p><h1>임무 관리<span className="title-dot">.</span></h1><p className="subtitle">모의 임무와 Gazebo 주행·경광등 점검을 시험합니다.</p></div><div className="header-meta"><div className="badge">시뮬레이션 전용</div><span>실제 로봇은 움직이지 않습니다</span></div></header>
    <div className="overview-notice attention"><span className="notice-icon">!</span><div><b>시뮬레이션 전용</b><p>Gazebo 실행을 누르면 가상 환경을 자동으로 준비하고 완료 후 정리합니다. 실제 로봇은 움직이지 않습니다.</p></div></div>
    {role === 'viewer' && <p className="record-note">조회자 계정은 임무를 조회할 수 있습니다. 임무 생성·실행·취소는 운영자 계정이 필요합니다.</p>}
    {mode === 'inspect_fetch' && <p className="record-note">Gazebo 한 번 기동으로 정상 모형 점검 순회를 마친 뒤, 책상의 큐브를 사용자 지점으로 가져오고 출발점으로 돌아옵니다(약 12~15분).</p>}
    {mode === 'tour' && <p className="record-note">Gazebo에 경광등·밸브·게이지·통로 모형을 모두 준비한 뒤 BT가 지점을 차례로 돌며 점검합니다. 주행이 안 되는 지점은 실패로 기록하고 다음 지점으로 갑니다(약 5~8분).</p>}
    {mode.startsWith('station_') && <p className="record-note">Gazebo와 가상 점검 모형(선택한 상태)을 자동으로 준비하고, 점검 자세로 주행한 뒤 로봇 카메라로 판정합니다. 판정하지 못하면 정상으로 기록하지 않습니다.</p>}
    {mode === 'gazebo_inspection' && <p className="record-note">Gazebo와 가상 경광등 시험판을 자동으로 준비합니다. 준비에 시간이 걸릴 수 있습니다.</p>}
    {refreshError && <p className="warning" role="status">임무 목록을 갱신하지 못했습니다. {refreshError}</p>}
    {error && <p className="warning" role="alert">{error} <button type="button" className="dismiss-error" onClick={() => setError('')}>닫기</button></p>}
    <InspectionVideoReview role={role}/>
    <MemoryPanel/>
    <div className="mission-layout"><section className="panel"><div className="panel-head"><div><h3>시뮬레이션 임무 목록</h3><p>종류 선택 → 임무 생성 → 상세에서 실행 · 페이지당 50건</p></div><div className="mission-create"><label htmlFor="mission-mode">임무 종류</label><select id="mission-mode" value={mode} disabled={busy} onChange={event => {setMode(event.target.value); setScenario('normal');}}><option value="simulation">모의 점검</option><option value="gazebo">Gazebo 주행</option><option value="gazebo_inspection">Gazebo 경광등 점검</option><option value="gazebo_return">Gazebo 출발점 복귀</option><option value="station_gauge">Gazebo 게이지 점검</option><option value="station_valve">Gazebo 밸브 점검</option><option value="station_aisle">Gazebo 안전통로 점검</option><option value="tour">Gazebo 점검 순회</option><option value="fetch">Gazebo 물건 가져오기</option><option value="inspect_fetch">Gazebo 점검 후 물건 가져오기</option></select>{mode.startsWith('station_') && <><label htmlFor="mission-scenario">모형 상태</label><select id="mission-scenario" value={scenario} disabled={busy} onChange={event => setScenario(event.target.value)}><option value="normal">{scenarioNames.normal}</option><option value="abnormal">{scenarioNames.abnormal}</option></select></>}{(mode === 'fetch' || mode === 'inspect_fetch') && <><label htmlFor="fetch-colour">큐브 색</label><select id="fetch-colour" value={colour} disabled={busy} onChange={event => setColour(event.target.value)}>{Object.entries(cubeNames).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></>}{mode === 'tour' && <><label htmlFor="tour-scenario">순회 시나리오</label><select id="tour-scenario" value={scenario} disabled={busy} onChange={event => setScenario(event.target.value)}>{Object.entries(tourScenarioNames).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></>}<button className="db-button" type="button" disabled={busy || role !== 'operator'} onClick={create}>+ 임무 생성</button></div></div>
      {missions === null ? <p className="empty-state">임무를 불러오는 중입니다.</p> : missions.length === 0 ? <p className="empty-state">생성된 시뮬레이션 임무가 없습니다.</p> : <div className="mission-list">{missions.map(item => <button type="button" key={item.id} className={item.id === selected ? 'mission-item active' : 'mission-item'} onClick={() => select(item.id)}><span><b>{missionName(item)}</b><small>{item.id.slice(0, 8)} · {new Date(item.created_at).toLocaleString('ko-KR')}</small></span><span className="pill neutral">{missionLabel(item.state, item.mode) || '상태 미확인'}</span></button>)}</div>}<div className="mission-actions"><button className="db-button" type="button" disabled={pageNumber === 0} onClick={() => page(pageNumber - 1, cursors[pageNumber - 1])}>이전</button><button className="db-button" type="button" disabled={nextCursor === null} onClick={nextPage}>다음</button></div></section>
      <section className="panel"><div className="panel-head"><div><h3>임무 상세</h3><p>상태와 단계별 기록</p></div>{mission && <span className="pill neutral">{mission.mode === 'gazebo' ? 'GAZEBO' : 'SIMULATION'}</span>}</div>{!mission ? <p className="empty-state">목록에서 임무를 선택하거나 새 임무를 생성하세요.</p> : <><div className="mission-details"><div><span>상태</span><b>{missionLabel(mission.state, mission.mode) || '미확인'}</b></div><div><span>현재 단계</span><b>{stageLabel(mission.stage)}</b></div>{mission.mode === 'gazebo' && ['queued', 'running', 'cancel_requested'].includes(mission.state) && <div><span>BT 노드</span><b data-testid="bt-node">{btNode || '—'}</b></div>}<div><span>임무 ID</span><b className="mission-id">{mission.id}</b></div><div><span>결과 / 사유</span><b>{(mission.reason ? (reasons[mission.reason] || mission.reason) : null) || (mission.state === 'succeeded' ? (mission.mode === 'gazebo' ? 'Gazebo 주행 완료' : '모의 완료') : '—')}</b></div></div>{['interrupted', 'failed', 'canceled'].includes(mission.state) && <p className="record-note">다시 실행하려면 임무 종류를 선택하고 새 임무를 생성해 주세요.</p>}{stationNames[mission.kind] && <div className="inspection-results"><h4>가상 설비 점검 결과</h4>{mission.state === 'succeeded' ? <StationResult inspection={mission.result?.inspection}/> : <p className="record-note">확인된 점검 결과가 없습니다.</p>}<StationDiagnostics diagnostics={mission.state === 'failed' ? mission.result?.diagnostics : null}/></div>}{mission.kind === 'fetch_object' && <div className="inspection-results"><h4>물건 가져오기 결과</h4><FetchResult fetch={mission.result?.fetch} state={mission.state}/></div>}{mission.kind === 'inspect_and_fetch' && <div className="inspection-results"><h4>점검 순회 결과</h4><TourResult tour={mission.result?.tour} state={mission.state}/><h4>물건 가져오기 결과</h4><FetchResult fetch={mission.result?.fetch} state={mission.state}/></div>}{mission.kind === 'inspect_tour' && <div className="inspection-results"><h4>점검 순회 결과</h4><TourResult tour={mission.result?.tour} state={mission.state}/></div>}{mission.kind === 'inspect_stack_light' && <div className="inspection-results"><h4>가상 경광등 관측 결과</h4>{inspectionColors ? <div className="inspection-colors">{Object.entries(colorNames).map(([key, label]) => <div className="inspection-color" key={key}><span className={`inspection-lamp ${key} ${inspectionColors[key]?.state || 'unknown'}`} aria-hidden="true"/><span>{label}</span><b>{colorStates[inspectionColors[key]?.state] || '미확인'}</b></div>)}</div> : <p className="record-note">{mission.state === 'succeeded' ? '점검 결과를 확인할 수 없습니다.' : '확인된 점검 결과가 없습니다.'}</p>}<InspectionDiagnostics diagnostics={mission.state === 'failed' ? mission.result?.diagnostics : null}/></div>}<div className="mission-actions"><button className="db-button" type="button" disabled={busy || role !== 'operator' || mission.state !== 'created'} onClick={() => command('start')}>{mission.mode === 'gazebo' ? 'Gazebo 실행' : '모의 실행'}</button><button className="db-button" type="button" disabled={busy || role !== 'operator' || !['created', 'queued', 'running'].includes(mission.state)} onClick={() => command('cancel')}>{mission.mode === 'gazebo' ? 'Gazebo 취소' : '모의 취소'}</button>{mission.mode === 'gazebo' && mission.state === 'running' && ['gazebo_navigation', 'gazebo_returning'].includes(mission.stage) && <> <button type="button" disabled={busy || role !== 'operator'} onClick={() => command('pause')}>일시정지</button></>}{mission.mode === 'gazebo' && mission.state === 'running' && mission.stage === 'gazebo_paused' && <> <button type="button" disabled={busy || role !== 'operator'} onClick={() => command('resume')}>계속</button></>}</div><h4 className="mission-history-title">상태 이력</h4>{events.length ? <div className="mission-history">{events.map(event => <div key={event.version}><span className="event-dot"/><b>{missionLabel(event.state, mission.mode) || event.state}{event.stage ? ` · ${stageLabel(event.stage)}` : ''}</b><time>{new Date(event.recorded_at).toLocaleString('ko-KR')}</time></div>)}</div> : <p className="record-note">이력을 불러오는 중입니다.</p>}<h4 className="mission-history-title">rosbag 기록</h4>{recordings.length ? <div className="mission-history">{recordings.map((rec, i) => <div key={i}><span className="event-dot"/><b className="mission-id">{rec.location}</b><time>{rec.kind === 'snapshot' ? '오류 스냅샷 · ' : ''}{new Date(rec.recorded_at).toLocaleString('ko-KR')}</time></div>)}</div> : <p className="record-note">저장된 rosbag 경로가 없습니다.</p>}</>}</section></div></div>;
}
