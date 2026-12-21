"""Supervise a simulation-only Gazebo subprocess. / Gazebo 시뮬레이션 전용 하위 프로세스를 관리한다."""
import json
import math
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import time
from uuid import uuid4

from mission_contract import ContractError


# Gazebo runs on the host PC (user decision 2026-11-23; the loaded Jetson ran it at ~1/5 real time,
# troubleshooting/065). The session runs over key-based SSH in a clone of this repository there;
# stdin/stdout carry pause/resume/cancel and MISSION_* lines unchanged, and losing the connection
# closes the session's stdin, which it treats as cancel. JETINSPECT_GAZEBO_HOST=local runs here.
# 한글: Gazebo는 호스트 PC에서 돌린다(2026-11-23 사용자 결정). 세션을 키 기반 SSH로 호스트의 저장소 복제본에서
# 실행하며, 표준 입출력으로 명령과 MISSION_* 줄을 그대로 주고받는다. 연결이 끊기면 세션 입력이 닫혀 취소로 처리된다.
GAZEBO_HOST = os.environ.get('JETINSPECT_GAZEBO_HOST', 'sang@172.30.1.50')
GAZEBO_ROOT = os.environ.get('JETINSPECT_GAZEBO_ROOT', '~/AI_rover')
POSE_FILE = Path.home() / '.local/share/jetinspect-ops/run/gazebo-pose.json'
LIVE_FILE = POSE_FILE.with_name('gazebo-live.json')   # path + BT node of the running mission / 실행 임무의 경로·BT 노드
DEBUG_DIR = os.environ.get('JETINSPECT_INSPECTION_DEBUG_DIR', '')   # host path / 호스트 경로


STATION_KINDS = ('inspect_gauge', 'inspect_valve', 'inspect_aisle')
KINDS = ('navigate_demo', 'inspect_stack_light', 'return_to_start', 'inspect_tour', 'fetch_object', 'inspect_and_fetch',
         *STATION_KINDS)
TOUR_SCENARIOS = ('normal', 'abnormal', 'unreachable')   # prd/mission-bt.md B6 / 순회 프리셋
FETCH_COLOURS = ('red', 'green', 'blue')                 # prd/fetch-object.md F7 / 큐브 색
# FetchObject arm steps shown as one dashboard stage. / 물건 가져오기 팔 작업 단계
FETCH_ARM_STAGES = (b'fetch_align', b'fetch_detect', b'fetch_pick', b'fetch_verify', b'fetch_place')


def remote_command(kind, scenario=None):
    """SSH argv that runs the managed session on the Gazebo host. / 호스트에서 관리 세션을 실행하는 SSH 명령."""
    valid = (('normal', 'abnormal') if kind in STATION_KINDS else TOUR_SCENARIOS if kind == 'inspect_tour'
             else FETCH_COLOURS if kind in ('fetch_object', 'inspect_and_fetch') else ())
    if kind not in KINDS or (scenario is not None and scenario not in valid):
        raise ValueError('unsupported kind')
    suffix = f' {scenario}' if scenario else ''
    root = GAZEBO_ROOT if GAZEBO_ROOT.startswith('~/') else shlex.quote(GAZEBO_ROOT)
    # Optional simulation diagnosis dump for unconfirmed inspections (station_observer.dump_debug).
    # 한글: 확인 불가 점검 진단 덤프(선택, 시뮬레이션 전용).
    debug = f' JETINSPECT_INSPECTION_DEBUG_DIR={shlex.quote(DEBUG_DIR)}' if DEBUG_DIR else ''
    script = (
        'set -e; unset ROS_STATIC_PEERS ROS_DISCOVERY_SERVER FASTDDS_DEFAULT_PROFILES_FILE CYCLONEDDS_URI '
        'PYTHONPATH FASTDDS_BUILTIN_TRANSPORTS ROS_LOCALHOST_ONLY; '
        f'cd {root}; echo "MISSION_INFO host_commit=$(git rev-parse --short HEAD 2>/dev/null)"; '
        # Cyclone DDS on the host (2026-12-09, user decision): Fast DDS dropped lifecycle service responses
        # (troubleshooting/067); Cyclone had 0 drops/relaunches in 24 sessions. Loopback-only discovery.
        # 한글: 호스트 세션은 Cyclone DDS(사용자 결정) — Fast DDS 응답 유실 회피, 루프백 검색만.
        'unset FASTRTPS_DEFAULT_PROFILES_FILE; '
        'export ROS_DOMAIN_ID=31 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST RMW_IMPLEMENTATION=rmw_cyclonedds_cpp '
        'GZ_IP=127.0.0.1 '
        f'GZ_PARTITION=jetinspect_dashboard_{uuid4().hex}{debug}; '
        'source /opt/ros/jazzy/setup.bash; source install/setup.bash; '
        f'exec /usr/bin/python3 tools/mission/gazebo_managed_session.py {kind}{suffix}')
    return ['ssh', '-T', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', '-o', 'ServerAliveInterval=5',
            '-o', 'ServerAliveCountMax=3', GAZEBO_HOST, 'bash -c ' + shlex.quote(script)]


def write_pose(line):
    """Store a MISSION_POSE line as the dashboard's Gazebo pose file. / MISSION_POSE 줄을 위치 파일로 저장한다."""
    try:
        data = json.loads(line[len(b'MISSION_POSE '):])
        pose = {'timestamp': time.time(), 'source': 'gazebo', 'frame': 'map',
                'x': float(data['x']), 'y': float(data['y']), 'yaw': float(data['yaw'])}
        if not all(math.isfinite(pose[k]) for k in ('x', 'y', 'yaw')):
            return
        POSE_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temp = POSE_FILE.with_suffix('.tmp')
        temp.write_text(json.dumps(pose))
        os.replace(temp, POSE_FILE)
    except (ValueError, KeyError, TypeError, OSError):
        pass


def parse_live(line):
    """MISSION_PATH / MISSION_BT_NODE line -> ('path', [[x, y], ...]) | ('bt_node', name) | None.

    한글: 전역 경로·BT 노드 줄을 검증해 해석한다. 형식이 틀리면 None.
    """
    try:
        if line.startswith(b'MISSION_PATH '):
            points = json.loads(line[len(b'MISSION_PATH '):])['points']
            if not isinstance(points, list) or len(points) > 200:
                return None
            out = [[float(x), float(y)] for x, y in points]
            return ('path', out) if all(math.isfinite(v) for p in out for v in p) else None
        if line.startswith(b'MISSION_BT_NODE '):
            name = line[len(b'MISSION_BT_NODE '):].decode('ascii').strip()
            return ('bt_node', name) if name and len(name) <= 64 and name.replace('_', '').isalnum() else None
    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
        return None
    return None


def write_live(live):
    """Atomically store the live view, or remove it for None. / 실시간 보기 상태를 원자적으로 저장(None이면 삭제)."""
    try:
        if live is None:
            LIVE_FILE.unlink(missing_ok=True)
            return
        LIVE_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temp = LIVE_FILE.with_suffix('.tmp')
        temp.write_text(json.dumps(live))
        os.replace(temp, LIVE_FILE)
    except OSError:
        pass


class GazeboWorker:
    """Own at most one isolated Gazebo trial process. / 격리 Gazebo 시험 프로세스를 최대 하나만 관리한다."""
    def __init__(self, manager, auto_start=True):
        self.manager = manager
        self.auto_start = auto_start
        self.process = None
        self.mission_id = None
        self.output = None
        self.cancel_sent = False
        self.pending_result = None
        self.kind = None
        self.scenario = None
        self.read_offset = 0
        self.live = None

    def _launch(self):
        env = os.environ.copy()
        for key in ('ROS_STATIC_PEERS', 'ROS_DISCOVERY_SERVER', 'FASTRTPS_DEFAULT_PROFILES_FILE',
                    'FASTDDS_DEFAULT_PROFILES_FILE', 'CYCLONEDDS_URI', 'PYTHONPATH',
                    'FASTDDS_BUILTIN_TRANSPORTS', 'ROS_LOCALHOST_ONLY'):
            env.pop(key, None)
        profile = Path(__file__).resolve().parents[2] / 'mission/fastdds-loopback.xml'
        env.update({'ROS_DOMAIN_ID': '31', 'ROS_AUTOMATIC_DISCOVERY_RANGE': 'SUBNET',
                    'RMW_IMPLEMENTATION': 'rmw_fastrtps_cpp', 'GZ_IP': '127.0.0.1',
                    'FASTRTPS_DEFAULT_PROFILES_FILE': str(profile)})
        script = Path(__file__).resolve().parents[2] / ('mission/gazebo_managed_session.py' if self.auto_start else 'mission/gazebo_nav_trial.py')
        if self.auto_start:
            env['GZ_PARTITION'] = 'jetinspect_dashboard_' + uuid4().hex
            command = 'set -e; source /opt/ros/jazzy/setup.bash; source "$1"; exec /usr/bin/python3 "$2" "$3"'
        else:
            command = 'set -e; source /opt/ros/jazzy/setup.bash; source "$1"; args=(--managed); if [ "$3" = inspect_stack_light ]; then args+=(--inspect); fi; if [ "$3" = return_to_start ]; then args+=(--return); fi; case "$3" in inspect_gauge|inspect_valve|inspect_aisle) args+=("--inspect-${3#inspect_}");; esac; exec /usr/bin/python3 "$2" "${args[@]}"'
        setup = Path(__file__).resolve().parents[3] / 'install/setup.bash'
        self.output = tempfile.TemporaryFile(mode='w+t', encoding='utf-8')
        if self.auto_start and GAZEBO_HOST != 'local':
            self.process = subprocess.Popen(remote_command(self.kind, self.scenario), stdin=subprocess.PIPE, stdout=self.output,
                                            stderr=subprocess.STDOUT, text=True, close_fds=True)
            return
        self.process = subprocess.Popen(['/bin/bash', '-c', command, 'gazebo-worker', str(setup), str(script), self.kind],
                                        env=env, stdin=subprocess.PIPE, stdout=self.output,
                                        stderr=subprocess.STDOUT, text=True, close_fds=True)

    def tick(self):
        """Advance supervision once without blocking on navigation. / 주행을 기다리지 않고 감독을 한 번 수행한다."""
        if self.pending_result is not None:
            result = self.pending_result
            try:
                self.manager.finish_gazebo(self.mission_id, result['state'], result['reason'],
                                           result.get('colors'), result.get('diagnostics'), result.get('inspection'),
                                           result.get('tour'), fetch=result.get('fetch'))
            except ContractError as error:
                if error.code != 'stale_result':
                    raise
            self.pending_result = None
            self.mission_id = None
            write_live(None)
            return
        if self.process is None:
            active = self.manager.active_gazebo()
            if active is None:
                return
            if active['state'] == 'cancel_requested':
                self.manager.finish_gazebo(active['id'], 'canceled', 'canceled_before_launch')
                return
            if active['state'] != 'queued':
                return
            self.manager.begin_gazebo(active['id'], active['version'], preparing=self.auto_start)
            self.mission_id = active['id']
            self.kind = active['kind']
            # Station inspections carry the fixture scenario in their parameters (I7). / 모형 시나리오
            try:
                parameters = json.loads(active.get('parameters') or '{}')
            except (TypeError, ValueError):
                parameters = {}
            self.scenario = parameters.get('scenario') if self.kind in (*STATION_KINDS, 'inspect_tour') else None
            if self.kind in ('fetch_object', 'inspect_and_fetch'):
                self.scenario = parameters.get('colour', 'green')
            if self.kind in ('inspect_tour', 'fetch_object', 'inspect_and_fetch') and not self.auto_start:
                # The tour / fetch need the managed session (BT runner + skill servers). / 순회·가져오기는 관리 세션 필요.
                self.manager.finish_gazebo(self.mission_id, 'interrupted',
                                           'tour_requires_managed_session' if self.kind == 'inspect_tour'
                                           else 'fetch_requires_managed_session' if self.kind == 'fetch_object'
                                           else 'inspect_fetch_requires_managed_session')
                self.mission_id = None
                return
            self.read_offset = 0
            self.live = {'mission_id': self.mission_id, 'path': None, 'path_at': None,
                         'bt_node': None, 'bt_node_at': None}
            write_live(self.live)
            try:
                self._launch()
            except OSError:
                if self.output:
                    self.output.close()
                    self.output = None
                self.mission_id = None
                self.manager.finish_gazebo(active['id'], 'interrupted', 'gazebo_worker_unavailable')
            return
        # pread does not move the file offset shared with the child writer.
        # 한글: pread는 하위 프로세스와 공유하는 파일 오프셋을 변경하지 않는다.
        while True:
            chunk = os.pread(self.output.fileno(), 65536, self.read_offset)
            complete = chunk.rfind(b'\n')
            if complete < 0:
                break
            for line in chunk[:complete + 1].splitlines():
                if line == b'MISSION_STAGE gazebo_navigation':
                    self.manager.mark_gazebo_navigation(self.mission_id)
                if line == b'MISSION_STAGE gazebo_inspection':
                    self.manager.mark_gazebo_inspection(self.mission_id)
                if line.startswith(b'MISSION_POSE '):
                    write_pose(line)
                live = parse_live(line)
                if live is not None and self.live is not None:
                    self.live[live[0]], self.live[live[0] + '_at'] = live[1], time.time()
                    write_live(self.live)
                # Mission rosbag path on the session host (prd/mission-rosbag.md R1). / 세션 호스트의 임무 bag 경로.
                if line.startswith(b'MISSION_INFO bag='):
                    path = line[len(b'MISSION_INFO bag='):].decode(errors='replace').strip()
                    try:
                        self.manager.add_recording(self.mission_id, 'mission', f'{GAZEBO_HOST}:{path}')
                    except ContractError:
                        pass
                for stage in (b'gazebo_returning', b'gazebo_paused', b'gazebo_navigation'):
                    if line == b'MISSION_STAGE ' + stage:
                        self.manager.mark_gazebo_motion(self.mission_id, stage.decode())
                # Inspection tour (BT runner) stages carry the station id. / 순회 단계(지점 id 포함).
                if line.startswith(b'MISSION_STAGE tour_navigation ') or line == b'MISSION_STAGE tour_resumed':
                    self.manager.mark_gazebo_motion(self.mission_id, 'gazebo_navigation')
                elif line.startswith(b'MISSION_STAGE tour_inspection '):
                    self.manager.mark_gazebo_inspection(self.mission_id)
                elif line == b'MISSION_STAGE tour_paused':
                    self.manager.mark_gazebo_motion(self.mission_id, 'gazebo_paused')
                # FetchObject (BT runner via fetch_trials --managed): driving legs and arm steps (F7).
                # 한글: 물건 가져오기 — 주행 구간과 팔 작업 단계.
                elif line.startswith(b'MISSION_STAGE fetch_navigation'):
                    self.manager.mark_gazebo_motion(self.mission_id, 'gazebo_navigation')
                elif line.startswith(b'MISSION_STAGE fetch_') and line[len(b'MISSION_STAGE '):].split(b' ')[0] in FETCH_ARM_STAGES:
                    self.manager.mark_gazebo_motion(self.mission_id, 'gazebo_manipulation')
            self.read_offset += complete + 1
            if len(chunk) < 65536:
                break
        row = self.manager.get(self.mission_id)
        if row['state'] == 'cancel_requested' and not self.cancel_sent:
            self.request_stop()
        if self.process.poll() is None:
            return
        self.output.seek(0)
        result = None
        for line in self.output:
            # Keep bounded diagnostic evidence after the temporary child output is closed.
            # 한글: 하위 프로세스 임시 출력이 닫힌 뒤에도 제한된 진단 근거를 남긴다.
            if line.startswith('INSPECTION_DIAGNOSTIC '):
                print(f'mission={self.mission_id} {line.strip()[:1024]}', flush=True)
            if line.startswith('MISSION_RESULT '):
                try:
                    result = json.loads(line[len('MISSION_RESULT '):])
                except ValueError:
                    pass
        self.process.stdin.close()
        self.output.close()
        self.output = None
        self.process = None
        self.cancel_sent = False
        if not isinstance(result, dict) or result.get('state') not in ('succeeded', 'failed', 'canceled', 'interrupted'):
            result = {'state': 'interrupted', 'reason': 'gazebo_result_unconfirmed'}
        self.pending_result = {'state': result['state'], 'reason': str(result.get('reason', 'unknown'))[:128],
                               'colors': result.get('colors'), 'diagnostics': result.get('diagnostics'),
                               'inspection': result.get('inspection'),
                               'tour': ({k: result.get(k) for k in ('stations', 'judged', 'failed')}
                                        if 'stations' in result else None),
                               'fetch': result.get('fetch') if isinstance(result.get('fetch'), dict) else None}
        # Retain the result until it is persisted; a transient DB failure must not lose it.
        # 한글: 일시적 DB 오류로 결과가 유실되지 않도록 저장될 때까지 보관한다.
        self.tick()

    def send_motion(self, mission_id, command):
        """Forward pause/resume to the running trial of this mission. / 해당 임무 시험에 일시정지·재개 전달.

        Returns False when no matching mission process is running.
        한글: 해당 임무의 프로세스가 없으면 False를 반환한다.
        """
        if command not in ('pause', 'resume'):
            raise ValueError('invalid command')
        if self.process is None or self.mission_id != mission_id or self.cancel_sent or self.process.poll() is not None:
            return False
        try:
            self.process.stdin.write(command + '\n')
            self.process.stdin.flush()
            return True
        except (BrokenPipeError, OSError, ValueError):
            return False

    def request_stop(self):
        """Request child cancellation without reporting success. / 취소 완료로 가정하지 않고 하위 프로세스에 요청한다."""
        if self.process is not None and not self.cancel_sent:
            self.cancel_sent = True
            try:
                self.process.stdin.write('cancel\n')
                self.process.stdin.flush()
            except (BrokenPipeError, OSError):
                pass

    def close(self):
        """Stop supervision and request cancellation on shutdown. / 종료 시 취소를 요청하고 감독을 중지한다."""
        if self.process is None:
            return
        self.request_stop()
        try:
            self.process.wait(timeout=25 if self.auto_start else 12)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            try:
                self.process.wait(timeout=10 if self.auto_start else 3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.process.stdin.close()
        self.output.close()
        self.process = None
        self.output = None
