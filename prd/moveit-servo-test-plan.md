# TEST_PLAN: MoveIt Servo와 시각 서보 (Gazebo)

PRD `prd/moveit-servo.md`. 모든 시험은 호스트 Gazebo(`world:=room_lap2_objects.sdf arm_mode:=moveit`, 팔 시험 자리 x 0.45 y 0.75 yaw 90°). 실기 팔은 움직이지 않는다.

| Parent task | 레벨 | 통과 기준 |
|---|---|---|
| S1 설치·설정·launch | L0 + L5-sim | `colcon build`·lint 통과. Servo 노드가 Gazebo 팔 상태를 받아 0 명령에서 관절이 움직이지 않음(10 s 동안 관절 변화 < 0.005 rad) |
| S2 축 제한(5축 x·y·z·pitch) | L5-sim | 각 축 단독 명령 3 s(0.03 m/s, 0.2 rad/s)에서 명령 축 이동이 기대값의 70~130 %, 다른 위치 축 이탈 ≤ 1 cm(축당 3회). 후보 방식별 비교 표. **2026-12-09 보정(사용자 결정)**: 한 자세로 8방향 × 3 s가 관절 한계 안에서 불가 → 방향별 시작 자세(`servo_axis_trial.py --same-direction --start-joints`), z+ 0.025 m/s·숙임+ 0.1 rad/s(관절 속도 0.4 rad/s 상한) |
| S3 키보드 조작 노드 | L0 + L5-sim | 키→Twist 변환 단위시험. 키 놓은 뒤 끝점 속도 0까지 ≤ 0.5 s. 속도 상한 초과 명령 0. **2026-12-13 보정(사용자 결정)**: "정지" = 끝점 속도(숙임 키는 숙임 속도)가 명령의 10 % 미만(시뮬 시간). 평활 필터의 느린 꼬리(관절 0.01 rad/s까지 약 0.8 s)는 참고로만 기록 |
| S4 안전 동작 | L5-sim | 관절 한계 쪽 연속 명령 → 한계 여유에서 정지(한계 초과 0). 바닥 방향 연속 명령 → 충돌 전 정지(끝점 z ≥ 바닥 + 3 cm). 명령 끊김 → `incoming_command_timeout` 안에 정지. 작업 영역 밖 명령 차단 |
| S5 시각 서보 노드 | L0 + L5-sim | 제어 법칙·포화·도착 판정·검출 끊김 정지 단위시험. 큐브 3자리×3회 도착 오차 ≤ 2 cm(Gazebo 큐브 실제 위치 기준), 시간 제한 안 도착 ≥ 8/9. 검출 가림(큐브 치우기) → 0.5 s 안 정지 |
| S6 집기 연결 | L5-sim | 시각 서보 도착 → `pick_detected.py`의 내리기·닫기·들기·확인으로 1회 이상 성공 |

기록: `docs/benchmarks/sim/moveit_servo_<날짜>.md`(방식 비교 표, 각 시험 수치), 체크리스트 16, 문제는 troubleshooting.
