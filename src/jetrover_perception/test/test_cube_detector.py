# 한글: cube_detector.py의 순수 함수 시험(ROS 없이) — 합성 영상에 색 사각형을 그리고 위치·depth·역투영을 확인한다.
# Unit tests for the pure helpers of cube_detector.py on synthetic images (no ROS).
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts'))
from cube_detector import (  # noqa: E402, I100
    blob_depth_m, blob_points, colour_masks, correct_pitch, erode_blob, largest_blob, pixel_to_point,
    square_yaw, top_face, top_face_centre, yaw_quaternion)

K = [362.5, 0.0, 318.5, 0.0, 362.5, 177.4, 0.0, 0.0, 1.0]   # the robot camera's colour intrinsics


def scene():
    img = np.full((360, 640, 3), 200, np.uint8)            # grey floor
    img[100:120, 100:120] = (230, 20, 20)                  # red
    img[200:230, 300:330] = (20, 200, 20)                  # green
    img[50:60, 500:510] = (20, 20, 220)                    # blue, small (100 px)
    return img


def test_each_colour_found_at_its_centre():
    masks = colour_masks(scene())
    centres = {'red': (109.5, 109.5), 'green': (314.5, 214.5), 'blue': (504.5, 54.5)}
    for name, (u, v) in centres.items():
        b = largest_blob(masks[name], 50)
        assert b is not None, name
        assert abs(b[0] - u) < 1.0 and abs(b[1] - v) < 1.0, (name, b[:2])


def test_grey_floor_and_other_colours_are_not_detected():
    masks = colour_masks(np.full((360, 640, 3), 200, np.uint8))
    assert all(largest_blob(m, 10) is None for m in masks.values())


def test_min_area_rejects_small_blobs():
    masks = colour_masks(scene())
    assert largest_blob(masks['blue'], 150) is None        # 100 px blob


def test_blob_depth_ignores_zero_and_far_pixels():
    depth = np.zeros((360, 640), np.uint16)
    depth[200:230, 300:330] = 300                          # 0.30 m
    depth[200:205, 300:330] = 0                            # holes
    depth[225:230, 300:330] = 5000                         # far outlier
    blob = largest_blob(colour_masks(scene())['green'], 50)[3]
    assert abs(blob_depth_m(depth, blob, 1.2) - 0.30) < 1e-6


def test_back_projection():
    x, y, z = pixel_to_point(318.5 + 36.25, 177.4, 0.5, K)   # 36.25 px right of centre at 0.5 m
    assert abs(x - 0.05) < 1e-9 and abs(y) < 1e-9 and z == 0.5


def test_pitch_correction():
    import math
    p = math.radians(5.0)
    y, z = correct_pitch(0.0, 1.0, p)      # the camera axis itself tilts 5 deg down
    assert abs(y - math.sin(p)) < 1e-12 and abs(z - math.cos(p)) < 1e-12
    assert correct_pitch(0.2, 0.7, 0.0) == (0.2, 0.7)


def test_magenta_red_in_daylight_is_red():
    # 2026-10-18 실기 큐브 색(H 167, S ~110, V ~200, OpenCV HSV) / the real cube in morning light
    import cv2
    img = np.full((60, 60, 3), 200, np.uint8)
    hsv = np.full((20, 20, 3), (167, 110, 200), np.uint8)
    img[20:40, 20:40] = cv2.cvtColor(hsv, cv2.COLOR_HSV2RGB)
    assert largest_blob(colour_masks(img)['red'], 60) is not None


def square_points(yaw_deg, n=400, side=0.03, noise=0.001, seed=0):
    """Dense points on a square's top face rotated by yaw_deg, with depth-like noise."""
    rng = np.random.default_rng(seed)
    p = rng.uniform(-side / 2, side / 2, (n, 2))
    a = math.radians(yaw_deg)
    rot = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    return p @ rot.T + rng.normal(0, noise, (n, 2)) + np.array([0.27, -0.05])


def test_square_yaw_recovers_rotation():
    import math
    for deg in (0, 10, 20, 30, 40, -15, -30, -40):
        got = math.degrees(square_yaw(square_points(deg)))
        assert abs(got - deg) < 4.0, (deg, got)


def test_square_yaw_is_periodic_every_90_degrees():
    import math
    got = math.degrees(square_yaw(square_points(70)))     # 70 deg = -20 deg for a square
    assert abs(got - (-20.0)) < 4.0, got


def test_square_yaw_none_with_few_points():
    assert square_yaw(square_points(10, n=10)) is None


def test_top_face_drops_side_points():
    top = np.column_stack([np.zeros(200), np.zeros(200), np.full(200, 0.030)])
    side = np.column_stack([np.zeros(80), np.zeros(80), np.linspace(0.0, 0.025, 80)])
    kept = top_face(np.vstack([top, side]))       # band 6 mm: side points below 0.024 are dropped
    assert 200 <= len(kept) <= 205 and kept[:, 2].min() > 0.0238


def test_blob_points_geometry():
    depth = np.zeros((360, 640), np.uint16)
    depth[100:110, 200:210] = 400
    blob = np.zeros((360, 640), bool)
    blob[100:110, 200:210] = True
    pts = blob_points(depth, blob, K, 1.2)
    assert pts.shape == (100, 3) and np.allclose(pts[:, 2], 0.4)
    assert abs(pts[:, 0].mean() - (204.5 - 318.5) * 0.4 / 362.5) < 1e-9


# 깊이 잡음 필터(2026-12-08) / depth noise filter
def green_blob():
    return largest_blob(colour_masks(scene())['green'], 50)[3]


def test_blob_depth_ignores_floor_depth_on_the_edges():
    # a far, small cube: 10x10 blob whose 2-pixel rim reads the floor behind it (64 of 100 pixels)
    # 한글: 멀리 있는 작은 큐브 — 테두리 2픽셀(100개 중 64개)이 뒤 바닥 깊이
    blob = np.zeros((40, 40), bool)
    blob[10:20, 10:20] = True
    depth = np.zeros((40, 40), np.uint16)
    depth[10:20, 10:20] = 470
    depth[12:18, 12:18] = 300
    assert abs(blob_depth_m(depth, blob, 1.2) - 0.30) < 1e-6
    assert blob_depth_m(depth, blob, 1.2, erode_px=0) > 0.40   # without erosion the rim wins


def test_blob_depth_refuses_a_mostly_empty_blob():
    depth = np.zeros((360, 640), np.uint16)
    depth[210:213, 310:320] = 300                          # 30 of ~676 inner pixels valid
    assert blob_depth_m(depth, green_blob(), 1.2) is None
    assert blob_depth_m(depth, green_blob(), 1.2, min_valid_ratio=0.0) is not None


def test_blob_depth_drops_spikes():
    rng = np.random.default_rng(0)
    depth = np.zeros((360, 640), np.uint16)
    depth[200:230, 300:330] = (300 + rng.normal(0, 1.5, (30, 30))).round().astype(np.uint16)
    depth[205:215, 305:325] = 340                          # glare patch 4 cm behind / 반사로 튄 값
    z = blob_depth_m(depth, green_blob(), 1.2)
    assert abs(z - 0.300) < 0.002, z


def test_erode_keeps_tiny_blobs():
    tiny = np.zeros((20, 20), bool)
    tiny[5:8, 5:8] = True                                  # 3x3: erosion by 2 would empty it
    assert erode_blob(tiny, 2).sum() == 9


def test_yaw_quaternion():
    x, y, z, w = yaw_quaternion(math.radians(30))
    assert (x, y) == (0.0, 0.0)
    assert abs(math.degrees(2 * math.atan2(z, w)) - 30) < 1e-9
    assert abs(x * x + y * y + z * z + w * w - 1) < 1e-12


def test_top_face_centre_ignores_the_side_facing_the_camera():
    # 3 cm cube centred at (0.38, -0.05), top z 0.03; the camera sees the top and the -x side face.
    # 한글: 윗면과 카메라 쪽(−x) 옆면이 보이는 3 cm 큐브 — 옆면이 중심을 끌면 안 된다.
    g = np.linspace(-0.015, 0.015, 16)
    top = np.array([(0.38 + a, -0.05 + b, 0.03) for a in g for b in g])
    side = np.array([(0.365, -0.05 + b, z) for b in g for z in np.linspace(0.0, 0.03, 16)])
    pts = np.vstack([top, side])
    x, y, z = top_face_centre(pts)
    assert abs(x - 0.38) < 5e-4 and abs(y + 0.05) < 5e-4 and abs(z - 0.03) < 5e-4
    assert pts[:, 0].mean() < 0.38 - 0.005          # all points together are pulled to the camera / 전체 평균은 끌림
    assert top_face_centre(side[:10]) is None        # too few points / 점 부족

