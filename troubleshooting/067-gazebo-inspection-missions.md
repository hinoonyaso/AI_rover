# 067 — Gazebo 설비 점검 임무(대시보드 끝단) 실패 원인들 (2026-12-03~04)

- 상태: **해결(2026-12-06)**, 기동 간헐 문제(#5)는 원인 확인·수정, 반복 재검증 중
- 관련: `prd/equipment-inspection.md` I7, `tools/mission/gazebo_managed_session.py`, `tools/mission/station_observer.py`, `tools/mission/test_dashboard_auto_gazebo.py`, `src/jetrover_perception/config/inspection_stations.yaml`

## 증상과 원인 (발견 순서)
1. **경광등 포함 모든 점검 임무가 주행에서 실패** — `nav2_aborted`(2.3~8 s) 또는 Nav2 기동 실패("Failed to bring up all requested nodes", 목표 거부). 점검 임무만 쓰던 MPPI 설정 `nav2_params_sim_inspect.yaml`(10-11)이 이후 설정(깊이 지우기 `depth_clear`, `failure_tolerance` 등)을 갖고 있지 않았다. 일반 주행(`navigate_demo`, `sim_tol05`)은 성공.
   → 점검 임무 전부 **검증된 주행 설정 + 도착 5 cm·3°**(`station_nav_params`). 판정기가 ±5 cm·±5°를 견딘다(I6).
2. **목표 16 cm 앞에서 제자리 회전만 하며 정지(시간 초과)** — DWB의 자체 "목표 근처" 거리 `FollowPath.xy_goal_tolerance` 0.18 m가 도착 판정(5 cm)보다 커서 회전만 허용("RotateToGoal/Nonrotation command near goal", "No valid trajectories")하는 교착. 11-23의 3 cm 시도 실패도 같은 원인으로 보인다.
   → `FollowPath.xy_goal_tolerance` 0.04(도착 판정 안쪽).
3. **안전통로 3/3 `nav2_aborted`(error 208 = 경로 없음)** — 통로 지점 (1.0, 0.75)이 월드의 낮은 상자 `obstacle_0`(1.21, 1.00, 28×25×10 cm)와 로봇 외곽이 겹침. 정지 시험(I5·I6)에서는 로봇이 상자 모서리에 걸쳐 앞이 들린 채(카메라 기준 바닥이 −9 cm) 시험됐다.
   → 통로 지점 (0.75, 0.70), 다각형 x 0.60~0.90 y 1.20~1.55로 이동 후 I5 3/3, I6 16/16 재확인.
4. **게이지·밸브 영역 이탈(확인 불가)** — 도착 오차로 대상이 등록 영역 밖. → 게이지 영역 확대 [150,50,340,260], 도착 방향 허용 5° → 3°. 합성 평가용 눈금판·밸브를 영역 크기와 무관한 고정 크기로(영역을 넓히면 그림이 커져 평가가 왜곡됐다).
5. **경광등 1/3 기동 실패** — Nav2 수명주기 기동 중 AMCL TF 대기 시간 초과로 planner가 활성화되지 않아 목표 거부(`simulated goal not accepted`). 간헐, 이번 변경과 무관(기존 문제).

## 남은 것 (조사 중)
- 대시보드 경로에서 **이상(abnormal) 시나리오의 게이지·밸브가 간헐적으로 확인 불가**. 진단 덤프(`JETINSPECT_INSPECTION_DEBUG_DIR`, 시뮬레이션 전용): 로봇 자세는 정확(예: (0.971, 1.386, 1.587))한데 **카메라가 다른 곳을 본다** — 게이지가 영상 오른쪽 끝(중심 x≈548, 정상 319), 밸브가 영상 위쪽(y≈105, 정상 180). 팔(카메라) 자세가 홈이 아닌 것으로 보인다(추정). 호스트 직접 실행 3/3은 정상. 관절값을 덤프에 추가해 재시험 중.

- **2026-12-04 07:00 이후 호스트 Gazebo가 아예 기동하지 않음**(`gazebo_start_timeout`, 토픽 0개). 원인: 06:56 unattended-upgrade가 NVIDIA 사용자 라이브러리를 580.178 → 580.196으로 올렸는데 커널 모듈은 580.178 그대로 — `nvidia-smi`: "Failed to initialize NVML: Driver/library version mismatch". 카메라 센서 렌더링이 안 되어 컨트롤러가 뜨지 않는다. **호스트 재부팅 필요(사용자)**. 위의 카메라 방향 문제(00:45~01:30)는 이 업데이트 전이라 별개다.
  재발 방지 후보(사용자 결정): 호스트에서 NVIDIA 패키지 자동 업데이트 제외(`/etc/apt/apt.conf.d/50unattended-upgrades`의 `Package-Blacklist`).

## 해결 (2026-12-06, 호스트 재부팅 후)
- 재부팅으로 NVIDIA 불일치 해소 → Gazebo 정상. 이상 시나리오 게이지는 재부팅 후 2/2 정상 — 재부팅 전 "카메라가 다른 곳을 봄"은 GPU 문제와 관련된 것으로 추정(관절값 덤프로 팔은 정확히 홈 확인).
- 밸브 닫힘 확인 불가: 팔은 홈, 로봇이 약 6 cm 멀리 서 밸브가 영상 위(y≈120)에 보여 세워진 레버가 영역 위로 나감 → 밸브 영역 [160, 30, 320, 235].
- 게이지 확인 불가 1회: 멀리 서서 눈금판 반지름 약 63 px < 최소 반지름(영역의 25 % = 65 px) → 최소 반지름 0.15, 게이지 영역 [150, 20, 340, 290].
- 대시보드 끝단 최종: 게이지 정상 2·이상 2, 밸브 정상 2·이상 4, 통로 정상 2·이상 1, 경광등 3 — 모두 시나리오와 일치, 오판 0. 남은 실패는 #5와 같은 기동 간헐 문제(목표 거부 2, Gazebo 시작 시간 초과 1).

## 확인·재발 방지
- 판정 결과는 한 번도 틀리지 않았다(정상 모형 → 정상, 이상 모형 → 이상). 실패는 모두 "확인 불가"나 주행 실패로 끝났다 — 판정 불가를 정상으로 기록하지 않는 설계가 동작.
- 점검 지점을 정할 때 `tools/nav/goal_clearance.py`뿐 아니라 월드의 낮은 물체(LiDAR에 안 보임)와 로봇 외곽 겹침도 확인한다.
- 진단: `JETINSPECT_INSPECTION_DEBUG_DIR=/tmp/x`(작업자 환경 → 호스트 세션)로 확인 불가 때 마지막 영상·TF 자세·팔 관절을 남긴다.

## #5 기동 간헐 문제 — 원인: Fast DDS 서비스 응답 유실 (2026-12-06)
- 측정: `tools/sim/session_repeat.sh 10 navigate_demo`(호스트, 관리 세션 그대로) 기준선 **9/10**. 실패 1회 `gazebo_start_timeout`.
- 처음 가설(AMCL 초기 자세가 늦어 Nav2 활성화가 경합)은 **폐기** — 로그상 Gazebo·컨트롤러는 정상, **map_server가 "Configuring"을 끝냈는데**
  `failed to send response to /map_server/change_state (timeout): client will not receive response`가 찍혔고, localization lifecycle
  관리자는 응답을 영원히 기다렸다(amcl 구성 단계로 넘어가지 않음 → 100 s 뒤 세션 시간 초과).
- 수정판 반복 중 다른 자리에서 같은 현상: `/controller_manager/list_hardware_components` 응답 유실 → 시험 실행기 "cannot verify simulated hardware"(30 s).
- 원인(추정, 근거: 두 경우 모두 같은 rmw 경고, 서비스 탐색 직후 첫 호출): Fast DDS에서 클라이언트의 응답 수신 쪽이 아직 연결(match)되지 않은
  상태로 요청이 처리되면 서버가 응답을 보내지 못하고 버린다. `wait_for_service`는 요청 쪽 연결만 확인한다.
- 수정:
  1. `gazebo_managed_session.py`: localization이 실행 40 s 안에 활성화되지 않으면 Nav2를 한 번 다시 띄운다(정상은 약 1 s).
  2. `gazebo_nav_trial.py`: 서비스 호출(하드웨어 목록·`use_sim_time` 조회)을 4 s × 최대 3회 재시도.
- 2026-12-07 점검 순회 3회 중 1회: 첫 실행 amcl 응답 유실 → 재실행 → 이번엔 **controller_server** 응답 유실로 navigation이 활성화 안 됨
  (세션은 localization만 기다려 진행 → BT 준비 확인 `nav2_action_unavailable`). 한 세션에 2번 날 만큼 잦다(약 40세션 중 6번).
  → 세션이 **localization·navigation 두 관리자 모두** 활성화를 기다리고(정상 1 s·6 s), 40 s 안에 안 되면 **최대 2번** 다시 띄움.
  재실행 뒤에는 마지막 재실행 표시 이후 줄만 본다(이전 실행의 활성 줄 무시, 단위시험).
- 근본 대책 후보(사용자 결정 필요): 호스트 Gazebo 세션만 Cyclone DDS로(`sudo apt install ros-jazzy-rmw-cyclonedds-cpp`, 세션은 ssh 표준 출력으로만
  대시보드와 연결되므로 내부 RMW를 바꿔도 된다. 단 여러 도구의 Fast DDS 전제 확인 코드를 바꿔야 함).
- 남은 위험: BT의 액션 목표 요청 응답이 유실되면 그 지점은 주행 시간 초과 → 1회 재시도로 흡수된다(점검 액션은 실패로 기록).

- 2026-12-20 `sim_avoid_run.sh`(Fast DDS 그대로, 시험 전용) FetchObject 시험에서 하루 3번(`fetch_f5b_navfail`, `fetch_f6d_navfail`,
  `fetch_f6f_abort_navfail`): lifecycle_manager가 `Failed to bring up all requested nodes. Aborting bringup.`을 낸 뒤에도 준비 확인이
  `ros2 lifecycle get` 5 s 시간 초과를 40번 반복해 최대 약 19분 기다렸다(11분째에 수동 종료).
  → 로그에 `Aborting bringup`이 나오면 바로 재시작하고, 실패한 시도의 로그는 `av_nav_attemptN.log`로 남긴다.

### Cyclone DDS 비교 (2026-12-08~09, 호스트)
- 사용자가 호스트에 `ros-jazzy-rmw-cyclonedds-cpp` 2.2.4를 설치했다. `gazebo_nav_trial.require_simulation`은 Cyclone을 **LOCALHOST 검색 + 설정 파일 없음** 조건에서만 허용하도록 바꿨다(단위시험). `session_repeat.sh`에는 `DDS=cyclone` 옵션과 회차별 재기동·응답 유실 집계를 추가했다.
- 실제 사용 확인: 세션 진행 중 `/proc/<pid>/maps`를 봤다. Nav2 전 노드(container 아님, 개별 프로세스), ros_gz 브리지, EKF, Gazebo(ruby), 파이썬 도구가 모두 `librmw_cyclonedds_cpp`를 쓰고 Fast DDS는 0개였다.
- 결과(navigate_demo):

  | DDS | 회차 | 성공 | Nav2 재기동 | 응답 유실 | 평균 소요 |
  |---|---|---|---|---|---|
  | Fast DDS | 10 | 10 | 0 | 0 | 59 s |
  | Cyclone | 24 | 23 | 0 | 0 | 49 s |

  - Cyclone 실패 1회는 planner의 "no valid path"(목표 (1.00, 1.45))였다. 통신이 아니라 065 끝의 경로 계획 간헐 실패와 같은 종류다.
  - 같은 날 Fast DDS 쪽에서는 return_to_start 2회 중 1회에 응답 유실 1건(list_hardware_components, 재시도로 흡수)이 있었다.
- 판단: 이번 Fast DDS 10회에서는 유실이 재현되지 않아(기존 약 6/40) 이 표본만으로 "Cyclone이 유실을 없앤다"고 확정할 수는 없다. Cyclone은 24회 동안 유실·재기동이 0이었고 기동이 약 10 s 빨랐다. 대시보드 작업자(`gazebo_worker.remote_command`)의 기본값은 아직 Fast DDS다. 바꿀지는 사용자가 결정한다.
- 교훈(도구): `ssh host 'cd X && cmd > f 2>&1 < /dev/null & echo started'`는 `cd && cmd` 전체가 백그라운드 서브셸이 된다. 그 서브셸이 ssh 표준 출력을 쥐고 있어 ssh가 명령이 끝날 때까지 돌아오지 않는다. `cd X; cmd … &`처럼 `;`로 나눈다.
- **2026-12-09 전환(사용자 결정)**: 대시보드 작업자(`gazebo_worker.remote_command`), `session_repeat.sh` 기본값, `tour_interrupt.py`, `gazebo_return_pause_trial.py`를 Cyclone(LOCALHOST)으로 바꿨다. `check_stack_fixture`·`fake_nav_adapter`는 두 RMW를 모두 허용한다. Fast DDS 진단 도구(`diagnose_nav2_restarts`, `dds_trial_initialpose`)는 그대로 둔다. Nav2 재기동·서비스 재시도 안전망은 유지한다. Jetson 로컬 경로(`_launch`, 옛 방식)와 실기 로봇은 Fast DDS 그대로다.
  - 전환 후 확인(재시작한 대시보드와 같은 백엔드의 시험 서버 → 실제 작업자 → 호스트): 점검 순회 normal 3/3(판정 4/4씩, 211~233 s), navigate_demo·경광등·게이지 3.268·밸브 열림·통로 정상·return_to_start 모두 성공.
  - 되돌리기: `remote_command`의 RMW 줄을 Fast DDS + `fastdds-loopback.xml`로 되돌리고 대시보드를 재시작한다.
