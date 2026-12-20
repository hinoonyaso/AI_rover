# TEST PLAN: FetchObject 임무 — Gazebo (`prd/fetch-object.md`)

| 단계 | 레벨 | 시험 | 통과 기준 |
|---|---|---|---|
| F1 인터페이스·트리 | L0 | `colcon build`. `test_fetch_object.cpp`(gtest): 가짜 액션 서버로 전체 성공, 단계별 실패(정렬·검출·집기·확인·내려놓기), 집기 재시도, 비상 중단 | 모두 통과. 실패 단계·사유가 `MISSION_RESULT`에 들어감. 중단 시 진행 중인 목표가 취소됨 |
| F2 스킬 서버 | L0 | 순수 함수(배치 계산, 결과 JSON, 사유 코드) 단위 시험 | 통과. `pick_detected.py`의 기존 CLI 시험 결과가 바뀌지 않음 |
| F3 같이 기동 | L5-sim | `room_lap2_objects` + Nav2 + MoveIt + 태그 + 큐브를 함께 기동 | Nav2 활성, move_group 준비, RTF 기록, 태그·큐브 검출 1회 |
| F4 단계별 | L5-sim | 각 액션을 하나씩 호출: 정렬 → 검출 → 집기 → 확인 → 이동 → 내려놓기 | 단계별 1회 성공 |
| F5 끝단 반복 | L5-sim | `fetch_object` 5회, 빨강 큐브 | 4/5 이상. 내려놓은 큐브가 목표에서 10 cm 이내. 실패는 단계·원인별로 분류 |
| F6 취소·중단 | L5-sim | 집기 도중 대시보드 취소 1회, `/mission/abort` 1회 | 2초 안에 팔·바퀴 명령 정지. 임무 상태 canceled / aborted |
| F7 대시보드 | L5-sim | 브라우저 시험 서버 + Firefox: 임무 생성 → 단계 표시 → 결과. 실제 Gazebo 1회 | 화면에 단계와 결과가 보이고 기억(물체 위치)에 저장됨 |
