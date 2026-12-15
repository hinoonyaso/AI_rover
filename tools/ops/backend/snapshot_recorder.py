"""Error snapshot rosbag on the robot computer (prd/mission-rosbag.md R2).

A `ros2 bag record --snapshot-mode` keeps a ring buffer (64 MiB, about 90 s of the non-image topics at an estimated
250 KB/s while driving). When a diagnostics ERROR is entered, the buffer is written 30 s later with one
/rosbag2_recorder/snapshot call, so the bag holds roughly 60 s before and 30 s after the error without duplicates.
The dashboard app owns it; ROS is reached through `bash -lc 'source ...; ros2 ...'` because the app venv has no rclpy.
한글: 오류 스냅샷 rosbag. 원형 버퍼(64 MiB, 주행 중 약 90초 추정)를 유지하다가 진단 ERROR 진입 30초 뒤 한 번 저장해
오류 전 약 60초·후 30초를 중복 없이 남긴다. 앱 venv에는 rclpy가 없어 ros2 명령을 bash로 실행한다.
"""
import os
import shlex
import subprocess
import time
from pathlib import Path

import bag_recorder

CACHE_BYTES = 64 * 1024 ** 2
DELAY_S = 30.0          # after the error / 오류 후 기록 시간
RESTART_S = 60.0        # retry a dead recorder at most once a minute / 죽은 기록기는 1분에 한 번만 재시작
ROS_SETUP = 'source /opt/ros/jazzy/setup.bash'


def ros_shell(command, domain):
    """argv running a ros2 command with the ROS environment and domain. 한글: ROS 환경으로 ros2 명령 실행."""
    return ['/bin/bash', '-c', f'{ROS_SETUP} && export ROS_DOMAIN_ID={int(domain)} && exec {command}']


class SnapshotRecorder:
    """Ring-buffer recorder + delayed snapshot trigger. start/call are injectable for tests."""

    def __init__(self, root, domain=25, start=None, call=None, clock=time.time):
        self.root = Path(root)
        self.domain = domain
        self.clock = clock
        self._start = start or self._start_process
        self._call = call or self._call_service
        self.process = None
        self.bag_dir = None
        self.started_at = None
        self.pending = None     # time of the error waiting for its snapshot / 스냅샷 대기 중인 오류 시각
        self.last_start_try = None

    def _start_process(self, out_dir):
        cmd = ' '.join(shlex.quote(a) for a in bag_recorder.record_command(out_dir, snapshot=True,
                                                                              cache_bytes=CACHE_BYTES))
        log = (self.root / f'{Path(out_dir).name}.log').open('w')
        return bag_recorder.BagProcess(ros_shell(cmd, self.domain), log=log)

    def _call_service(self):
        r = subprocess.run(ros_shell('ros2 service call /rosbag2_recorder/snapshot rosbag2_interfaces/srv/Snapshot',
                                     self.domain), capture_output=True, text=True, timeout=30)
        return r.returncode == 0 and 'success=True' in r.stdout

    def ensure_running(self):
        """Start the ring buffer if it is not running (rate-limited). Returns True when running."""
        if self.process is not None and self.process.running():
            return True
        now = self.clock()
        if self.last_start_try is not None and now - self.last_start_try < RESTART_S:
            return False
        self.last_start_try = now
        self.root.mkdir(parents=True, exist_ok=True)
        bag_recorder.prune(self.root, protect=[self.bag_dir] if self.bag_dir else ())
        if not bag_recorder.disk_ok(self.root):
            return False
        self.bag_dir = self.root / f'snapshots_{time.strftime("%Y%m%d_%H%M%S")}'
        self.process = self._start(self.bag_dir)
        self.started_at = now
        return True

    def trigger(self):
        """An ERROR was entered: schedule one snapshot DELAY_S later (later errors join the pending one)."""
        if self.pending is None:
            self.pending = self.clock()

    def tick(self):
        """Take the due snapshot. Returns the bag location when one was written, else None."""
        if self.pending is None or self.clock() - self.pending < DELAY_S:
            return None
        self.pending = None
        if self.process is None or not self.process.running():
            return None
        return str(self.bag_dir) if self._call() else None

    def stop(self):
        if self.process is not None:
            self.process.stop()
            self.process = None


def enabled():
    return os.environ.get('JETINSPECT_SNAPSHOT_BAG', '1') != '0'
