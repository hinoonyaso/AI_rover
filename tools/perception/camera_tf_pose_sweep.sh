#!/usr/bin/env bash
# THE ARM MOVES (needs user approval each time). Steps one joint at a time from the home pose and runs
# camera_floor_check.py 3x per pose, to separate joint reading errors from the camera mount error
# (troubleshooting/068). Needs base_node with arm_command_enabled:=true and nothing publishing cmd_vel.
# 한글: 팔이 움직인다(매번 사용자 승인). 홈에서 관절 하나씩 바꿔 자세마다 바닥 측정 3회 — 관절 판독 오차와 장착 오차 분리.
#   tools/perception/camera_tf_pose_sweep.sh OUT_DIR
set -uo pipefail
OUT=${1:?OUT_DIR}
mkdir -p "$OUT"
cd "$(dirname "$0")/../.."
HOME_POSE="joint1=0.004 joint2=-0.658 joint3=1.663 joint4=1.454 joint5=0.017"
# name: joint=value changes from home (applied after returning the other joints to home)
POSES=(
  "home:"
  "j3p:joint3=1.863"
  "home2:"
  "j4p:joint4=1.654"
  "j4m:joint4=1.254"
  "home3:"
  "j2p:joint2=-0.458"
  "j2m:joint2=-0.858"
  "home4:"
  "j1p:joint1=0.304"
  "j1m:joint1=-0.296"
  "home5:"
)
log() { echo "$(date +%T) $*" | tee -a "$OUT/sweep.log"; }
set_joint() { python3 tools/perception/arm_set_joint.py "$1" "$2" 2>&1 | tail -3 >> "$OUT/sweep.log"; }
for entry in "${POSES[@]}"; do
  name=${entry%%:*}; changes=${entry#*:}
  declare -A target=()
  for kv in $HOME_POSE; do target[${kv%%=*}]=${kv#*=}; done
  for kv in $changes; do target[${kv%%=*}]=${kv#*=}; done
  log "pose $name move start"
  for j in joint1 joint2 joint3 joint4; do set_joint "$j" "${target[$j]}"; done
  sleep 3
  log "pose $name measure"
  for i in 1 2 3; do
    timeout 90 tools/diagnostics/memcap.sh --max 2G -- python3 tools/perception/camera_floor_check.py \
      --json "$OUT/pose_${name}_r$i.json" > /dev/null 2>&1 || log "pose $name r$i failed"
  done
  unset target
done
log "sweep done"
