"""Exercise automatic simulation startup through an isolated dashboard API.

한글: 격리 대시보드 API에서 시뮬레이션 자동 시작을 검증한다.
"""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from uuid import uuid4

from test_dashboard_gazebo import ROOT, VENV, request, stop


def main():
    """Run one inspection without prestarting Gazebo. / Gazebo 선행 기동 없이 점검을 한 번 실행한다."""
    # --kind inspect_gauge|inspect_valve|inspect_aisle [--scenario normal|abnormal] (prd/equipment-inspection.md I7):
    # the verdict must match the fixture scenario. 한글: 지점 점검은 판정이 모형 시나리오와 같아야 한다.
    # --kind fetch_object [--colour red|green|blue] (prd/offline-remaining-plan-20261220.md F7): the cube must end
    # at the user point. 한글: 물건 가져오기는 큐브가 사용자 지점에 놓였다는 결과까지 확인한다.
    args = sys.argv[1:]
    kind, scenario, colour = 'inspect_stack_light', None, None
    if args[:1] == ['--kind'] and len(args) >= 2:
        kind, args = args[1], args[2:]
        if args[:1] == ['--scenario'] and len(args) >= 2:
            scenario, args = args[1], args[2:]
        if args[:1] == ['--colour'] and len(args) >= 2:
            colour, args = args[1], args[2:]
    fetch = kind == 'fetch_object'
    combo = kind == 'inspect_and_fetch'   # prd/sim-one-world-fetch.md W4 / 한 월드 점검 후 가져오기
    if (args not in ([], ['--cancel-preparing'], ['--cancel-navigation'])
            or kind not in ('inspect_stack_light', 'inspect_gauge', 'inspect_valve', 'inspect_aisle', 'fetch_object',
                             'inspect_and_fetch')
            or (scenario is not None and (kind in ('inspect_stack_light', 'fetch_object', 'inspect_and_fetch')
                                          or scenario not in ('normal', 'abnormal')))
            or (colour is not None and (not (fetch or combo) or colour not in ('red', 'green', 'blue')))):
        raise ValueError('unsupported test option')
    parameters = {'scenario': scenario} if scenario else ({'colour': colour} if colour else {})
    cancel_stage = {'--cancel-preparing': 'gazebo_preparing', '--cancel-navigation': 'gazebo_navigation'}.get(args[0] if args else '')
    with tempfile.TemporaryDirectory(prefix='auto-gazebo-test-', dir='/tmp') as folder:
        directory = Path(folder)
        env = os.environ.copy()
        for key in ('JETINSPECT_LAN_IP', 'JETINSPECT_LAN_CIDR', 'ROS_STATIC_PEERS', 'ROS_DISCOVERY_SERVER',
                    'FASTRTPS_DEFAULT_PROFILES_FILE', 'FASTDDS_DEFAULT_PROFILES_FILE', 'CYCLONEDDS_URI'):
            env.pop(key, None)
        env.update({'PYTHONPATH': str(ROOT / 'tools/ops/backend') + ':' + str(ROOT / 'tools/ops'),
                    'MISSION_BROWSER_TEST_DB': str(directory / 'missions.sqlite3'),
                    'MISSION_TEST_CHILD_LOG_DIR': str(directory / 'child-logs'),
                    'MISSION_TEST_AUTO_GAZEBO': '1'})
        server_log = (directory / 'server.log').open('w+')
        server = subprocess.Popen([str(VENV), '-m', 'uvicorn', 'browser_test_server:app', '--host', '127.0.0.1', '--port', '18765'],
                                  env=env, stdout=server_log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            deadline = time.monotonic() + 20
            while True:
                try:
                    request('/api/missions')
                    break
                except (OSError, URLError):
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(.5)
            mission = request('/api/missions', {'request_id': str(uuid4()), 'mode': 'gazebo', 'kind': kind,
                                                'parameters': parameters})
            mission_id = mission['id']
            request(f'/api/missions/{mission_id}/start', {})
            deadline = time.monotonic() + (2400 if combo else 1500 if fetch else 420)  # fetch ~10 min / 가져오기는 약 10분
            last = None
            cancel_sent = False
            while time.monotonic() < deadline:
                mission = request(f'/api/missions/{mission_id}')
                pair = mission['state'], mission['stage']
                if pair != last:
                    print('STATE', pair, flush=True)
                    last = pair
                if cancel_stage and mission['state'] == 'running' and mission['stage'] == cancel_stage and not cancel_sent:
                    request(f'/api/missions/{mission_id}/cancel', {})
                    cancel_sent = True
                    print('CANCEL requested during', cancel_stage, flush=True)
                if mission['state'] in ('succeeded', 'failed', 'interrupted', 'canceled'):
                    events = request(f'/api/missions/{mission_id}/events')['events']
                    print('RESULT', json.dumps(mission), flush=True)
                    print('STAGES', [event['stage'] for event in events], flush=True)
                    log = directory / 'child-logs' / f'{mission_id}.log'
                    if log.exists():
                        print('CHILD_LOG', log.read_text(errors='replace')[-5000:], flush=True)
                    if cancel_stage:
                        if not cancel_sent or mission['state'] != 'canceled':
                            raise RuntimeError('preparation cancellation not confirmed')
                        return
                    stages = [event['stage'] for event in events]
                    if combo:
                        saved = mission.get('result') or {}
                        result, tour = saved.get('fetch') or {}, saved.get('tour') or {}
                        if (mission['state'] != 'succeeded' or mission['reason'] != 'inspect_fetch_completed'
                                or not {'gazebo_inspection', 'gazebo_manipulation', 'gazebo_returning'} <= set(stages)
                                or tour.get('failed') != 0 or not (result.get('drop_err_cm') is not None
                                                                   and result['drop_err_cm'] <= 10)):
                            raise RuntimeError('automatic Gazebo inspect-and-fetch did not succeed')
                        with sqlite3.connect(directory / 'missions.sqlite3') as db:
                            memory = db.execute('SELECT kind, subject, summary FROM robot_memory WHERE mission_id=?',
                                                (mission_id,)).fetchall()
                        kinds = [m[0] for m in memory]
                        if kinds.count('object') != 1 or kinds.count('inspection') < len(tour['stations']):
                            raise RuntimeError(f'inspect-and-fetch memory incomplete: {memory}')
                        print('COMBO_OK', json.dumps({'tour': tour, 'fetch': result}), flush=True)
                        print('MEMORY_OK', memory, flush=True)
                        return
                    if fetch:
                        result = (mission.get('result') or {}).get('fetch') or {}
                        if (mission['state'] != 'succeeded' or mission['reason'] != 'fetch_completed'
                                or not {'gazebo_preparing', 'gazebo_navigation', 'gazebo_manipulation'} <= set(stages)
                                or not (result.get('drop_err_cm') is not None and result['drop_err_cm'] <= 10)):
                            raise RuntimeError('automatic Gazebo fetch did not succeed')
                        # The object position must be in robot memory too (test plan F7). / 물체 위치가 기억에도 있어야 한다.
                        with sqlite3.connect(directory / 'missions.sqlite3') as db:
                            memory = db.execute('SELECT subject, x, y, summary FROM robot_memory WHERE mission_id=? '
                                                "AND kind='object'", (mission_id,)).fetchall()
                        if not memory or memory[0][0] != f'cube_{result["colour"]}' or memory[0][1] is None:
                            raise RuntimeError(f'fetch object memory missing: {memory}')
                        print('FETCH_OK', json.dumps(result), flush=True)
                        print('MEMORY_OK', memory, flush=True)
                        return
                    if (mission['state'] != 'succeeded' or mission['reason'] != 'inspection_observed' or
                            'gazebo_preparing' not in [event['stage'] for event in events] or
                            'gazebo_inspection' not in [event['stage'] for event in events]):
                        raise RuntimeError('automatic Gazebo inspection did not succeed')
                    if kind != 'inspect_stack_light':
                        verdict = (mission.get('result') or {}).get('inspection') or {}
                        if verdict.get('state') != (scenario or 'normal'):
                            raise RuntimeError(f'verdict {verdict.get("state")} does not match scenario {scenario or "normal"}')
                        print('VERDICT_OK', json.dumps(verdict), flush=True)
                    return
                time.sleep(2)
            raise RuntimeError(f'automatic Gazebo {kind} timed out')
        finally:
            stop(server)
            server_log.close()


if __name__ == '__main__':
    main()
