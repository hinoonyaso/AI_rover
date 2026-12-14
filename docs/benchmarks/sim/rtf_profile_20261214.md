# 호스트 Gazebo 실시간 비율(RTF) 병목 측정 (2026-12-14, 체크리스트 8.15 7.2)

시뮬레이션 환경 측정이며 로봇과 무관하다. 측정 중이던 시험: 9.4a `sim_avoid_run.sh`(D11/D12, `nav2_params_sim_tol05.yaml`, 정밀 BT, 정답 위치), 월드 `room_lap2_objects.sdf`.

## 호스트
Intel i7-8750H(12 스레드), 15.8 GB, GTX 1050. 데스크톱(GNOME)과 Chrome이 함께 떠 있다.

## 측정 (`top -c` 10 s 평균, `nvidia-smi`, `ros2 topic hz /clock`)
| 항목 | 값 |
|---|---|
| 전체 CPU | user 69 %·sys 13 %·idle 16~27 %, load average 19~25 |
| GPU | 7~21 %, 263 MiB |
| `/clock` | 벽시계 약 **260 Hz**(물리 간격 `max_step_size` 0.001 s → RTF 약 0.26) |
| `gz sim` | **150~165 %** |
| `sparse_point_cloud.py` | 51 % |
| `depth_float_to_mm.py` | 50 % |
| `precise_approach.py` | 45 % |
| `gt_localization.py` | 42 % |
| `cmd_vel_to_stamped.py` | **41 %**(입력이 없을 때도) |
| `arm_hold.py` | **38 %**(입력이 없을 때도) |
| Nav2 서버(planner·controller·bt_navigator·lifecycle 등 약 10개) | 각 15~29 % |
| `parameter_bridge` | 28 % |
| Chrome 렌더러 / gnome-shell | 35 % / 31 % |

## 해석
- **GPU는 병목이 아니다**(최대 21 %). 깊이·색 카메라 렌더링보다 CPU가 먼저 찬다.
- 하는 일이 거의 없는 노드(`cmd_vel_to_stamped`, `arm_hold`, lifecycle_manager)까지 각각 30~40 %를 쓴다. sim 시간을 쓰는 모든 노드가 `/clock`을 초당 약 260번 받기 때문으로 **추정**한다(노드 약 20개 × 260 Hz). 노드를 하나씩 끄며 비교하지는 않았다.
- 물리 1 ms 간격이라 RTF 1.0이면 `/clock`이 1 kHz가 된다. 노드 부하가 RTF에 비례해 늘어나 RTF를 다시 끌어내리는 구조다.

## 개선 후보 (적용 안 함, 결정 필요)
1. `/clock` 브리지 발행을 줄이기(예: 100 Hz로 솎는 중계). 노드 시간 해상도가 10 ms가 된다 — Nav2 제어 20 Hz에는 충분하지만, Servo(50 Hz)·시험 도구의 시각 측정이 거칠어진다.
2. `max_step_size` 0.001 → 0.002. 물리 계산과 `/clock` 모두 절반. 메카넘 마찰·그리퍼 접촉 동작이 바뀔 수 있어 S2/S4·집기 재검증이 필요하다.
3. 파이썬 깊이 노드(`sparse_point_cloud`, `depth_float_to_mm`)를 C++/컴포넌트로 옮기거나 처리 주기 낮추기.
4. 시험 중 Chrome·데스크톱 부하 줄이기(약 0.6 코어).

## A/B 시험 (2026-12-14, 사용자 결정 "지금 A/B 시험")
- 조건: 호스트에서 차례로 돌렸다. tol05, S2·S4 왕복 ×3이다. `RTFLOG=1`로 `/world/jetrover_room/stats`의 real_time_factor를 10초마다 기록했다(발사 시간 포함). 원자료: 호스트 `~/AI_rover/Log/rtf_ab_20261214/{rtf_base,rtf_clk100,rtf_step2}`.
  - base: 기본값
  - clk100: `SIMARGS='clock_hz:=100'` (63f5b3f). 브리지는 `/clock_gz`로 내보내고, `clock_throttle.py`가 sim 시간 10 ms마다 `/clock`에 다시 낸다.
  - step2: 월드 사본에서 `max_step_size` 0.002만 바꿨다.

| 변형 | RTF 평균 / 중앙값 | 같은 12회 벽시계 | 성공 | 목표 오차 | 상자 간격 | S4 시간 s |
|---|---:|---:|---:|---:|---:|---:|
| base | 0.40 / 0.41 | 735 s | 12/12 | 1.8 cm | 5.1~7.0 cm | 18.3 / 18.5±2.5 |
| clk100 | 0.54 / 0.53 | 534 s (−27 %) | 12/12 | 1.7~1.8 cm | 4.9~6.3 cm | 18.8 / 18.2 |
| step2 | 0.68 / 0.76 | 486 s (−34 %) | 12/12 | 1.7~1.8 cm | 5.8~6.6 cm | 18.8 / 19.0±2.0 |

- **확정(sim, 각 3회)**:
  - 두 변형 모두 RTF를 올렸다. clk100은 약 1.3배, step2는 약 1.7~1.8배다.
  - 주행 지표(성공, 오차, 간격, 시간)는 base와 차이가 없다.
  - 이것은 `/clock` 수신 부하 추정을 뒷받침하지만 노드별 대조는 아니다.
- **주의**:
  - step2는 물리 간격 자체를 바꾼다. 그리퍼 접촉, 집기(15·16번), 동적 장애물 시나리오는 재검증하지 않았다.
  - clk100은 노드 시간 해상도를 10 ms로 만든다. Servo(50 Hz)와 시험 도구의 시각 측정은 확인하지 않았다.
  - 두 변형을 함께 쓰는 조합은 시험하지 않았다.
- **반영(2026-12-14, 사용자 결정 "clock 100 Hz만 반영")**: `sim.launch.py`의 `clock_hz` 기본값을 0에서 100으로 바꿨다. 예전 동작은 `clock_hz:=0`으로 돌아간다. 물리 2 ms는 반영하지 않았다(월드 step 0.001 유지).
