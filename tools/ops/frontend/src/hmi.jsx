// Robot screen (1024x600, DP-1, no touch; checklist 20, prd/robot-screen-hmi.md). Output only: no buttons.
// Polls /api/hmi every 2 s; after 3 failed polls every value becomes "미확인" (stale values are never shown as live).
// 한글: 본체 화면(1024×600, 터치 없음). 출력 전용. 2초마다 /api/hmi를 읽고, 3회 연속 실패하면 모든 값을 "미확인"으로 바꾼다.
import React, {useEffect, useState} from 'react';
import {createRoot} from 'react-dom/client';
import {stageLabel} from './Missions.jsx';
import './hmi.css';

const BATTERY = {ok: ['정상', 'good'], caution: ['주의', 'warn'], charge: ['충전 필요', 'bad'], unknown: ['미확인', 'unknown']};
const ROBOT = {ok: ['정상', 'good'], warning: ['주의', 'warn'], error: ['오류', 'bad'], unknown: ['미확인', 'unknown']};
const MODE = {auto: ['자동 임무 중', 'good'], idle: ['대기', 'idle'], unknown: ['미확인', 'unknown']};
const MOTION = {returning: '출발점으로 복귀 중', canceling: '취소 중', paused: '일시정지', canceled: '마지막 임무 취소됨',
  aborted: '마지막 임무 비상 중단', none: ''};
const VOICE = {waiting_wake: ['호출어 기다리는 중', 'idle'], recording: ['듣는 중', 'good'], transcribing: ['알아듣는 중', 'good'],
  answering: ['답 찾는 중', 'good'], speaking: ['말하는 중', 'good'], off: ['음성 꺼짐', 'idle'], error: ['음성 오류', 'bad'],
  unknown: ['미확인', 'unknown']};
const STATES = {created: '생성됨', queued: '대기열', running: '실행 중', cancel_requested: '취소 요청', succeeded: '성공',
  failed: '실패', canceled: '취소', interrupted: '중단'};

// Simple face for the demo (optional item 6). / 데모용 단순 얼굴(선택 항목 6).
function Face({mood}) {
  const mouth = {listen: 'M 30 66 Q 50 72 70 66', speak: 'M 32 62 Q 50 80 68 62 Z', error: 'M 30 72 Q 50 60 70 72',
    idle: 'M 32 66 L 68 66'}[mood];
  return <svg className={`face ${mood}`} viewBox="0 0 100 100" aria-label={`표정 ${mood}`}><circle cx="50" cy="50" r="46"/>
    <circle className="eye" cx="34" cy="40" r={mood === 'listen' ? 8 : 6}/><circle className="eye" cx="66" cy="40" r={mood === 'listen' ? 8 : 6}/>
    <path className="mouth" d={mouth}/></svg>;
}

function Hmi() {
  const [data, setData] = useState(null);
  const [failures, setFailures] = useState(0);
  const [login, setLogin] = useState(false);
  const [clock, setClock] = useState(new Date());
  useEffect(() => {
    let stop = false;
    const poll = () => fetch('/api/hmi', {cache: 'no-store'})
      .then(r => { if (r.status === 401) { setLogin(true); throw new Error('login'); } if (!r.ok) throw new Error(); return r.json(); })
      .then(body => { if (!stop) { setData(body); setFailures(0); setLogin(false); } })
      .catch(() => { if (!stop) setFailures(n => n + 1); });
    poll();
    const timer = setInterval(() => { poll(); setClock(new Date()); }, 2000);
    return () => { stop = true; clearInterval(timer); };
  }, []);
  const lost = failures >= 3 || !data;
  const d = lost ? null : data;
  const [battery, batteryClass] = BATTERY[d?.battery.level || 'unknown'];
  const [robot, robotClass] = ROBOT[d?.robot.level || 'unknown'];
  const [mode, modeClass] = MODE[d?.mode || 'unknown'];
  const [voice, voiceClass] = VOICE[d?.voice.stage || 'unknown'];
  const mood = !d ? 'error' : d.voice.stage === 'speaking' || d.voice.stage === 'answering' ? 'speak'
    : ['recording', 'transcribing'].includes(d.voice.stage) ? 'listen' : d.robot.level === 'error' ? 'error' : 'idle';
  const mission = d?.mission;
  return <div className="hmi">
    <header><b>JetInspect-M</b><span className={`mode ${modeClass}`} data-testid="hmi-mode">{mode}</span><time>{clock.toLocaleTimeString('ko-KR', {hour: '2-digit', minute: '2-digit'})}</time></header>
    {lost && <div className="banner bad" role="alert" data-testid="hmi-lost">{login ? '로그인 필요 — 로그인 없이는 로봇 본체에서만 표시됩니다' : '관제 서버 연결 끊김 — 값 미확인'}</div>}
    {d && MOTION[d.motion] && <div className="banner warn" data-testid="hmi-motion">{MOTION[d.motion]}</div>}
    <main>
      <section className="tile wide"><h2>현재 임무</h2>{mission ? <><p className="big">{mission.name}</p><p>{STATES[mission.state] || mission.state} · {stageLabel(mission.stage)}{mission.elapsed_s != null ? ` · ${Math.floor(mission.elapsed_s / 60)}분 ${Math.round(mission.elapsed_s % 60)}초` : ''}{mission.mode === 'gazebo' ? ' · 시뮬레이션' : ''}</p></> : <p className="big muted" data-testid="hmi-no-mission">{d ? (d.missions_available ? '실행 중인 임무 없음' : '임무 기록 미확인') : '미확인'}</p>}
        {d?.last_mission && <p className="small">지난 임무: {d.last_mission.name} · {STATES[d.last_mission.state] || d.last_mission.state}</p>}</section>
      <section className={`tile ${batteryClass}`}><h2>배터리</h2><p className="big" data-testid="hmi-battery">{d?.battery.voltage != null ? `${d.battery.voltage.toFixed(1)} V` : '—'}</p><p>{battery}</p></section>
      <section className={`tile ${robotClass}`}><h2>로봇 상태</h2><p className="big" data-testid="hmi-robot">{robot}</p><p className="small">{d?.robot.problems.join(', ') || (d ? '진단 이상 없음' : '')}</p></section>
      <section className={`tile ${voiceClass}`}><h2>음성</h2><div className="voice"><Face mood={mood}/><p className="big" data-testid="hmi-voice">{voice}</p></div></section>
      <section className="tile"><h2>수동 조작</h2><p className="big muted">미확인</p><p className="small">게임패드 신호 없음</p></section>
    </main>
    <footer>출력 전용 화면 · 비상정지는 이 화면에 의존하지 않습니다</footer>
  </div>;
}

createRoot(document.getElementById('root')).render(<Hmi/>);
