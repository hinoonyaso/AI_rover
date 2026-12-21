# TEST_PLAN: 운영 DB PostgreSQL 전환

| Parent Task | 필요 레벨 | 통과 기준 |
|---|---|---|
| P1 설정 분기·PostgreSQL 임무 관리자 | L0 | `test_mission_mysql.py`와 같은 시나리오를 PostgreSQL 시험 DB로 통과한다. 단일 소유 잠금 두 번째 획득은 거부된다. 기존 SQLite·MySQL 시험은 회귀 없음 |
| P2 대시보드 SQL·스키마·평가 스크립트 | L0 | 지표 보존 삭제(7일), 이벤트 기록, 상태 확인 쿼리가 두 DB에서 동작한다(격리 시험) |
| P3 이전 도구 | L0 | MySQL 시험 DB → PostgreSQL 시험 DB 복사. 행 수와 지문이 일치하고, 대상이 비어 있지 않으면 거부한다 |
| P4 백업 | L0 | `backup.sh`가 `JETINSPECT_DB`에 따라 `pg_dump`/`mysqldump` 파일을 만든다 |
| P5 운영 전환 | 운영(사용자 확인) | 전환 직전 MySQL 덤프 → 이전 → 표 11개 일치 → 서비스 변경·재시작 → 대시보드 지표·이벤트·지난 임무 확인 → 모의 임무 1건 저장. 되돌리기 절차 문서화 |
