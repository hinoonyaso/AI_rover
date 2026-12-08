#!/usr/bin/env python3
# 한글: 호스트에서 점검 순회 관리 세션을 띄우고 두 번째 지점 주행 중에 취소(cancel) 또는 비상 중단(/mission/abort)을
#       보내 결과까지 걸린 시간과 남은 프로세스를 잰다(prd/mission-bt.md B6). Gazebo 전용(실기 아님).
"""Interrupt an inspection tour on the Gazebo host and time the stop (prd/mission-bt.md B6). Simulation only.

  tools/sim/tour_interrupt.py cancel|abort [--at STATION] [--log DIR]

Starts gazebo_managed_session.py inspect_tour normal with the dashboard's environment, waits for
"MISSION_STAGE tour_navigation <STATION>" (default valve_t, the 2nd station), then either writes "cancel" to the
session's stdin or publishes std_msgs/Bool true on /mission/abort, and reports the seconds until MISSION_RESULT and
until the session exits, plus leftover Gazebo / Nav2 / runner processes.
"""
import argparse
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[2]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument('mode', choices=['cancel', 'abort'])
    ap.add_argument('--at', default='valve_t')
    ap.add_argument('--log', default=None)
    args = ap.parse_args()
    env = os.environ.copy()
    # PYTHONPATH stays: the ROS setup was sourced before this script (the worker unsets it *before* sourcing).
    # 한글: PYTHONPATH는 유지 — ROS 설정을 이미 source한 뒤라 지우면 ros2 CLI가 동작하지 않는다.
    for key in ('ROS_STATIC_PEERS', 'ROS_DISCOVERY_SERVER', 'FASTDDS_DEFAULT_PROFILES_FILE', 'CYCLONEDDS_URI',
                'FASTDDS_BUILTIN_TRANSPORTS', 'ROS_LOCALHOST_ONLY'):
        env.pop(key, None)
    # Host sessions use Cyclone DDS (2026-12-09, troubleshooting/067). 한글: 호스트 세션은 Cyclone DDS.
    env.pop('FASTRTPS_DEFAULT_PROFILES_FILE', None)
    env.update({'ROS_DOMAIN_ID': '31', 'ROS_AUTOMATIC_DISCOVERY_RANGE': 'LOCALHOST', 'RMW_IMPLEMENTATION': 'rmw_cyclonedds_cpp',
                'GZ_IP': '127.0.0.1',
                'GZ_PARTITION': 'jetinspect_dashboard_interrupt' + uuid.uuid4().hex[:8]})
    if args.log:
        env['JETINSPECT_SESSION_LOG_DIR'] = args.log
    session = subprocess.Popen(['/usr/bin/python3', str(ROOT / 'tools/mission/gazebo_managed_session.py'), 'inspect_tour',
                                'normal'], cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT)
    trigger = f'MISSION_STAGE tour_navigation {args.at}'
    sent = result_at = None
    result = None
    buffer = b''
    deadline = time.monotonic() + 900
    while time.monotonic() < deadline:
        ready, _, _ = select.select([session.stdout], [], [], .2)
        if ready:
            chunk = os.read(session.stdout.fileno(), 65536)
            if not chunk:
                break
            buffer += chunk
            while b'\n' in buffer:
                raw, buffer = buffer.split(b'\n', 1)
                line = raw.decode(errors='replace')
                if line.startswith('MISSION_'):
                    print(f'{time.strftime("%T")} {line[:300]}', flush=True)
                if line == trigger and sent is None:
                    time.sleep(3)                         # let the robot start driving / 주행 시작 대기
                    sent = time.monotonic()
                    if args.mode == 'cancel':
                        session.stdin.write(b'cancel\n')
                        session.stdin.flush()
                    else:
                        subprocess.run(['ros2', 'topic', 'pub', '--once', '-w', '1', '/mission/abort', 'std_msgs/msg/Bool',
                                        '{data: true}'], env=env, capture_output=True, timeout=20)
                    print(f'{time.strftime("%T")} SENT {args.mode}', flush=True)
                if line.startswith('MISSION_RESULT '):
                    result_at = time.monotonic()
                    result = json.loads(line[len('MISSION_RESULT '):])
    session.wait(timeout=60)
    exit_at = time.monotonic()
    leftovers = subprocess.run(['pgrep', '-c', '-f', 'gz sim|mission_bt_runner|inspection_action_server|nav2.launch|sim.launch'],
                               capture_output=True, text=True).stdout.strip()
    report = {'mode': args.mode, 'sent': sent is not None,
              'result_state': result and result['state'], 'result_reason': result and result['reason'],
              'stations_recorded': [s['station'] for s in (result or {}).get('stations', [])],
              'seconds_to_result': round(result_at - sent, 2) if sent and result_at else None,
              'seconds_to_exit': round(exit_at - sent, 2) if sent else None,
              'leftover_processes': int(leftovers or 0)}
    print('INTERRUPT_REPORT ' + json.dumps(report), flush=True)


if __name__ == '__main__':
    sys.exit(main())
