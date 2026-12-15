# 071 Gazebo 집기: 든 큐브가 옮기는 중 떨어짐 (우회: sim 부착)

## 증상 (2026-12-14)
- 호스트 Gazebo `pick_detected.py`가 대부분 "lift check: cube still on the floor"로 실패한다(종합 약 4/23, `docs/benchmarks/sim/pick_detected_20261214.md`). 10-18에는 6/6이었다.
- gz 궤적상 큐브는 들리기 시작하지만 팔보다 늦게 따라오고(최고 0.09~0.16 m), "다시 보기" 이동 시작 약 4 s 안에 떨어진다.

## 원인 (추정)
- 닫힘 0.3과 0.15 모두에서 r_joint가 명령값까지 간다. 큐브가 손가락을 멈추지 못한다.
- mimic 손가락 5개는 gz_ros2_control이 위치로 맞추므로(공식 gripper_mimic 예제 방식, xacro 주석) 큐브에 파고든다. 그러면 쥐는 힘이 접촉 침투 해소에 맡겨져 약하고 들쭉날쭉하다.
- **폐기**:
  - 손목 yaw 정렬 오류: FK로 닫힘 축 90°를 확인했다.
  - 도구 회귀: 10-18 코드(c7f825d)도 1/3이었다.
  - 닫힘 목표가 덜 조여서라는 가설: 0.15에서 0/7이었다.
- 10-18과 무엇이 달라졌는지는 확인하지 못했다. 호스트 gz/ros2_control 패키지는 10-14 이후 그대로다.

## 해결 / 우회
- 우회(사용자 결정 2026-12-14): DetachableJoint 부착을 넣었다. `sim.launch.py grasp_attach:=true`, `pick_detected.py --attach`(gz 정답으로 큐브가 손가락 사이일 때만), `sim_pickdet.sh` ATTACH=1 기본. 결과 7/7(`docs/benchmarks/sim/pick_detected_20261214.md`).
- 손가락 물리(쥐는 힘)는 고치지 않았다. 손가락이 큐브에 파고드는 원인 자체는 미해결이다.
- 함정: 플러그인은 시작하면서 큐브를 붙인다. 기동 직후 detach를 보내지 않으면 로봇이 큐브 세 개에 묶여 기운다.

## 재발 방지
- 맨손가락 동작을 보려면 `ATTACH=0`. 집기 실패는 "들기 단계 PASS"만 보지 말고 gz 큐브 궤적(`TRACE=1 tools/sim/sim_pickdet.sh`)으로 어느 단계에서 놓치는지 확인한다.

## 부착 음성 시험 (2026-12-14)
- 2.5~4 cm 어긋나게 5회 집었다. 다섯 번 모두 닫기 전 IK 또는 계획 단계에서 FAIL이었다. 부착은 0회였다(`docs/benchmarks/sim/pick_detected_20261214.md`).
- "닫았는데 사이에 없음" 상황의 거부는 아직 직접 재현하지 않았다.

## 맨손가락 물리 A/B (2026-12-15, ATTACH=0, 각 5회)
호스트 `Log/grasp_ab_20261215`, `Log/grasp_mu_20261215`. 큐브 (0.33, 1.02), 로봇 팔 시험 자리.

| 변형 | 집기 성공 |
|---|---|
| 기본(effort 2, mu 기본) | 0/5 |
| DART bullet 충돌 검출(world 사본) | 0/5 — 팔이 "above cube"에서 90 s 시간 초과(오차 0.08~0.12 rad), 다른 문제 |
| gripper effort 0.5 | 1/5 |
| 손가락·큐브 mu 2 (`finger_mu:=2` + 큐브 surface) | 0/5 |
| 손가락·큐브 mu 5 | 0/5 |
| mu 5 + effort 0.5 | 0/5 |

- 궤적(base1): 닫기 후 큐브가 실제로 13 cm까지 들렸다가 약 35 s 동안 수평으로 3 cm 미끄러지며 떨어졌다. 즉 처음에는 잡힌다.
- 닫힘 r_joint는 매번 명령 0.30보다 큰 0.308~0.310이었다. 큐브에 막혀 멈추지 않고 끝까지 닫혔다.
- 마찰 5가 SDF로 변환된 손가락 collision 6개에 실제로 들어간 것을 확인했다(`gz sdf -p`). 따라서 마찰 부족은 **폐기**.
- **추정**: 손가락은 mimic 관절이고, gz_ros2_control이 r_joint를 따라 위치를 직접 맞춘다. 그래서 큐브를 힘으로 쥐는 게 아니라 위치로 파고든다. 접촉이 관통 보정에만 의존해 서서히 빠져나간다.
- 고치려면 손가락 구조를 바꿔야 한다(mimic 대신 각 손가락 독립 effort 제어, 또는 단순 박스 충돌체). 실기 URDF와 다른 sim 전용 변경이라 범위가 크다. DetachableJoint 우회를 유지한다.
- `finger_mu` launch 인자(기본 0 = 기존 그대로)와 `SIMARGS`/`WORLD`(`sim_pickdet.sh`)는 시험용으로 남겼다.
