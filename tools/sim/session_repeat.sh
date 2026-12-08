#!/usr/bin/env bash
# Run the dashboard's managed Gazebo session N times on this host (same environment as gazebo_worker.remote_command)
# and record result, reason, duration and the session logs, to measure intermittent startup failures
# (troubleshooting/067 #5). Host only (Gazebo). 한글: 대시보드와 같은 환경으로 관리 세션을 N번 반복해 기동 간헐 실패를 잰다.
#   tools/sim/session_repeat.sh N KIND [SCENARIO]      e.g. tools/sim/session_repeat.sh 10 navigate_demo
#   DDS=fastdds tools/sim/session_repeat.sh ...        old Fast DDS + loopback profile (default: Cyclone, as the dashboard)
# (no set -u: the ROS setup scripts use unset variables)
N=${1:?N}; KIND=${2:?KIND}; SCEN=${3:-}
cd "$(dirname "$0")/../.."
OUT=${OUT:-Log/session_repeat_$(date +%Y%m%d_%H%M%S)}
mkdir -p "$OUT"
unset ROS_STATIC_PEERS ROS_DISCOVERY_SERVER FASTDDS_DEFAULT_PROFILES_FILE CYCLONEDDS_URI PYTHONPATH \
  FASTDDS_BUILTIN_TRANSPORTS ROS_LOCALHOST_ONLY
if [ "${DDS:-cyclone}" = cyclone ]; then  # default Cyclone like the dashboard (2026-12-09)
  # Cyclone DDS comparison (troubleshooting/067 #5): loopback-only discovery, no config file.
  # 한글: Cyclone 비교 — LOCALHOST 검색, 설정 파일 없음.
  unset FASTRTPS_DEFAULT_PROFILES_FILE
  export ROS_DOMAIN_ID=31 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST RMW_IMPLEMENTATION=rmw_cyclonedds_cpp GZ_IP=127.0.0.1
else
  export ROS_DOMAIN_ID=31 ROS_AUTOMATIC_DISCOVERY_RANGE=SUBNET RMW_IMPLEMENTATION=rmw_fastrtps_cpp GZ_IP=127.0.0.1 \
    FASTRTPS_DEFAULT_PROFILES_FILE="$PWD/tools/mission/fastdds-loopback.xml"
fi
source /opt/ros/jazzy/setup.bash
source install/setup.bash
echo "run,start,seconds,state,reason" > "$OUT/results.csv"
for i in $(seq 1 "$N"); do
  export GZ_PARTITION=jetinspect_dashboard_repeat$(date +%s%N) JETINSPECT_SESSION_LOG_DIR="$OUT/run$i"
  t0=$(date +%s)
  line=$(timeout 600 /usr/bin/python3 tools/mission/gazebo_managed_session.py "$KIND" $SCEN < <(sleep 900) 2>&1 \
         | tee "$OUT/run$i.out" | grep '^MISSION_RESULT ' | tail -1)
  t1=$(date +%s)
  # Top-level fields only (a tour result nests per-station states). / 최상위 값만(순회 결과는 지점별 state 포함).
  state=$(echo "${line#MISSION_RESULT }" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("state",""))' 2>/dev/null)
  reason=$(echo "${line#MISSION_RESULT }" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("reason", ""), *(["judged=%s failed=%s" % (d["judged"], d["failed"])] if "judged" in d else []))' 2>/dev/null)
  # Nav2 relaunches and Fast DDS response drops in this run / 이번 실행의 Nav2 재기동·응답 유실 수
  relaunch=$(cat "$OUT/run$i"/*/nav.log 2>/dev/null | grep -c '==== SESSION: Nav2 relaunch')
  dropped=$(cat "$OUT/run$i"/*/*.log 2>/dev/null | grep -c 'client will not receive response')
  echo "$i,$(date -d @"$t0" +%T),$((t1 - t0)),${state:-none},${reason:-},relaunch=$relaunch,dropped=$dropped" | tee -a "$OUT/results.csv"
  sleep 5
done
echo "done -> $OUT"
