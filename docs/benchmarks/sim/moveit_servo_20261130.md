# MoveIt Servo 축별 시험 S2 (2026-11-30, 호스트 Gazebo)

PRD `prd/moveit-servo.md`, 시험 계획 S2. 원자료 `moveit_servo_s2_20261130.jsonl`. 실행:
`TRIAL_CMD="python3 tools/manipulation/servo_axis_trial.py --axis x --speed 0.03 --repeat 4 --start-joints 0 -0.4 1.3 1.2 0" bash tools/sim/servo_trial_run.sh`

구성: `servo.launch.py` = MoveIt Servo(관절 조그 입력) + `servo_cartesian_bridge.py`(손끝 x·y·z·숙임 → 4×4 야코비안 감쇠 최소제곱 → joint1~4 속도). Servo의 twist 입력은 5축 팔에서 불가(troubleshooting/066).
시작 자세 joint2 −0.4, joint3 1.3, joint4 1.2(손끝 0.19, 0, 0.24 m, 숙임 30°, 관절 한계 여유 0.37 rad) — 홈 자세는 joint3 1.663으로 한계에 붙어 있어 되돌아오는 방향이 멈춘다. 명령 3 s(시뮬 시간), 회차마다 방향 반대.

## 결과 (마지막 실행, 컨트롤러 수정 후)

| 축 | 명령 | 이동/명령 | 다른 축 이탈 | 정지까지 | 비고 |
|---|---|---|---|---|---|
| x | ±0.03 m/s | 0.71~0.73 | 1.0~5.1 mm | 0.4~0.5 s | |
| y | ±0.03 m/s | 0.72~0.74 | 3.1~3.5 mm | 0.4~0.5 s | |
| z | ±0.03 m/s | **0.51~0.62** | 0~2.2 mm | 0.1~0.5 s | 1회차 joint4 한계(코드 6) |
| 숙임 | ±0.2 rad/s | **0.50~0.68** | 5.0~7.2 mm | ~0.1 s | 1회차 한계(코드 6) |

판정: 이탈 ≤ 1 cm **16/16 통과**, 정지 ≤ 0.5 s 통과, 이동 비율 70~130 %는 x·y만 통과(z·숙임 미달). **S2 미완** — 명령보다 일관되게 덜 움직이는 원인(시뮬/벽 시계 처리, Servo 평활·지연 등 추정) 확인 필요.

## 이 결과에 오기까지 고친 것 (troubleshooting/066)
1. 호스트 `pick_ik` 미설치 → "No IK solver"로 0 이동(설치).
2. Servo twist 입력: 특이점 계산 6축 가정 → 항상 비상정지 → 자체 변환 + 관절 조그로 설계 변경(사용자 결정).
3. 홈 자세 손가락-카메라 받침 6.5 mm → 자기 충돌 근접 0.01 → 0.005.
4. 관절 한계 여유 0.1이면 홈(joint3 1.663)이 이미 한계 → 0.03.
5. 시작 자세를 Servo 관절 조그 P 제어로 옮기면 크게 지나침(joint3 −1.56) → 컨트롤러에 궤적 한 점.
6. **Gazebo `arm_controller`가 마지막 점 속도 ≠ 0인 Servo 궤적을 전부 거부** → 명령이 끝난 뒤에야 움직임(이전 실행: 0 이동 회차, 이탈 1.2~2.6 cm) → `allow_nonzero_velocity_at_trajectory_end: true`.
