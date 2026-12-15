# 한글: yolo_detector.py의 순수 함수 시험(ROS·GPU 없이) — 레터박스, 좌표 복원, 클래스별 NMS.
# Unit tests for the pure helpers of yolo_detector.py (no ROS, no GPU).
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts'))
from yolo_detector import COCO_NAMES, letterbox_params, nms, postprocess, preprocess  # noqa: E402


def raw_output(dets, n=8400, size=640):
    """Build a fake 84 x n output with given (cx, cy, w, h, class, score) in network-input pixels."""
    out = np.zeros((84, n), np.float32)
    for i, (cx, cy, w, h, c, s) in enumerate(dets):
        out[:4, i] = (cx, cy, w, h)
        out[4 + c, i] = s
    return out[None]


def test_coco_has_80_names():
    assert len(COCO_NAMES) == 80 and COCO_NAMES[0] == 'person' and COCO_NAMES[39] == 'bottle'


def test_letterbox_camera_frame():
    # 640x360 camera -> scale 1, 140 px grey bands above and below / 위아래 140 px 회색
    r, top, left, nh, nw = letterbox_params(360, 640)
    assert (r, top, left, nh, nw) == (1.0, 140, 0, 360, 640)


def test_preprocess_shape_range_and_padding():
    img = np.full((360, 640, 3), 255, np.uint8)
    x, (r, top, left) = preprocess(img)
    assert x.shape == (1, 3, 640, 640) and x.dtype == np.float32
    assert abs(x[0, 0, 0, 0] - 114 / 255) < 1e-6          # padding / 여백
    assert abs(x[0, 0, 320, 320] - 1.0) < 1e-6            # image / 영상
    assert (r, top, left) == (1.0, 140, 0)


def test_box_maps_back_to_image_pixels():
    # object at image (100..200, 50..150) -> network y shifted by 140 / 네트워크 좌표는 y + 140
    out = raw_output([(150, 100 + 140, 100, 100, 0, 0.9)])
    boxes, conf, cls = postprocess(out, 0.25, 0.45, (1.0, 140, 0), (360, 640))
    assert len(boxes) == 1 and cls[0] == 0 and abs(conf[0] - 0.9) < 1e-6
    assert np.allclose(boxes[0], [100, 50, 200, 150], atol=1e-4)


def test_scaled_letterbox_round_trip():
    h, w = 480, 1280
    r, top, left, _, _ = letterbox_params(h, w)
    x1, y1, x2, y2 = 300, 100, 500, 300
    cx, cy = ((x1 + x2) / 2) * r + left, ((y1 + y2) / 2) * r + top
    out = raw_output([(cx, cy, (x2 - x1) * r, (y2 - y1) * r, 41, 0.8)])
    boxes, _, cls = postprocess(out, 0.25, 0.45, (r, top, left), (h, w))
    assert cls[0] == 41 and np.allclose(boxes[0], [x1, y1, x2, y2], atol=1e-3)


def test_nms_merges_same_class_keeps_other_class():
    dets = [(200, 300, 100, 100, 0, 0.9), (205, 300, 100, 100, 0, 0.8),    # same person twice / 같은 사람 2번
            (205, 300, 100, 100, 39, 0.7)]                                # bottle on top / 같은 자리 병
    boxes, conf, cls = postprocess(raw_output(dets), 0.25, 0.45, (1.0, 0, 0), (640, 640))
    assert sorted(cls.tolist()) == [0, 39]
    assert abs(conf[cls == 0][0] - 0.9) < 1e-6


def test_threshold_and_empty():
    out = raw_output([(100, 100, 20, 20, 2, 0.2)])
    boxes, conf, cls = postprocess(out, 0.25, 0.45, (1.0, 0, 0), (640, 640))
    assert boxes.shape == (0, 4) and conf.size == 0 and cls.size == 0


def test_boxes_clipped_to_image():
    out = raw_output([(5, 145, 40, 40, 0, 0.9)])            # left/top edge crosses the image / 영상 밖으로 걸침
    boxes, _, _ = postprocess(out, 0.25, 0.45, (1.0, 140, 0), (360, 640))
    assert boxes[0, 0] == 0 and boxes[0, 1] == 0


def test_nms_order_and_disjoint():
    b = np.array([[0, 0, 10, 10], [100, 100, 110, 110], [1, 1, 11, 11]], np.float32)
    keep = nms(b, np.array([0.5, 0.9, 0.6], np.float32), 0.45)
    assert keep == [1, 2]
