"""Mission rosbag recording and retention (prd/mission-rosbag.md R1-R3). No ROS imports: runs `ros2 bag` as a child.

Used by the host Gazebo session (tools/mission/gazebo_managed_session.py) and, later, the Jetson for real missions.
The recorder never commands the robot; it only subscribes through `ros2 bag record`.
한글: 임무 rosbag 기록과 보관 관리. ROS를 직접 불러오지 않고 `ros2 bag`을 자식 프로세스로 실행한다.
기록기는 구독만 하며 로봇에 명령을 보내지 않는다.
"""
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

# Checklist 28 topics + battery, global plan, BT log. Camera images are left out (size). 한글: 카메라 영상 제외.
DEFAULT_TOPICS = ('/cmd_vel', '/cmd_vel_nav', '/odom', '/imu/data_raw', '/scan', '/tf', '/tf_static', '/detections',
                  '/diagnostics', '/battery_state', '/plan', '/behavior_tree_log', '/amcl_pose')
MAX_BYTES = 20 * 1024 ** 3          # user decision 2026-12-16: 20 GB / 사용자 결정 20 GB
MAX_AGE_S = 14 * 24 * 3600          # 14 days / 14일
MIN_FREE_BYTES = 10 * 1024 ** 3     # do not start below 10 GB free / 여유 10 GB 미만이면 시작 안 함


def record_command(out_dir, topics=DEFAULT_TOPICS, snapshot=False, cache_bytes=None):
    """`ros2 bag record` argv. MCAP; snapshot mode keeps a ring buffer until /rosbag2_recorder/snapshot."""
    cmd = ['ros2', 'bag', 'record', '-s', 'mcap', '-o', str(out_dir), '--include-hidden-topics', *topics]
    if snapshot:
        cmd += ['--snapshot-mode', '--max-cache-size', str(int(cache_bytes or 50 * 1024 ** 2))]
    return cmd


class BagProcess:
    """One `ros2 bag record` in its own process group; stop() sends SIGINT so the bag is closed cleanly."""

    def __init__(self, cmd, env=None, cwd=None, log=None):
        self.cmd = cmd
        self.process = subprocess.Popen(cmd, env=env, cwd=cwd, stdout=log or subprocess.DEVNULL,
                                        stderr=subprocess.STDOUT, start_new_session=True)

    def running(self):
        return self.process.poll() is None

    def stop(self, timeout=15.0):
        """SIGINT the group and wait; SIGKILL after timeout. Returns the exit code (None if it had to be killed)."""
        if self.process.poll() is not None:
            return self.process.returncode
        try:
            os.killpg(self.process.pid, signal.SIGINT)
            return self.process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(self.process.pid, signal.SIGKILL)
            self.process.wait(timeout=5)
            return None
        except ProcessLookupError:
            return self.process.wait(timeout=5)


def dir_size(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def bag_entries(root):
    """(path, bytes, mtime) of bag folders directly under root (a folder holding metadata.yaml or *.mcap)."""
    out = []
    root = Path(root)
    if not root.is_dir():
        return out
    for p in root.iterdir():
        if p.is_dir() and not p.is_symlink() and ((p / 'metadata.yaml').exists() or any(p.glob('*.mcap'))):
            out.append((p, dir_size(p), p.stat().st_mtime))
    return out


def select_deletions(entries, now, max_bytes=MAX_BYTES, max_age_s=MAX_AGE_S, protect=()):
    """Oldest-first bags to delete: older than max_age_s, then until the total fits max_bytes. protect is never chosen.

    한글: 오래된 것부터 고른다. 기간 초과분을 먼저, 그다음 총량이 기준 아래가 될 때까지. protect는 제외.
    """
    protect = {str(p) for p in protect}
    keep = sorted((e for e in entries if str(e[0]) not in protect), key=lambda e: e[2])
    total = sum(e[1] for e in entries)
    chosen = []
    for e in keep:
        if now - e[2] > max_age_s or total > max_bytes:
            chosen.append(e)
            total -= e[1]
    return chosen


def prune(root, now=None, protect=(), **limits):
    """Delete the selected bag folders under root; returns [(path, bytes)]. 한글: 선택된 bag 폴더를 지운다."""
    now = time.time() if now is None else now
    root = Path(root).resolve()
    removed = []
    for path, size, _ in select_deletions(bag_entries(root), now, protect=protect, **limits):
        path = Path(path).resolve()
        if path.parent != root:   # only direct children of the bag root / bag 폴더 바로 아래만
            continue
        shutil.rmtree(path)
        removed.append((str(path), size))
    return removed


def disk_ok(root, min_free=MIN_FREE_BYTES):
    Path(root).mkdir(parents=True, exist_ok=True)
    return shutil.disk_usage(root).free >= min_free
