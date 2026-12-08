#!/bin/bash
# Host: Gazebo arm test spot (arm_mode:=moveit) + MoveIt Servo, then run TRIAL_CMD (prd/moveit-servo.md).
#   TRIAL_CMD="python3 tools/manipulation/servo_axis_trial.py --axis x --speed 0.03 --repeat 3" bash tools/sim/servo_trial_run.sh
# SERVO_ARGS (optional) extra servo.launch.py arguments, e.g. max_expected_latency:=0.1
# EXTRA_CMD (optional) is started in the background before TRIAL_CMD (e.g. move_group or cube_detector).
# 한글: 호스트에서 팔 시험 자리 Gazebo(arm_mode:=moveit)와 Servo를 띄우고 TRIAL_CMD를 실행한 뒤 정리한다.
cd "$(dirname "$0")/../.."
unset PYTHONPATH
source /opt/ros/jazzy/setup.bash; source install/setup.bash
export ROS_DOMAIN_ID=31 GZ_IP=127.0.0.1 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST GZ_PARTITION=servo_$$
LOG=${LOG:-/tmp/servo_trial}; mkdir -p "$LOG"
G=""; S=""; E=""
cleanup() { for g in $E $S $G; do kill -INT -- -$g 2>/dev/null; done; sleep 5; for g in $E $S $G; do kill -KILL -- -$g 2>/dev/null; done
  echo "gz left: $(ps -eo args | grep -c '^gz sim')"; }
trap cleanup EXIT
setsid ros2 launch jetrover_gazebo sim.launch.py gui:=false world:=room_lap2_objects.sdf arm_mode:=moveit \
  x:=0.45 y:=0.75 yaw:=1.5708 > "$LOG/gz.log" 2>&1 & G=$!
sleep 40
setsid ros2 launch jetrover_manipulation servo.launch.py use_sim_time:=true ${SERVO_ARGS:-} > "$LOG/servo.log" 2>&1 & S=$!
if [ -n "${EXTRA_CMD:-}" ]; then setsid bash -c "$EXTRA_CMD" > "$LOG/extra.log" 2>&1 & E=$!; fi
sleep 15
timeout ${TRIAL_TIMEOUT:-600} bash -c "$TRIAL_CMD"
echo "trial rc=$?"
