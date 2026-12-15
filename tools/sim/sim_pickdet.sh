#!/usr/bin/env bash
# 한글: host Gazebo에서 빨간 큐브를 (CX, CY, CYAW°)에 놓고, 카메라 검출만으로 집는다(pick_detected.py).
#       끝나면 프로세스 그룹을 종료한다. 실기 팔은 움직이지 않는다. 사용: CX=0.33 CY=1.02 CYAW=30 bash tools/sim/sim_pickdet.sh
# Host: put the red cube at (CX, CY, CYAW deg) in the Gazebo room, then pick it from the camera detection only.
#   env: CX, CY (world m, default 0.33 1.02), CYAW (deg, default 0), PICKARGS (extra pick_detected.py args),
#        DETARGS (extra cube_detector ros-args, e.g. "-p point_method:=blob"), GUI=true to show Gazebo,
#        LOGDIR (default /tmp), ATTACH=0 to test the bare fingers (default 1: grasp_attach + --attach,
#        troubleshooting/071). WORLD world file or absolute path (default room_lap2_objects.sdf), SIMARGS extra
#        sim.launch.py args (e.g. gripper_effort:=0.5). Robot spawns at the arm-test spot (0.45, 0.75, yaw 90 deg).
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
source /opt/ros/jazzy/setup.bash; source "$ROOT/install/setup.bash"
LOGDIR=${LOGDIR:-/tmp}
export ROS_DOMAIN_ID=31 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST GZ_IP=127.0.0.1 GZ_PARTITION=pickdet$$
set -m
ATTACH=${ATTACH:-1}; GA=false; [ "$ATTACH" = 1 ] && { GA=true; PICKARGS="--attach $PICKARGS"; }
ros2 launch jetrover_gazebo sim.launch.py world:=${WORLD:-room_lap2_objects.sdf} gui:=${GUI:-false} ${SIMARGS:-} arm_mode:=moveit grasp_attach:=$GA x:=0.45 y:=0.75 yaw:=1.5708 > $LOGDIR/pd_gz.log 2>&1 &
G=$!; sleep 40
# DetachableJoint는 시작할 때 붙인 채로 뜬다(로봇이 큐브에 묶여 기울어짐, 2026-12-14 확인) → 먼저 모두 뗀다.
# DetachableJoint starts attached (the robot was tied to the cubes and tilted) -> detach all first.
if [ "$ATTACH" = 1 ]; then
  for m in object_1 object_2 object_3; do gz topic -t /grasp_attach/$m/detach -m gz.msgs.Empty -p ' '; done; sleep 1
fi
QZ=$(python3 -c "import math;print(math.sin(math.radians(${CYAW:-0})/2))")
QW=$(python3 -c "import math;print(math.cos(math.radians(${CYAW:-0})/2))")
gz service -s /world/jetrover_room/set_pose --reqtype gz.msgs.Pose --reptype gz.msgs.Boolean --timeout 3000 \
  --req "name: \"object_1\", position: {x: ${CX:-0.33}, y: ${CY:-1.02}, z: 0.015}, orientation: {x: 0, y: 0, z: $QZ, w: $QW}" >/dev/null
# 같은 줄의 초록·파랑 큐브는 치운다(옆 큐브가 손가락을 막지 않게) / move the other cubes out of the way
for obj in "object_2 0.45 1.35" "object_3 0.55 1.35"; do set -- $obj
  gz service -s /world/jetrover_room/set_pose --reqtype gz.msgs.Pose --reptype gz.msgs.Boolean --timeout 3000 \
    --req "name: \"$1\", position: {x: $2, y: $3, z: 0.015}" >/dev/null
done
sleep 2; echo "red cube now (yaw ${CYAW:-0} deg): $(gz model -m object_1 -p | grep -A1 XYZ | tail -1)"
ros2 launch jetrover_manipulation move_group.launch.py mode:=real use_sim_time:=true > $LOGDIR/pd_mg.log 2>&1 &
M=$!; sleep 15
ros2 run jetrover_perception cube_detector.py --ros-args -p use_sim_time:=true $DETARGS > $LOGDIR/pd_det.log 2>&1 &
D=$!; sleep 4
# TRACE=1: 큐브 위치를 0.5 s마다, 집기 출력에 시각을 붙여 어느 단계에서 밀리는지 본다(2026-12-14).
# TRACE=1: log the cube pose every 0.5 s and timestamp the pick output, to see in which phase it moves.
T=""
if [ "${TRACE:-0}" = 1 ]; then
  ( while true; do echo "$(date +%T.%2N) $(gz model -m object_1 -p | grep -A1 XYZ | tail -1)"; sleep 0.5; done ) > $LOGDIR/pd_trace.log 2>&1 &
  T=$!
fi
cd $LOGDIR && timeout 300 python3 -u "$ROOT/tools/manipulation/pick_detected.py" red --gripper sim $PICKARGS 2>&1 | grep --line-buffered -vE "^\s*$|QoS" \
  | while IFS= read -r l; do [ -n "$T" ] && echo "$(date +%T.%2N) $l" || echo "$l"; done
[ -n "$T" ] && kill $T 2>/dev/null
echo "red cube after: $(gz model -m object_1 -p | grep -A1 XYZ | tail -1)"
[ "${KEEP:-0}" = 1 ] && { echo "kept running (pgids $G $M, detector $D)"; exit 0; }
kill -INT -- -$D 2>/dev/null; kill -INT -- -$M 2>/dev/null; kill -INT -- -$G 2>/dev/null; sleep 10
kill -TERM -- -$D -$M -$G 2>/dev/null; sleep 3; kill -KILL -- -$D -$M -$G 2>/dev/null
echo "gz left: $(ps -eo args | grep -c '^gz sim')"
