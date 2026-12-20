# PRD: Jetson 동시 부하 시험 (체크리스트 30.3)

- 작성 2026-12-16. 상태: 사용자 지시("이거 ㄱㄱ", 순서 YOLO→진단→rosbag→AprilTag→부하→systemd)로 착수. 기준값은 제안이며 결과를 보고 사용자와 조정.
- 신뢰 수준: 계획.

## 목표
실제 임무에 함께 떠 있을 노드를 **Jetson 한 대에 동시에** 띄워 메모리·CPU·GPU·온도·전력과 핵심 토픽 수신율이 버티는지 확인한다.
지금까지는 YOLO(`docs/benchmarks/perception/yolo_20261216.md`), Nav2, MoveIt을 따로따로만 쟀다.

## 범위
- 대상(바퀴·팔은 움직이지 않음, L2): base 센서 전용 모드(`sensor_only`), 로봇 TF(URDF), LiDAR(가능하면), 카메라, YOLO TensorRT 노드,
  진단 노드, Nav2(지도 위치 추정 모드, 목표 없음), MoveIt move_group(계획만, 실행 안 함), 대시보드(FastAPI)·MySQL·ros_monitor(이미 상시 실행), 음성 whisper 서버(상시 실행).
- 기록: tegrastats 1 Hz(RAM, CPU, GPU, Tj, VDD_IN 전력), 프로세스별 RSS, YOLO fps·지연, IMU·카메라·LiDAR 수신율, 노드 비정상 종료.
- 시간: 10분 유지.

## 비범위
- 주행·팔 동작(부하는 대기 상태 기준 — 실제 계획·제어 부하는 L4/L5에서 다시).
- 최적화 자체(결과로 병목을 찾으면 별도 작업).

## 안전장치
- MemAvailable이 300 MiB 아래로 내려가면 시험 스크립트가 띄운 것을 모두 즉시 끈다(2026-12-06 메모리 폭주로 재부팅된 적 있음, troubleshooting/069).
- 시험 스크립트가 띄운 프로세스만 정리한다. 상시 서비스(대시보드·MySQL·whisper)는 건드리지 않는다.

## 완료 기준 (제안)
- 10분 동안 노드 비정상 종료 0, OOM 0.
- MemAvailable 최소 ≥ 500 MiB(VS Code 서버 등 개발용 프로세스는 따로 표시).
- Tj 최고 < 85 °C.
- YOLO ≥ 15 fps(단독 22.6 fps), IMU ≥ 45 Hz, 카메라 ≥ 20 Hz.
