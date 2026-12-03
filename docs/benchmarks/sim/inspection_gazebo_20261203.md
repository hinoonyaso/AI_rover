# 설비 점검 Gazebo 모형 확인 I5 (2026-12-03, 호스트)

PRD `prd/equipment-inspection.md`, 시험 계획 I5. 모형 `tools/mission/make_inspection_fixture.py`(도형만, 질감 없음), 확인 `tools/mission/check_inspection_station.py`,
실행 `TRIAL_CMD="..." bash tools/sim/inspection_station_run.sh`(기본 월드 `lap2_room_box.sdf`, 로봇 정지·팔 홈). 원자료 `inspection_gazebo_i5_20261203.jsonl`,
영상 `inspection_gazebo_gauge_20261203.png`(3.2 bar), `inspection_gazebo_valve_20261203.png`(열림). **시뮬레이션 결과이며 실제 설비 성능이 아니다.**

각 경우 8프레임, 등록 파일(`inspection_stations.yaml`)의 영역·설정 그대로.

| 대상 | 설정 → 판정 |
|---|---|
| 게이지(로봇 1.0, 1.45, 90°) | 0.5 → 0.489 이상 · 2.37 → 2.363 정상 · 3.2 → 3.200 정상 · 6.0 → 5.993 이상 · 9.5 → 9.497 이상 (최대 오차 0.11 % 눈금) |
| 밸브(같은 자세) | 0° → open 0.0° 정상 · 45° → unknown(부분 열림) · 90° → closed 90.0° 이상 |
| 안전통로(로봇 1.0, 0.75, 90°) | 빈 통로 → CLEAR · 5 cm 상자 → BLOCKED (0.78, 1.37) 높이 0.05 · 10 cm 상자 → BLOCKED (0.74, 1.42) 높이 0.10 |

**11/11 정답.**

## 확인하면서 고친 것
- `ros2 run ros_gz_sim create`는 SDF 안의 모형 자세를 무시하고 원점에 놓는다 → `-x -y -z -R -P -Y`로 자세를 넘김(경광등 관리 세션은 `set_pose`로 같은 처리).
- 처음 스캔 방 월드(`room_lap2_objects.sdf`)에서 시험해 모형이 안 보이는데도 **밸브 판정기가 방 안의 빨간 물체를 손잡이로 보고 "open"** 이라고 했다 — 색만 쓰는 판정의 한계. 점검 지점 영역을 좁게 두고, 손잡이 주변(배관·몸체) 확인은 남은 과제(I6/실기 전).
- 게이지·밸브 영역을 실측(눈금판 중심 (319, 180) 반지름 74 px)으로 조정, 안전통로는 게이지 자세 앞이 0.5 m 벽이라 다른 자세(1.0, 0.75)로 옮김(카메라 바닥 시야 0.25~0.94 m, fx 362.5).
