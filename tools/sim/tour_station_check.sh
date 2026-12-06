#!/bin/bash
# Host: park the robot at a tour station (prd/mission-bt.md B5) and judge it twice — directly
# (check_inspection_station.py, I5 method) and through the inspect_station action (B4). Robot does not move.
#   tools/sim/tour_station_check.sh gauge_t "--value 3.2"
#   tools/sim/tour_station_check.sh valve_t "--angle 90"
# 한글: 호스트에서 로봇을 순회 지점에 세우고(움직이지 않음) 판정기 직접 호출(I5 방식)과 점검 액션(B4)으로 두 번 판정한다.
set -e
STATION=$1; FIXTURE_ARGS=$2
cd "$(dirname "$0")/../.."
KIND=$(python3 -c "import sys; sys.path.insert(0,'src/jetrover_perception/scripts'); import inspection_stations as s; print(s.load()['$STATION']['type'])")
POSE=$(python3 -c "import sys; sys.path.insert(0,'src/jetrover_perception/scripts'); import inspection_stations as s; p=s.load()['$STATION']['robot_pose']; print(p['x'], p['y'], p['yaw'])")
export POSE LOG=${LOG:-/tmp/tour_station_check}
export TRIAL_CMD="python3 tools/mission/check_inspection_station.py $KIND --station $STATION $FIXTURE_ARGS --keep \
  --save $LOG/${STATION}.png; \
python3 tools/mission/inspection_action_server.py --ros-args -p use_sim_time:=true > $LOG/server.log 2>&1 & S=\$!; sleep 3; \
timeout 90 ros2 action send_goal /inspect_station jetrover_interfaces/action/InspectStation '{station_id: $STATION}' \
  | grep -E 'state|reason|inspection_json|Goal finished'; kill -INT \$S; wait \$S"
bash tools/sim/inspection_station_run.sh
