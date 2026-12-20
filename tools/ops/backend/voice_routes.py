"""Bounded local speech recognition for authenticated dashboard users.

한글: 인증된 대시보드용 제한된 로컬 음성 인식을 제공한다.
"""
import asyncio
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import wave

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from voice_intent import interpret

router = APIRouter(prefix='/api/voice')
LOCK = threading.Lock()
VOICE = Path(__file__).resolve().parents[2] / 'voice' / 'voice.py'
PYTHON = Path.home() / '.local/share/jetrover-voice/venv/bin/python'
MAX_BYTES = 320_128


class Transcript(BaseModel):
    """Bound text used for local interpretation. / 로컬 해석에 쓰는 제한된 전사 텍스트."""
    text: str = Field(max_length=300)


@router.post('/interpret')
def interpret_text(payload: Transcript):
    """Interpret text without executing actions. / 동작 없이 텍스트만 해석한다."""
    return {'transcript': payload.text, **interpret(payload.text)}


# Persistent local whisper-server (CUDA, small model; tools/voice/systemd/jetrover-whisper.service).
# Keeps the model loaded, so a command costs inference time only. Empty to disable.
# 한글: 상시 실행 로컬 whisper-server(CUDA, small 모델). 모델을 계속 올려 두어 추론 시간만 든다.
STT_URL = os.environ.get('JETROVER_STT_URL', 'http://127.0.0.1:8178/inference')


def _server_stt(raw, prompt):
    """Return text from the local server, or None when it is not reachable.

    한글: 로컬 서버의 전사 문장을 반환하고, 서버에 연결할 수 없으면 None을 반환한다.
    """
    if not STT_URL:
        return None
    import httpx
    try:
        with httpx.Client(timeout=httpx.Timeout(30.0, connect=0.5), trust_env=False) as client:
            response = client.post(STT_URL, files={'file': ('voice.wav', raw, 'audio/wav')},
                                   data={'language': 'ko', 'response_format': 'text',
                                         'prompt': prompt or '', 'temperature': '0.0'})
    except httpx.HTTPError:
        return None
    if response.status_code != 200:
        return None
    return response.text


def _run_stt(raw, prompt=None):
    # The worker owns the lock and temporary WAV even if the client disconnects.
    # 한글: 클라이언트 연결이 끊겨도 워커가 잠금과 임시 WAV를 종료까지 소유한다.
    try:
        text = _server_stt(raw, prompt)
        if text is not None:
            return subprocess.CompletedProcess(['whisper-server'], 0, stdout=text.strip() + '\n', stderr='')
        # Fallback: one-shot CPU CLI (loads the base model every call).
        # 한글: 서버가 없으면 기존 CPU CLI(매번 base 모델 로드)로 처리한다.
        with tempfile.TemporaryDirectory(prefix='jetinspect-stt-') as directory:
            path = Path(directory) / 'voice.wav'
            path.write_bytes(raw)
            env = os.environ.copy(); env.pop('PYTHONPATH', None)
            extra = ['--prompt', prompt] if prompt else []
            return subprocess.run([str(PYTHON), str(VOICE), 'stt', str(path), *extra], env=env,
                                  capture_output=True, text=True, timeout=120, check=True)
    finally:
        LOCK.release()


@router.post('/transcribe')
async def transcribe(request: Request):
    """Transcribe one bounded WAV in a private temporary directory.

    한글: 제한된 WAV 한 개를 개인 임시 디렉터리에서 전사한다.
    """
    if not LOCK.acquire(blocking=False):
        return JSONResponse({'error': '다른 음성을 인식 중입니다.'}, status_code=409)
    scheduled = False
    try:
        parts, size = [], 0
        async for part in request.stream():
            size += len(part)
            if size > MAX_BYTES:
                return JSONResponse({'error': '음성 길이 제한을 초과했습니다.'}, status_code=413)
            parts.append(part)
        raw = b''.join(parts)
        try:
            with wave.open(io.BytesIO(raw), 'rb') as wav:
                if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getcomptype()) != (1, 2, 16000, 'NONE'):
                    raise ValueError()
                count = wav.getnframes()
                if not 4800 <= count <= 160000 or len(wav.readframes(count)) != count * 2:
                    raise ValueError()
        except (ValueError, EOFError, wave.Error):
            return JSONResponse({'error': '16kHz 모노 PCM WAV 형식과 음성 길이를 확인하세요.'}, status_code=400)
        try:
            task = asyncio.create_task(asyncio.to_thread(_run_stt, raw))
            scheduled = True
            task.add_done_callback(lambda done: None if done.cancelled() else done.exception())
            # Shield the independently-owned worker from client cancellation.
            # 한글: 클라이언트 취소가 독립 워커에 전파되지 않게 한다.
            result = await asyncio.shield(task)
        except (OSError, subprocess.SubprocessError):
            return JSONResponse({'error': '로컬 음성 인식에 실패했습니다. 모델과 장치 상태를 확인하세요.'}, status_code=503)
        text = result.stdout.strip()
        if len(text) > 300:
            return JSONResponse({'error': '인식된 문장이 너무 깁니다.'}, status_code=400)
        return {'transcript': text, **interpret(text)}
    finally:
        if not scheduled:
            LOCK.release()


# Allowed robot commands as a Whisper hint. Safe here because the wake word comes from the
# R818 board, not from the transcript; a biased guess can at most create a pending simulated
# action that still needs confirmation.
# 한글: 허용 명령 어휘를 Whisper 힌트로 준다. 호출어는 R818 보드가 판단하므로 안전하며, 잘못 유도돼도
# 확인이 필요한 모의 동작 대기까지만 생긴다.
COMMAND_PROMPT = ('배터리 상태 알려줘. 라이다 연결 상태 알려줘. 카메라 수신 상태 알려줘. '
                  '모의 점검 시작해. 모의 임무 취소해. 임무 상태 알려줘. 확인. 취소.')


def transcribe_wav(raw):
    """Synchronous local STT shared with the robot microphone worker.

    한글: 로봇 마이크 작업자와 같은 잠금을 쓰는 동기 로컬 전사.
    """
    if not LOCK.acquire(blocking=False):
        raise RuntimeError('stt_busy')
    return _run_stt(raw, COMMAND_PROMPT).stdout  # _run_stt releases LOCK / 잠금은 _run_stt가 해제


_robot = None
_robot_guard = threading.Lock()


def robot(request):
    """Create the robot-microphone worker bound to this app. / 이 앱에 묶인 로봇 마이크 작업자."""
    global _robot
    with _robot_guard:
        if _robot is None:
            from robot_voice import RobotVoice
            import knowledge_routes
            import places_routes
            import memory_routes
            app = request.app
            status = getattr(app.state, 'robot_status', None)
            _robot = RobotVoice(
                real_switch=REAL_SWITCH,
                real_gate=lambda kind: real_gate(app, kind),
                missions=lambda: getattr(app.state, 'mission_manager', None),
                status=lambda: {'robot': status()} if status else {},
                knowledge=knowledge_routes.ask_with_fallback,
                places=places_routes.answer,
                memory=lambda question: memory_routes.ask_memory(question, app.state.mission_manager,
                                                                  getattr(app.state, 'ops_engine', None)),
                motion=lambda mission_id, command: bool(
                    getattr(app.state, 'gazebo_worker', None)
                    and app.state.gazebo_worker.send_motion(mission_id, command)),
                transcribe=transcribe_wav)
        return _robot


# ---- V2 real-robot gate (prd/voice-mission-control.md) / V2 실기 게이트 ----
from real_mission_gate import ArmSwitch  # noqa: E402
REAL_SWITCH = ArmSwitch()
# Saved real start point for return_to_start (V2 "실기 출발점 저장" is a later, approved step).
# 한글: 실기 출발점 저장은 이후 승인 단계라 아직 파일이 없으면 여유 게이트가 거부한다.
REAL_START_FILE = Path.home() / '.local/share/jetinspect-ops/real_start_point.json'
MAP_YAML = Path(__file__).resolve().parents[3] / 'maps/lap2_20261005.yaml'


def _collision_monitor_active():
    """True only if `ros2 lifecycle get /collision_monitor` says active. / 수명주기 상태가 active인지."""
    import subprocess
    out = subprocess.run(['ros2', 'lifecycle', 'get', '/collision_monitor'], capture_output=True,
                         text=True, timeout=8)
    return out.returncode == 0 and out.stdout.strip().startswith('active')


def real_gate(app, kind):
    """Evaluate every V2 gate with live inputs; never moves the robot. / 실시간 입력으로 게이트 검사."""
    import json as _json
    import real_mission_gate
    status_fn = getattr(app.state, 'robot_status', None)
    status = status_fn() if status_fn else None
    manager = getattr(app.state, 'mission_manager', None)
    try:
        missions = manager.list_recent(limit=100) if manager is not None else None
    except Exception:  # noqa: BLE001
        missions = None
    points = {}
    if kind == 'return_to_start':
        try:
            data = _json.loads(REAL_START_FILE.read_text())
            points['저장된 출발점'] = (float(data['x']), float(data['y']))
        except (OSError, ValueError, KeyError, TypeError):
            points['저장된 출발점'] = None

    def clearance(x, y):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'nav'))
        from goal_clearance import MapClearance
        return MapClearance(str(MAP_YAML)).clearance(x, y)

    return real_mission_gate.evaluate(
        kind, switch=REAL_SWITCH, status=status, missions=missions,
        collision_monitor_active=_collision_monitor_active, clearance=clearance, points=points)


@router.get('/real-arm')
def real_arm_state():
    """Real-robot voice arm switch state. / 실기 허용 스위치 상태."""
    return REAL_SWITCH.state()


@router.post('/real-arm/{command}')
def real_arm_command(command: str, request: Request):
    """Arm (10 min) or disarm real-robot voice requests; operator only (access_guard).

    한글: 실기 음성 요청 허용 스위치 켜기(10분)/끄기. 쓰기 요청이라 운영자만 가능하다.
    """
    if command == 'on':
        return REAL_SWITCH.arm(by='dashboard')
    if command == 'off':
        return REAL_SWITCH.disarm()
    return JSONResponse({'error': 'not_found'}, status_code=404)


def shutdown_robot():
    """Stop the worker on server shutdown. / 서버 종료 시 작업자를 멈춘다."""
    if _robot is not None:
        _robot.stop()


@router.get('/robot')
def robot_state(request: Request):
    """Report robot-microphone voice state. / 로봇 마이크 음성 상태."""
    return robot(request).snapshot()


@router.post('/robot/{command}')
def robot_command(command: str, request: Request):
    """Start/stop listening or confirm/dismiss a pending simulated action.

    한글: 듣기 시작·중지, 대기 중인 모의 동작의 확인·취소.
    """
    worker = robot(request)
    if command == 'start':
        worker.start()
    elif command == 'stop':
        worker.stop()
    elif command == 'confirm':
        return {'reply': worker.confirm(source='button'), **worker.snapshot()}
    elif command == 'dismiss':
        worker.dismiss()
    else:
        return JSONResponse({'error': 'not_found'}, status_code=404)
    return worker.snapshot()
