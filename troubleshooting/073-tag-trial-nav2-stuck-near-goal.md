# 073 태그 정렬 sim 시험 출발점 5·10회의 Nav2 접근 시간 초과 — 해결(2026-12-20)

## 증상
- 2026-12-20 태그 정렬 sim 시험 A·B·C 세 번 모두 같은 회차(seed 16의 5·10회)가 `NAV_FAILED timeout`(약 6분)으로 끝났다.
- 정렬 단계까지 간 회차는 전부 기준 안이었다(docs/benchmarks/sim/apriltag_align_20261220.md).

## 원인 (확정)
### 10회 — 시험 도구가 벽과 겹치는 출발점을 골랐다
- 출발점 (0.925, 0.299, 74°)에서 로봇 발자국(FootprintStop ±0.20×±0.15 m)을 돌려 보면, 지도상 벽 모서리 (0.77, 0.14)가 로봇 기준 (−0.196, +0.105)에 들어온다. 발자국 **안**이다.
- 그래서 collision_monitor가 출발 직후 "Robot to stop due to FootprintStop polygon"을 낸 뒤 6분 동안 한 번도 풀지 않았다.
- Nav2 로그는 "Failed to make progress"만 반복했다.
- Nav2 결함이 아니다.

### 5회 — 목표 바로 옆에서 RotationShim이 로봇을 돌려 상자 옆에 갇혔다
- `--only 5 --repeat 3` 재현에서 2/3이 실패했다(`Log/tag_t5_repro`, 0.5 s 위치 기록).
- 실패 회차의 위치 기록:
  - 약 25 s에 목표 접근점 (1.029, 1.285, 88.8°) 옆 (0.92, 1.32)에 방향 74°로 도착한다.
  - 약 47 s에는 방향이 −33°다. 목표의 반대쪽으로 약 107° 돌았다.
  - 이후 6분 동안 그 자세로 멈춰 있었다.
- Nav2 회복 동작(spin)은 없었다. 로봇을 돌린 것은 컨트롤러다.
  - RotationShim은 2초마다 갱신되는 경로의 방향(목표 쪽 약 −17°)과 로봇 방향 차이가 `angular_dist_threshold` 1.65 rad(약 95°)를 넘으면 제자리에서 돌린다.
  - 해제 여유 0.2 rad까지 도니, 최종 방향 −30°·−41°와 맞는다.
- 그 자리는 상자 obstacle_0 모서리 (1.07, 1.125)에서 약 0.2 m다. 제자리 회전 반경은 0.25 m다.
  - 그래서 목표 방향으로 돌아갈 수 없었다(DWB "RotateToGoal/Nonrotation", "Hits Obstacle 0.00").
- **대조 실험** (`Log/tag_t5_shim30`): 설정 사본에서 `angular_dist_threshold`만 3.0 rad로 올렸다(운영 설정은 그대로). Nav2 접근 3/3 성공, 정렬 오차 최대 0.87 cm·0.51°였다. → 원인 확정.

### 함께 본 것 (원인 아님)
- AMCL "Failed to transform initial pose in time (extrapolation into the future)"는 30번 발행 중 29번 났다. 성공 회차에서도 나므로 원인이 아니다.
  - Nav2 AMCL은 변환에 실패하면 항등 변환으로 그 자세를 그대로 적용한다.

## 해결 / 우회
- 10회: `tools/sim/tag_align_trials.py`가 출발점 발자국 + 3 cm가 지도 장애물과 겹치면 다시 뽑는다(`tools/sim/start_clearance.py`, 단위 시험 5개).
  - seed 16의 1~9회 출발점·접근점은 그대로 재현된다.
  - 도구에 `--only`·`--repeat`(같은 회차 반복)와 실패 회차 위치 기록도 넣었다.
- 5회: 2026-12-20 사용자 결정으로 (a)를 적용했다 — `tag_places.yaml` workstation 접근점 y 1.30 → 1.43(상자 모서리 여유 0.19 → 약 0.31 m).
  - 재시험(호스트, lap2_room_box, AMCL): 출발점 5회만 3번 반복 3/3(최대 1.07 cm), 전체 10회 10/10(최대 1.08 cm·0.40°, 38~56 s). **해결.**
  - 검토했던 후보:
  - (a) 태그 장소 `workstation`의 접근점을 상자에서 멀리 옮긴다(`tag_places.yaml`, 값은 sim 작업대 기준).
  - (b) Nav2 RotationShim `angular_dist_threshold`를 올린다. 코너에서 몸을 돌리는 2026-10-09 요구와 충돌할 수 있다.
  - (c) 태그 접근 목표에만 shim 없는 컨트롤러를 쓰는 BT를 둔다.
  - FetchObject sim 배치(`tools/sim/fetch_sim_places.yaml`)는 처음부터 여유 있는 자리를 골랐다.
- 3.0 rad 대조 1회의 NOT_CONVERGED는 별개 문제다. 태그 잔차 1.19 cm로 1 cm 기준을 넘었지만 실제 오차는 0.87 cm였다. 태그 측정 잡음이 정밀 접근 기준(1 cm)에 가까운 것으로 보인다(추정).

## 확인·재발 방지
- 무작위 출발점·목표를 쓰는 sim 시험은 발자국-지도 겹침을 검사한다.
- 같은 회차가 반복해서 실패하면 그 회차만 위치 기록과 함께 재현한다(`--only N --repeat 3`).
