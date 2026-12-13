# 065 Jetson의 Gazebo 임무가 시간 초과·START_OCCUPIED로 실패

상태: 우회 적용 (2026-11-22). 근본 해결(호스트 PC에서 Gazebo 실행)은 미적용.

## 증상
음성 출발점 복귀(Gazebo `return_to_start`) 시험 3회 중 2회 실패.
- 일시정지 → 재개 뒤 같은 구간이 180초(벽시계) 안에 끝나지 않아 `timeout_cancel_confirmed`. STT 서버를 꺼도 재현.
- 일시정지 없는 대조 1회는 목표 전송 직후 `ABORTED error_code=205`(ComputePathToPose `START_OCCUPIED`).
- 주행 중 collision_monitor가 "depth_cloud 시각 차 1초 초과, invalid source로 정지"를 반복.

## 원인
Jetson에서 Gazebo+Nav2+센서 서비스+대시보드+MySQL+STT 서버가 함께 돌아 load average 약 16(6코어), 메모리 거의 소진, 스왑 1.9GB. 성공 회차에서 시뮬 시간 25초·36초인 구간이 벽시계 약 124초·186초 걸려 **Gazebo가 실시간의 약 1/5로 동작**했다. 벽시계 180초 제한(기존 단일 구간 125~131초, 2026-11-16 기록)과 늦게 도착하는 depth 점 때문에 진행 중인 주행이 실패했다. START_OCCUPIED는 시작 직후 비용지도 정리 전의 경쟁으로 보이며 원인 확정은 아니다.

## 조치
- `gazebo_nav_trial.py` 구간 제한을 **시뮬레이션 시간 180초**로 변경, 벽시계 600초 안전 상한.
- 목표 전송 5초(시뮬) 안의 START_OCCUPIED는 3초 뒤 한 번 재전송.
- 결과: 같은 시험(일시정지 8초 → 재개 → 두 구간) `succeeded / returned_to_start`, 벽시계 355초.

## 남은 것
대시보드 Gazebo 임무가 5~6분 걸린다. AGENTS.md의 원래 계획대로 Gazebo를 호스트 PC에서 돌리거나 Jetson 동시 실행 서비스를 줄여야 실사용 속도가 나온다. 반복 횟수 1회라 안정성 판단에 충분하지 않다.

## 호스트 PC 이전 시도 (2026-11-22)

사용자 지시로 호스트(172.30.1.50, 12코어, GTX 1050) `~/AI_rover`에서 진행. 호스트의 미커밋 문서 수정은 `git stash`(`host local edits before pull 2026-11-22`)로 보존 후 `2e260c2`로 pull, `colcon build --packages-up-to jetrover_gazebo jetrover_navigation jetrover_bringup` 성공.

- 첫 실행 `gazebo_start_failed`: 원인은 **`tools/nav/ab_params/nav2_params_mppi.yaml` 없음**(git 제외 생성 파일). `make_variants.sh`는 `~/jetrover_ws` 경로가 고정돼 있다.
- **Jetson의 이 파일은 2026-10-11 생성본으로, 10-25에 바뀐 공식 nav2_params(VoxelLayer·footprint padding 등)를 반영하지 않는다.** 11-16 Gazebo 임무 성공 기록과 오늘 Jetson 시험은 모두 이 옛 설정으로 돌았다.
- 호스트에서 현재 공식 설정으로 만든 파일(`nav2_params_mppi.current.yaml`로 보관): 첫 계획 "no valid path", 재개 후 2초 만에 BT 중단.
- Jetson과 같은 옛 파일 사용: 출발 → 일시정지 → 재개 → 1구간 도착 성공(시뮬 21초, 벽시계 약 46초), **복귀 구간은 8초 만에 BT 중단**. 호스트에서도 collision_monitor가 "depth 데이터 지연(invalid source)"으로 반복 정지했다. 호스트 load average 약 3(12코어)으로 CPU 부족은 아니며, 실시간 비율이 1보다 낮은 원인(센서 렌더링 등)은 미확인.
- 결론: 일시정지·재개 자체는 Jetson·호스트 모두 동작했다. **Gazebo 주행 안정성(특히 복귀 구간, depth 지연, 현재 공식 설정과 Gazebo 맵의 불일치)은 별도 과제**이며 음성 기능과 분리해 다룬다.

## 원인 확정과 해결 (2026-11-23, 호스트)

1. **복귀 목표가 벽 옆**: Gazebo 시작 자세 (1.02, 0.37)는 전역 비용 88, 왼쪽 10 cm가 내접 영역(costmap_probe). 검증된 시뮬 설정(`nav2_params_sim_tol05.yaml`, 여유 포함 외곽)은 이 점을 목표로 받지 못한다.
2. **DirStop 교착**: 벽에서 약 0.2~0.3 m 안의 지점(시범 지점 앞 벽, 시작점 옆 벽)에서 되돌아서거나 다가갈 때 → 제어기가 움직임 → collision_monitor DirStop(LiDAR, 앞 0.33·옆 0.25·뒤 0.29 m)이 즉시 정지 → "Failed to make progress" → 대기 BT가 무한 재시도. BT가 포기하지 않아 180초(시뮬) 시간 초과로만 끝났다. 같은 DirStop이 **공식 실기 설정에도 있어 실기에서도 벽 가까이 목표는 같은 교착이 날 수 있다**(V2 착수 전 확인 필요).
3. 시작점 옆 벽 때문에 출발 직후 경로가 벽을 따라가다 내접 영역으로 들어가 NO_VALID_PATH(208)로 끝난 경우도 있었다.

**조치**
- 대시보드 Gazebo 주행 임무(`navigate_demo`, `return_to_start`)의 Nav2 설정을 10-11 생성 `nav2_params_mppi.yaml` → 추적되는 시뮬 검증 변형 `nav2_params_sim_tol05.yaml`로 변경. BT XML 등 `.../jetrover_ws/install/...` 절대 경로는 실행 중인 체크아웃의 install로 바꿔 임시 파일로 쓴다(`gazebo_managed_session.workspace_paths`). 경광등 점검 임무는 시야 보정 때문에 기존 설정 유지(후속).
- `return_to_start`만 시작 자세를 모든 벽에서 0.35 m 이상인 **(1.30, 0.40, 1.45)**로 두고, 왕복 지점을 (1.00, 1.25)로(앞 벽에서 0.2 m 더), 복귀 목표를 그 시작 자세로 한다.
- 진단용 `JETINSPECT_SESSION_LOG_DIR`(세션 로그 보존), 재사용 시험 도구 `tools/mission/gazebo_return_pause_trial.py`.

**결과(호스트, 실시간 비율 약 0.45)**: `return_to_start` 일시정지·재개 2/2, 일시정지 없음 1/1 성공(각 약 110초). `navigate_demo` 2/2 성공(각 약 50초). 변경 전 같은 조건 복귀 성공 2/7.

## 호스트 이전과 점검 임무 (2026-11-23)

- 사용자 결정: Gazebo는 호스트 PC에서만. 대시보드 작업자가 SSH로 호스트 `~/AI_rover`에서 세션을 실행하고 위치는 `MISSION_POSE` 줄로 받는다(`tools/ops/README.md`). Jetson의 `jetinspect-gazebo-pose.service`는 중지·비활성화.
- 점검 임무를 시뮬 검증 변형(DWB, sim_tol05)+3 cm 허용으로 바꾸자 픽스처 앞에서 `No valid trajectories`로 진행 불가(시간 초과). 점검은 검증된 MPPI 설정을 유지하되 git 제외 파일을 **추적 파일 `nav2_params_sim_inspect.yaml`**로 고정(내용은 10-11 `nav2_params_mppi.yaml` 그대로).
- 같은 설정으로도 벽 옆 기본 시작점에서는 "no valid path"로 실패 → **모든 대시보드 Gazebo 임무가 (1.30, 0.40)에서 시작**(`--clear-start`). 점검 결과는 도착 자세만 영향을 받는다.
- 호스트 결과: 점검 2/2(빨강 켜짐·노랑 꺼짐·초록 켜짐 관측), navigate_demo 1/1, 실제 작업자 → SSH → 호스트 return_to_start 일시정지·재개 1/1.

## DirStop 교착 조건 재확인 (2026-11-25, 호스트 sim, 공식 실기와 같은 DirStop/BT)

`tools/sim/wall_escape_run.sh`(+`wall_escape_probe.py`: 0.5 s마다 collision_monitor 전·후 속도와 정지 영역 기록).
- 벽을 마주보고 정면 벽까지 약 0.2 m인 (1.00, 1.45, 90°)에서 빈 곳 목표 (0.75, 1.10): 제자리 약 140° 회전 → 주행 → **40.7초에 도착**, DirStop 정지 0. 즉 "벽 앞에 서 있음" 자체는 교착 조건이 아니다.
- 같은 출발에서 목표 (1.00, 0.95): 회전 후 "no valid path" 반복 — 대시보드 월드의 33×22 cm 상자 바로 옆(내접 비용 99)이라 목표 자체가 불가능했다(시험 목표 선택 실수, costmap_probe로 확인).
- 앞선 교착들은 모두 **시작점·목표가 벽/장애물에서 약 0.3 m 이내**였다(벽 옆 시작점, 복귀 목표 (1.12, 0.45)). 그 거리에서는 다가가거나 벗어나는 동작이 DirStop 영역(앞 0.33·옆 0.25 m)에 걸려 정지 → 진행 실패 → 대기 → 재시도가 반복된다. 외곽 BT 재시도 6회 뒤 실패로 끝나므로 충돌 위험은 아니고 "수 분 멈춘 뒤 실패" 문제다.
- 실기 대책(계획, V2 전): 출발점 저장·목표 수락 시 코스트맵으로 장애물까지 0.35 m 이상인지 확인하고 아니면 거부·경고. 공식 DirStop은 실기 B(벽까지 몸 옆 약 11 cm 통과 5/5)에서 검증된 값이라 바꾸지 않는다. 실기 확인은 사용자 승인 후.

## 출발점·목표 여유 확인 기능 (2026-11-25)

`tools/nav/goal_clearance.py`: 기준 **LiDAR에 보이는 장애물까지 0.40 m 이상**.
- 근거(sim): 교착 지점은 LiDAR가 보는 벽까지 0.33 m 이하((1.12, 0.45) 0.33, (1.00, 1.45) 약 0.27, 벽 옆 시작점 0.20), 정상 지점은 0.46 m 이상. (0.75, 1.10)·(1.00, 1.25)는 11 cm 상자까지 0.16~0.32 m였지만 정상 동작 — DirStop은 LiDAR(`scan`)만 쓰므로 LiDAR에 안 보이는 낮은 물체는 교착 원인이 아니다. 그래서 전체 코스트맵 lethal 거리로는 구분되지 않았다(`costmap_probe.py --clearance`로 확인).
- 원격 목표: 저장 지도(실기 지도는 LiDAR로 만든 것) 기준 `MapClearance`. 현재 위치를 출발점으로 저장: 현재 LiDAR 기준 `scan_clearance`(팔에 가린 뒤쪽 ±80° 제외).
- 한계: sim 월드 벽(깊이 스캔 메쉬)은 저장 지도보다 가까워 sim에서는 저장 지도 값이 0.47 m로 나왔다(실제 sim 벽 약 0.3 m). 실기에서는 지도와 LiDAR가 같은 출처라 이 차이가 작을 것으로 본다(추정). 이 기능은 V2에서 출발점 저장·음성 목표 수락에 연결한다(아직 미연결).

## 재발: return_to_start 첫 구간 "no valid path" (2026-12-08, 미해결)

- 증상: 대시보드(격리 시험 서버 → 실제 작업자 → 호스트) `return_to_start` 1회 `nav2_aborted`, 호스트 `session_repeat.sh 2 return_to_start` 1/2 실패(`Log/return_20261208`). 실패 회차는 출발 (1.30, 0.40)에서 7 cm 움직인 뒤 멈추고, planner가 (1.26, 0.47) → 왕복 지점 (1.00, 1.25)를 "no valid path found"로 약 70초 동안 계속 거부했다. AMCL 위치는 정상(시작 1.299, 0.397), Nav2 재기동 0.
- 같은 날 navigate_demo·경광등·밸브·통로·게이지 단일 임무와 점검 순회는 성공. 이 경로의 코드(gazebo_nav_trial 구간·Nav2 설정)는 11-23 이후 바뀌지 않았다.
- 원인 추정(미검증): 왕복 지점 (1.00, 1.25)는 LiDAR에 안 보이는 11 cm 상자까지 0.16~0.32 m(위 11-25 기록). 깊이 카메라가 그 상자를 어떻게 보느냐에 따라 전역 코스트맵 팽창이 목표를 덮을 수 있다. 확인하려면 실패 시점 전역 코스트맵(`costmap_probe.py`)을 떠야 한다.
- 후보 대책: 왕복 지점을 상자에서 더 먼 곳으로 옮기고 goal_clearance(전체 코스트맵 기준)로 확인. 별도 작업으로 둔다(체크리스트 8.14).

## 해결: 왕복 지점 이동 (2026-12-14)
- 원인(기하 계산으로 확정): 왕복 지점 (1.00, 1.25)는 `object_0`(중심 (1.21, 1.00), 33×22×11 cm) 모서리에서 약 0.15 m라, 로봇 외곽(앞뒤 ±0.19, 좌우 ±0.14 m)을 목표에 놓으면 상자와 겹친다. 상자는 LiDAR에 안 보이고 깊이 카메라에만 보여, 카메라가 상자를 전역 코스트맵에 그린 회차만 "no valid path"가 났다.
- 해결(사용자 결정 2026-12-14): 왕복 지점 → **(0.70, 1.40)**, yaw 90°(벽 0.50 m, 상자 0.48 m). `tools/mission/gazebo_nav_trial.py`.
- 확인: 호스트 `session_repeat.sh 10 return_to_start` **10/10 성공**, 97~115 s, Nav2 재기동 0(`Log/return_wp_20261214`).
