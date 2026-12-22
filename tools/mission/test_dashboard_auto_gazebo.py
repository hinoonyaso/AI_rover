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

HOST = os.environ.get('JETINSPECT_GAZEBO_HOST', 'sang@172.30.1.50')
# Host processes that must not outlive a session (same patterns as tools/sim/sim_avoid_run.sh).
# 한글: 세션이 끝난 뒤 호스트에 남으면 안 되는 프로세스(sim_avoid_run.sh와 같은 패턴).
HOST_LEFTOVER = ("ps -eo pid,args | awk '$2 ~ /^(gz|ruby)$/ && $0 ~ / sim / || $2 ~ /\\/opt\\/ros\\/jazzy\\/lib\\/(nav2_|ros_gz_bridge)/ "
                 # ros2 launch / ros2 bag record and the session's own helpers (view relay, skill servers)
                 # 한글: ros2 launch·bag 기록과 세션 보조 프로세스(경로 중계, 기술 서버)
                 "|| ($2 == \"/usr/bin/python3\" && $3 ~ /(gazebo_managed_session\\.py|tools\\/mission\\/.*\\.py|\\/bin\\/ros2)$/) {print}'")


def host_leftovers():
    """Lines of leftover simulation processes on the Gazebo host. / 호스트에 남은 시뮬레이션 프로세스 줄."""
    out = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', HOST, HOST_LEFTOVER],
                         capture_output=True, text=True, timeout=30)
    return [line for line in out.stdout.splitlines() if line.strip()]


def local_ssh_children(parent):
    """PIDs of the worker's ssh children under the test server. / 시험 서버 아래 작업자 ssh 하위 프로세스."""
    found = []
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / 'stat').read_text().rsplit(')', 1)[1].split()
            argv = (entry / 'cmdline').read_bytes().split(b'\0')
        except OSError:
            continue
        if int(stat[1]) == parent and argv[0] == b'ssh' and any(b'gazebo_managed_session.py' in a for a in argv):
            found.append(int(entry.name))
    return found


def orphan_ssh():
    """Worker ssh processes left without the test server. / 시험 서버 없이 남은 작업자 ssh."""
    return [pid for pid in local_ssh_children(1)]


def start_server(env, server_log):
    """Start the isolated test server and wait until the API answers. / 격리 시험 서버를 띄우고 API 응답을 기다린다."""
    server = subprocess.Popen([str(VENV), '-m', 'uvicorn', 'browser_test_server:app', '--host', '127.0.0.1', '--port', '18765'],
                              env=env, stdout=server_log, stderr=subprocess.STDOUT, start_new_session=True)
    deadline = time.monotonic() + 20
    while True:
        try:
            request('/api/missions')
            return server
        except (OSError, URLError):
            if time.monotonic() >= deadline:
                raise
            time.sleep(.5)


def inject_kill(target, server):
    """Hard-kill one link of the chain during navigation (prd/offline-remaining-plan-20261222.md R).
    한글: 주행 중 사슬의 한 곳을 강제 종료한다 — ssh(Jetson 작업자 ssh), session(호스트 관리 세션), server(시험 서버)."""
    if target == 'ssh':
        pids = local_ssh_children(server.pid)
        if len(pids) != 1:
            raise RuntimeError(f'expected one worker ssh, found {pids}')
        os.kill(pids[0], 9)
        return pids
    if target == 'session':
        # The session's own watchdog runs the same script with --watchdog. / 감시 프로세스(--watchdog)는 제외
        pick = ("ps -eo pid,args | awk '$2 == \"/usr/bin/python3\" && $3 ~ /gazebo_managed_session\\.py$/ "
                "&& $4 != \"--watchdog\" {print $1}'")
        out = subprocess.run(['ssh', '-o', 'BatchMode=yes', HOST, pick], capture_output=True, text=True, timeout=30)
        pids = out.stdout.split()
        if len(pids) != 1:
            raise RuntimeError(f'expected one host session, found {pids}')
        subprocess.run(['ssh', '-o', 'BatchMode=yes', HOST, f'kill -9 {pids[0]}'], check=True, timeout=30)
        return pids
    os.kill(server.pid, 9)
    server.wait()
    return [server.pid]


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
    kill_target = None
    if args[:1] == ['--kill-navigation'] and len(args) == 2 and args[1] in ('ssh', 'session', 'server'):
        kill_target, args = args[1], []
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
        server = start_server(env, server_log)
        try:
            mission = request('/api/missions', {'request_id': str(uuid4()), 'mode': 'gazebo', 'kind': kind,
                                                'parameters': parameters})
            mission_id = mission['id']
            request(f'/api/missions/{mission_id}/start', {})
            deadline = time.monotonic() + (2400 if combo else 1500 if fetch else 420)  # fetch ~10 min / 가져오기는 약 10분
            last = None
            cancel_sent = False
            killed = None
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
                if kill_target and not killed and mission['state'] == 'running' and mission['stage'] == 'gazebo_navigation':
                    time.sleep(20)   # well into driving / 주행 중간쯤
                    print('KILL', kill_target, inject_kill(kill_target, server), flush=True)
                    killed = time.monotonic()
                    if kill_target == 'server':
                        server = start_server(env, server_log)   # restart recovery / 재시작 복구
                if mission['state'] in ('succeeded', 'failed', 'interrupted', 'canceled'):
                    events = request(f'/api/missions/{mission_id}/events')['events']
                    print('RESULT', json.dumps(mission), flush=True)
                    print('STAGES', [event['stage'] for event in events], flush=True)
                    log = directory / 'child-logs' / f'{mission_id}.log'
                    if log.exists():
                        print('CHILD_LOG', log.read_text(errors='replace')[-5000:], flush=True)
                    if kill_target:
                        check_kill_cleanup(kill_target, mission, killed)
                        return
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



def check_kill_cleanup(target, mission, killed):
    """After a hard kill the mission must end unsuccessful and nothing may be left running.
    한글: 강제 종료 뒤 임무는 성공이 아닌 상태로 끝나고, 호스트·Jetson에 남은 프로세스가 없어야 한다."""
    print('KILL_END', target, mission['state'], mission['reason'], 'after %.0f s' % (time.monotonic() - killed), flush=True)
    if mission['state'] == 'succeeded':
        raise RuntimeError('mission succeeded after a hard kill')
    # Give the remote side time to notice and unwind (sshd EOF, cleanup ladder up to ~30 s).
    # 한글: 원격이 알아차리고 정리할 시간(sshd 입력 종료, 정리 단계 최대 약 30초).
    deadline = time.monotonic() + 120
    while True:
        host, local = host_leftovers(), orphan_ssh()
        if not host and not local:
            print('KILL_CLEAN', target, 'after %.0f s' % (time.monotonic() - killed), flush=True)
            return
        if time.monotonic() >= deadline:
            print('LEFTOVER_HOST', host, flush=True)
            print('LEFTOVER_LOCAL', local, flush=True)
            raise RuntimeError(f'leftover processes after killing {target}')
        time.sleep(5)


if __name__ == '__main__':
    main()
