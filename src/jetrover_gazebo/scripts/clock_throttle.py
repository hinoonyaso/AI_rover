#!/usr/bin/env python3
"""
Republish the Gazebo clock (/clock_gz) on /clock at most every period_s of sim time.

한글: Gazebo 시계(/clock_gz)를 sim 시간 period_s(기본 0.01 s)마다 한 번만 /clock으로 다시 낸다.
물리 1 ms 간격이면 /clock이 매 단계(벽시계 약 260 Hz) 나가고, sim 시간을 쓰는 노드 약 20개가
모두 그걸 받아 각각 CPU 30~40 %를 썼다(추정, docs/benchmarks/sim/rtf_profile_20261214.md).
sim.launch.py clock_hz:=<Hz>일 때만 쓴다(기본 끔). 이 노드는 sim 시간을 쓰지 않는다(자기 /clock
구독 금지). 노드 시각 해상도가 period_s로 거칠어진다.
"""
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy
from rosgraph_msgs.msg import Clock


class ClockThrottle(Node):
    """Forward /clock_gz to /clock when sim time advanced by period_s. / sim 시간 간격으로 솎기."""

    def __init__(self):
        super().__init__('clock_throttle')
        self.period_ns = int(float(self.declare_parameter('period_s', 0.01).value) * 1e9)
        self.last_ns = None
        qos = QoSProfile(depth=10, reliability=ReliabilityPolicy.RELIABLE)
        self.pub = self.create_publisher(Clock, '/clock', qos)
        self.create_subscription(Clock, '/clock_gz', self.on_clock, qos)
        self.get_logger().info(f'/clock_gz -> /clock every {self.period_ns / 1e9:.3f} s sim time')

    def on_clock(self, msg):
        ns = msg.clock.sec * 1_000_000_000 + msg.clock.nanosec
        # 시간이 되감기면(월드 리셋) 바로 다시 낸다 / sim time went back (reset): publish now
        if self.last_ns is None or ns < self.last_ns or ns - self.last_ns >= self.period_ns:
            self.last_ns = ns
            self.pub.publish(msg)


def main():
    rclpy.init()
    node = ClockThrottle()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
