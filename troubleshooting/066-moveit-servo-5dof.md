# 066 — MoveIt Servo가 5축 팔에서 움직이지 않음 (2026-11-30, Gazebo)

- 상태: **원인 확인**. 2번(근접 감속)은 설정으로 해결, 1번(Cartesian 모드)은 MoveIt 구조상 불가 → 우회 설계 필요(체크리스트 16 S2)
- 관련: `prd/moveit-servo.md`, `src/jetrover_manipulation/config/servo.yaml`, `tools/manipulation/servo_axis_trial.py`, `tools/sim/servo_trial_run.sh`

## 증상
호스트 Gazebo(`arm_mode:=moveit`, 팔 시험 자리)에서 `servo.launch.py` + Cartesian(twist) 명령: x·y·z·숙임 각 3회 모두 끝점 이동 0. 정지 중에도 상태 코드 4(충돌 근접 감속).
그 전 단계로, 호스트에 `pick_ik`가 없으면 "No IK solver for planning group arm"으로 움직이지 않는다(설치로 해결, `setup/ENVIRONMENT_SETUP.md`).

## 원인 1 — Cartesian 모드: 특이점 계산이 6축을 가정
- Servo 로그 "Very close to a singularity, emergency stop" 2,936회. 특이점 임계값을 10⁶·10⁷로 올려도 똑같이 정지(959회).
- URDF로 직접 계산한 홈 자세 야코비안(6×5) 조건수는 **22.6**(정지 기준 30 미만) → 실제 특이점이 아니다.
- Jazzy `moveit_servo` `utils/common.cpp`의 `velocityScalingFactorForSingularity`는 차원을 **명령 벡터 크기(6)**로 잡고 `singularValues()(dims - 1)`, `matrixU().col(dims - 1)`을 읽는다. 5축 팔의 thin SVD는 특이값이 5개라 **범위 밖 읽기**(정의되지 않은 동작) → 항상 비정상 조건수. 6축 미만 팔을 위한 설정(축 제외 등)은 없다(소스 확인, jazzy 브랜치).
- → **이 팔에서는 Servo의 twist 입력을 쓸 수 없다.** 관절 조그(JointJog) 입력은 이 계산을 타지 않는다.

## 원인 2 — 홈 자세에서 자기 충돌 근접(코드 4)
- Servo는 `getCollisionEnvUnpadded()->checkSelfCollision`(SRDF ACM) 거리로 감속한다: 기준 거리에서 1, 0 mm에서 0.001(지수).
- 진단(MoveIt C++ `distanceSelf`, 같은 환경·ACM): 홈 자세 최소 거리 **6.5 mm, `r_link`(그리퍼 손가락) ↔ `camera_connect_link`(카메라 받침)**. 다음 10~18 mm: link3↔servo_link2, link2↔back_shell_green_link. 둘 다 손목에 붙어 팔을 움직여도 거리가 그대로라 모든 명령이 감속됐다.
- `move_group`의 `/check_state_validity`는 접촉 0(유효)이고, LinkPadding도 자기 충돌 검사에는 적용되지 않아(20 cm 패딩에도 접촉 0) 이 방법으로는 근접 쌍을 찾을 수 없었다.

## 해결·우회
- `self_collision_proximity_threshold` 0.01 → **0.005**(충돌 검사는 켠 채). 관절 조그 joint2 +0.1 rad/s × 3 s → **0.257 rad 이동**(86 %), 상태 "No warnings", 컨트롤러로 궤적 212~225개.
- Cartesian 4축(x·y·z·숙임)은 **자체 변환(4행 야코비안 → 관절 속도) → Servo 관절 조그 입력**으로 바꾼다(관절 한계·충돌·평활·timeout은 Servo가 계속 맡음). PRD 설계 위험 1의 후보 (c) 변형.

## 확인·재발 방지
- 5축 미만 팔에 Servo를 쓸 때는 twist 입력을 쓰지 않는다. 근접 기준은 홈 자세 최소 자기 거리보다 작게(지금 6.5 mm).
- 그리퍼를 더 닫거나 joint5를 돌리면 손가락-카메라 받침 거리가 바뀐다 — 실제 접근은 5 mm 기준과 충돌 검사가 막는다.

## 추가 (같은 날): Gazebo 궤적 컨트롤러가 Servo 궤적을 거부
- 증상: 변환 노드로 움직이기 시작했지만 약 4회 중 1회는 측정 구간에 0 이동이고 그 뒤에 움직였다(숙임 2회차 −2.5° 후 다음 회차 시작 전 −22°). 이탈 1.2~2.6 cm.
- 원인: 명령·Servo 출력·관절값 타임라인 — Servo가 50 Hz로 궤적을 보내는 2.3 s 동안 관절 변화 0, 명령이 끝나자 0.5 s 안에 최종값으로 이동. Gazebo 로그 "Velocity of last trajectory point of joint joint2 is not zero" — JointTrajectoryController 기본값이 끝점 속도 ≠ 0 궤적을 거부.
- 해결: `jetrover_gazebo/config/sim_controllers.yaml` `arm_controller`에 `allow_nonzero_velocity_at_trajectory_end: true`. 이후 16회 모두 이동, 거부 0, 이탈 ≤ 7.2 mm(`docs/benchmarks/sim/moveit_servo_20261130.md`). 실기 팔 경로(trajectory_bridge → base_node)는 이 컨트롤러를 쓰지 않는다.
- 남음: 이동이 명령의 50~74 %(원인 미확인).

## 추가 (2026-12-09): z·숙임 미달 원인 = 관절 한계 정지
- `tools/manipulation/servo_timeline.py`(명령·관절 조그·Servo 궤적·관절값 동시 기록): Gazebo는 Servo 출력을 거의 그대로 따라감. z·숙임의 손실은 Servo 상태 코드 6(관절 위치 한계 — 모든 관절 정지)에서 나옴. 한계 ±1.70, 여유 0.03 → 1.67.
- 한 자세로 8방향 × 3 s를 한계 없이 내는 자세는 격자 탐색으로 없음(z+·숙임+는 관절 속도 0.4 rad/s에도 걸림) → 방향별 시작 자세(사용자 결정), z+ 0.025 m/s·숙임+ 0.1 rad/s.
- 한 회차가 시작 자세에 못 가고 홈에 머문 채 시작해 joint4 한계에 걸림 → `servo_axis_trial.py`가 시작 자세 도달(최대 오차 < 0.03 rad, 3번 시도)을 확인하고 못 가면 중단.
- 결과: 한계 정지 0/24, 이탈·정지 기준 24/24, 이동 비율 22/24(숙임 2회 0.69). 남은 고른 ~25 % 부족은 시작 지연으로 **추정**, 미확인(`docs/benchmarks/sim/moveit_servo_20261209.md`).
- (같은 날 이어서) 25 % 부족 원인 확인: moveit_servo jazzy는 새 점의 시각을 `현재 + max_expected_latency`로 찍고, 궤적 시작 시각을 창의 가장 오래된 점으로 잡는다 → 반영 지연 = `max_expected_latency`(0.2 s). 0.1로 바꾸면 S2 비율이 x+ 0.89~0.92, 숙임− 0.84~0.87. S3 키보드 정지(관절 0.01 rad/s)는 0.9 → 0.8 s로만 줄어, 나머지는 Butterworth 평활 꼬리로 **추정**. `servo.yaml` 반영은 사용자 결정 대기(`docs/benchmarks/sim/moveit_servo_20261209.md` 추가 2).
