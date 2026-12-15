import React from 'react';

// /diagnostics from jetrover_diagnostics, via the ROS monitor snapshot (prd/diagnostics.md D4). Read-only.
// 한글: 진단 노드의 항목별 상태(OK/WARN/ERROR/STALE). 수신율은 위 "센서 모니터링"과 별도 계산이라 값이 조금 다를 수 있다.
const LABEL = {OK: '정상', WARN: '주의', ERROR: '오류', STALE: '미확인'};

export default function Diagnostics({robot}) {
  const diag = robot?.status === 'monitoring' ? robot?.diagnostics : null;
  const items = diag?.items || [];
  return <section className="panel diagnostics-panel" aria-label="진단 상태">
    <div className="panel-head"><div><h3>진단 상태</h3><p>{diag ? `진단 노드 /diagnostics · ${diag.age_seconds}초 전` : '진단 노드 미수신 (jetrover_diagnostics 실행 필요)'}</p></div><span className="panel-symbol" aria-hidden="true">✚</span></div>
    {!items.length ? <p className="empty-state" role="status">표시할 진단 항목이 없습니다.</p> :
      <div className="sensor-list">{items.map(item => <div className="sensor-row" key={item.name}>
        <div className="sensor-name"><div><b>{item.name.replace(/^jetrover\//, '')}</b><small>{item.message}</small></div></div>
        <div className="sensor-value"><b className={`pill diag-${item.level.toLowerCase()}`}>{LABEL[item.level] || item.level}</b></div>
      </div>)}</div>}
    <p className="sensor-disclaimer"><span>ⓘ</span> 오류·주의 진입과 복구는 아래 "최근 운영 기록"에 남습니다. 진단은 감시만 하며 로봇을 제어하지 않습니다.</p>
  </section>;
}
