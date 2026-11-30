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
