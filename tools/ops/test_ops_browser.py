"""Firefox interaction test of the ops data panels (prd/ops-data-completion.md P10).

Builds the frontend into a scratch directory (the deployed frontend/dist is never touched), seeds a disposable
SQLite file, then clicks through: open alerts -> ack, detections table, event search -> "더 보기".
Run with the ops venv python: ~/.local/share/jetinspect-ops/venv/bin/python test_ops_browser.py
한글: 경보 확인·검출 표·이벤트 검색과 더 보기를 Firefox로 눌러 본다. 배포 dist는 건드리지 않고 임시 폴더에 빌드한다.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from sqlalchemy import create_engine, text

from test_mission_browser import call, wait_for

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'backend'))
import ops_store  # noqa: E402

PYTHON = Path.home() / '.local/share/jetinspect-ops/venv/bin/python'
NODE_BIN = Path.home() / '.local/share/jetinspect-ops/node/bin'
PORT, DRIVER = 18765, 18444


def seed(path):
    e = create_engine('sqlite:///' + str(path))
    ops_store.ensure_schema(e)
    with e.begin() as c:
        c.execute(text('CREATE TABLE robot_events (id INTEGER PRIMARY KEY AUTOINCREMENT, '
                       'recorded_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP, severity TEXT, source TEXT, message TEXT)'))
        for i in range(25):
            c.execute(text("INSERT INTO robot_events (severity, source, message) VALUES ('error', 'diagnostics', :m)"),
                      {'m': f'jetinspect/lidar: ERROR no /scan #{i}'})
        c.execute(text("INSERT INTO robot_events (severity, source, message) VALUES ('info', 'diagnostics', 'camera ok')"))
    ops_store.apply_transitions(e, [('jetinspect/lidar', 'ERROR', 'no /scan for 5 s')])
    ops_store.record_detections(e, [{'source': 'yolo', 'label': 'person', 'count': 2, 'max_score': 0.91,
                                     'mission_id': None}])
    e.dispose()


def main():
    with tempfile.TemporaryDirectory(dir='/tmp') as tmp:
        dist = Path(tmp) / 'dist'
        env = os.environ.copy()
        env['PATH'] = f'{NODE_BIN}:{env["PATH"]}'
        subprocess.run(['npx', 'vite', 'build', '--outDir', str(dist), '--emptyOutDir'], cwd=ROOT / 'frontend', env=env,
                       check=True, stdout=subprocess.DEVNULL, timeout=180)
        seed(Path(tmp) / 'ops.db')
        env.update({'MISSION_BROWSER_TEST_DB': str(Path(tmp) / 'missions.db'), 'OPS_BROWSER_TEST_DB': str(Path(tmp) / 'ops.db'),
                    'BROWSER_TEST_DIST': str(dist), 'PYTHONPATH': str(ROOT / 'backend') + ':' + str(ROOT)})
        def start_server():
            return subprocess.Popen([str(PYTHON), '-m', 'uvicorn', 'browser_test_server:app', '--host', '127.0.0.1',
                                     '--port', str(PORT)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        server = start_server()
        driver = subprocess.Popen(['geckodriver', '--host', '127.0.0.1', '--port', str(DRIVER)],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        session = None
        try:
            wait_for(lambda: call(f'http://127.0.0.1:{PORT}/api/alerts'))
            wait_for(lambda: call(f'http://127.0.0.1:{DRIVER}/status')['value']['ready'])
            session = call(f'http://127.0.0.1:{DRIVER}/session', 'POST', {'capabilities': {'alwaysMatch': {
                'browserName': 'firefox', 'moz:firefoxOptions': {'args': ['-headless']}}}})['value']['sessionId']
            base = f'http://127.0.0.1:{DRIVER}/session/{session}'
            call(base + '/url', 'POST', {'url': f'http://127.0.0.1:{PORT}/'})

            def element(xpath):
                return call(base + '/element', 'POST', {'using': 'xpath', 'value': xpath})['value']['element-6066-11e4-a52e-4f735466cecf']

            def click(xpath):
                found = wait_for(lambda: element(xpath))
                call(base + '/element/' + found + '/click', 'POST', {})

            def content():
                return call(base + '/execute/sync', 'POST', {'script': 'return document.body.innerText', 'args': []})['value']

            def has(*words, seconds=15):
                return wait_for(lambda: (body if all(w in (body := content()) for w in words) else None), seconds)

            # Open alert and the operator ack. / 열린 경보와 운영자 확인
            has('경보', 'jetinspect/lidar', 'no /scan for 5 s', '진행 중')
            click("//section[@aria-label='경보']//button[normalize-space(.)='확인']")
            has('경보를 확인 처리했습니다.', '확인 operator')
            assert call(f'http://127.0.0.1:{PORT}/api/alerts?open=true')['alerts'][0]['acknowledged_by'] == 'operator'
            # Detections table. / 검출 표
            has('최근 검출', 'person', '0.91')
            # Event search with a Korean device word, then the next page. / 한국어 장치 이름 검색과 다음 페이지
            box = wait_for(lambda: element("//input[@aria-label='검색어']"))
            call(base + '/element/' + box + '/value', 'POST', {'text': '라이다 오류'})
            click("//form[@class='event-search']//button[normalize-space(.)='검색']")
            has('검색어: lidar', '20건 표시', 'no /scan #24')
            click("//button[normalize-space(.)='더 보기']")
            has('25건 표시', 'no /scan #0')
            # No session on the test server -> /api/ws is refused -> 5 s polling still shows new alerts (P6 fallback).
            # 한글: 시험 서버엔 세션이 없어 WebSocket이 거부된다 → 5초 조회로도 새 경보가 보여야 한다.
            has('5초 조회')
            e = create_engine('sqlite:///' + str(Path(tmp) / 'ops.db'))
            ops_store.apply_transitions(e, [('jetinspect/camera', 'WARN', 'camera slow 9 Hz')])
            e.dispose()
            has('camera slow 9 Hz', seconds=12)
            # P11 on screen: DB outage -> error text, recovery -> rows back; server restart -> page recovers itself.
            # 한글: 화면에서 DB 중단·복구와 서버 재시작 후 자동 복구를 확인한다.
            db = Path(tmp) / 'ops.db'
            os.chmod(db, 0)
            try:
                has('경보를 가져오지 못했습니다.', '검출 기록을 가져오지 못했습니다.', seconds=12)
            finally:
                os.chmod(db, 0o600)
            has('camera slow 9 Hz', 'person', seconds=12)
            server.terminate()
            server.wait(timeout=10)
            has('경보를 가져오지 못했습니다.', seconds=12)
            server = start_server()
            has('camera slow 9 Hz', 'person', seconds=20)
            assert 'camera ok' not in content().split('오류·이벤트 이력 검색')[1]
            print('Firefox: alert ack, detections, event search with paging, polling fallback, DB outage and server restart recovery passed')
        finally:
            if session:
                try:
                    call(f'http://127.0.0.1:{DRIVER}/session/{session}', 'DELETE')
                except Exception:  # noqa: BLE001
                    pass
            for process in (driver, server):
                process.terminate()
            for process in (driver, server):
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


if __name__ == '__main__':
    main()
