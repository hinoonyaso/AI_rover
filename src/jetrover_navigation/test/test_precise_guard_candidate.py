# Offline candidate tests; no ROS or actuator commands.
# 한글: 오프라인 후보 단위시험이며 ROS 또는 구동 명령을 사용하지 않는다.
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from precise_guard_candidate import footprint_path_clear, path_clear  # noqa: E402


def grid():
    return [0] * 100


def check(data, start=(2.5, 5.5), end=(7.5, 5.5), radius=0.4, **kwargs):
    return path_clear(data, 10, 10, 1.0, (0.0, 0.0), start, end, radius, **kwargs)


def test_empty_and_obstacle_through_middle():
    cells = grid()
    assert check(cells)
    cells[5 * 10 + 5] = 100
    assert not check(cells)


def test_near_corner_and_unknown_are_blocked():
    cells = grid()
    cells[6 * 10 + 5] = 100
    assert not check(cells)  # conservative cell radius includes the corner
    cells[6 * 10 + 5] = -1
    assert not check(cells)


def test_obstacle_away_and_rotation_in_place():
    cells = grid()
    cells[8 * 10 + 5] = 100
    assert check(cells)
    cells[5 * 10 + 5] = 100
    assert not check(cells, start=(5.5, 5.5), end=(5.5, 5.5))


def test_map_boundary_and_invalid_data_fail_closed():
    assert not check(grid(), start=(0.1, 5.0))
    assert not check(grid()[:-1])
    assert not check(grid(), radius=float('nan'))
    cells = grid()
    cells[5 * 10 + 5] = 101
    assert not check(cells)


def test_threshold_is_explicit():
    cells = grid()
    cells[5 * 10 + 5] = 75
    assert check(cells, blocked_at=100)
    assert not check(cells, blocked_at=75)


# --- footprint (swept rectangle) / 사각 footprint 검사 (2026-12-14) ---


def fcheck(data, start=(0.5, 1.0, 0.0), end=(1.5, 1.0, 0.0), **kwargs):
    # 0.05 m cells, 40 x 40 = 2 x 2 m; body 0.38 x 0.28 m, margin 0.02 / 몸 0.38×0.28
    kw = {'half_length': 0.19, 'half_width': 0.14, 'margin': 0.02}
    kw.update(kwargs)
    return footprint_path_clear(data, 40, 40, 0.05, (0.0, 0.0), start, end, **kw)


def fcell(data, x, y, v=100):
    data[int(y / 0.05) * 40 + int(x / 0.05)] = v


def test_footprint_side_gap_passes_where_disc_blocks():
    cells = [0] * 1600
    # 몸 옆면(y 1.14)에서 약 6 cm 떨어진 상자 셀(중심 y 1.225) / box cell ~6 cm beside the body side
    fcell(cells, 1.0, 1.21)
    assert fcheck(cells)
    assert not path_clear(cells, 40, 40, 0.05, (0.0, 0.0), (0.5, 1.0), (1.5, 1.0), 0.30)


def test_footprint_blocks_obstacle_ahead_and_close_beside():
    cells = [0] * 1600
    fcell(cells, 1.0, 1.0)
    assert not fcheck(cells)
    cells = [0] * 1600
    fcell(cells, 1.0, 1.16)  # 2 cm beside the side / 옆면 2 cm
    assert not fcheck(cells)


def test_footprint_rotation_sweeps_corners():
    cells = [0] * 1600
    # 회전하면 모서리(0.235 m)가 쓸고 지나가는 자리 / reached only by the corner while turning
    fcell(cells, 1.0 + 0.0, 1.0 + 0.21)
    assert not fcheck(cells, start=(1.0, 1.0, 0.0), end=(1.0, 1.0, math.pi / 2))
    # no turn: 7 cm beside / 회전 없으면 통과
    assert fcheck(cells, start=(1.0, 1.0, 0.0), end=(1.0, 1.0, 0.0))


def test_footprint_inflation_ignored_unknown_and_outside_blocked():
    cells = [0] * 1600
    fcell(cells, 1.0, 1.0, 99)  # inscribed/inflated cost, not lethal / inflation만
    assert fcheck(cells)
    fcell(cells, 1.0, 1.0, -1)
    assert not fcheck(cells)
    assert not fcheck([0] * 1600, end=(1.95, 1.0, 0.0))  # body would leave the map / 지도 밖
    assert not fcheck([0] * 1599)
    assert not fcheck([0] * 1600, end=(1.5, 1.0, float('nan')))


def test_footprint_overlap_is_exact_cell_test():
    # 셀 [1.15, 1.20) 옆면(1.14)에서 1 cm: 겹침 검사 margin 0이면 통과, 중심+대각선 절반이면 차단
    # cell 1 cm beside the side: exact overlap with margin 0 passes; centre + half diagonal blocks
    cells = [0] * 1600
    fcell(cells, 1.0, 1.16)
    assert fcheck(cells, margin=0.0, overlap=True)
    assert not fcheck(cells, margin=0.0)
    # margin 1 cm이면 겹침 검사도 차단 / margin 1 cm blocks it
    assert not fcheck(cells, margin=0.011, overlap=True)
    # 회전 중 모서리 쓸림은 겹침 검사도 잡는다 / corner sweep still caught
    cells = [0] * 1600
    fcell(cells, 1.0, 1.21)
    assert not fcheck(cells, start=(1.0, 1.0, 0.0), end=(1.0, 1.0, math.pi / 2), overlap=True)
    assert fcheck(cells, start=(1.0, 1.0, 0.0), end=(1.0, 1.0, 0.0), overlap=True)
