#!/usr/bin/env bash
# 한글: host에서 Gazebo(깊이 장애물) + Nav2(컨트롤러 선택, auto_localize:=false)를 띄우고 avoid_trials.py로 회피 주행 시험을 반복한다.
#       끝나면 프로세스 그룹을 종료한다. 실기 로봇은 쓰지 않는다. 사용: CTRL=dwb SCEN=S2 REPEATS=5 bash tools/sim/sim_avoid_run.sh
# Host: Gazebo (depth obstacles) + Nav2 with the chosen controller, then tools/sim/avoid_trials.py.
#   env: CTRL  dwb | mppi | mppi_nolr | <path to a params yaml>   (default dwb = nav2_params.yaml)
#        TAG   label in the CSV (default = CTRL)     SCEN S1|S2|S4|all|D1..D12|N50|dyn or a comma list (default S2)     REPEATS (default 3)
#        APPROACH 1: also run the precise approach node and call it after Nav2
#        TIMEOUT wall-clock seconds per leg (default 90; a blocked goal with the precise BT needs ~200)
#        BT  NavigateToPose.behavior_tree for each goal (starts the precise approach node; the BT calls it)
#        APPROACH_ARGS extra --ros-args for that node, e.g. '-p max_start_dist_m:=0.0' to force a failure (9.5 retry check)
#        GTLOC 1 (default) ground-truth localization / 0 AMCL   GTNOISE position error sigma m for GTLOC=1
#        RTFLOG=1 logs gz real_time_factor every 10 s to $LOGDIR/rtf.log
#        WORLD world file or absolute path (default room_lap2_objects.sdf)   SIMARGS extra sim.launch.py args (e.g. clock_hz:=100)
#        NAVMAP Nav2 map yaml (default: maps/room1_slam_20261215.yaml for the room_lap2* mesh worlds, else the nav2.launch default lap2)
#        RUNCMD command to run instead of the trials   PARAMS extra Nav2 params file overriding CTRL   GUI=true to show Gazebo   LOGDIR (default /tmp)
# Repo root from the script location (the host's ~/jetrover_ws is an old 10-18 checkout; Gazebo runs from ~/AI_rover).
# 한글: 저장소 위치는 스크립트 기준(호스트의 ~/jetrover_ws는 10-18 옛 체크아웃, Gazebo는 ~/AI_rover).
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
source /opt/ros/jazzy/setup.bash; source "$ROOT/install/setup.bash"
CTRL=${CTRL:-dwb}; TAG=${TAG:-$CTRL}; LOGDIR=${LOGDIR:-/tmp}
case "$CTRL" in
  dwb) PF="" ;;
  # The variants are generated, untracked files: regenerate them from this checkout's nav2_params.yaml every run.
  # 2026-12-22 the host still had an 11-22 nav2_params_mppi.yaml and no _nolr file at all (troubleshooting/080).
  # 한글: 변형은 git이 추적하지 않는 생성 파일 → 매번 이 체크아웃의 nav2_params.yaml로 다시 만든다(호스트에 옛 파일이 남아 있었다).
  mppi|mppi_nolr|mppi_nodb) bash "$ROOT/tools/nav/ab_params/make_variants.sh" >/dev/null || exit 1
    PF="params_file:=$ROOT/tools/nav/ab_params/nav2_params_${CTRL}.yaml" ;;
  *) PF="params_file:=$CTRL" ;;
esac
[ -n "${PARAMS:-}" ] && PF="params_file:=$PARAMS"
# The mesh worlds come from the room1 bag; the slam_toolbox map of the same bag matches their LiDAR (median 2 cm vs 9 cm
# for lap2, docs/benchmarks/sim/new_map_20261215.md). The box world lap2_room_box.sdf is built from lap2 -> keep lap2.
# 한글: 메쉬 world는 room1 bag 기반 → 같은 bag의 SLAM 지도가 맞는다(2 cm vs 9 cm). 상자 world는 lap2로 만든 것이라 lap2 유지.
case "${WORLD:-room_lap2_objects.sdf}" in
  *room_lap2*) NAVMAP=${NAVMAP:-$ROOT/maps/room1_slam_20261215.yaml} ;;
esac
[ -n "${NAVMAP:-}" ] && PF="$PF map:=$NAVMAP"
echo "Nav2 map: ${NAVMAP:-nav2.launch default}"
export ROS_DOMAIN_ID=31 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST GZ_IP=127.0.0.1 GZ_PARTITION=avoid$$
# 이전 실행이 남아 있으면(같은 ROS 도메인의 노드 이름 충돌로 Nav2가 안 뜨거나 결과가 오염됨) 시작하지 않는다(2026-10-22).
# Refuse to start over leftovers of an earlier run (duplicate node names in the same domain broke the Nav2 bringup).
LEFT=$(ps -eo args | grep -cE '^(gz sim|/opt/ros/jazzy/lib/nav2_|/opt/ros/jazzy/lib/ros_gz_bridge/parameter_bridge)')
if [ "$LEFT" != 0 ]; then echo "leftover simulation/Nav2 processes: $LEFT - stop them first"; exit 1; fi
set -m
G=""; BR=""; N=""; L=""; AP=""; W=""
# 정리: 외부 timeout/Ctrl-C로 끊겨도 실행된다(trap). 2026-10-22: timeout으로 래퍼만 죽어 Gazebo·Nav2·브리지가 남았었다.
# Cleanup also runs when the wrapper is interrupted (an outer `timeout` used to leave Gazebo, Nav2 and bridges behind).
cleanup() {
  trap - EXIT INT TERM
  [ -n "$RL" ] && kill $RL 2>/dev/null
  [ -n "$W" ] && kill -INT -- -$W 2>/dev/null
  [ -n "$AP" ] && { kill -INT -- -$AP 2>/dev/null; sleep 2; kill -KILL -- -$AP 2>/dev/null; }
  [ -n "$L" ] && kill -INT $L 2>/dev/null
  [ -n "$BR" ] && kill -INT -- -$BR 2>/dev/null
  [ -n "$N" ] && kill -INT -- -$N 2>/dev/null
  [ -n "$G" ] && kill -INT -- -$G 2>/dev/null
  sleep 10
  for g in $W $AP $BR $N $G; do kill -TERM -- -$g 2>/dev/null; done; sleep 3
  for g in $W $AP $BR $N $G; do kill -KILL -- -$g 2>/dev/null; done
  echo "gz left: $(ps -eo args | grep -c '^gz sim')"
}
trap cleanup EXIT
trap 'exit 130' INT TERM
ros2 launch jetrover_gazebo sim.launch.py world:=${WORLD:-room_lap2_objects.sdf} gui:=${GUI:-false} depth_obstacles:=true \
  x:=1.02 y:=0.37 yaw:=1.449 $SIMARGS > $LOGDIR/av_gz.log 2>&1 &
G=$!; sleep 40
# RTFLOG=1: 10 s마다 gz 월드 통계의 실시간 비율을 $LOGDIR/rtf.log에 남긴다(8.15 7.2). / log gz real_time_factor every 10 s
RL=""
if [ "${RTFLOG:-0}" = 1 ]; then
  ( while true; do echo "$(date +%s) $(gz topic -e -t /world/jetrover_room/stats -n 1 2>/dev/null | grep -m1 real_time_factor)"; sleep 10; done ) > $LOGDIR/rtf.log 2>&1 &
  RL=$!
fi
# 동적 장애물(8.16) 구동용 set_pose 서비스 브리지. 정지 상자 시험엔 쓰이지 않지만 항상 띄워 둔다(가벼움).
# set_pose service bridge for the dynamic-obstacle driver (unused by the static scenarios, always started: cheap).
ros2 run ros_gz_bridge parameter_bridge /world/jetrover_room/set_pose@ros_gz_interfaces/srv/SetEntityPose > $LOGDIR/av_bridge.log 2>&1 &
BR=$!
# Nav2가 정말 준비됐는지 확인한다(2026-10-19): 시작할 때 라이프사이클 전환이 시간 초과돼 지도를 못 받는 실행이 있었고, 그러면
# 플래너가 "Costmap timed out waiting for update"만 내서 시험 결과가 로봇 동작이 아니라 시작 실패에 오염된다. 안 되면 한 번 재시작.
# Wait until Nav2 is really up; one startup race left the global costmap without a map. Restart once if needed.
nav2_ready() {
  for i in $(seq 40); do
    # lifecycle_manager gave up (Fast DDS lost reply, troubleshooting/067): restart now instead of up to ~19 min of
    # 5 s lifecycle timeouts (2026-12-20 fetch F6 waited 11 min). / 기동 포기가 로그에 나오면 바로 재시작.
    grep -q "Aborting bringup" $LOGDIR/av_nav.log 2>/dev/null && return 1
    ok=1
    for n in map_server amcl planner_server controller_server bt_navigator; do
      st=$(timeout 5 ros2 lifecycle get /$n 2>/dev/null | head -1)
      [ "${st%% *}" = active ] || ok=0
    done
    if [ $ok = 1 ] && timeout 10 ros2 topic echo --once --field info.width /global_costmap/costmap >/dev/null 2>&1; then return 0; fi
    sleep 3
  done
  return 1
}
N=""
for attempt in 1 2; do
  ros2 launch jetrover_navigation nav2.launch.py use_sim_time:=true auto_localize:=false precise_approach:=false $PF > $LOGDIR/av_nav.log 2>&1 &
  N=$!
  if nav2_ready; then echo "Nav2 ready (attempt $attempt)"; break; fi
  echo "Nav2 not ready after attempt $attempt"; kill -INT -- -$N 2>/dev/null; sleep 8; kill -KILL -- -$N 2>/dev/null; N=""
  mv $LOGDIR/av_nav.log $LOGDIR/av_nav_attempt$attempt.log 2>/dev/null
done
if [ -z "$N" ]; then
  echo "Nav2 failed to start"; exit 1
fi
sleep 5
cd "$ROOT"
# 정답 위치 추정(기본 켬): AMCL이 스캔 월드에서 회전 뒤 12~24 cm 어긋나서(troubleshooting/046) 회피 평가를 가린다. GTLOC=0이면 AMCL.
# Ground-truth localization (default on): AMCL drifts 12-24 cm after a rotation in the scan world. GTLOC=0 keeps AMCL; GTNOISE=m adds error.
if [ "${GTLOC:-1}" = 1 ]; then
  ros2 param set /amcl tf_broadcast false > $LOGDIR/av_gtloc.log 2>&1
  python3 tools/sim/gt_localization.py --noise "${GTNOISE:-0}" >> $LOGDIR/av_gtloc.log 2>&1 &
  L=$!; sleep 4
fi
if [ "${APPROACH:-0}" = 1 ] || [ -n "${BT:-}" ]; then
  # BT(정밀 도착 BT 파일)를 주면 그 BT가 이 노드를 부른다 / the precise-arrival BT calls this node
  # relocalize 끔: sim은 정답 위치를 쓴다(스캔 매칭 재위치는 실기 AMCL용) / sim uses ground-truth localization
  ros2 run jetrover_navigation precise_approach.py --ros-args -p use_sim_time:=true -p relocalize:=false ${APPROACH_ARGS:-} > $LOGDIR/av_approach.log 2>&1 &
  AP=$!; sleep 4
fi
# 시험은 백그라운드로 돌리고 wait: 전경 명령 중엔 bash가 신호(trap)를 늦게 처리한다. / run in the background so traps fire promptly
# 서브셸로 감싸 $!가 프로세스 그룹 리더가 되게 한다 / subshell so that $! is the process-group leader
(
if [ -n "${RUNCMD:-}" ]; then bash -c "$RUNCMD" 2>&1 | grep -v "^\s*$"        # e.g. RUNCMD='python3 tools/sim/amcl_drift_check.py --spin --drive'
else python3 tools/sim/avoid_trials.py run --tag "$TAG" --scenario "${SCEN:-S2}" --repeats "${REPEATS:-3}" --timeout "${TIMEOUT:-90}" $([ "${APPROACH:-0}" = 1 ] && echo --approach) $([ -n "${BT:-}" ] && echo --bt "$BT") 2>&1 | grep -v "^\s*$"; fi
) &
W=$!
wait $W
