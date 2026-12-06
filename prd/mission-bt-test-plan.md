# TEST_PLAN: 임무 BT — 점검 순회 (`prd/mission-bt.md`)

| Parent Task | 필요 레벨 | 통과 기준 |
|---|---|---|
| B1 패키지·인터페이스·CI | L0 | `jetrover_mission` 빌드, `InspectStation.action` 생성, CI build/test 목록 반영, 기존 패키지 빌드 깨짐 0 |
| B2 BT 노드(C++) | L0 | 가짜 액션 서버 상대로 Navigate·Inspect 노드 성공/실패/시간 초과/취소(halt 시 목표 취소 확인) 각 1건 이상 gtest |
| B3 트리·실행기 | L0 | 시나리오 시험: 전 지점 성공, 한 지점 주행 실패 → 재시도 1회 후 실패 기록·다음 지점, 판정 unknown 기록, stdin cancel → 즉시 종료·목표 취소, `/mission/abort` → 즉시 정지. 출력 `MISSION_RESULT` 형식 검증 |
| B4 Python 점검 액션 서버 | L0 + L5-sim | 단위: 판정 결과 → 액션 결과 변환, 취소. Gazebo: 단일 지점(게이지 정상) 액션 호출 1회 판정 일치 |
| B5 순회 지점 등록·모형 배치 | L5-sim | 순회 지점 3~4곳 `goal_clearance` 통과 + 월드 낮은 물체 겹침 없음, 지점별 정지 로봇 판정 정답(I5 방식) |
| B6 관리 세션 `inspect_tour` | L5-sim | 호스트 직접 실행 3회 연속 성공(판정 오판 0), 주행 불가 지점 시나리오 1회(실패 기록 후 계속), 취소 1회·비상 중단 1회 즉시 정지 |
| B7 대시보드·기억 | L5-sim | 대시보드에서 `inspect_tour` 생성 → 단계 표시 → 지점별 결과·기억 저장 1회, 기존 단일 지점 임무 회귀 1회씩 |
