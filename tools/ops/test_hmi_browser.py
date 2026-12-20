"""Firefox 1024x600 test of the robot screen /hmi/ (checklist 20, prd/robot-screen-hmi-test-plan.md H2).

Builds the frontend into a scratch directory (frontend/dist is never touched). browser_test_server serves /api/hmi
from a JSON file this test rewrites (backend/hmi_summary.py output shapes); deleting it makes the API fail.
Checks: normal, mission running + voice, return/cancel banners, outage after 3 failed polls -> 미확인, recovery,
layout fits 1024x600 without scrolling. Screenshots go to the given folder (default: scratch, deleted).
Run: ~/.local/share/jetinspect-ops/venv/bin/python test_hmi_browser.py [SCREENSHOT_DIR]
한글: 본체 화면을 Firefox 1024×600으로 시험한다(정상·임무·음성·복귀/취소·끊김→미확인·복구·스크롤 없음).
"""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from test_mission_browser import call, wait_for

ROOT = Path(__file__).resolve().parent
PYTHON = Path.home() / '.local/share/jetinspect-ops/venv/bin/python'
NODE_BIN = Path.home() / '.local/share/jetinspect-ops/node/bin'
PORT, DRIVER = 18765, 18444

IDLE = {'generated_at': 0, 'monitor': True, 'battery': {'voltage': 11.92, 'level': 'ok'},
        'robot': {'level': 'ok', 'problems': []}, 'missions_available': True, 'mission': None,
        'last_mission': {'kind': 'inspect_tour', 'name': '점검 순회', 'state': 'succeeded', 'reason': 'tour_completed',
                         'finished_at': None},
        'mode': 'idle', 'manual': 'unknown', 'motion': 'none', 'voice': {'stage': 'waiting_wake', 'running': True}}
RUNNING = {**IDLE, 'battery': {'voltage': 10.41, 'level': 'caution'},
           'robot': {'level': 'warning', 'problems': ['jetrover/sensor/lidar']},
           'mission': {'kind': 'inspect_tour', 'name': '점검 순회', 'state': 'running', 'stage': 'gazebo_navigation',
                       'mode': 'gazebo', 'elapsed_s': 75.0},
           'mode': 'auto', 'voice': {'stage': 'recording', 'running': True}}
RETURNING = {**RUNNING, 'mission': {**RUNNING['mission'], 'kind': 'return_to_start', 'name': '출발점 복귀',
                                    'stage': 'gazebo_returning'}, 'motion': 'returning',
             'voice': {'stage': 'speaking', 'running': True}}
CANCELED = {**IDLE, 'last_mission': {**IDLE['last_mission'], 'state': 'canceled'}, 'motion': 'canceled',
            'battery': {'voltage': 9.7, 'level': 'charge'}, 'robot': {'level': 'error', 'problems': ['jetrover/base']}}


def main():
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    with tempfile.TemporaryDirectory(dir='/tmp') as tmp:
        dist, state = Path(tmp) / 'dist', Path(tmp) / 'hmi.json'
        env = os.environ.copy()
        env['PATH'] = f'{NODE_BIN}:{env["PATH"]}'
        subprocess.run(['npx', 'vite', 'build', '--outDir', str(dist), '--emptyOutDir'], cwd=ROOT / 'frontend', env=env,
                       check=True, stdout=subprocess.DEVNULL, timeout=180)
        state.write_text(json.dumps(IDLE))
        env.update({'MISSION_BROWSER_TEST_DB': str(Path(tmp) / 'missions.db'), 'BROWSER_TEST_HMI_FILE': str(state),
                    'BROWSER_TEST_DIST': str(dist), 'PYTHONPATH': str(ROOT / 'backend') + ':' + str(ROOT)})
        server = subprocess.Popen([str(PYTHON), '-m', 'uvicorn', 'browser_test_server:app', '--host', '127.0.0.1',
                                   '--port', str(PORT)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        driver = subprocess.Popen(['geckodriver', '--host', '127.0.0.1', '--port', str(DRIVER)],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        session = None
        try:
            wait_for(lambda: call(f'http://127.0.0.1:{PORT}/api/hmi'))
            wait_for(lambda: call(f'http://127.0.0.1:{DRIVER}/status')['value']['ready'])
            session = call(f'http://127.0.0.1:{DRIVER}/session', 'POST', {'capabilities': {'alwaysMatch': {
                'browserName': 'firefox', 'moz:firefoxOptions': {'args': ['-headless', '--width=1024', '--height=600']}}}})[
                'value']['sessionId']
            base = f'http://127.0.0.1:{DRIVER}/session/{session}'
            call(base + '/window/rect', 'POST', {'width': 1024, 'height': 600})
            call(base + '/url', 'POST', {'url': f'http://127.0.0.1:{PORT}/hmi/'})
            # Make the viewport itself 1024x600 (the window has toolbars; the kiosk has none). / 보이는 영역을 1024×600으로
            inner = call(base + '/execute/sync', 'POST', {'script': 'return [window.innerWidth, window.innerHeight];',
                                                          'args': []})['value']
            call(base + '/window/rect', 'POST', {'width': 1024 + 1024 - inner[0], 'height': 600 + 600 - inner[1]})

            def js(code):
                return call(base + '/execute/sync', 'POST', {'script': code, 'args': []})['value']

            def text(testid):
                return js(f"const e=document.querySelector('[data-testid={testid}]'); return e ? e.innerText : null;")

            def until(testid, want, seconds=12):
                return wait_for(lambda: (v if (v := text(testid)) is not None and want in v else None), seconds)

            def shot(name):
                if shots:
                    shots.mkdir(parents=True, exist_ok=True)
                    png = call(base + '/screenshot', 'GET')['value']
                    (shots / f'hmi_{name}.png').write_bytes(base64.b64decode(png))

            until('hmi-mode', '대기')
            assert text('hmi-battery') == '11.9 V' and text('hmi-robot') == '정상' and '호출어' in text('hmi-voice')
            assert '실행 중인 임무 없음' in text('hmi-no-mission')
            size = js('return [document.documentElement.scrollWidth, document.documentElement.scrollHeight, '
                      'window.innerWidth, window.innerHeight];')
            assert size[2:] == [1024, 600] and size[0] <= 1024 and size[1] <= 600, size   # no scrolling / 스크롤 없음
            assert js("const f=document.querySelector('footer').getBoundingClientRect(); return f.bottom;") <= 600
            shot('idle')
            state.write_text(json.dumps(RUNNING))
            until('hmi-mode', '자동 임무 중')
            body = js('return document.body.innerText')
            assert '점검 순회' in body and 'Gazebo 주행' in body and '1분 15초' in body and '10.4 V' in body, body
            assert text('hmi-robot') == '주의' and text('hmi-voice') == '듣는 중'
            shot('running')
            state.write_text(json.dumps(RETURNING))
            until('hmi-motion', '출발점으로 복귀 중')
            assert text('hmi-voice') == '말하는 중'
            state.write_text(json.dumps(CANCELED))
            until('hmi-motion', '마지막 임무 취소됨')
            assert text('hmi-battery') == '9.7 V' and text('hmi-robot') == '오류'
            shot('canceled')
            # Outage: values must turn to 미확인 after 3 failed polls (~6 s). / 끊김 → 3회 실패 뒤 미확인
            state.unlink()
            t0 = time.monotonic()
            until('hmi-lost', '연결 끊김', seconds=15)
            lost_after = time.monotonic() - t0
            assert text('hmi-battery') == '—' and text('hmi-robot') == '미확인' and text('hmi-mode') == '미확인'
            assert text('hmi-motion') is None
            shot('lost')
            state.write_text(json.dumps(IDLE))
            until('hmi-mode', '대기')
            assert text('hmi-lost') is None and text('hmi-battery') == '11.9 V'
            print(f'Firefox 1024x600: idle, running+voice, returning, canceled, outage -> 미확인 after {lost_after:.1f} s, '
                  f'recovery, no scrolling ({size[0]}x{size[1]}) passed')
        finally:
            if session:
                try:
                    call(f'http://127.0.0.1:{DRIVER}/session/{session}', 'DELETE')
                except Exception:
                    pass
            for process in (driver, server):
                process.terminate()
                process.wait(timeout=10)


if __name__ == '__main__':
    main()
