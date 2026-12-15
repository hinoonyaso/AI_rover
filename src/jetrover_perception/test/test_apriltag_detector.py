# 한글: apriltag_detector.py 순수 함수 시험(ROS 없이) — 알려진 자세로 합성한 36h11 영상에서 id·위치·각도 복원(10.1 L0).
# Unit tests for apriltag_detector.py: tags rendered at known poses (homography) must give back id and pose.
import math
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts'))
from apriltag_detector import (detect, make_detector, object_points, parse_sizes, render_tag,  # noqa: E402
                               reprojection_error, rot_to_quat, tag_pose)

# The real colour camera intrinsics (640x360, about 75 deg HFOV). / 실기 컬러 카메라와 비슷한 내부 파라미터
K = np.array([[455.0, 0, 320.0], [0, 455.0, 180.0], [0, 0, 1]])
D = np.zeros(5)
W, H = 640, 360


def rot(axis, deg):
    v = np.zeros(3)
    v['xyz'.index(axis)] = math.radians(deg)
    return cv2.Rodrigues(v)[0]


def synth(tag_id, size, R, t, bg=120):
    """Camera image of a tag (black square `size` m) with a white quiet zone at pose (R, t) in the optical frame."""
    side = 400
    q = side // 4
    tex = render_tag(tag_id, side, q)
    n = tex.shape[0]
    m_per_px = size / side
    # texture corners -> tag-frame 3D (x right, y up) / 텍스처 모서리 → 태그 좌표
    half = n * m_per_px / 2
    obj = np.array([[-half, half, 0], [half, half, 0], [half, -half, 0], [-half, -half, 0]])
    img_pts, _ = cv2.projectPoints(obj, cv2.Rodrigues(R)[0], t.reshape(3, 1), K, D)
    # Render at SS x resolution and area-average down (a plain bilinear warp aliases the edges and biased the
    # corners by ~0.4 px). Pixel centres: image coordinate x maps to SS*x + (SS-1)/2 in the large image.
    # 한글: 4배 해상도로 그린 뒤 면적 평균으로 줄인다(그냥 bilinear 축소는 경계가 계단져 모서리가 0.4 px 치우쳤다).
    ss = 4
    big = img_pts.reshape(4, 2) * ss + (ss - 1) / 2.0
    src = np.float32([[0, 0], [n, 0], [n, n], [0, n]]) - 0.5
    Hm = cv2.getPerspectiveTransform(src, np.float32(big))
    out = cv2.warpPerspective(tex, Hm, (W * ss, H * ss), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                              borderValue=bg)
    return cv2.resize(out, (W, H), interpolation=cv2.INTER_AREA)


def facing(yaw_deg=0.0, pitch_deg=0.0):
    """Tag facing the camera (tag z towards the camera = optical -z), turned by yaw about the vertical axis."""
    base = np.diag([1.0, -1.0, -1.0])  # tag x = cam x, tag y up = cam -y, tag z = cam -z
    return rot('y', yaw_deg) @ rot('x', pitch_deg) @ base


def angle_between(Ra, Rb):
    return math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(Ra.T @ Rb) - 1) / 2))))


def test_object_points_order_and_size():
    p = object_points(0.1)
    assert np.allclose(p[0], [-0.05, 0.05, 0]) and np.allclose(p[2], [0.05, -0.05, 0])


def test_parse_sizes():
    assert parse_sizes('3:0.05, 7:0.16') == {3: 0.05, 7: 0.16} and parse_sizes('') == {}


def test_rot_to_quat_identity_and_half_turn():
    assert np.allclose(rot_to_quat(np.eye(3)), (0, 0, 0, 1))
    x, y, z, w = rot_to_quat(np.diag([1.0, -1.0, -1.0]))
    assert abs(abs(x) - 1) < 1e-9 and abs(w) < 1e-9


def test_pose_within_1cm_1deg_over_range():
    det = make_detector()
    worst_t, worst_a = 0.0, 0.0
    for dist in (0.3, 0.5, 0.75, 1.0):
        for yaw in (-30, 0, 25):
            for dx in (-0.05, 0.04):
                R = facing(yaw, 5)
                t = np.array([dx, 0.02, dist])
                found = detect(synth(5, 0.10, R, t), det)
                assert [i for i, _ in found] == [5], (dist, yaw, dx, found)
                Rm, tm = tag_pose(found[0][1], 0.10, K, D)
                worst_t = max(worst_t, np.linalg.norm(tm - t))
                worst_a = max(worst_a, angle_between(Rm, R))
                assert reprojection_error(found[0][1], 0.10, K, D, Rm, tm) < 1.0
    # 완료 기준 < 1 cm, < 1° / pass criteria
    assert worst_t < 0.01, worst_t
    assert worst_a < 1.0, worst_a


def test_tag_z_points_to_camera():
    det = make_detector()
    R = facing(0)
    found = detect(synth(0, 0.10, R, np.array([0, 0, 0.5])), det)
    Rm, _ = tag_pose(found[0][1], 0.10, K, D)
    assert Rm[2, 2] < -0.99  # tag z = camera -z


def test_no_tag_and_wrong_family_give_nothing():
    det = make_detector()
    assert detect(np.full((H, W), 128, np.uint8), det) == []
    aruco4 = cv2.aruco.drawMarker(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50), 3, 120)
    img = np.full((H, W), 255, np.uint8)
    img[100:220, 260:380] = aruco4
    assert detect(img, det) == []


def test_small_detections_dropped():
    det = make_detector()
    img = synth(2, 0.10, facing(0), np.array([0, 0, 0.5]))
    assert detect(img, det, min_side_px=12)
    assert detect(img, det, min_side_px=500) == []


def test_two_tags():
    det = make_detector()
    img = np.full((H, W), 255, np.uint8)
    render_tag(1, 100, image=img, top_left=(80, 120))
    render_tag(9, 100, image=img, top_left=(420, 120))
    assert sorted(i for i, _ in detect(img, det)) == [1, 9]


def test_noise_and_blur_still_accurate():
    # 실영상 흉내: 흐림 + 잡음(σ 4). 기준은 완화 — 2 cm / 2° 정렬 허용오차의 절반. / blur + noise, looser bound
    det = make_detector()
    rng = np.random.default_rng(1)
    for dist in (0.4, 0.8):
        R = facing(15, 8)
        t = np.array([0.03, -0.01, dist])
        img = cv2.GaussianBlur(synth(3, 0.10, R, t), (3, 3), 0.8).astype(np.float32)
        img = np.clip(img + rng.normal(0, 4, img.shape), 0, 255).astype(np.uint8)
        found = detect(img, det)
        assert [i for i, _ in found] == [3]
        Rm, tm = tag_pose(found[0][1], 0.10, K, D)
        assert np.linalg.norm(tm - t) < 0.01 and angle_between(Rm, R) < 1.0, (dist, tm - t, angle_between(Rm, R))


def test_quiet_zone_needs_more_than_one_cell():
    # OpenCV 4.6 aruco: 흰 여백이 1칸이면 배경 밝기와 무관하게 검출 0, 1.5칸부터 검출(2026-12-16 sim 태그 0회 검출 원인).
    # Print / build tags with >= 2 cells of white margin. / 실물 태그는 흰 여백 2칸 이상.
    det = make_detector()
    for bg in (60, 200):
        one = np.pad(render_tag(0, 200, quiet_px=25), 50, constant_values=bg)
        two = np.pad(render_tag(0, 200, quiet_px=50), 50, constant_values=bg)
        assert detect(one, det) == [] and len(detect(two, det)) == 1
