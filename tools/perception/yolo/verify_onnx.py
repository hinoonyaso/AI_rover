#!/usr/bin/env python3
"""Host: compare YOLO11n PyTorch vs ONNX raw output on the same letterboxed image; save reference outputs.

Usage (in the export venv): python verify_onnx.py [image] [out_dir]
Writes ref_input.npy (1x3x640x640 float32) and ref_onnx_out.npy (1x84x8400) for the Jetson TensorRT check.
한글: 같은 입력에서 PyTorch와 ONNX 원출력 차이를 재고, Jetson TensorRT 대조용 기준 입력·출력을 저장한다.
"""
import sys
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort
import torch
from ultralytics import YOLO
from ultralytics.utils import ASSETS


def letterbox(img, size=640):
    h, w = img.shape[:2]
    r = min(size / h, size / w)
    nh, nw = round(h * r), round(w * r)
    out = np.full((size, size, 3), 114, np.uint8)
    top, left = (size - nh) // 2, (size - nw) // 2
    out[top:top + nh, left:left + nw] = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
    x = out[:, :, ::-1].transpose(2, 0, 1)[None].astype(np.float32) / 255.0
    return np.ascontiguousarray(x)


img_path = sys.argv[1] if len(sys.argv) > 1 else str(ASSETS / 'bus.jpg')
out_dir = Path(sys.argv[2] if len(sys.argv) > 2 else '.')
x = letterbox(cv2.imread(img_path))
model = YOLO('yolo11n.pt').model.eval().float()
with torch.no_grad():
    pt = model(torch.from_numpy(x))[0].numpy()
sess = ort.InferenceSession('yolo11n.onnx', providers=['CPUExecutionProvider'])
ox = sess.run(None, {sess.get_inputs()[0].name: x})[0]
d = np.abs(pt - ox)
print(f'image {img_path}; shapes pt {pt.shape} onnx {ox.shape}; max abs diff {d.max():.2e}, '
      f'box rows max {d[:, :4].max():.2e}, class rows max {d[:, 4:].max():.2e}')
best = ox[0, 4:].max(0)
print(f'anchors with class score > 0.25: {(best > 0.25).sum()}')
np.save(out_dir / 'ref_input.npy', x)
np.save(out_dir / 'ref_onnx_out.npy', ox)
