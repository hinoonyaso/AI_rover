# PRD: 운영 DB를 MySQL에서 PostgreSQL로 전환

체크리스트 21 "(최종 단계) PostgreSQL로 마이그레이션". 2026-12-22 사용자 결정: **데이터를 옮기고 MySQL은 보관**한다.

## 목표
- 대시보드가 쓰는 운영 DB를 사설 MySQL(`jetinspect-mysql.service`)에서 시스템 PostgreSQL 16(`jetinspect` DB)으로 바꾼다.
  - 바뀌는 것: 운영 데이터(ops_store), 임무, 기억, 녹화 경로, 시스템 지표, 이벤트.
- 기존 MySQL 데이터를 빠짐없이 옮긴다.
- 문제가 생기면 설정 한 줄로 MySQL로 되돌릴 수 있게 둔다.

## 범위
- `JETINSPECT_DB` 설정(`mysql`|`postgresql`, 기본은 전환 후 `postgresql`)으로 대시보드 백엔드의 DB를 고른다.
  - 고르는 대상: SQLAlchemy 엔진 URL, 임무 관리자 클래스, 예외 종류.
- `mission_postgres.py`: `MySQLMissionManager`와 같은 동작을 PostgreSQL로 구현한다.
  - 단일 소유 잠금은 `GET_LOCK` 대신 `pg_try_advisory_lock`으로 한다.
  - DDL은 PostgreSQL 문법(BIGSERIAL, DOUBLE PRECISION, `ON CONFLICT DO NOTHING`)으로 쓴다.
- 대시보드 원시 SQL 중 MySQL 전용 구문을 방언별로 나눈다(`NOW() - INTERVAL 7 DAY` 등).
- 스키마 준비(`init_db.py`)를 PostgreSQL에도 적용한다.
- 이전 도구 `tools/ops/migrate_mysql_to_postgres.py`:
  - 표마다 행을 그대로 복사한다(id 보존, 시퀀스 재설정).
  - 표마다 행 수와 내용 지문을 대조한다.
  - 이미 데이터가 있는 표에는 쓰지 않는다.
- 백업 `backup.sh`: PostgreSQL은 `pg_dump`로 백업한다. MySQL 분기도 남긴다.
- 서비스: 대시보드가 MySQL 대신 PostgreSQL 준비를 기다리게 한다.
  - 사용자 서비스는 시스템 서비스에 `After=`로 걸 수 없으므로 `ExecStartPre`에서 `pg_isready`로 기다린다.
  - MySQL 서비스는 멈추고 disable하지만 데이터 폴더(`mysql-data`)와 전환 직전 덤프는 남긴다.
- 평가 스크립트(`evaluate_generation_stability.py`)의 DB 상태 확인도 설정을 따르게 한다.

## 비범위
- MySQL 데이터·바이너리 삭제(보관 결정).
- PostgreSQL 튜닝, 원격 접속, 복제.
- Qdrant(벡터 DB)와 pgvector 통합.

## 제약
- PostgreSQL은 apt 시스템 서비스다(2026-12-22 사용자 설치). 접속은 로컬 유닉스 소켓 peer 인증(사용자 sang)만 쓰고, 비밀번호와 네트워크 접속은 만들지 않는다.
- 운영 DB 이름 `jetinspect`는 sang 소유로 만든다. 만드는 데 sudo가 필요하므로 사용자에게 요청한다: `sudo -u postgres createdb -O sang jetinspect`.
- 전환 중 대시보드가 멈추는 시간(서비스 재시작)은 사용자 확인 후 진행한다.
- 시험은 운영 DB가 아닌 시험 DB(`jetinspect_pgtest`)에서 한다.

## 완료 기준
- 임무, ops_store, 기억, 라우트 시험이 PostgreSQL과 MySQL 양쪽에서 통과한다.
- 이전 도구가 11개 표의 행 수와 지문을 모두 일치로 보고한다.
- 전환 후 운영 대시보드에서 다음을 확인한다:
  - 지표와 이벤트가 새로 쌓인다.
  - 지난 임무와 경보가 그대로 보인다.
  - 모의 임무 1건이 생성부터 완료까지 저장된다.
- `backup.sh`가 PostgreSQL 덤프를 만든다.
- `JETINSPECT_DB=mysql`로 되돌리는 절차를 문서에 남긴다(MySQL 서비스를 다시 켜는 것 포함).
