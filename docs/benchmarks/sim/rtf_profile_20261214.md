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
