#!/bin/bash
# Host: isolated Gazebo with the robot parked at the inspection station pose (arm at home), then TRIAL_CMD.
#   TRIAL_CMD="python3 tools/mission/check_inspection_station.py gauge --value 3.2" bash tools/sim/inspection_station_run.sh
# POSE="x y yaw" overrides the spawn pose (default: the stations' robot_pose 1.0 1.45 1.5708).
# SIM_ARGS adds sim.launch arguments, e.g. "depth_obstacles:=true" as in dashboard missions.
# 한글: 호스트에서 로봇을 점검 자세(팔 홈)에 세운 격리 Gazebo를 띄우고 TRIAL_CMD를 실행한 뒤 정리한다. 로봇은 움직이지 않는다.
cd "$(dirname "$0")/../.."
unset PYTHONPATH
source /opt/ros/jazzy/setup.bash; source install/setup.bash
export ROS_DOMAIN_ID=31 GZ_IP=127.0.0.1 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST GZ_PARTITION=inspect_$$
LOG=${LOG:-/tmp/inspection_station}; mkdir -p "$LOG"
read -r PX PY PYAW <<< "${POSE:-1.0 1.45 1.5708}"
G=""
cleanup() { [ -n "$G" ] && kill -INT -- -$G 2>/dev/null; sleep 5; [ -n "$G" ] && kill -KILL -- -$G 2>/dev/null
  echo "gz left: $(ps -eo args | grep -c '^gz sim')"; }
trap cleanup EXIT
setsid ros2 launch jetrover_gazebo sim.launch.py gui:=false x:=$PX y:=$PY yaw:=$PYAW ${SIM_ARGS:-} \
  > "$LOG/gz.log" 2>&1 & G=$!
sleep 45
timeout ${TRIAL_TIMEOUT:-900} bash -c "$TRIAL_CMD"
echo "trial rc=$?"
