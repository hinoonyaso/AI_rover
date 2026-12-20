import React, {useEffect, useState} from 'react';
import {missionLabel, missionName, stageLabel} from './Missions.jsx';

export default function RobotView({data, statusError, onNavigate}) {
  const [tick, setTick] = useState(Date.now());
  const [imageError, setImageError] = useState(false);
  const [pose, setPose] = useState(null);
  const [live, setLive] = useState(null);   // global path + BT node of the running Gazebo mission / 경로·BT 노드
  const [missions, setMissions] = useState(null);
  const [places, setPlaces] = useState(null);
  const [placesError, setPlacesError] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/places', {cache: 'no-store', signal: controller.signal})
      .then(response => { if (!response.ok) throw new Error(); return response.json(); })
      .then(result => { setPlaces(result.places); setPlacesError(false); })
      .catch(error => { if (error.name !== 'AbortError') setPlacesError(true); });
    return () => controller.abort();
  }, []);
  const [missionError, setMissionError] = useState(false);
  const [hasOlderMissions, setHasOlderMissions] = useState(false);
  useEffect(() => {
    const timer = setInterval(() => setTick(Date.now()), 2000);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/gazebo/pose', {cache: 'no-store', signal: controller.signal})
      .then(response => { if (!response.ok) throw new Error(); return response.json(); })
      .then(setPose).catch(error => { if (error.name !== 'AbortError') setPose(null); });
    return () => controller.abort();
  }, [tick]);
  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/gazebo/live', {cache: 'no-store', signal: controller.signal})
      .then(response => { if (!response.ok) throw new Error(); return response.json(); })
      .then(setLive).catch(error => { if (error.name !== 'AbortError') setLive(null); });
    return () => controller.abort();
  }, [tick]);
  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/missions?limit=50', {cache: 'no-store', signal: controller.signal})
      .then(response => { if (!response.ok) throw new Error(); return response.json(); })
      .then(result => { setMissions(result.missions); setHasOlderMissions(Boolean(result.next_cursor)); setMissionError(false); })
      .catch(error => { if (error.name !== 'AbortError') setMissionError(true); });
    return () => controller.abort();
  }, [tick]);
  // Named places (semantic map, prd/semantic-map-memory.md S2); places sharing a pose share one marker.
  // 한글: 의미 지도 장소. 같은 자세의 장소는 표시 하나로 묶는다.
  const placeGroups = Object.values((places || []).reduce((groups, place) => {
    const key = `${place.pose.x.toFixed(2)},${place.pose.y.toFixed(2)}`;
    (groups[key] = groups[key] || {pose: place.pose, names: []}).names.push(place.name);
    return groups;
  }, {}));
  const activeMission = missions?.find(item => ['queued', 'running', 'cancel_requested'].includes(item.state));
  const px = pose ? (pose.x + 1.254) / 0.05 : null;
  const py = pose ? 68 - (pose.y + 1.184) / 0.05 : null;
  const inMap = pose && px >= 0 && px <= 83 && py >= 0 && py <= 68;
  // Nav2 global path (/plan) in the same map pixels as the pose. / 위치와 같은 지도 픽셀의 전역 경로.
  const pathPoints = live?.path?.length > 1 ? live.path.map(([x, y]) => `${((x + 1.254) / 0.05).toFixed(2)},${(68 - (y + 1.184) / 0.05).toFixed(2)}`).join(' ') : null;
  const boxes = data?.robot?.detection_boxes;
  return <div className="content"><header className="page-header"><div><p className="eyebrow"><span/> ROBOT MONITORING</p><h1>로봇 관제<span className="title-dot">.</span></h1><p className="subtitle">카메라와 저장된 지도를 확인합니다.</p></div><div className="header-meta"><div className="badge">읽기 전용</div><span>로봇 제어 미연결</span></div></header>
    <div className="robot-grid"><section className="panel camera-panel"><div className="panel-head"><div><h3>카메라 미리보기</h3><p>컬러 카메라 · 약 2초마다 갱신</p></div><span className="panel-symbol" aria-hidden="true">◧</span></div><div className="camera-frame"><img src={`/api/camera/preview?t=${tick}`} alt="로봇 컬러 카메라 미리보기" onError={() => setImageError(true)} onLoad={() => setImageError(false)} style={{visibility: imageError ? 'hidden' : 'visible'}}/>{!imageError && boxes && <svg className="detection-overlay" viewBox={`0 0 ${boxes.width} ${boxes.height}`} preserveAspectRatio="xMidYMid meet" aria-label="YOLO 검출 상자">{boxes.boxes.map((box, i) => <g key={i}><rect x={box.x} y={box.y} width={box.w} height={box.h} fill="none" stroke="#ffd23f" strokeWidth={Math.max(2, boxes.width / 320)}/><text x={box.x + 3} y={Math.max(box.y - 4, 14)} fontSize={Math.max(12, boxes.width / 40)} fill="#ffd23f" stroke="#16221e" strokeWidth="3" paintOrder="stroke">{box.label} {Math.round(box.score * 100)}%</text></g>)}</svg>}{imageError && <div className="camera-placeholder" role="status"><b>카메라 영상 미확인</b><span>카메라 토픽과 모니터 연결을 확인해 주세요.</span></div>}</div><p className="record-note">실시간 동영상이 아닌 주기적 정지 화면입니다. 지연될 수 있으므로 안전 판단에 사용하지 마세요.{boxes ? ` YOLO 상자 ${boxes.boxes.length}개는 최근 3초 안의 검출이며 화면과 시점이 다를 수 있습니다.` : ' YOLO 검출 없음 또는 미수신.'}</p></section>
    <section className="panel map-panel"><div className="panel-head"><div><h3>저장된 지도</h3><p>lap2_20261005 · Gazebo 위치</p></div><span className="panel-symbol" aria-hidden="true">⌖</span></div><div className="map-frame"><svg viewBox="0 0 83 68" role="img" aria-label="저장 지도와 Gazebo 위치"><image href="/saved-map.png" width="83" height="68"/>{pathPoints && <polyline points={pathPoints} fill="none" stroke="#e0782f" strokeWidth="0.8" strokeLinejoin="round" strokeDasharray="1.6 0.8" data-testid="global-path"/>}{placeGroups.map(group => <g key={group.names.join()} transform={`translate(${(group.pose.x + 1.254) / 0.05} ${68 - (group.pose.y + 1.184) / 0.05})`}><rect x="-1.3" y="-1.3" width="2.6" height="2.6" transform="rotate(45)" fill="#2f6fdb" stroke="white" strokeWidth="0.5"/><text x="2.2" y="0.9" fontSize="2.4" fill="#1d3b73" stroke="white" strokeWidth="0.35" paintOrder="stroke">{group.names.join(' · ')}</text></g>)}{inMap && <g transform={`translate(${px} ${py}) rotate(${-pose.yaw * 180 / Math.PI})`}><circle r="2.5" fill="#16a06f" stroke="white" strokeWidth="0.7"/><path d="M 0 -1.4 L 4 0 L 0 1.4 Z" fill="white"/></g>}</svg></div><p className="record-note">{inMap ? `시뮬레이션 위치: ${pose.x.toFixed(2)}, ${pose.y.toFixed(2)} m` : pose ? 'Gazebo 위치가 지도 범위 밖입니다.' : 'Gazebo 위치 미확인'}{pathPoints ? ' · 주황 점선은 Nav2 전역 경로' : ''}{live?.bt_node ? ` · BT 노드 ${live.bt_node}` : ''} · 저장 지도이며 실제 로봇 위치가 아닙니다.</p>{places && <div className="record-note"><b>등록 장소 (의미 지도)</b>{places.map(place => <p key={place.id}>◆ {place.name} · {({start: '출발점', inspection: '점검 지점', aisle: '통로', waypoint: '경유지', charger: '충전 위치'})[place.type] || place.type} · ({place.pose.x.toFixed(2)}, {place.pose.y.toFixed(2)}) m · 별칭 {place.aliases.join(', ') || '없음'}</p>)}<p>조회 전용입니다. 장소로 주행하는 기능은 아직 없습니다.</p></div>}{placesError && <p className="warning">등록 장소를 불러오지 못했습니다.</p>}</section>
    <section className="panel mission-panel"><div className="panel-head"><div><h3>시뮬레이션 임무</h3><p>모의 및 Gazebo 임무 현황</p></div><span className="pill neutral">{missionError ? '확인 불가' : activeMission ? missionLabel(activeMission.state, activeMission.mode) : missions ? '최근 임무 확인됨' : '확인 중'}</span></div><p className="mission-empty">{missionError ? '임무 상태를 불러오지 못했습니다.' : activeMission ? `${missionName(activeMission)} · ${missionLabel(activeMission.state, activeMission.mode)} · ${stageLabel(activeMission.stage)}` : missions ? (hasOlderMissions ? '최근 50개 임무 중 진행 중인 임무가 없습니다. 전체 기록은 임무 관리에서 확인하세요.' : '현재 진행 중인 시뮬레이션 임무가 없습니다.') : '임무 상태를 확인하고 있습니다.'}</p><button type="button" className="db-button" onClick={() => onNavigate('missions')}>임무 관리로 이동</button><p className="record-note">실제 로봇 임무 관리자는 연결되지 않았습니다.</p></section>
    <section className="panel mission-panel"><div className="panel-head"><div><h3>관제 연결</h3><p>데이터 제공 상태</p></div></div><div className="service-list"><div className="service-row"><span>관제 서버</span><b className={statusError ? 'pill neutral' : data ? 'pill online' : 'pill neutral'}>{statusError ? '연결 끊김' : data ? '연결됨' : '확인 중'}</b></div><div className="service-row"><span>Gazebo 위치</span><b className={pose ? 'pill online' : 'pill neutral'}>{pose ? '수신 중' : '미확인'}</b></div><div className="service-row"><span>실제 임무 관리자</span><b className="pill neutral">미연결</b></div></div></section></div>
  </div>;
}
