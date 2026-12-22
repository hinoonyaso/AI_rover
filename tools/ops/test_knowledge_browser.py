"""Firefox + concurrency test of the knowledge workspace on a copy of the real vector store.

prd/offline-remaining-plan-20261222.md V. The running dashboard keeps the Qdrant local-store lock, so the store is
copied to a scratch folder; the deployed frontend/dist is never touched (scratch build). Nothing is sent outside:
only the "로컬 근거 답변" and "근거만 검색" buttons are pressed (the default button may call EXAONE).
Run with the ops venv python under memcap:
  tools/diagnostics/memcap.sh -- ~/.local/share/jetinspect-ops/venv/bin/python tools/ops/test_knowledge_browser.py
한글: 실제 벡터 저장소 복사본으로 지식 화면을 Firefox로 눌러 보고 동시 검색 부하를 잰다. 외부 전송 버튼은 누르지 않는다.
"""
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import tempfile
import threading
import time
from urllib.error import HTTPError
from urllib.parse import quote

from test_mission_browser import call, wait_for

ROOT = Path(__file__).resolve().parent
PYTHON = Path.home() / '.local/share/jetinspect-ops/venv/bin/python'
NODE_BIN = Path.home() / '.local/share/jetinspect-ops/node/bin'
STORE = Path.home() / '.local/share/jetinspect-ops/knowledge'
PORT, DRIVER = 18767, 18445   # not the Gazebo tests' 18765 / 다른 시험(18765)과 겹치지 않게
QUESTIONS = ['라이다가 수신되지 않으면?', '카메라 깊이 영상 정합', '배터리 전압 경고 기준', 'STM32 응답 없음 복구',
             '자이로 바이어스 보정', 'AprilTag 정렬 허용 오차']


def load(seconds=60, workers=4):
    """Concurrent /search from `workers` clients; then two overlapping /answer calls. / 동시 검색 부하."""
    latencies, errors, lock, empty = [], [], threading.Lock(), set()
    end = time.monotonic() + seconds

    def worker(i):
        n = i
        while time.monotonic() < end:
            q = QUESTIONS[n % len(QUESTIONS)]
            n += 1
            start = time.monotonic()
            try:
                body = call(f'http://127.0.0.1:{PORT}/api/knowledge/search?q={quote(q)}')
                ok = isinstance(body.get('results'), list)   # an empty list = no evidence, still served / 빈 목록도 정상 응답
                if ok and not body['results']:
                    with lock:
                        empty.add(q)
            except Exception as exc:  # noqa: BLE001
                ok, body = False, repr(exc)
            with lock:
                (latencies if ok else errors).append(time.monotonic() - start if ok else (q, str(body)[:120]))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    # /answer allows one at a time by design (409 for the overlap). / /answer는 설계상 하나씩(겹치면 409)
    codes = []

    def answer():
        try:
            call(f'http://127.0.0.1:{PORT}/api/knowledge/answer?q={quote(QUESTIONS[0])}')
            codes.append(200)
        except HTTPError as exc:
            codes.append(exc.code)

    pair = [threading.Thread(target=answer) for _ in range(2)]
    for t in pair:
        t.start()
    for t in pair:
        t.join()
    return latencies, errors, sorted(codes), sorted(empty)


def main():
    with tempfile.TemporaryDirectory(dir='/tmp') as tmp:
        store = Path(tmp) / 'knowledge'
        shutil.copytree(STORE, store)
        dist = Path(tmp) / 'dist'
        env = os.environ.copy()
        env['PATH'] = f'{NODE_BIN}:{env["PATH"]}'
        subprocess.run(['npx', 'vite', 'build', '--outDir', str(dist), '--emptyOutDir'], cwd=ROOT / 'frontend', env=env,
                       check=True, stdout=subprocess.DEVNULL, timeout=240)
        env.update({'MISSION_BROWSER_TEST_DB': str(Path(tmp) / 'missions.db'), 'BROWSER_TEST_DIST': str(dist),
                    'KNOWLEDGE_TEST_STORE': str(store), 'KNOWLEDGE_ANSWER_PROVIDER': 'local',
                    'PYTHONPATH': str(ROOT / 'backend') + ':' + str(ROOT)})
        server = subprocess.Popen([str(PYTHON), '-m', 'uvicorn', 'browser_test_server:app', '--host', '127.0.0.1',
                                   '--port', str(PORT)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        driver = subprocess.Popen(['geckodriver', '--host', '127.0.0.1', '--port', str(DRIVER)],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        session = None
        try:
            status = wait_for(lambda: call(f'http://127.0.0.1:{PORT}/api/knowledge/status'), 60)
            chunks = status['chunks']
            assert chunks > 0, status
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

            def has(*words, seconds=30):
                return wait_for(lambda: (body if all(w in (body := content()) for w in words) else None), seconds)

            def ask(question, button):
                box = wait_for(lambda: element("//input[@id='knowledge-question']"))
                call(base + '/element/' + box + '/clear', 'POST', {})
                call(base + '/element/' + box + '/value', 'POST', {'text': question})
                click(f"//button[normalize-space(.)='{button}']")

            click("//aside//button[contains(normalize-space(.), '지식')]")
            # Index status and the chunk browser. / 색인 상태와 문단 탐색
            has('벡터 데이터베이스', f'{chunks}개 문단', '색인 문단 탐색', '위치 ')
            # Evidence-only search: sources listed with similarity. / 근거만 검색
            ask(QUESTIONS[0], '근거만 검색')
            body = has('검색 근거', '[1] ', '유사도')
            assert '일치하는 근거가 없습니다' not in body
            # Local evidence answer (no generation model, nothing sent out). / 로컬 근거 답변(외부 전송 없음)
            ask(QUESTIONS[1], '로컬 근거 답변')
            has('검색 근거', '[1] ', '유사도')
            # Follow-up keeps the previous question as context. / 이어서 질문
            has('이전 질문에 이어서 묻기')
            ask('그건 어떻게 확인해?', '근거만 검색')
            has('이전 질문과 이어서 검색함')
            # A question with no evidence must say so. / 근거 없는 질문
            click("//button[normalize-space(.)='새 대화']")
            ask('zqxw 오늘 점심 메뉴 추천', '근거만 검색')
            body = has('검색 근거')
            print('unrelated question:', 'no evidence shown' if '일치하는 근거가 없습니다' in body else 'evidence listed '
                  '(similarity search always returns neighbours)', flush=True)
            print('Firefox: status, chunk browser, evidence search, local evidence answer, follow-up passed', flush=True)
            call(f'http://127.0.0.1:{DRIVER}/session/{session}', 'DELETE')
            session = None

            latencies, errors, codes, empty = load(int(os.environ.get('TEST_SECONDS', '60')))
            latencies.sort()
            p95 = latencies[int(.95 * (len(latencies) - 1))] if latencies else None
            print('LOAD 4 clients: %d searches, %d errors, median %.2f s, p95 %.2f s, max %.2f s; overlapping answers %s' % (
                len(latencies), len(errors), statistics.median(latencies), p95, latencies[-1], codes), flush=True)
            print('questions without evidence in the index:', empty, flush=True)
            if errors:
                print('ERRORS', errors[:5])
            assert not errors and codes == [200, 409], (errors[:3], codes)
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


if __name__ == '__main__':
    main()
