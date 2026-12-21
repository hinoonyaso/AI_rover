# TEST_PLAN: 한 월드 점검 순회 → 물건 가져오기 → 복귀

| Parent Task | 필요 레벨 | 통과 기준 |
|---|---|---|
| W1 상자 월드 가져오기 단독 | L5-sim | 상자 월드 + lap2 지도에서 `fetch_trials.py` 1~3회. 태그 정렬, 집기, 놓기 오차 ≤ 10 cm. 점검 설정 Nav2로 되는지 확인 |
| W2 moveit 팔 모드에서 순회 | L5-sim | `arm_mode:=moveit` 세션에서 정상 순회 4지점 판정이 기존과 같다 |
| W3 계약·작업자·관리 세션·화면 | L0 | `inspect_and_fetch` 계약, 결과 검증(tour+fetch), 기억 기록, 단계 처리, Firefox 결과 카드. 기존 시험 회귀 없음 |
| W4 대시보드 끝단 1회 | L5-sim | `test_dashboard_auto_gazebo.py --kind inspect_and_fetch` 통과, 기억에 점검 4건 + 물체 1건 |
| W5 연속 5회 | L5-sim | 5회 기록, 실패는 원인별로 분류 |
