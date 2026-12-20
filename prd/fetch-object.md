# PRD: FetchObject 임무 — Gazebo (체크리스트 17)

- 상태: 초안 2026-12-20. 범위는 사용자 결정 2026-12-20(`prd/offline-remaining-plan-20261220.md` 결정 1)에 따름
- TEST PLAN: `prd/fetch-object-test-plan.md`
- 관련 문서:
  - `prd/mission-bt.md`: 점검 순회 BT. 노드·실행기·관리 세션을 재사용한다.
  - `prd/apriltag-alignment.md`: 태그 정렬.
  - 체크리스트 15 집기: `tools/manipulation/pick_detected.py`

## 목표
대시보드에서 "물건 가져오기" 임무를 만들면 Gazebo 로봇이 차례로 다음을 끝까지 해낸다.
1. 작업대(태그 표시)로 간다.
2. 태그로 정렬한다.
3. 작업대 앞 바닥의 **지정 색 큐브**를 카메라로 찾는다.
4. 큐브를 집고, 제대로 집었는지 확인한다.
5. 사용자 지점으로 가서 큐브를 **내려놓는다**.

새 집기 알고리즘은 만들지 않는다. 이미 sim에서 검증한 도구를 BT 노드로 묶는다.

## 사용자 결정 (2026-12-20)
- 범위: 색 큐브 → 사용자 지점에 내려놓기. Gazebo에서만 한다.

## 설계
- **트리** `trees/fetch_object.xml`(점검 순회와 같은 실행기 `mission_bt_runner`, `--tree` 선택):
  ```
  ReactiveSequence(Inverter(AbortRequested),
    Sequence(CheckRobotReady,
             Retry(nav_attempts, Timeout(NavigateToStation desk)),
             Timeout(AlignToTag desk),
             Retry(pick_attempts, Sequence(DetectObject colour → {target}, PickObject {target}, VerifyGrasp colour)),
             Retry(nav_attempts, Timeout(NavigateToStation user)),
             PlaceObject))
  ```
  - 점검 순회와 다르게 **한 단계라도 실패하면 임무가 실패**한다. 실패 단계와 사유는 `MISSION_RESULT`에 담는다.
  - 집기를 다시 시도할 때마다 DetectObject부터 다시 한다. 집기에 실패하면 큐브가 밀려 위치가 바뀔 수 있기 때문이다.
- **인터페이스** (`jetrover_interfaces`):
  - `AlignToTag.action`
    - goal: `place`
    - result: `success`, `reason`(TAG_NOT_SEEN·NAV_FAILED·APPROACH_FAILED·NOT_CONVERGED 등 `tag_align.py` 코드 그대로), `residual_json`
    - feedback: `stage`
  - `FetchSkill.action`
    - goal: `skill`(detect·pick·verify·place), `colour`, `target`(PointStamped, pick에서 사용), `params_json`
    - result: `success`, `reason`, `target`(detect 결과), `result_json`
    - feedback: `stage`
- **BT 노드** (C++, 기존 `RosActionNode` 템플릿):
  - `AlignToTag`
  - `DetectObject`, `PickObject`, `VerifyGrasp`, `PlaceObject`: 모두 `FetchSkill`을 쓰고 skill 값만 다르다.
  - 노드마다 `on_stage("fetch_<단계>")`를 출력한다. C단계(BT 현재 노드 표시)에서 이 값을 쓴다.
- **Python 액션 서버** (`tools/mission/fetch_action_servers.py` 한 파일에 두 액션, 2026-12-20 구현 시 합침):
  - `align_action_server.py`
    - `tag_align.py`의 정렬 함수를 불러 쓴다. 필요하면 함수로 분리하되 동작은 바꾸지 않는다.
    - 대략 접근(Nav2)은 BT가 이미 했으므로 정렬 단계만 실행한다(`--skip-nav`에 해당).
  - `fetch_skill_server.py`
    - `pick_detected.py`의 단계를 함수로 나눠 재사용한다.
      - detect: 관찰 자세 → `cubes/<색>` 중앙값
      - pick: IK → MoveIt → 닫기 → 들기
      - verify: 관찰 자세로 바닥을 다시 봐서 큐브가 남아 있으면 실패. sim에서는 부착 상태도 확인한다.
      - place: 앞 바닥에 내려놓기 → 열기 → 관찰 자세
    - `pick_detected.py`의 CLI 동작은 그대로 둔다(기존 sim 시험 유지).
- **지점** (`fetch_places.yaml`, 지도 좌표):
  - `desk`: 태그 앞 접근점
  - `user`: 내려놓을 지점. 경로에 낮은 물체가 없고 `goal_clearance.py` 여유를 통과하는 곳으로 정한다.
- **월드**: 큐브(object_1~3)가 있는 `room_lap2_objects.sdf`를 쓰고 지도는 `room1_slam_20261215`를 쓴다.
  - 태그 모형은 `apriltag_fixture.spawn`으로 실행 중에 놓는다.
  - 빨강 큐브는 작업대 앞, 로봇 팔이 닿는 자리에 놓는다.
  - Nav2와 MoveIt을 함께 띄운다: `arm_mode:=moveit`, `grasp_attach`.
- **대시보드**:
  - 임무 종류 `fetch_object`(Gazebo 모드)를 추가하고 색(빨강·초록·파랑)을 고른다.
  - 결과에는 단계별 성공 여부, 실패 단계·사유, 내려놓은 큐브의 실제 위치(Gazebo 정답)와 사용자 지점 사이 거리를 담는다.
  - `mission_contract`·관리 세션·기억 저장(`robot_memory`, 물체 위치)에 연결한다.

## 비범위
- 실기 실행. 실기 집기 재교시가 먼저 필요하다(체크리스트 15).
- 작업대 **위**(높이 있는 면)에서 집기. 지금 검증된 것은 바닥 집기뿐이다. 작업대는 태그로 표시한 자리와 그 앞 바닥이다.
- 큐브가 아닌 물체, YOLO 기반 집기, 사람 인식으로 사용자 위치 찾기.
- 음성 명령으로 시작하기. 기존 음성 → 임무 연결은 나중에 한다.

## 제약
- Gazebo는 호스트 전용이다(도메인 31, 루프백).
- `jetrover_interfaces`를 바꾸면 의존 패키지를 다시 빌드해야 한다(호스트·Jetson 모두).
- 기존 sim 도구(`pick_detected.py`, `tag_align.py`, `tag_align_trials.py`)의 CLI 동작을 깨지 않는다.

## 완료 기준
- L0:
  - BT 시나리오 시험: 가짜 액션 서버로 성공, 단계별 실패, 집기 재시도, 비상 중단을 확인한다.
  - 스킬 서버 순수 함수 단위 시험.
  - CI 통과.
- L5-sim:
  - Gazebo 끝단 5회 중 4회 이상 성공. 성공은 큐브가 사용자 지점 내려놓기 위치에서 10 cm 이내에 놓인 것이다.
  - 임무 도중 취소 1회, 비상 중단 1회에서 각각 즉시 정지한다.
- 대시보드: `fetch_object` 생성 → 단계 표시 → 결과·기억 저장을 1회 확인한다.

## 위험
- Nav2와 MoveIt을 한 sim에서 같이 띄운 적은 거의 없다. 메모리와 RTF가 떨어질 수 있다. → 먼저 같이 기동되는지와 RTF부터 잰다.
- 태그 정렬 뒤 큐브가 팔이 닿는 범위 밖에 있을 수 있다. → 큐브 배치를 정렬 정차점 기준으로 계산한다.
  - 태그 정차점 standoff는 0.40 m이고, 큐브는 로봇 앞 0.22~0.28 m에 둔다.
- 내려놓기 정확도는 Nav2 정차 오차(수 cm)에 좌우된다. 10 cm 기준은 이 오차를 감안해 정했다.
