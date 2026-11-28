# PRD: MoveIt Servo와 시각 서보 (Gazebo)

작성: 2026-11-28. 상태: **승인(2026-11-28 사용자 결정 3개 반영)**. 체크리스트 16번. 시험 계획 `prd/moveit-servo-test-plan.md`.

## 목표
팔 끝을 **Cartesian 속도 명령**으로 실시간 움직이고(MoveIt Servo), 그 위에 **카메라로 본 색 큐브를 향해 다가가는 시각 서보 루프**를 만든다. 지금 팔은 목표 관절각·목표 자세를 계획해 한 번에 움직이는 방식(MoveIt `move_group`, `pick_detected.py`)뿐이라, 움직이는 동안 목표를 고쳐 갈 수 없다.

## 결정 사항 (2026-11-28 사용자)
1. **Gazebo 먼저.** 호스트 Gazebo(`arm_mode:=moveit`)에서 완성한다. 실기는 별도 PRD로 나중에(아래 "실기로 가려면").
2. **입력 둘 다, 순서대로.** 1단계 키보드 Cartesian 조작(속도 제어 확인) → 2단계 색 큐브 시각 서보 루프.
3. **제어 축: 위치 x·y·z + 숙임(pitch).** 팔이 5축(joint1 회전, joint2~4 숙임 평면, joint5 손목 돌림)이라 6방향을 따로 제어할 수 없다. 좌우 방향(yaw)은 joint1이 위치 이동에 따라 맞춰지고, 손목 돌림(roll)은 명령하지 않는다.

## 범위
1. **설치·설정**: `ros-jazzy-moveit-servo`(호스트, sudo는 사용자), `jetrover_manipulation`에 Servo 설정(`config/servo.yaml`)과 launch(`servo.launch.py`). 출력은 Gazebo의 기존 `arm_controller`(JointTrajectoryController, 실기 브리지와 같은 이름)로.
2. **축 제한**: 5축 팔에서 x·y·z·pitch 명령이 서로 싸우지 않게 하는 방법을 정해 구현(아래 "설계 위험" 1). 
3. **키보드 조작 노드**: 키 입력 → `TwistStamped`(planning frame 또는 끝점 frame 선택), 놓으면 0, 속도 상한.
4. **시각 서보 노드**: `cube_detector.py`의 `cubes/<색>`(PointStamped) → 끝점이 큐브 위 목표 오프셋(기본 0.12 m 위)으로 가도록 비례 제어 → `TwistStamped`. 속도 포화, 도착 판정(오차 1 cm 이내 연속 N회), **검출 끊기면 즉시 0 명령**, 시간 제한.
5. **안전**: Servo의 관절 한계 여유·특이점 감속/정지·충돌 검사(자기 충돌 + 바닥) 켜기, 명령 timeout 시 정지, 끝점 작업 영역 상자(벗어나는 방향 명령 차단).
6. **기록·문서**: 시험 도구, 결과(`docs/benchmarks/sim/`), README, 체크리스트, troubleshooting.

## 비범위
- **실기 팔 Servo**(다음 PRD). 대화형 조이스틱, 그리퍼 자동 닫기(집기는 기존 `pick_detected.py`가 맡고, 시각 서보는 "집기 직전 자세까지 다가가기"만).
- 이미지 기반 서보(IBVS: 픽셀 오차 → 속도). 이번에는 위치 기반(PBVS: 큐브 3D 위치 → 끝점 속도). 큐브 검출이 이미 3D 위치를 낸다.
- 손목 돌림(roll) 정렬, 6D 자세 제어, 움직이는 목표 추적.

## 설계 위험 (구현 첫 단계에서 확인)
1. **5축 + 6D Servo**: Jazzy의 새 `moveit_servo`는 야코비안 의사역행렬로 6D 명령을 관절 속도로 바꾼다. roll·yaw를 0으로 둔 x·y 명령은 최소제곱 타협으로 위치가 틀어질 수 있다. 후보: (a) Servo 설정의 축 제한 기능이 있으면 사용, (b) 명령을 끝점 frame에서 주고 y 이동은 joint1 회전과 맞는 yaw를 함께 계산해 넣기, (c) Servo 대신 자체 4D 야코비안(행 선택) 루프. 실제 동작을 재서 고른다.
2. **Gazebo 실시간 비율**(호스트 RTF 약 0.45): Servo 주기는 sim 시간 기준(`use_sim_time`), 지연 여유(`max_expected_latency`)를 크게.
3. **카메라가 팔 끝에 있음(eye-in-hand)**: 움직이는 동안 TF·검출 지연으로 큐브 위치가 흔들린다. 검출 지연 상한과 저역 통과로 다룬다. 시야 밖으로 나가면 정지.

## 제약
- AGENTS.md 안전 규칙: 이번 범위는 Gazebo만이라 실기 팔은 움직이지 않는다. 실기 팔 명령 경로(`base_node arm/*`)는 바꾸지 않는다.
- Gazebo는 호스트 PC 전용(`~/AI_rover`, AGENTS.md). 호스트 복제본은 같은 커밋으로 pull·빌드한다.
- 개발 순서: MoveIt2 단계 안의 항목(체크리스트 16)이며 YOLO(보류)에 의존하지 않는다(색 큐브 검출 사용).

## 실기로 가려면 (다음 PRD에서 다룰 것)
실기 팔은 관절을 0.3 s마다 읽고(`arm_poll_hz` 20, 서보 6개 순환) 한 명령을 2 s에 걸쳐 움직이며(`arm_move_duration_s`), 한 번에 0.35 rad 이상은 거부한다. 실시간 서보에는 짧은 이동 시간 스트리밍 명령 경로, 관절 읽기 주기, 명령 지연 측정, 사람 입회 L3 시험이 필요하다.

## 완료 기준
- 키보드: x·y·z·pitch 각 방향 명령에 끝점이 그 방향으로 움직이고 다른 축 이탈이 작다(수치는 시험 계획). 키를 놓으면 0.5 s 안에 정지. 관절 한계·특이점·충돌 접근 시 감속/정지하고 Gazebo에서 팔이 무언가를 치지 않는다.
- 시각 서보: 큐브 3자리 × 3회에서 끝점이 목표(큐브 위 0.12 m) 오차 ≤ 2 cm에 도착하고 정지, 검출을 가리면 즉시 정지. 기존 `pick_detected.py`의 집기 단계로 이어 붙여 1회 이상 집기 성공.
- 단위시험(L0), Gazebo 시험(L5-sim) 결과 기록.
