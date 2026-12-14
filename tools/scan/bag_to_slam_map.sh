#!/bin/bash
# Build a 2D occupancy map from a recorded scan bag with slam_toolbox (host, checklist 8.14 "새 2D 지도").
# Replays only /scan /tf /tf_static with --clock into slam_toolbox (project params, sim time) in an isolated
# ROS domain, then saves <out>/map.{pgm,yaml}. The bag must have odom->base_footprint and no map frame.
# 한글: 녹화 bag의 /scan·/tf만 재생해 slam_toolbox로 2D 지도를 만든다(격리 도메인 88, sim 시간). 로봇 불필요.
# Usage: tools/scan/bag_to_slam_map.sh ~/scans/room1_20261014_012113 out_dir [rate]
BAG=$1; OUT=$2; RATE=${3:-1.0}
# ROOT = workspace with src/jetrover_navigation (host copies of tools/ live in ~/scans/tools, so pass ROOT=~/AI_rover)
ROOT=${ROOT:-$(cd "$(dirname "$0")/../.." && pwd)}
mkdir -p "$OUT"
source /opt/ros/jazzy/setup.bash
export ROS_DOMAIN_ID=88 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST
set -m
ros2 launch slam_toolbox online_async_launch.py \
  slam_params_file:="$ROOT/src/jetrover_navigation/config/slam_toolbox_online_async.yaml" use_sim_time:=true \
  > "$OUT/slam.log" 2>&1 &
S=$!
trap 'kill -INT -- -$S 2>/dev/null; sleep 3; kill -KILL -- -$S 2>/dev/null' EXIT
sleep 8
ros2 bag play "$BAG" --clock --rate "$RATE" --topics /scan /tf /tf_static > "$OUT/play.log" 2>&1
sleep 10   # last map update (map_update_interval 2 s) / 마지막 지도 갱신 대기
# slam_toolbox 자체 저장 서비스(재생이 끝나 /clock이 멈추면 sim 시간 map_saver가 /map을 못 받는 경우가 있었다, 2026-12-15).
# Save through slam_toolbox itself: map_saver with sim time sometimes failed once /clock stopped.
ros2 service call /slam_toolbox/save_map slam_toolbox/srv/SaveMap "{name: {data: '$OUT/map'}}" > "$OUT/save.log" 2>&1
[ -f "$OUT/map.yaml" ] || ros2 run nav2_map_server map_saver_cli -f "$OUT/map" --ros-args -p use_sim_time:=false \
  -p map_subscribe_transient_local:=true >> "$OUT/save.log" 2>&1
ls -l "$OUT"/map.*
