#!/usr/bin/env bash
# 한글: 호스트 Gazebo에서 큐브 3D 인식 반복 측정(체크리스트 13). Gazebo + move_group + cube_detector를 띄우고
#       cube_repeatability.py를 돌린 뒤 프로세스 그룹을 정리한다. 실기는 움직이지 않는다.
# Host only: cube 3D-detection repeatability (checklist 13). Starts Gazebo, move_group and cube_detector,
# runs cube_repeatability.py, then stops the process groups.
#   env: SPOTS ("x,y,yaw;..." robot frame), SAMPLES (default 20), DETARGS (extra cube_detector ROS args),
#        OUT (JSON result), LOGDIR (default /tmp). Robot spawns at (0.45, 0.75, yaw 90 deg) as in sim_pickdet.sh.
source /opt/ros/jazzy/setup.bash; source ~/AI_rover/install/setup.bash 2>/dev/null || source ~/jetrover_ws/install/setup.bash
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
LOGDIR=${LOGDIR:-/tmp}
export ROS_DOMAIN_ID=31 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST GZ_IP=127.0.0.1 GZ_PARTITION=cuberep$$
set -m
ros2 launch jetrover_gazebo sim.launch.py world:=room_lap2_objects.sdf gui:=false arm_mode:=moveit x:=0.45 y:=0.75 yaw:=1.5708 > $LOGDIR/cr_gz.log 2>&1 &
G=$!; sleep 40
# 다른 색 큐브는 시야 밖으로 / other cubes out of view
for obj in "object_2 1.20 0.20" "object_3 1.30 0.20"; do set -- $obj
  gz service -s /world/jetrover_room/set_pose --reqtype gz.msgs.Pose --reptype gz.msgs.Boolean --timeout 3000 \
    --req "name: \"$1\", position: {x: $2, y: $3, z: 0.015}" >/dev/null
done
ros2 launch jetrover_manipulation move_group.launch.py mode:=real use_sim_time:=true > $LOGDIR/cr_mg.log 2>&1 &
M=$!; sleep 15
ros2 run jetrover_perception cube_detector.py --ros-args -p use_sim_time:=true $DETARGS > $LOGDIR/cr_det.log 2>&1 &
D=$!; sleep 4
ARGS=(--samples "${SAMPLES:-20}")
[ -n "$SPOTS" ] && ARGS+=(--spots "$SPOTS")
[ -n "$OUT" ] && ARGS+=(--out "$OUT")
cd $LOGDIR && timeout 400 python3 "$ROOT/tools/sim/cube_repeatability.py" "${ARGS[@]}" 2>&1 | grep -E "^CUBE_|FAIL|Error|error|failed"
RC=${PIPESTATUS[0]}
kill -INT -- -$D 2>/dev/null; kill -INT -- -$M 2>/dev/null; kill -INT -- -$G 2>/dev/null; sleep 10
kill -TERM -- -$D -$M -$G 2>/dev/null; sleep 3; kill -KILL -- -$D -$M -$G 2>/dev/null
echo "gz left: $(ps -eo args | grep -c '^gz sim')"
exit $RC
