# 진단(/diagnostics)·임무 rosbag 검증 — 2026-12-16

PRD: `prd/diagnostics.md`, `prd/mission-rosbag.md` (시험 계획은 각 `-test-plan.md`).

## 진단 (체크리스트 27)

| 항목 | 결과 | 신뢰 |
|---|---|---|
| D1 단위시험 | `test_system_diagnostics.py` 11개 통과 | 확정 |
| D2 실제 센서 (base 센서 모드 + 카메라) | IMU 48.8 Hz, 배터리 12.52 V, 카메라 21.6 Hz OK. 카메라 끄면 4.0 s 뒤 ERROR, 켜면 약 7 s 뒤 OK. 흔들림 없음 | 확정 |
| D2 LiDAR | 드라이버가 스캔 모드에 들어간 뒤 /scan이 안 나와 감시기가 3회 재시작 후 포기(troubleshooting/062). 진단은 ERROR로 맞게 표시 | 미확인 |
| D3 Nav2 (호스트 sim) | 전부 active 뒤 OK(기동 49.7 s), 종료 후 STALE. sim LiDAR·카메라는 RTF 때문에 WARN | 확정(sim) |
| D4 대시보드 | 이름별 병합(EKF·controller_manager·lifecycle manager도 /diagnostics를 냄), `jetrover/` 항목만 이벤트. 격리 monitor(domain 185)·렌더 시험 통과 | 배포 대기 |

수정 이력: 영상 구독은 역직렬화 부하로 수신율이 낮아 camera_info로 측정, 첫 창 워밍업, WARN 히스테리시스 0.1,
Node 속성과 충돌하던 `self.clients` → `nav2_clients`.

## 임무 rosbag (체크리스트 28)

| 항목 | 결과 |
|---|---|
| R1 성공 (navigate_demo, 호스트 sim) | bag 24 s, 메시지 5,086개, 토픽 11개, metadata 있음, 정상 종료 |
| R1 취소 | bag 4.3 s, 441개, metadata 있음 |
| R1 지점 실패 포함 순회 (inspect_tour unreachable) | 293 s, 61,550개, metadata 있음. blocked_t는 지점 실패로 기록되고 임무는 succeeded — 임무 전체 failed 경우는 미재현(bag 종료는 결과와 무관한 finally) |
| R2 스냅샷 (domain 185, 가짜 IMU) | 트리거 이전 68.5 s, 이후 31.7 s, 중복 0 → 통과. 실제 주행 데이터율에서 64 MiB 캐시가 몇 초인지는 추정 |
| R3 보존 | 14일·20 GB, 여유 10 GB 하한, 단위시험 6개 |
| R4 화면 | 임무 상세에 경로 표시(크기는 bag이 호스트에 있어 미표시) |

bag 위치: 호스트 `~/AI_rover/Log/mission_bags/<시각>_<kind>` (MCAP). DB에는 `mission_recordings`에 `호스트:경로`만 저장.
끄기: `JETINSPECT_MISSION_BAG=0`.
