# Nav2 목표 허용 오차 재검토 (체크리스트 9.7, 2026-12-09, 호스트 Gazebo)

배경: 12-09 좁은 통로 시험(8.15 7.1)에서 공식 설정의 모든 성공이 목표 12.6~12.9 cm 앞에서 끝났다. 공식 값은
`general_goal_checker.xy_goal_tolerance` 0.10, `FollowPath.xy_goal_tolerance` 0.08(2026-10-11, `goal_tolerance_20261011.md`).

## 조건
- `tools/sim/sim_avoid_run.sh`, 정답 위치(GTLOC=1), 기본 RMW(Fast DDS), A (1.02, 0.30) → B (1.00, 1.25), 시나리오 S1(직진)·N45(폭 0.45 m 통로) 각 3회.
- 설정 3개:
  - **official**: `nav2_params.yaml` 그대로.
  - **goal05**: `tools/nav/ab_params/nav2_params_goal05.yaml` — goal checker 0.10 → 0.05, FollowPath 0.08 → 0.04.
  - **precise**: official + 목표마다 `navigate_to_pose_precise.xml` BT(Nav2 도착 뒤 `precise_approach` 노드로 재위치, 9.5).
- 로그: 호스트 `~/AI_rover/Log/tol97_20261209/<설정>/`, CSV `Log/sim_avoid_trials.csv`(TAG `tol_*`).

## 결과 (18/18 성공, 접촉 0)

| 설정 | S1 오차 | N45 오차 | S1 시간 | N45 시간 | N45 최소 간격 |
|---|---|---|---|---|---|
| official | 12.7~13.0 cm | 12.5~13.0 cm | 8.5~11.7 s | 9.9~12.4 s | 7.7~8.1 cm |
| goal05 | 7.8~8.0 cm | 7.9~8.2 cm | 9.5~12.7 s | 10.8~13.0 s | 7.3~7.9 cm |
| precise | **1.7~1.9 cm** | **1.8~1.9 cm** | 10.9~14.0 s | 11.6~16.3 s | 7.1~7.6 cm |

- 오차는 매번 거의 같다(편차 ±0.3 cm) — 우연이 아니라 종료 판정이 정한 값. 오차 ≈ 허용 오차 + 약 3 cm(**추정**: 계획 경로 끝이 목표보다 약 3 cm 앞,
  Smac `tolerance` 0.05·격자 5 cm). goal05는 오차를 약 5 cm 줄이고 시간은 약 1 s 늘림.
- 정밀 BT는 1.8 cm(10-29 9.5의 1.7~1.9 cm와 같음), 시간 +2~4 s. 간격·성공에는 차이 없음.
- 실기는 여기에 위치 추정 오차가 더해진다(정답 위치 sim이라 AMCL 오차 0).

## 해석
- 허용 오차를 줄이는 것만으로는 5 cm 이내가 안 된다(0.05에서도 8 cm). 더 줄이면 10-05 기록처럼 막판 미세 조정·회복 동작이 늘 위험(그때는 옛 펌웨어 데드존이 원인이었지만 실기 재확인 필요).
- 정밀 도착이 필요한 목표(점검 지점·집기 위치)는 정밀 BT를 고르는 쪽이 오차·위험 모두 낫다. 지금 미션/대시보드 Gazebo 세션은 `precise_approach:=false`로 정밀 BT를 쓰지 않는다.
- 결정(사용자): 공식 허용 오차 유지 여부, 미션에서 어떤 목표에 정밀 BT를 쓸지.

## 결정과 적용 (2026-12-13)
- 사용자 결정: 공식 허용 오차는 유지한다. 정밀 도착 BT는 **점검 지점·출발점 복귀**에 쓰고, **단순 이동과 복귀 임무의 왕복 지점**에는 쓰지 않는다. 집기 위치는 Gazebo 미션이 생기면 정밀 BT를 쓴다.
- 적용(fe0b92a):
  - `tools/mission/gazebo_nav_trial.py`: 구간마다 `NavigateToPose.behavior_tree`를 고른다. `--no-precise`면 모두 기본 BT.
  - `mission_bt_runner --nav-bt`: 순회 지점 목표마다 BT를 싣는다(gtest `StationGoalsCarryTheConfiguredBehaviorTree`).
  - `gazebo_managed_session.py`: `precise_approach:=false`를 없애 정밀 접근 노드를 띄운다.
- 확인(호스트, 대시보드와 같은 Cyclone 환경, `tools/sim/session_repeat.sh`, 로그 `~/AI_rover/Log/precise97_20261213/`):

| 임무 | 결과 | 정밀 접근 |
|---|---|---|
| navigate_demo ×1 | 성공 | 안 씀 |
| inspect_gauge ×2, valve ×1, aisle ×1 | 성공(판정 완료) | 1.7~1.8 cm |
| inspect_stack_light ×2 | 성공 | 1.6~1.7 cm |
| return_to_start ×2 | 성공(복귀 구간만 정밀) | 1.7 cm |
| inspect_tour normal ×1 | 성공, 4지점 판정·실패 0 | 4지점 1.3~1.7 cm |

- 정밀 접근 12/12 성공, 0.5~6.9 s. Nav2 재기동·응답 유실 0.
- 오차는 정밀 접근 노드가 보고한 값이다(AMCL 추정 위치 기준). sim에서는 스캔 매칭 재위치가 꺼진다(`relocalize False`).
