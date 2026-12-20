# 한글: system_diagnostics.py 순수 함수 시험(ROS 없이) — 주기 판정, 배터리, /proc 파서, Jetson·Nav2 집계.
# Unit tests for the pure helpers of system_diagnostics.py (no ROS).
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts'))
from system_diagnostics import (  # noqa: E402, I100
    ERROR, OK, STALE, WARN, RateTracker, battery_status, cpu_percent, jetson_status, nav2_status,
    parse_cpu_times, parse_meminfo, parse_sensor_spec, rate_status)


def feed(hz, seconds, start=0.0):
    tr = RateTracker(5.0)
    n = int(hz * seconds)
    for i in range(n):
        tr.tick(start + i / hz)
    return tr, start + (n - 1) / hz


def test_rate_ok_slow_and_silent():
    tr, now = feed(50, 6)
    assert rate_status(tr.rate(now), tr.last, now, 50, 3.0, 0.7)[0] == OK
    tr, now = feed(30, 6)                                   # 30 < 35 Hz / 기준 70 % 미만
    lvl, msg = rate_status(tr.rate(now), tr.last, now, 50, 3.0, 0.7)
    assert lvl == WARN and '30.0 Hz' in msg
    lvl, msg = rate_status(tr.rate(now + 4), tr.last, now + 4, 50, 3.0, 0.7)
    assert lvl == ERROR and 'no message for 4.0 s' in msg


def test_never_received_error_or_stale_when_optional():
    tr = RateTracker(5.0)
    assert rate_status(tr.rate(10), tr.last, 10, 14, 3.0, 0.7)[0] == ERROR
    assert rate_status(tr.rate(10), tr.last, 10, 14, 3.0, 0.7, optional=True)[0] == STALE


def test_rate_window_forgets_old_messages():
    tr, now = feed(14, 6)
    assert abs(tr.rate(now) - 14) < 0.5
    assert tr.rate(now + 10) == 0.0


def test_battery_levels():
    assert battery_status(12.4, 0, 1, 10.5, 10.0, 10)[0] == OK
    assert battery_status(10.3, 0, 1, 10.5, 10.0, 10)[0] == WARN
    lvl, msg = battery_status(9.8, 0, 1, 10.5, 10.0, 10)
    assert lvl == ERROR and 'charge' in msg
    assert battery_status(12.4, 0, 20, 10.5, 10.0, 10)[0] == STALE
    assert battery_status(None, None, 5, 10.5, 10.0, 10)[0] == STALE


MEMINFO = """MemTotal:        7664640 kB
MemFree:          500000 kB
MemAvailable:    2949120 kB
SwapTotal:       4194304 kB
SwapFree:        3145728 kB
"""


def test_meminfo_and_cpu():
    m = parse_meminfo(MEMINFO)
    assert round(m['total']) == 7485 and round(m['available']) == 2880 and round(m['swap_used']) == 1024
    a = parse_cpu_times('cpu  100 0 100 800 0 0 0 0 0 0\ncpu0 1 2 3 4\n')
    b = parse_cpu_times('cpu  150 0 150 900 0 0 0 0 0 0\n')
    assert a == (200, 1000) and abs(cpu_percent(a, b) - 50.0) < 1e-9


def test_jetson_warns_on_low_ram_and_heat():
    m = parse_meminfo(MEMINFO)
    lvl, msg, vals = jetson_status(m, 20.0, 35.0, {'gpu': 50.0, 'tj': 52.0}, 500, 85)
    assert lvl == OK and vals['gpu_load_percent'] == '35' and vals['temp_tj_c'] == '52.0'
    m['available'] = 300
    lvl, msg, _ = jetson_status(m, 20.0, None, {'tj': 90.0}, 500, 85)
    assert lvl == WARN and 'RAM available 300' in msg and 'tj 90.0 C' in msg


def test_nav2_states():
    assert nav2_status({'bt_navigator': None, 'amcl': None})[0] == STALE
    assert nav2_status({'bt_navigator': 'active', 'amcl': 'active'})[0] == OK
    lvl, msg = nav2_status({'bt_navigator': 'active', 'amcl': 'inactive', 'map_server': None})
    assert lvl == WARN and 'amcl=inactive' in msg and 'map_server=absent' in msg


def test_sensor_spec():
    assert parse_sensor_spec('lidar, /scan, scan, 14.0') == ('lidar', '/scan', 'scan', 14.0)


def test_first_window_uses_elapsed_time():
    tr = RateTracker(5.0, start=0.0)
    for i in range(40):                                     # 20 Hz for 2 s after subscribing / 구독 2초
        tr.tick(i / 20)
    assert abs(tr.rate(2.0) - 20) < 1.0


def test_warn_hysteresis():
    # 34 Hz with expected 50: WARN; 36 Hz clears only from OK, a WARN needs > 40 Hz / 히스테리시스
    assert rate_status(34, 0, 0.1, 50, 3.0, 0.7)[0] == WARN
    assert rate_status(36, 0, 0.1, 50, 3.0, 0.7, prev=OK)[0] == OK
    assert rate_status(36, 0, 0.1, 50, 3.0, 0.7, prev=WARN)[0] == WARN
    assert rate_status(41, 0, 0.1, 50, 3.0, 0.7, prev=WARN)[0] == OK


def test_no_warn_while_warming_up_but_silence_still_errors():
    assert rate_status(10, 0.0, 0.5, 50, 3.0, 0.7, warming_up=True)[0] == OK
    assert rate_status(0, None, 4.0, 50, 3.0, 0.7, warming_up=True)[0] == ERROR


def test_startup_grace_never_received_is_stale():
    # 기동 유예 중 한 번도 안 온 토픽은 STALE, 유예 뒤 또는 한 번 왔다 끊기면 ERROR
    assert rate_status(0.0, None, 10.0, 30, 3.0, 0.7, starting=True)[0] == STALE
    assert rate_status(0.0, None, 100.0, 30, 3.0, 0.7, starting=False)[0] == ERROR
    assert rate_status(0.0, 2.0, 10.0, 30, 3.0, 0.7, starting=True)[0] == ERROR
