# TEST_PLAN: 진단·모니터링

| Parent Task | 레벨 | 통과 기준 |
|---|---|---|
| D1 진단 노드(센서·배터리·Jetson·Nav2) | L0 | 단위시험: 주기 판정(정상·느림·끊김), 배터리 문턱, `/proc`·`/sys` 파서(고정 텍스트), 상태 집계. `colcon test` 통과 |
| D2 실제 센서 확인 | L2 (센서만, 로봇 정지) | 카메라·LiDAR·base 센서 모드에서 각 항목 OK. 센서 하나를 끄면 stale_s(3 s) + 발행 주기(1 s) 안에 ERROR, 다시 켜면 OK (12-16 기준 명확화) |
| D3 Nav2 상태 | L5-sim | Gazebo에서 Nav2 활성 시 OK, Nav2 종료 시 STALE |
| D4 대시보드 연결 | L0 + 격리 서버 | 가짜 `/diagnostics`로 상태 변화 이벤트 저장·화면 표시. 백엔드 시험 통과. 운영 서비스 재시작은 사용자 확인 후 |
