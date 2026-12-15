#!/usr/bin/env bash
# Host PC: YOLO11n COCO (.pt) -> ONNX (opset 17, static 1x3x640x640, no NMS) in a uv venv (CPU torch).
# Usage: bash tools/perception/yolo/export_onnx.sh [OUT_DIR]   (default ~/yolo_export)
# Weights/engines are not committed (Ultralytics AGPL-3.0); the sha256 is printed for the record.
# 한글: 호스트 PC uv 환경에서 YOLO11n을 ONNX로 변환한다(NMS 미포함, 정적 입력). 가중치는 git에 넣지 않는다.
set -euo pipefail
OUT=${1:-$HOME/yolo_export}
UV=${UV:-$HOME/.local/bin/uv}
mkdir -p "$OUT"; cd "$OUT"
[ -d .venv ] || "$UV" venv -q .venv --python 3.12
"$UV" pip install -q --python .venv/bin/python --index-url https://download.pytorch.org/whl/cpu torch torchvision
"$UV" pip install -q --python .venv/bin/python ultralytics onnx onnxruntime onnxslim
.venv/bin/python - <<'PY'
from ultralytics import YOLO
m = YOLO('yolo11n.pt')
m.export(format='onnx', opset=17, imgsz=640, dynamic=False, simplify=True, nms=False, half=False)
PY
sha256sum yolo11n.pt yolo11n.onnx
.venv/bin/python -c "import ultralytics,torch,onnx;print('ultralytics',ultralytics.__version__,'torch',torch.__version__,'onnx',onnx.__version__)"
