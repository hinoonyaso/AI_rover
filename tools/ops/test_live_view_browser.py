"""Firefox test of the live map/camera overlays (checklist 19: global path, YOLO boxes, BT node).

Builds the frontend into a scratch directory (frontend/dist is never touched) and serves it from
browser_test_server with BROWSER_TEST_LIVE=1 (synthetic pose, /plan path, BT node, 640x480 preview, 2 boxes).
Run with the ops venv python: ~/.local/share/jetinspect-ops/venv/bin/python test_live_view_browser.py
한글: 지도 위 전역 경로, 카메라 위 YOLO 상자, BT 노드 표시를 Firefox로 확인한다. 배포 dist는 건드리지 않는다.
"""
import os
from pathlib import Path
import subprocess
import tempfile

from test_mission_browser import call, wait_for

ROOT = Path(__file__).resolve().parent
PYTHON = Path.home() / '.local/share/jetinspect-ops/venv/bin/python'
NODE_BIN = Path.home() / '.local/share/jetinspect-ops/node/bin'
PORT, DRIVER = 18765, 18444


def main():
    with tempfile.TemporaryDirectory(dir='/tmp') as tmp:
        dist = Path(tmp) / 'dist'
        env = os.environ.copy()
        env['PATH'] = f'{NODE_BIN}:{env["PATH"]}'
        subprocess.run(['npx', 'vite', 'build', '--outDir', str(dist), '--emptyOutDir'], cwd=ROOT / 'frontend', env=env,
                       check=True, stdout=subprocess.DEVNULL, timeout=180)
        env.update({'MISSION_BROWSER_TEST_DB': str(Path(tmp) / 'missions.db'), 'BROWSER_TEST_LIVE': '1',
                    'BROWSER_TEST_DIST': str(dist), 'PYTHONPATH': str(ROOT / 'backend') + ':' + str(ROOT)})
        server = subprocess.Popen([str(PYTHON), '-m', 'uvicorn', 'browser_test_server:app', '--host', '127.0.0.1',
                                   '--port', str(PORT)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        driver = subprocess.Popen(['geckodriver', '--host', '127.0.0.1', '--port', str(DRIVER)],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        session = None
        try:
            wait_for(lambda: call(f'http://127.0.0.1:{PORT}/api/gazebo/live'))
            wait_for(lambda: call(f'http://127.0.0.1:{DRIVER}/status')['value']['ready'])
            session = call(f'http://127.0.0.1:{DRIVER}/session', 'POST', {'capabilities': {'alwaysMatch': {
                'browserName': 'firefox', 'moz:firefoxOptions': {'args': ['-headless']}}}})['value']['sessionId']
            base = f'http://127.0.0.1:{DRIVER}/session/{session}'
            call(base + '/url', 'POST', {'url': f'http://127.0.0.1:{PORT}/'})

            def script(js):
                return call(base + '/execute/sync', 'POST', {'script': js, 'args': []})['value']

            def element(xpath):
                return call(base + '/element', 'POST', {'using': 'xpath', 'value': xpath})['value']['element-6066-11e4-a52e-4f735466cecf']

            menu = "//button[contains(normalize-space(.), '로봇 관제')]"
            wait_for(lambda: element(menu))
            call(base + '/element/' + element(menu) + '/click', 'POST', {})
            # Global path: 3 points in map pixels; first point = pose (0.5, 0.4) -> (35.08, 36.32).
            # 한글: 전역 경로 3점, 첫 점은 위치 (0.5, 0.4)의 지도 픽셀.
            points = wait_for(lambda: script(
                "const p=document.querySelector('[data-testid=global-path]'); return p && p.getAttribute('points');"))
            first = [float(v) for v in points.split(' ')[0].split(',')]
            assert len(points.split(' ')) == 3 and abs(first[0] - 35.08) < 0.01 and abs(first[1] - 36.32) < 0.01, points
            # YOLO overlay: 640x480 viewBox, 2 rectangles, labels with percent. / 상자 2개와 라벨
            overlay = wait_for(lambda: script(
                "const s=document.querySelector('svg.detection-overlay'); return s && "
                "[s.getAttribute('viewBox'), s.querySelectorAll('rect').length, s.textContent];"))
            assert overlay[0] == '0 0 640 480' and overlay[1] == 2 and 'person 91%' in overlay[2] and 'cup 55%' in overlay[2], overlay
            # Overlay matches the displayed image box (object-fit: contain). / 겹침 영역이 표시 영상과 같은지
            boxes = script("const i=document.querySelector('.camera-frame img').getBoundingClientRect();"
                           "const r=document.querySelector('svg.detection-overlay rect').getBoundingClientRect();"
                           "const f=document.querySelector('.camera-frame').getBoundingClientRect();"
                           "return [i.width, i.height, r.left - f.left, r.top - f.top, r.width, f.width, f.height];")
            scale = min(boxes[5] / 640, boxes[6] / 480)
            offset_x, offset_y = (boxes[5] - 640 * scale) / 2, (boxes[6] - 480 * scale) / 2
            assert abs(boxes[2] - (offset_x + 100 * scale)) < 2.5 and abs(boxes[3] - (offset_y + 80 * scale)) < 2.5, (boxes, scale)
            assert abs(boxes[4] - 120 * scale) < 3, (boxes, scale)
            body = wait_for(lambda: (b if 'BT 노드 PickObject' in (b := script('return document.body.innerText')) else None))
            assert '주황 점선은 Nav2 전역 경로' in body and 'YOLO 상자 2개' in body
            print('Firefox: global path polyline, YOLO overlay aligned with the image, BT node text passed')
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
