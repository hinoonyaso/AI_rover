# 053. 동적 장애물 시뮬레이션 준비: 옮긴 모델이 LiDAR에서 안 사라짐, 지나간 장애물 흔적이 코스트맵에 남음, 끊긴 시험의 잔여 프로세스

체크리스트 8.16 1번(2026-10-22). 도구: `tools/sim/dyn_obstacles.py`, `tools/sim/check_dyn_obstacles.py`.

## 1. 사람 모델을 옮겨도 LiDAR 값이 그대로
- 증상: `set_pose`로 `person_0`을 로봇 앞에 놓고 숨겨도 LiDAR 정면 거리가 숨기기 전후로 같았다. `gz model -p`의 위치는 바뀌어 있었다.
- 원인(확인): 숨기는 위치를 **바닥 아래(z = −5)**로 둔 것. 처음부터 앞에 둔 모델은 잘 보였고, 앞으로 옮기는 것도 반영됐지만 바닥 아래로 보낸 뒤에도 LiDAR에 계속 남았다.
  (처음엔 static 모델의 렌더링 미반영을 의심해 일반 모델 + 중력 끔으로 바꿨는데, 그것만으로는 해결되지 않았다.)
- 해결: 방 밖 바닥 위 (8, 8)에 세워 둔다. 놓기·숨기기·4 cm 단위 이동이 모두 LiDAR에 바로 반영됨. 모델은 일반 모델 + 중력 끔(놓은 자리에 머묾, Gazebo 정답 토픽에도 나옴).

## 2. 지나간 장애물의 흔적이 local 코스트맵에 계속 남음
- 증상: 사람(D1)·낮은 상자(D3)가 로봇 앞을 지나간 뒤 6 s가 지나도 경로 위 칸이 80~154칸 표시돼 있었다.
- 원인(코드와 시험으로 확인): `sparse_point_cloud.py`는 기준 깊이보다 가까운 **장애물 점만** 보낸다. Nav2 ObstacleLayer의 지우기는 관측된 점까지 광선을 긋는데,
  장애물이 떠나면 보낼 점이 없어 지울 광선도 없다. depth `clearing: true/false`가 정지 상자 시험에서 차이가 작았던 것도 같은 이유로 보인다(추정).
- 해결: `sparse_point_cloud.py`에 `publish_clearing`(기본 false) — 기준과 margin 안으로 같은 픽셀(빈 바닥)을 `depth/points_clear`로 보낸다.
  sim launch가 켜고(`SIM_DEPTH_CLEARING`, 기본 1), sim 변형 `nav2_params_dyn_clr.yaml`의 depth 레이어에 `depth_clear`(marking false, clearing true,
  `min_obstacle_height -0.2` — launch의 −0.1→0.09 치환을 피해 바닥 점을 받음)를 추가했다. 실기 설정은 그대로.
- 결과: 흔적 D1 80 → 3칸, D3 154 → 0칸(즉시). 남은 3칸은 로봇 중심에서 0.76~0.78 m — 카메라가 바닥을 보는 끝 너머(장애물 점을 시선 뒤로 25 cm 늘린 부분)라
  지울 광선이 닿지 않는다. 로봇이 다가가면 시야에 들어와 지워질 것으로 추정(8.16 3단계에서 확인).

## 3. `timeout`으로 끊은 시험이 Gazebo·Nav2·브리지를 남김 → 다음 실행의 Nav2가 안 뜸
- 증상: `map_server: Unable to start transition 1 from current state active`, `Failed to bring up all requested nodes`. 확인해 보니 이전 실행의 Gazebo·Nav2와 `set_pose` 브리지 7개가 남아 있었다.
- 원인: 바깥 `timeout`이 래퍼 bash만 죽여서 정리 단계가 돌지 않았고, 브리지는 `ros2 run` 래퍼 PID만 종료해 실제 브리지가 남았다. 같은 ROS 도메인에 같은 이름의 노드가 생겨 lifecycle이 꼬였다.
- 해결(`tools/sim/sim_avoid_run.sh`): 정리를 `trap cleanup EXIT`로 묶고, 시험을 서브셸 백그라운드 + `wait`로 돌려 신호를 바로 처리, 브리지를 프로세스 그룹으로 종료,
  시작할 때 남은 Gazebo/Nav2/브리지가 있으면 중단. 확인: `timeout 120`으로 끊은 뒤 남은 프로세스 0.

## 확인 방법
`RUNCMD="python3 tools/sim/check_dyn_obstacles.py" PARAMS=tools/nav/ab_params/nav2_params_dyn_clr.yaml bash tools/sim/sim_avoid_run.sh`
→ D1/D3 속도 오차, 감지 비율, 경로 위 흔적 칸 수와 지워진 시간. 깊이 점은 광학 프레임이라 3D 변환이 필요하다(2D yaw만 쓰면 점이 로봇 앞에 몰려 보임 — 도구 오류로 0/8을 낸 적 있음).

## 4. 떠난 사람·상자의 depth 흔적 진단 (2026-12-15, `tools/sim/stale_mark_probe.py`)
- 방법: 로봇은 서 있고 사람·상자를 목표 자리에 4 s 놓았다가 치운 뒤 15 s 기다린다. local costmap VoxelGrid(`publish_voxel_map` 켠 사본 `tol05_voxpub.yaml`)를 해석해 남은 복셀과 지우기 광선의 최근접 거리를 잰다. 호스트 `Log/stale_mark_20261215/s2.out`.
- 결과: 세 자리 모두 대부분 지워진다. 있을 때 18~106개 복셀 → 15 s 뒤 0~6개.
  - 남은 복셀은 카메라에서 수평 0.38~0.67 m, 높이 z 0.125~0.225였다.
  - 다시 마킹되지는 않았다. 마킹 광선이 23 cm 넘게 떨어져 있었다.
  - 지우기 광선은 0.6~3.5 cm 옆을 지나갔다. 복셀 폭은 2.5 cm다.
  - 남은 lethal 칸 일부는 LiDAR 레이어에서 나왔다.
- **추정**: 지우기 점을 솎아서(`clearing_stride_factor` 2, 16픽셀마다) 광선이 약 1 m에서 3.6 cm 간격이 되고, 일부 복셀을 비껴간다.
- 확인 중: `SIM_DEPTH_CLEAR_STRIDE=1`로 프로브와 가드 켠 D7 ×10을 배수 1과 2로 대조한다.
- 2026-12-15~16 결과(`Log/stale_mark_20261215/s3.out`, `d7s1`, `d7s2`):
  - 프로브, 배수 1: 15 s 뒤 남은 복셀이 (0.80, 1.00) 사람 3→0, 상자 4→0. (0.70, 0.75) 상자는 2, (0.95, 1.20)은 1로 그대로다. 남은 lethal 칸 대부분은 LiDAR 레이어다. 시야 안 흔적은 촘촘할수록 줄어든다(**확정**, n=1).
  - 가드 켠 D7 ×10: 배수 1은 1/10, 배수 2는 2/10. 차이가 없다. 실패는 모두 Nav2가 목표 19.2~19.7 cm 앞에서 넘긴 회였다.
  - 막은 칸은 매번 차체 왼쪽 **뒤** 모서리 바로 밖(차체 기준 −0.18~−0.20, +0.16)이다. 카메라 시야 밖이고 LiDAR 뒤쪽 사각(팔)이라 어떤 광선도 다시 지나가지 않는다. 지우기 밀도로는 고칠 수 없다.
  - 12-14(lap2 지도) 7/10보다 나쁜 것은 새 지도에서 Nav2가 거의 매번 19.5 cm 앞에서 넘겨 그 자리를 지나야 하기 때문으로 추정한다. 가드를 끈 D7은 새 지도에서 14/15다.
  - 남은 선택지: 시간 감쇠 레이어(STVL 등), 가드가 시야 밖 depth 칸을 다르게 취급, 또는 그대로 두기(fail-safe 오탐). `SIM_DEPTH_CLEAR_STRIDE` 기본은 2 그대로 둔다.
- **결정(2026-12-16, 사용자 "a")**: 그대로 둔다. 뒤쪽 사각 흔적으로 가드가 멈추는 것은 fail-safe 오탐으로 받아들인다. STVL·가드 수정은 하지 않는다. 053의 이 부분은 **미해결(수용)**.
