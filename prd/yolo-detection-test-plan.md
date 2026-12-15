# TEST_PLAN: YOLO 물체 검출 파이프라인

| Parent Task | 레벨 | 통과 기준 |
|---|---|---|
| Y1 모델·ONNX | L0 | 호스트에서 `yolo11n.onnx` 생성, 입력 1×3×640×640·출력 1×84×8400 확인. 같은 입력에서 ONNX와 PyTorch 출력 차이: 상자 좌표(픽셀) ≤ 0.01 px, 클래스 점수 ≤ 1e-3 (12-16 단위 명시) |
| Y2 TensorRT FP16 엔진 | L0 (Jetson) | `trtexec` 빌드 성공, 엔진 단독 지연 중앙값·p99와 GPU 메모리 기록. 엔진 출력과 ONNX 출력 상자 일치(같은 영상에서 IoU ≥ 0.9, 클래스 동일) |
| Y3 ROS2 노드 `/detections` | L0 + L5-sim | 단위시험(레터박스 좌표 복원, NMS, 메시지 변환). 고정 사진(사람·병 포함)에서 기대 클래스 검출. Gazebo 카메라 또는 bag 재생에서 `/detections` 발행 지속 1분, 예외 0 |
| Y4 성능 측정 | L2 (센서만, 로봇 정지) 또는 bag | 노드 전체 FPS·단계별 지연·RSS·GPU·온도를 5분 측정해 `docs/benchmarks/perception/`에 기록. 목표(계획): 카메라 속도(약 24~30 Hz) 따라감, 전체 지연 < 50 ms |
