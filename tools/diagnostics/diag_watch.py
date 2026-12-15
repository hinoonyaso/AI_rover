#!/usr/bin/env python3
"""Print each /diagnostics status whenever its level changes, for DURATION seconds (default 60).

Usage: python3 tools/diagnostics/diag_watch.py [DURATION]
한글: /diagnostics 항목의 상태가 바뀔 때마다 한 줄씩 출력한다(진단 노드 확인용).
"""
import sys
import time

import rclpy
from diagnostic_msgs.msg import DiagnosticArray
from rclpy.node import Node

NAMES = {0: 'OK', 1: 'WARN', 2: 'ERROR', 3: 'STALE'}


def main():
    duration = float(sys.argv[1]) if len(sys.argv) > 1 else 60.0
    rclpy.init()
    node = Node('diag_watch')
    last, t0 = {}, time.time()

    def on_msg(msg):
        for s in msg.status:
            level = NAMES[s.level[0] if isinstance(s.level, bytes) else s.level]
            if last.get(s.name) != level:
                print(f'{time.time() - t0:7.1f}s {s.name:28s} {level:5s} {s.message}', flush=True)
                last[s.name] = level

    node.create_subscription(DiagnosticArray, '/diagnostics', on_msg, 10)
    end = time.time() + duration
    while time.time() < end:
        rclpy.spin_once(node, timeout_sec=0.2)
    node.destroy_node()
    rclpy.try_shutdown()


if __name__ == '__main__':
    main()
