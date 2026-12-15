import assert from 'node:assert/strict';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {createServer} from 'vite';

const vite = await createServer({server: {middlewareMode: true}, appType: 'custom', logLevel: 'silent'});
try {
  const {Dashboard} = await vite.ssrLoadModule('/src/App.jsx');
  const robot = {status: 'monitoring', snapshot_age_seconds: 1, battery_voltage: 12.3, battery_age_seconds: 2,
    streams: {imu: {hz: 10, age_seconds: 1}, scan: {hz: null, age_seconds: 2}, camera: {hz: null, age_seconds: null}}};
  const data = {robot, database: 'connected', host: {timestamp: '2026-11-15T00:00:00Z', cpu_percent: 10, memory_percent: 20, memory_used_gb: 1, memory_total_gb: 8, disk_percent: 30, disk_free_gb: 5, temperature_c: 40}};
  const ok = {data: {database: 'connected', events: [], samples: []}, error: false};
  const render = overrides => renderToStaticMarkup(React.createElement(Dashboard, {data, statusError: false, events: ok, history: ok, now: 100000, receivedAt: 100000, ...overrides}));
  // Diagnostics panel (prd/diagnostics.md D4) / 진단 상태 패널
  assert.ok(render().includes('진단 노드 미수신'));
  const diagRobot = {...robot, diagnostics: {age_seconds: 1.2, items: [
    {name: 'jetrover/sensor/lidar', level: 'ERROR', message: 'never received'},
    {name: 'jetrover/battery', level: 'OK', message: '12.50 V'}]}};
  const diagHtml = render({data: {...data, robot: diagRobot}});
  assert.ok(diagHtml.includes('sensor/lidar') && diagHtml.includes('pill diag-error') && diagHtml.includes('오류'));
  assert.ok(diagHtml.includes('1.2초 전') && diagHtml.includes('pill diag-ok'));
  assert.ok(!render({data: {...data, robot: {...diagRobot, status: 'monitor_unavailable'}}}).includes('pill diag-error'));
  const {default: Knowledge} = await vite.ssrLoadModule('/src/Knowledge.jsx');
  const operatorKnowledge = renderToStaticMarkup(React.createElement(Knowledge, {role: 'operator'}));
  const viewerKnowledge = renderToStaticMarkup(React.createElement(Knowledge, {role: 'viewer'}));
  assert.ok(operatorKnowledge.includes('답변 (EXAONE 우선)'));
  assert.ok(operatorKnowledge.includes('색인 백업'));
  assert.ok(viewerKnowledge.includes('답변 (EXAONE 우선)'));
  assert.ok(!viewerKnowledge.includes('색인 백업'));
  const {InspectionDiagnostics} = await vite.ssrLoadModule('/src/Missions.jsx');
  const diagnosticHtml = renderToStaticMarkup(React.createElement(InspectionDiagnostics, {diagnostics: {
    received: 12, window_frames: 3, invalid_time: 2, gap_resets: 1, invalid_format: 0,
    color_reasons: {red: 'fixture_not_found'},
  }}));
  for (const value of ['수신 영상 12개', '시각 오류 2개', '시험판의 위치']) assert.ok(diagnosticHtml.includes(value), value);
  const {RobotMicrophone} = await vite.ssrLoadModule('/src/Voice.jsx');
  const robotOperator = renderToStaticMarkup(React.createElement(RobotMicrophone, {role: 'operator'}));
  const robotViewer = renderToStaticMarkup(React.createElement(RobotMicrophone, {role: 'viewer'}));
  assert.ok(robotOperator.includes('Hello Hiwonder') && robotOperator.includes('>듣기 시작</button>'));
  assert.ok(!robotViewer.includes('>듣기 시작</button>') && robotViewer.includes('운영자만'));
  const {stageLabel} = await vite.ssrLoadModule('/src/Missions.jsx');
  assert.equal(stageLabel('gazebo_paused'), '일시정지(목표 유지)');
  // Gauge / valve / aisle results and diagnostics (prd/equipment-inspection.md I7). / 설비 점검 결과 표시
  const {StationResult, StationDiagnostics, missionName} = await vite.ssrLoadModule('/src/Missions.jsx');
  const gaugeHtml = renderToStaticMarkup(React.createElement(StationResult, {inspection: {station: 'gauge_a', type: 'gauge', state: 'abnormal', frames: 8, read_frames: 8, value: 7.49, unit: 'bar', normal_range: [2, 4]}}));
  for (const value of ['7.49 bar', '이상', '2~4 bar']) assert.ok(gaugeHtml.includes(value), value);
  const aisleHtml = renderToStaticMarkup(React.createElement(StationResult, {inspection: {station: 'aisle_a', type: 'aisle', state: 'abnormal', frames: 8, read_frames: 8, aisle: 'blocked', coverage: 0.93, objects: [{x: 0.8, y: 1.37, size_x: 0.15, size_y: 0.15, height: 0.05}]}}));
  for (const value of ['막힘', '높이 5 cm', '관측 비율 93%']) assert.ok(aisleHtml.includes(value), value);
  const stationDiag = renderToStaticMarkup(React.createElement(StationDiagnostics, {diagnostics: {station: 'gauge_a', type: 'gauge', reason: 'insufficient_readings', frame_reasons: ['dial_not_found'], colour: 40, depth: 0, tf_missing: 0}}));
  assert.ok(stationDiag.includes('눈금판을 찾지 못했습니다') && stationDiag.includes('수신 컬러 40개'));
  assert.equal(missionName({kind: 'inspect_valve', mode: 'gazebo'}), 'Gazebo 밸브 점검');
  // Robot memory list (prd/semantic-map-memory.md M3). / 로봇 기억 목록
  const {MemoryList} = await vite.ssrLoadModule('/src/Missions.jsx');
  const memoryHtml = renderToStaticMarkup(React.createElement(MemoryList, {rows: [{id: 3, recorded_at: '2026-12-04T01:25:00+00:00', kind: 'inspection', subject: 'gauge_a', summary: '압력 게이지 7.53 bar 이상', source_name: 'Gazebo 시뮬레이션'}]}));
  for (const value of ['압력 게이지 7.53 bar 이상', 'Gazebo 시뮬레이션', '점검']) assert.ok(memoryHtml.includes(value), value);
  assert.ok(renderToStaticMarkup(React.createElement(MemoryList, {rows: []})).includes('아직 기록이 없습니다'));
  assert.equal(stageLabel('gazebo_returning'), '출발점으로 복귀 중');
  const missionPage = render({page: 'missions'});
  for (const label of ['임무 관리', '시뮬레이션 전용', '임무 생성', 'Gazebo 출발점 복귀']) assert.ok(missionPage.includes(label), label);
  const robotPage = render({page: 'robot'});
  for (const label of ['카메라 미리보기', '저장된 지도', '실제 로봇 임무 관리자는 연결되지 않았습니다']) assert.ok(robotPage.includes(label), label);
  const normal = render({});
  for (const value of ['12.30 V', '10 Hz', '주기 계산 중', '수신 미확인', '표시할 지표 기록이 없습니다', '표시할 운영 기록이 없습니다']) assert.ok(normal.includes(value), value);
  const stale = render({now: 110000, statusError: true});
  assert.ok(stale.includes('서버 연결 끊김'));
  assert.ok(stale.includes('이전 값'));
  assert.ok(!stale.includes('12.30 V'));
  assert.ok(!stale.includes('10 Hz'));
  const failed = render({events: {data: {database: 'unavailable', events: []}, error: false}, history: {data: null, error: true}});
  assert.ok(failed.includes('데이터베이스를 사용할 수 없습니다'));
  assert.ok(failed.includes('데이터를 가져오지 못했습니다'));
  const restored = render({history: {data: {database: 'connected', samples: [{recorded_at: '2026-11-15T01:00:00', cpu_percent: 15, memory_percent: 20, disk_percent: 30, temperature_c: null}]}, error: false}});
  assert.ok(restored.includes('15%'));
  assert.ok(restored.includes('DB 기록 시각의 시간대는 미확인'));
  console.log('Dashboard rendering: normal, stale, failure, and recovery cases passed');
} finally {
  await vite.close();
}
