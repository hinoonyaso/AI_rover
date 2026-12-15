#!/usr/bin/env bash
# Jetson: run yolo_detector.py for DUR seconds and record its stage timings, node RSS and tegrastats (GPU, RAM, temps).
# Usage: tools/perception/yolo/measure.sh OUT_DIR [IMAGE_TOPIC] [DUR=300]   (engine: ENGINE=~/yolo_models/yolo11n_fp16.engine)
# 한글: YOLO 노드를 DUR초 돌리며 단계별 지연, 노드 RSS, tegrastats(GPU·RAM·온도)를 기록한다. 로봇은 움직이지 않는다.
set -o pipefail
OUT=$1; TOPIC=${2:-/depth_cam/color/image_raw}; DUR=${3:-300}
ENGINE=${ENGINE:-$HOME/yolo_models/yolo11n_fp16.engine}
ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
mkdir -p "$OUT"
source "$ROOT/install/setup.bash"; set -u   # setup.bash breaks under -u / setup.bash는 -u에서 실패
tegrastats --interval 1000 --logfile "$OUT/tegrastats.log" &
TEG=$!
timeout "$DUR" "$ROOT/tools/diagnostics/memcap.sh" --max 2G -- ros2 run jetrover_perception yolo_detector.py --ros-args \
  -p engine_path:="$ENGINE" -p image_topic:="$TOPIC" -p stats_period_s:=10.0 > "$OUT/node.log" 2>&1 &
RUN=$!
sleep 10
: > "$OUT/rss.log"
while kill -0 $RUN 2>/dev/null; do
  P=$(pgrep -f "lib/jetrover_perception/yolo_detector.py" | head -1)
  [ -n "$P" ] && echo "$(date +%s) $(ps -o rss= -p "$P")" >> "$OUT/rss.log"
  sleep 5
done
tegrastats --stop 2>/dev/null; kill $TEG 2>/dev/null
python3 - "$OUT" <<'PY'
import re, sys, numpy as np
out = sys.argv[1]
lines = [l for l in open(f'{out}/node.log') if 'fps ' in l][1:]   # drop the first (warm-up) window
f = lambda k: np.array([[float(a), float(b)] for a, b in re.findall(k + r' ([0-9.]+)/([0-9.]+)', ''.join(lines))])
fps = np.array([float(x) for x in re.findall(r'fps ([0-9.]+)', ''.join(lines))])
print(f'windows {len(lines)}; fps mean {fps.mean():.1f} min {fps.min():.1f}')
for k in ('pre', 'infer', 'post', 'total', 'publish'):
    a = f(k)
    if len(a): print(f'{k:8s} median-of-medians {np.median(a[:,0]):.1f} ms, worst p99 {a[:,1].max():.1f} ms')
rss = np.array([int(l.split()[1]) for l in open(f'{out}/rss.log') if len(l.split()) == 2]) / 1024
print(f'node RSS MiB: start {rss[0]:.0f} max {rss.max():.0f} end {rss[-1]:.0f}')
t = open(f'{out}/tegrastats.log').read()
ram = [int(x) for x in re.findall(r'RAM (\d+)/', t)]
gr = [int(x) for x in re.findall(r'GR3D_FREQ (\d+)%', t)]
gpu = [float(x) for x in re.findall(r'gpu@([0-9.]+)C', t)]
tj = [float(x) for x in re.findall(r'tj@([0-9.]+)C', t)]
pw = [int(x) for x in re.findall(r'VDD_IN (\d+)mW', t)]
print(f'system RAM MiB min {min(ram)} max {max(ram)}; GR3D mean {np.mean(gr):.0f}% max {max(gr)}%; '
      f'gpu temp max {max(gpu):.1f} C, tj max {max(tj):.1f} C; VDD_IN mean {np.mean(pw)/1000:.2f} W')
PY
