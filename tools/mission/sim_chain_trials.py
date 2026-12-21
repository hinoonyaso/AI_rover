"""Back-to-back dashboard missions in Gazebo: inspection tour -> FetchObject -> return (offline plan G).

Runs the isolated dashboard server (browser_test_server, real Gazebo worker on the host) and, per round, creates and
starts three missions one after another. The tour and the fetch use different worlds and maps, so each mission gets
its own Gazebo session (user decision 2026-12-21). Every mission's state, reason, stages and duration go to a JSONL
file; a failed mission does not stop the round, so failures can be classified by cause.
Usage: ~/.local/share/jetinspect-ops/venv/bin/python sim_chain_trials.py [--rounds 5] [--colour green] [--one-world] [--out FILE]

한글: 대시보드 임무 3개(점검 순회 → 물건 가져오기 → 출발점 복귀)를 Gazebo에서 연달아 실행한다.
      순회와 가져오기는 월드·지도가 달라 임무마다 Gazebo를 새로 띄운다(12-21 사용자 결정).
      임무별 상태·사유·단계·시간을 JSONL로 남기고, 한 임무가 실패해도 다음 임무를 계속해 원인별로 분류한다.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from urllib.error import URLError
from uuid import uuid4

from test_dashboard_gazebo import ROOT, VENV, request, stop

TERMINAL = ('succeeded', 'failed', 'interrupted', 'canceled')
TIMEOUT_S = 2400   # one mission, generous: fetch ~7 min, one-world ~15 min / 임무 하나의 상한(가져오기 약 7분, 한 월드 약 15분)


def chain(colour, one_world=False):
    """The missions of one round: three, or one inspect_and_fetch (--one-world). / 한 회차의 임무."""
    if one_world:   # prd/sim-one-world-fetch.md W5: one Gazebo session / Gazebo 한 번
        return [('inspect_and_fetch', {'colour': colour})]
    return [('inspect_tour', {'scenario': 'normal'}), ('fetch_object', {'colour': colour}), ('return_to_start', {})]


def run_mission(kind, parameters):
    """Create, start and follow one mission to its end. / 임무 하나를 만들고 실행해 끝까지 따라간다."""
    started = time.monotonic()
    mission = request('/api/missions', {'request_id': str(uuid4()), 'mode': 'gazebo', 'kind': kind,
                                        'parameters': parameters})
    request(f'/api/missions/{mission["id"]}/start', {})
    deadline = started + TIMEOUT_S
    last = None
    while time.monotonic() < deadline:
        mission = request(f'/api/missions/{mission["id"]}')
        pair = mission['state'], mission['stage']
        if pair != last:
            print('  STATE', kind, pair, flush=True)
            last = pair
        if mission['state'] in TERMINAL:
            events = request(f'/api/missions/{mission["id"]}/events')['events']
            return {'kind': kind, 'parameters': parameters, 'id': mission['id'], 'state': mission['state'],
                    'reason': mission['reason'], 'stages': [e['stage'] for e in events if e['stage']],
                    'duration_s': round(time.monotonic() - started, 1), 'result': mission.get('result')}
        time.sleep(2)
    # Cancel so the worker frees Gazebo before the next mission. / 다음 임무 전에 Gazebo를 비우도록 취소한다.
    request(f'/api/missions/{mission["id"]}/cancel', {})
    return {'kind': kind, 'parameters': parameters, 'id': mission['id'], 'state': 'timeout', 'reason': 'chain_timeout',
            'stages': [], 'duration_s': round(time.monotonic() - started, 1), 'result': mission.get('result')}


def main():
    """Run the rounds and print a summary. / 회차를 돌리고 요약을 출력한다."""
    parser = argparse.ArgumentParser()
    parser.add_argument('--rounds', type=int, default=5)
    parser.add_argument('--colour', choices=('red', 'green', 'blue'), default='green')
    parser.add_argument('--one-world', action='store_true', help='one inspect_and_fetch mission per round')
    parser.add_argument('--out', default=str(ROOT / 'Log/sim_chain' / time.strftime('%Y%m%d_%H%M%S.jsonl')))
    args = parser.parse_args()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='sim-chain-', dir='/tmp') as folder:
        directory = Path(folder)
        env = os.environ.copy()
        for key in ('JETINSPECT_LAN_IP', 'JETINSPECT_LAN_CIDR', 'ROS_STATIC_PEERS', 'ROS_DISCOVERY_SERVER',
                    'FASTRTPS_DEFAULT_PROFILES_FILE', 'FASTDDS_DEFAULT_PROFILES_FILE', 'CYCLONEDDS_URI'):
            env.pop(key, None)
        env.update({'PYTHONPATH': str(ROOT / 'tools/ops/backend') + ':' + str(ROOT / 'tools/ops'),
                    'MISSION_BROWSER_TEST_DB': str(directory / 'missions.sqlite3'),
                    'MISSION_TEST_AUTO_GAZEBO': '1'})
        server_log = (directory / 'server.log').open('w+')
        server = subprocess.Popen([str(VENV), '-m', 'uvicorn', 'browser_test_server:app', '--host', '127.0.0.1',
                                   '--port', '18765'], env=env, stdout=server_log, stderr=subprocess.STDOUT,
                                  start_new_session=True)
        rows = []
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
            for round_no in range(1, args.rounds + 1):
                print(f'ROUND {round_no}', flush=True)
                for kind, parameters in chain(args.colour, args.one_world):
                    row = {'round': round_no, **run_mission(kind, parameters)}
                    rows.append(row)
                    with out.open('a') as f:
                        f.write(json.dumps(row) + '\n')
                    print('  RESULT', kind, row['state'], row['reason'], row['duration_s'], flush=True)
        finally:
            stop(server)
            server_log.close()
    rounds_ok = sum(all(r['state'] == 'succeeded' for r in rows if r['round'] == n) for n in range(1, args.rounds + 1))
    print(f'SUMMARY rounds all-succeeded {rounds_ok}/{args.rounds}; file {out}', flush=True)
    for kind, _ in chain(args.colour, args.one_world):
        mine = [r for r in rows if r['kind'] == kind]
        causes = sorted({r['reason'] for r in mine if r['state'] != 'succeeded'})
        print(f'  {kind}: {sum(r["state"] == "succeeded" for r in mine)}/{len(mine)} failures {causes}', flush=True)


if __name__ == '__main__':
    main()
