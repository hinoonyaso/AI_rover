# PRD: 진단·모니터링 `/diagnostics` (체크리스트 27)

- 작성 2026-12-16. 상태: **사용자 결정 반영** — 새 패키지 `jetrover_diagnostics`.
- 신뢰 수준: 계획.

## 목표
로봇 상태를 표준 `diagnostic_msgs/DiagnosticArray`(`/diagnostics`, 1 Hz)로 한곳에 모은다. 대시보드가 이를 받아 경고를 보여 주고 이벤트로 남긴다.

## 범위
1. 노드 `system_diagnostics.py`(새 패키지 `jetrover_diagnostics`, ament_cmake + Python 스크립트). 항목마다 OK/WARN/ERROR/STALE을 낸다.
   - **센서 주기**: IMU `/imu/data_raw`(기준 50 Hz), LiDAR `/scan`(약 14 Hz), 카메라 color/depth(약 24 Hz), `/detections`(있을 때). 기대값의 70 % 미만은 WARN, 3 s 동안 수신이 없으면 ERROR.
   - **배터리** `/battery_state`: 10.5 V 미만 WARN, 10.0 V 미만 ERROR(AGENTS 안전 규칙 10 V). 10 s 수신 없으면 STALE.
   - **Jetson 자원**: CPU(`/proc/stat`), RAM·스왑(`/proc/meminfo`), GPU 부하(`/sys/devices/platform/*gpu*/load`), 온도(`/sys/class/thermal`). EMC는 tegrastats가 필요해 선택 항목으로 둔다. RAM 가용 < 500 MiB 또는 온도 ≥ 85 °C면 WARN.
   - **Nav2 상태**: lifecycle 노드(`bt_navigator`, `controller_server`, `planner_server` 등)의 `get_state` 결과. Nav2가 없으면 STALE(오류 아님).
   - 기준값은 파라미터 YAML(`config/diagnostics.yaml`)로 둔다.
2. 대시보드 연결:
   - ROS 모니터가 `/diagnostics`를 구독한다.
   - 상태 변화(OK→WARN/ERROR, 복구)를 `robot_events`에 저장한다.
   - 화면에 항목별 상태와 마지막 변화 시각을 표시한다.
   - 임무 상태는 대시보드가 가진 임무 기록에서 함께 표시한다(ROS 토픽 아님).
3. 오류 알림: ERROR 진입 시 대시보드 이벤트와 화면 강조. 음성·외부 알림은 범위 밖이다.

## 비범위
- 로봇을 움직이거나 노드를 재시작하는 자동 조치(감시만 한다).
- 외부 알림(메일·메신저), `diagnostic_aggregator` 계층 구성.

## 제약
- 진단 노드는 읽기만 한다. 발행하는 것은 `/diagnostics` 하나다.
- 기존 대시보드 ROS 모니터의 수신율 계산은 그대로 둔다. 같은 값을 두 곳에서 다르게 보여 주지 않도록 화면 문구를 구분한다.
- 새 패키지는 `.github/workflows/ci.yml` 빌드·시험 목록에 추가한다.

## 완료 기준
`prd/diagnostics-test-plan.md`.
