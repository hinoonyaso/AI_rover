#!/usr/bin/env bash
# 한글: Jetson 동시 부하 시험(prd/jetson-stress.md, 체크리스트 30.3). 바퀴·팔은 움직이지 않는다(base는 sensor_only,
#       Nav2에 목표를 주지 않음, MoveIt은 plan_only). 이 스크립트가 띄운 프로세스 그룹만 정리한다.
#       MemAvailable < 300 MiB면 즉시 모두 끈다(troubleshooting/069).
# Jetson concurrent-load test (checklist 30.3). No wheel or arm motion. Cleans up only what it started.
#   tools/diagnostics/stress_run.sh OUT_DIR [DUR=600]
#   env: ENGINE (YOLO engine), SKIP="lidar moveit ..." to leave components out, MIN_AVAIL_MIB (300)
set -o pipefail
OUT=$1; DUR=${2:-600}
ENGINE=${ENGINE:-$HOME/yolo_models/yolo11n_fp16.engine}
MIN_AVAIL=${MIN_AVAIL_MIB:-300}
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
mkdir -p "$OUT"
source /opt/ros/jazzy/setup.bash; source "$ROOT/install/setup.bash"; set -u
BASE_SHARE=$(ros2 pkg prefix jetrover_base)/share/jetrover_base
declare -A PG=()
skip() { [[ " ${SKIP:-} " == *" $1 "* ]]; }
start() {  # name, command... — own session so the whole group can be stopped / 그룹 단위 정리
  local name=$1; shift
  skip "$name" && { echo "skip $name"; return; }
  setsid "$@" > "$OUT/$name.log" 2>&1 &
  PG[$name]=$!
  echo "$(date +%s) start $name pid ${PG[$name]}" | tee -a "$OUT/events.log"
}
cleanup() {
  trap - EXIT INT TERM
  [ -n "${TEG:-}" ] && kill "$TEG" 2>/dev/null
  [ -n "${RATES:-}" ] && kill -INT "$RATES" 2>/dev/null
  for n in "${!PG[@]}"; do kill -INT -- -"${PG[$n]}" 2>/dev/null; done
  sleep 8
  for n in "${!PG[@]}"; do kill -KILL -- -"${PG[$n]}" 2>/dev/null; done
  echo "$(date +%s) cleanup done" >> "$OUT/events.log"
  pgrep -x base_node >/dev/null && echo "WARNING: base_node still running" | tee -a "$OUT/events.log"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

tegrastats --interval 1000 --logfile "$OUT/tegrastats.log" & TEG=$!
grep MemAvailable /proc/meminfo | tee "$OUT/mem_before.txt"
ps -eo rss,args --sort=-rss | head -20 > "$OUT/ps_before.txt"

# 센서·TF / sensors and TF (sensor_only: no cmd_vel subscription, no arm writes)
start base ros2 run jetrover_base base_node --ros-args --params-file "$BASE_SHARE/config/base.yaml" \
  -p sensor_only:=true -p arm_command_enabled:=false -p clear_estop_on_start:=false
start tf ros2 launch jetrover_description description.launch.py
start ekf ros2 run robot_localization ekf_node --ros-args --params-file "$BASE_SHARE/config/ekf.yaml" \
  -r odometry/filtered:=odom -r __node:=ekf_filter_node
start lidar ros2 launch jetrover_bringup lidar.launch.py
start camera ros2 launch jetrover_perception camera.launch.py
sleep 15
start yolo ros2 run jetrover_perception yolo_detector.py --ros-args -p engine_path:="$ENGINE" -p stats_period_s:=10.0
start apriltag ros2 run jetrover_perception apriltag_detector.py
start diag ros2 launch jetrover_diagnostics diagnostics.launch.py
sleep 10
start nav2 ros2 launch jetrover_navigation nav2.launch.py auto_localize:=false
start moveit ros2 launch jetrover_manipulation move_group.launch.py mode:=plan_only
sleep 20
python3 "$ROOT/tools/diagnostics/topic_rates.py" --out "$OUT/rates.jsonl" --period 10 > "$OUT/rates.log" 2>&1 &
RATES=$!
echo "$(date +%s) all started; holding ${DUR}s" | tee -a "$OUT/events.log"

# 유지 + 감시: 메모리 하한, 그룹별 RSS, 죽은 구성 요소 / hold: memory floor, per-group RSS, dead components
T0=$(date +%s); : > "$OUT/rss.log"; ABORT=0
declare -A DEAD=()
while [ $(( $(date +%s) - T0 )) -lt "$DUR" ]; do
  AV=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)
  if [ "$AV" -lt "$MIN_AVAIL" ]; then
    echo "$(date +%s) ABORT MemAvailable ${AV} MiB < ${MIN_AVAIL}" | tee -a "$OUT/events.log"; ABORT=1; break
  fi
  LINE="$(date +%s) avail=$AV"
  for n in "${!PG[@]}"; do
    R=$(ps -eo pgid=,rss= | awk -v g="${PG[$n]}" '$1==g {s+=$2} END {print int(s/1024)}')
    LINE="$LINE $n=$R"
    if [ -z "${DEAD[$n]:-}" ] && ! kill -0 "${PG[$n]}" 2>/dev/null; then
      DEAD[$n]=1; echo "$(date +%s) DIED $n" | tee -a "$OUT/events.log"
    fi
  done
  echo "$LINE" >> "$OUT/rss.log"
  sleep 5
done
echo "$(date +%s) hold end abort=$ABORT" >> "$OUT/events.log"
ps -eo rss,args --sort=-rss | head -25 > "$OUT/ps_during.txt"
cleanup
python3 "$ROOT/tools/diagnostics/stress_summary.py" "$OUT" | tee "$OUT/summary.txt"
