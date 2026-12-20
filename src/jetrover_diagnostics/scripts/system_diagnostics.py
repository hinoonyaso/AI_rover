#!/usr/bin/env python3
"""Read-only robot health on /diagnostics (diagnostic_msgs/DiagnosticArray, 1 Hz). prd/diagnostics.md.

Sensor rates (IMU, LiDAR, camera, detections), battery voltage, Jetson CPU/RAM/swap/GPU/temperatures and the Nav2
lifecycle states. It only subscribes and calls get_state services; the one thing it publishes is /diagnostics.
한글: 읽기 전용 진단 노드. 센서 주기·배터리·Jetson 자원·Nav2 lifecycle 상태를 /diagnostics로 1 Hz 발행한다.
판정 로직은 순수 함수로 두고 ROS 없이 단위시험한다.
"""
import collections
import time

OK, WARN, ERROR, STALE = 0, 1, 2, 3
LEVEL_NAMES = {OK: 'OK', WARN: 'WARN', ERROR: 'ERROR', STALE: 'STALE'}


# ---------- pure helpers / 순수 함수 ----------

class RateTracker:
    """Message arrival times over a sliding window. 한글: 최근 창 안의 수신 시각."""

    def __init__(self, window_s, start=None):
        self.window = window_s
        self.start = start   # subscription time: the first window is shorter / 구독 시각(첫 창은 짧음)
        self.stamps = collections.deque()
        self.last = None
        self.level = None    # last reported level, for hysteresis / 히스테리시스용 직전 상태

    def tick(self, now):
        self.stamps.append(now)
        self.last = now

    def rate(self, now):
        while self.stamps and self.stamps[0] < now - self.window:
            self.stamps.popleft()
        span = self.window if self.start is None else min(self.window, max(now - self.start, 1.0))
        return len(self.stamps) / span


def rate_status(rate, last, now, expected, stale_s, slow_ratio, optional=False, prev=None, hysteresis=0.1,
                warming_up=False, starting=False):
    """Return (level, message) for a topic rate. Never received or silent > stale_s -> ERROR (STALE if optional).

    A WARN clears only above expected * (slow_ratio + hysteresis), so a rate near the threshold does not flap.
    No WARN while warming_up (first window after subscribing: discovery delays the first messages).
    한글: WARN은 기준보다 hysteresis만큼 높아져야 풀린다(문턱 근처에서 OK/WARN이 오가지 않게).
    구독 후 첫 창에는 WARN을 내지 않는다(연결 지연으로 첫 메시지가 늦다).
    starting: within the startup grace a topic never received is STALE, not ERROR (boot order: the camera came up
    > 40 s after this node and every boot logged a false ERROR + error snapshot, 2026-12-20).
    한글: 기동 유예 중 아직 한 번도 안 온 토픽은 ERROR 대신 STALE(부팅 순서 때문에 매 부팅 가짜 ERROR가 났다).
    """
    if last is None and starting:
        return STALE, 'waiting for the first message (startup)'
    if last is None or now - last > stale_s:
        silent = 'never received' if last is None else f'no message for {now - last:.1f} s'
        return (STALE if optional else ERROR), silent
    if warming_up:
        return OK, f'{rate:.1f} Hz (warming up)'
    ratio = slow_ratio + hysteresis if prev == WARN else slow_ratio
    if rate < expected * ratio:
        return WARN, f'{rate:.1f} Hz < {slow_ratio:.0%} of {expected:.0f} Hz'
    return OK, f'{rate:.1f} Hz'


def battery_status(voltage, last, now, warn_v, error_v, stale_s):
    if last is None or now - last > stale_s:
        return STALE, 'no battery message'
    if voltage < error_v:
        return ERROR, f'{voltage:.2f} V < {error_v:.1f} V, charge now'
    if voltage < warn_v:
        return WARN, f'{voltage:.2f} V < {warn_v:.1f} V'
    return OK, f'{voltage:.2f} V'


def parse_meminfo(text):
    """MiB values from /proc/meminfo: total, available, swap_used."""
    kv = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].endswith(':'):
            kv[parts[0][:-1]] = int(parts[1]) / 1024.0
    return {'total': kv.get('MemTotal', 0.0), 'available': kv.get('MemAvailable', 0.0),
            'swap_used': kv.get('SwapTotal', 0.0) - kv.get('SwapFree', 0.0)}


def parse_cpu_times(text):
    """(busy, total) jiffies from the aggregate 'cpu' line of /proc/stat."""
    for line in text.splitlines():
        if line.startswith('cpu '):
            v = [int(x) for x in line.split()[1:]]
            idle = v[3] + (v[4] if len(v) > 4 else 0)
            return sum(v) - idle, sum(v)
    raise ValueError('no cpu line')


def cpu_percent(prev, cur):
    db, dt = cur[0] - prev[0], cur[1] - prev[1]
    return 100.0 * db / dt if dt > 0 else 0.0


def jetson_status(mem, cpu, gpu_load, temps, ram_warn_mib, temp_warn_c):
    """(level, message, key-values) for the Jetson resources. gpu_load in percent or None."""
    level, why = OK, []
    if mem['available'] < ram_warn_mib:
        level, why = WARN, why + [f'RAM available {mem["available"]:.0f} MiB < {ram_warn_mib:.0f}']
    hot = {k: v for k, v in temps.items() if v >= temp_warn_c}
    if hot:
        level, why = WARN, why + [f'hot: {", ".join(f"{k} {v:.1f} C" for k, v in hot.items())}']
    values = {'cpu_percent': f'{cpu:.0f}', 'ram_available_mib': f'{mem["available"]:.0f}',
              'ram_total_mib': f'{mem["total"]:.0f}', 'swap_used_mib': f'{mem["swap_used"]:.0f}',
              'gpu_load_percent': '' if gpu_load is None else f'{gpu_load:.0f}'}
    values.update({f'temp_{k}_c': f'{v:.1f}' for k, v in temps.items()})
    return level, ('; '.join(why) if why else 'ok'), values


def nav2_status(states):
    """states: node -> lifecycle label or None (no service). All None -> STALE (Nav2 not running)."""
    if all(s is None for s in states.values()):
        return STALE, 'Nav2 not running'
    bad = {n: s for n, s in states.items() if s != 'active'}
    if bad:
        return WARN, 'not active: ' + ', '.join(f'{n}={s or "absent"}' for n, s in bad.items())
    return OK, 'all active'


def parse_sensor_spec(spec):
    name, topic, kind, hz = [p.strip() for p in spec.split(',')]
    return name, topic, kind, float(hz)


def read_text(path):
    with open(path) as f:
        return f.read()


def read_temps():
    """Thermal zones that report (some Orin zones give no data). 한글: 값이 나오는 온도 존만."""
    import glob
    out = {}
    for z in sorted(glob.glob('/sys/class/thermal/thermal_zone*')):
        try:
            name = read_text(z + '/type').strip().replace('-thermal', '')
            out[name] = int(read_text(z + '/temp').strip()) / 1000.0
        except (OSError, ValueError):
            continue
    return out


# ---------- ROS node / ROS 노드 ----------

def main():
    import rclpy
    from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
    from lifecycle_msgs.srv import GetState
    from rclpy.node import Node
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import BatteryState, CameraInfo, Image, Imu, LaserScan
    from vision_msgs.msg import Detection2DArray

    # camera_info: same rate as the frames but tiny (deserialising images throttled this node, 2026-12-16)
    # 한글: 영상 대신 camera_info로 주기를 잰다(영상 역직렬화 부하로 수신율이 낮게 나왔다).
    types = {'imu': Imu, 'scan': LaserScan, 'image': Image, 'camera_info': CameraInfo,
             'detections': Detection2DArray}

    class SystemDiagnostics(Node):
        def __init__(self):
            super().__init__('system_diagnostics')
            p = self.declare_parameter
            p('period_s', 1.0)
            p('rate_window_s', 5.0)
            p('stale_s', 3.0)
            p('slow_ratio', 0.7)
            p('sensors', ['imu,/imu/data_raw,imu,50.0'])
            p('optional_sensors', [''])
            p('battery_warn_v', 10.5)
            p('battery_error_v', 10.0)
            p('battery_stale_s', 10.0)
            p('startup_grace_s', 90.0)  # never-received topics are STALE (not ERROR) this long / 기동 유예
            p('ram_available_warn_mib', 500.0)
            p('temp_warn_c', 85.0)
            p('gpu_load_path', '/sys/devices/platform/17000000.gpu/load')
            p('nav2_nodes', ['bt_navigator'])
            g = lambda k: self.get_parameter(k).value  # noqa: E731
            self.cfg = {k: g(k) for k in ('stale_s', 'slow_ratio', 'battery_warn_v', 'battery_error_v',
                                          'battery_stale_s', 'ram_available_warn_mib', 'temp_warn_c',
                                          'gpu_load_path', 'startup_grace_s')}
            self.started = time.monotonic()
            window = float(g('rate_window_s'))
            self.sensors = []
            for specs, optional in ((g('sensors'), False), (g('optional_sensors'), True)):
                for spec in specs:
                    if not spec.strip():
                        continue
                    name, topic, kind, hz = parse_sensor_spec(spec)
                    tr = RateTracker(window, start=time.monotonic())
                    self.create_subscription(types[kind], topic, lambda _m, tr=tr: tr.tick(time.monotonic()),
                                             qos_profile_sensor_data)
                    self.sensors.append((name, topic, hz, optional, tr))
            self.battery = (None, None)
            self.create_subscription(BatteryState, '/battery_state', self.on_battery, qos_profile_sensor_data)
            self.nav2 = {n: None for n in g('nav2_nodes')}
            self.nav2_clients = {n: self.create_client(GetState, f'/{n}/get_state') for n in self.nav2}
            self.cpu_prev = parse_cpu_times(read_text('/proc/stat'))
            self.pub = self.create_publisher(DiagnosticArray, '/diagnostics', 10)
            self.create_timer(float(g('period_s')), self.publish)

        def on_battery(self, msg):
            self.battery = (msg.voltage, time.monotonic())

        def poll_nav2(self):
            for n, cli in self.nav2_clients.items():
                if not cli.service_is_ready():
                    self.nav2[n] = None
                    continue
                fut = cli.call_async(GetState.Request())
                fut.add_done_callback(lambda f, n=n: self.nav2.__setitem__(
                    n, f.result().current_state.label if f.result() else None))

        def status(self, name, level, message, values=None):
            s = DiagnosticStatus(level=bytes([level]), name=f'jetrover/{name}', message=message,
                                 hardware_id='jetrover')
            s.values = [KeyValue(key=k, value=str(v)) for k, v in (values or {}).items()]
            return s

        def publish(self):
            now, c = time.monotonic(), self.cfg
            arr = DiagnosticArray()
            arr.header.stamp = self.get_clock().now().to_msg()
            for name, topic, hz, optional, tr in self.sensors:
                r = tr.rate(now)
                lvl, msg = rate_status(r, tr.last, now, hz, c['stale_s'], c['slow_ratio'], optional, tr.level,
                                       warming_up=now - tr.start < tr.window,
                                       starting=now - self.started < c['startup_grace_s'])
                tr.level = lvl
                arr.status.append(self.status(f'sensor/{name}', lvl, msg,
                                              {'topic': topic, 'rate_hz': f'{r:.1f}', 'expected_hz': hz}))
            v, last = self.battery
            lvl, msg = battery_status(v, last, now, c['battery_warn_v'], c['battery_error_v'],
                                      c['battery_stale_s'])
            arr.status.append(self.status('battery', lvl, msg, {'voltage': '' if v is None else f'{v:.2f}'}))
            mem = parse_meminfo(read_text('/proc/meminfo'))
            cur = parse_cpu_times(read_text('/proc/stat'))
            cpu, self.cpu_prev = cpu_percent(self.cpu_prev, cur), cur
            try:
                gpu = int(read_text(c['gpu_load_path']).strip()) / 10.0   # per mille / 천분율
            except (OSError, ValueError):
                gpu = None
            lvl, msg, vals = jetson_status(mem, cpu, gpu, read_temps(), c['ram_available_warn_mib'],
                                           c['temp_warn_c'])
            arr.status.append(self.status('jetson', lvl, msg, vals))
            lvl, msg = nav2_status(self.nav2)
            arr.status.append(self.status('nav2', lvl, msg, {n: s or 'absent' for n, s in self.nav2.items()}))
            self.pub.publish(arr)
            self.poll_nav2()   # results used on the next tick / 결과는 다음 주기에 반영

    rclpy.init()
    node = SystemDiagnostics()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
