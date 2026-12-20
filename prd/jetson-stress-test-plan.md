# TEST_PLAN: Jetson 동시 부하 시험 (`prd/jetson-stress.md`)

- 작성 2026-12-16. 신뢰 수준: 계획.

| parent task | 레벨 | 통과 기준 |
|---|---|---|
| S1 시험 스크립트 `tools/diagnostics/stress_run.sh` | L0 | 띄운 것만 정리(종료 시·중단 시 trap), MemAvailable < 300 MiB면 자동 중단, tegrastats·RSS·토픽 수신율 기록 |
| S2 동시 실행 10분 (모터·팔 정지) | L2 | 비정상 종료 0, MemAvailable 최소 ≥ 500 MiB, Tj < 85 °C, YOLO ≥ 15 fps, IMU ≥ 45 Hz, 카메라 ≥ 20 Hz |
| S3 결과 문서 | — | `docs/benchmarks/jetson_stress_20261216.md`: 구성별 RAM 증가분, 최고 온도·전력, 병목 |
