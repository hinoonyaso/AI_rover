# PRD: 임무 BT — 점검 순회 (체크리스트 17)

- 상태: 초안 2026-12-06, 범위 결정은 사용자 답(2026-12-06 22시)으로 확정
- TEST PLAN: `prd/mission-bt-test-plan.md`
- 관련: `prd/mission-management.md`(대시보드 임무 관리), `prd/equipment-inspection.md`(판정기 I1~I7),
  `prd/semantic-map-memory.md`(장소·기억), `prd/navigation-bt.md`(Nav2 내부 BT — 이것과 별개)

## 목표
지금 대시보드 임무는 Python 순차 코드(`tools/mission/gazebo_nav_trial.py`)로 "한 지점 주행 → 한 번 판정"만 한다.
이를 **BehaviorTree.CPP 임무 트리**로 바꿔, 여러 점검 지점을 차례로 방문해 판정·기록하는 **점검 순회** 임무를
Gazebo에서 끝단까지 동작시킨다. 재시도·시간 초과·취소·비상 중단을 트리 구조로 표현해 이후 FetchObject 등
다른 임무가 같은 노드를 재사용하게 한다.

## 사용자 결정 (2026-12-06)
1. 첫 임무: **점검 순회**(경광등·게이지·밸브·통로). FetchObject는 이후.
2. 구현: **BehaviorTree.CPP(C++) 트리·제어 노드 + 기존 Python 판정기를 ROS 액션 서버로 감쌈**.
3. 대시보드: **임무 종류로 추가** — 호스트 관리 세션이 BT를 실행하고, 결과 형식·기억 저장은 기존 그대로.
4. 지점 실패: **기록하고 다음 지점**(주행 1회 재시도). 취소·비상 중단은 즉시 정지.

## 범위
- 새 패키지 `jetrover_mission`(ament_cmake, C++17, BehaviorTree.CPP 4.10 — 호스트·Jetson apt 설치 확인).
  - `mission_bt_runner`: XML 트리를 읽어 실행, 노드 등록, stdin 명령(`cancel`/`pause`/`resume` — 기존 세션 규약)
    처리, `/mission/abort`(std_msgs/Bool) 비상 중단, 진행·결과를 `MISSION_STAGE`/`MISSION_RESULT` 줄로 출력.
  - BT 노드: `NavigateToStation`(Nav2 `navigate_to_pose` 액션, 지점 자세는 등록 파일), `InspectStation`
    (아래 Python 액션), `RecordStationResult`/`RecordStationFailure`(블랙보드 결과 목록), `CheckRobotReady`
    (시뮬 시계·Nav2 활성·위치 추정), `AbortRequested` 조건.
  - 트리 `trees/inspection_tour.xml`: CheckRobotReady → 각 지점마다
    `Fallback(Sequence(Retry(2, Timeout(Navigate)), Timeout(Inspect), Record), RecordFailure)` → 요약.
    상위에 `ReactiveSequence(Inverter(AbortRequested), …)`로 비상 중단.
- 인터페이스: `jetrover_interfaces/action/InspectStation.action`(goal: station_id; result: state, reason,
  inspection_json; feedback: stage).
- Python 액션 서버 `inspection_action_server.py`: 기존 `station_observer.observe`(게이지·밸브·통로)와
  경광등 판정을 그대로 호출 — 판정 로직은 바꾸지 않는다.
- 순회용 점검 지점: 지금 단일 지점 임무는 모든 모형이 같은 자리(1.0, 1.77)에 있어 순회가 불가능하다 →
  **순회 전용 지점**을 등록(기존 지점의 로봇-모형 상대 배치를 그대로 옮긴 사본, 영상 영역 동일). 위치는
  `goal_clearance.py` + 월드의 낮은 물체 겹침(troubleshooting/067 교훈)을 확인해 정한다. 기존 단일 지점 임무는 그대로.
- 관리 세션·대시보드: 임무 종류 `inspect_tour`(시나리오: 지점별 정상/이상 조합 고정 프리셋 2~3개), 결과는
  지점별 `inspection` 목록 + 요약. `mission_contract`·`mission_simulator`·기억 저장(`robot_memory`)에 지점별로 기록.

## 비범위
- 실기 실행(L2 이상) — 이 PRD는 Gazebo까지. 실기는 별도 승인·안전 게이트 후.
- FetchObject·집기·AprilTag 노드(트리 골격도 이번엔 안 만듦 — 결정 1).
- 음성 명령으로 순회 시작(기존 음성 임무 연결은 이후), Groot2 실시간 모니터링(파일 로그만).
- 판정기 알고리즘 변경.

## 제약
- Gazebo는 호스트 전용(`~/AI_rover`), 격리 환경(도메인 31, 루프백 DDS) 규칙 그대로.
- 새 ROS 패키지 → `.github/workflows/ci.yml` build/test 목록·apt 의존성(`ros-jazzy-behaviortree-cpp`) 추가.
- `jetrover_interfaces`에 액션 추가 → 의존 패키지 재빌드.

## 완료 기준
- L0: BT 노드 단위시험(가짜 액션 서버로 성공·실패·시간 초과·취소), 트리 시나리오 시험(지점 실패 → 다음 지점,
  비상 중단 → 즉시 정지·Nav2 목표 취소), CI 통과.
- L5-sim: Gazebo 순회 3지점 이상 끝단 3회 성공(판정 오판 0), 지점 하나 주행 불가 시나리오에서 실패 기록 후
  다음 지점 계속, 순회 중 취소·비상 중단 각 1회 즉시 정지.
- 대시보드: `inspect_tour` 생성 → 진행 단계 표시 → 지점별 결과·기억 저장 1회.

## 위험
- 지점 사이 이동이 길어져 Nav2 기동·주행 간헐 실패(067 #5)가 순회 전체를 깨뜨릴 수 있음 → 계획 1번(기동 간헐 실패)을 먼저.
- BT.CPP `StatefulActionNode` + rclcpp 액션 클라이언트의 스레드 처리(트리 tick과 spin 분리).
