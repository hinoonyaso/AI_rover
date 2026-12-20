# Jetson 동시 부하 시험 — 2026-12-16

PRD `prd/jetson-stress.md`, 시험 계획 `prd/jetson-stress-test-plan.md`, 도구 `tools/diagnostics/stress_run.sh`(+`stress_summary.py`, `topic_rates.py`).
바퀴·팔 정지(L2): base `sensor_only`, Nav2 목표 없음, MoveIt `plan_only`. 상시 서비스(대시보드·MySQL·ros_monitor·whisper)와 개발용 VS Code 서버(약 2 GB)는 떠 있는 상태.

## 구성
base(sensor_only) · URDF TF · EKF · LiDAR 드라이버 · 카메라 · YOLO TensorRT FP16 · AprilTag 검출기 · 진단 노드 · Nav2(AMCL 위치 추정) · move_group.

## 결과

| 항목 | 전체 10분 | AprilTag 빼고 3분 | 기준 |
|---|---|---|---|
| 비정상 종료·자동 중단 | 0 | 0 | 0 |
| MemAvailable 최소 | 1,498 MiB | 1,738 MiB | ≥ 500 |
| 사용 RAM | 5,013~5,996 MiB / 7,485 | 4,813~5,807 | — |
| CPU(코어 평균) | 평균 53 %, 최대 100 % | 46 % | — |
| GPU(GR3D) | 평균 5 %, 최대 28 % | 6 % | — |
| Tj 최고 | 56.8 °C | 56.2 °C | < 85 |
| VDD_IN | 평균 8.48 W, 최대 10.14 W | 8.29 W | — |
| IMU | 49.6 Hz | 49.6 Hz | ≥ 45 |
| 카메라(camera_info) | 29.7 Hz | 29.7 Hz | ≥ 20 |
| **YOLO** | **11.3 fps(최저 9.1)** | **13.1 fps** | ≥ 15 → **미달** |
| LiDAR /scan | 0 Hz (드라이버가 스캔 모드 진입 후 무출력, troubleshooting/062) | 0 | — (미확인) |

구성 요소별 최대 RSS(MiB): Nav2 748, YOLO 723, 카메라 421, AprilTag 191, MoveIt 135, 진단 111, TF 71, LiDAR 69, EKF 65, base 60.

## YOLO 병목
- YOLO 노드 자체 처리 시간은 단독 때와 같다(median 15 ms: 전처리 3.8, 추론 7.1, 후처리 4.2). 노드가 **영상을 11 Hz밖에 못 받는다**
  (`in 11.1, dropped 0` — 받은 건 다 처리). 카메라는 29.7 Hz로 낸다. 영상 나이 65~80 ms.
- 원인(추정): CPU 53 % 상황에서 Python(rclpy) 영상 구독의 역직렬화·전달 비용. 같은 컬러 영상을 Python으로 구독하는 노드가
  AprilTag 검출기와 대시보드 `ros_monitor`(컬러+깊이 영상 구독, 상시)까지 셋이다. AprilTag를 빼면 11.3 → 13.1 fps.
- 개선 후보(미시험): ① ros_monitor는 영상 대신 camera_info만 구독, ② YOLO·AprilTag를 필요한 임무 단계에만 켜기,
  ③ 영상 구독을 C++ 컴포넌트(intra-process)로, ④ 카메라 해상도·fps 낮추기.
- 측정 한계: Nav2는 /scan이 없어 AMCL·코스트맵 갱신 부하가 실제보다 작다(LiDAR 문제 해결 후 재시험 필요). 주행·팔 계획 부하도 없음.
