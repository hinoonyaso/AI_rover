#!/usr/bin/env python3
"""Jetson: compare the TensorRT engine with the host ONNX reference output (same letterboxed input).

Usage: python3 verify_engine.py ENGINE REF_DIR   (REF_DIR has ref_input.npy, ref_onnx_out.npy from verify_onnx.py)
Pass: every ONNX detection has an engine detection of the same class with IoU >= 0.9, and vice versa.
한글: 같은 입력에서 엔진과 ONNX 검출을 짝지어 클래스 동일·IoU ≥ 0.9인지 본다. 원출력 차이와 반복 지연도 출력.
"""
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..',
                                'src', 'jetrover_perception', 'scripts'))
from yolo_detector import COCO_NAMES, TrtRunner, postprocess  # noqa: E402


def iou(a, b):
    x1, y1 = np.maximum(a[0], b[0]), np.maximum(a[1], b[1])
    x2, y2 = np.minimum(a[2], b[2]), np.minimum(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def match(src, dst):
    worst = 1.0
    for b, c in zip(*src):
        cands = [iou(b, d) for d, k in zip(*dst) if k == c]
        worst = min(worst, max(cands) if cands else 0.0)
    return worst


engine, ref = sys.argv[1], sys.argv[2]
x = np.load(os.path.join(ref, 'ref_input.npy'))
ref_out = np.load(os.path.join(ref, 'ref_onnx_out.npy'))
r = TrtRunner(engine)
out = r.infer(x)
d = np.abs(out - ref_out)
print(f'raw diff: box rows max {d[0, :4].max():.3f} px, class rows max {d[0, 4:].max():.4f}')
lb, hw = (1.0, 0, 0), (640, 640)
eb, es, ec = postprocess(out, 0.25, 0.45, lb, hw)
ob, os_, oc = postprocess(ref_out, 0.25, 0.45, lb, hw)
print('onnx  :', sorted(COCO_NAMES[c] for c in oc))
print('engine:', sorted(COCO_NAMES[c] for c in ec))
w1, w2 = match((ob, oc), (eb, ec)), match((eb, ec), (ob, oc))
print(f'worst IoU onnx->engine {w1:.3f}, engine->onnx {w2:.3f}: {"PASS" if min(w1, w2) >= 0.9 else "FAIL"}')
ts = []
for _ in range(200):
    t = time.perf_counter()
    r.infer(x)
    ts.append((time.perf_counter() - t) * 1000)
ts = np.array(ts[20:])
print(f'infer incl. copies: median {np.median(ts):.2f} ms, p99 {np.percentile(ts, 99):.2f} ms (n={len(ts)})')
r.close()
