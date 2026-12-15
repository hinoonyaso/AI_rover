# PRD: YOLO 물체 검출 파이프라인 (체크리스트 12 Detection, 30 Edge AI)

- 작성 2026-12-16. 상태: **사용자 결정 반영(2026-12-16)** — YOLO11n COCO 사전학습, 순서 YOLO → 진단 → rosbag → AprilTag → 부하 → systemd.
- 신뢰 수준: 계획.

## 목표
카메라 영상에서 사람·병·컵 등 COCO 80종을 Jetson에서 실시간으로 검출해 `/detections`로 내보낸다. 모델 선택부터 ONNX·TensorRT FP16 엔진·ROS2 노드까지 한 줄로 잇고, FPS·지연·GPU/RAM을 잰다. 프로젝트 물체(큐브·게이지·밸브) 학습은 이번 범위가 아니다.

## 범위
1. 모델: Ultralytics **YOLO11n** COCO 사전학습 가중치, 입력 640×640.
   - 라이선스: AGPL-3.0. 가중치와 엔진 파일은 git에 넣지 않는다. 받는 방법과 해시만 기록한다.
2. ONNX 변환: 호스트 PC의 uv 환경(`ultralytics`, CPU)에서 `opset 17`, 정적 입력, NMS 미포함.
3. TensorRT FP16 엔진: Jetson에서 `trtexec --fp16`으로 빌드한다. 엔진은 장치·TensorRT 버전에 묶이므로 Jetson에서만 만든다.
4. ROS2 노드 `yolo_detector.py`(`jetrover_perception`):
   - 입력: `/depth_cam/color/image_raw`
   - 처리: 레터박스 전처리 → TensorRT 추론 → 후처리(신뢰도 문턱, 클래스별 NMS)
   - 출력: `vision_msgs/Detection2DArray`(`/detections`), 선택적으로 주석 영상
   - GPU 버퍼: pip 설치 없이 `libcudart`를 ctypes로 쓴다(Jetson에 pycuda 없음).
   - 영상을 다 처리하지 못하면 최신 프레임만 처리한다(큐 1).
5. 측정: FPS, 단계별 지연(전처리·추론·후처리·전체), GPU 사용률, 프로세스 RSS, 온도. 엔진 단독(`trtexec`)과 노드 전체를 따로 잰다.
6. 검증 입력: 저장된 bag·영상, Gazebo 카메라. 로봇은 움직이지 않는다.

## 비범위
- 프로젝트 물체 학습, 세그멘테이션, 추적(ByteTrack), INT8 보정.
- 검출 결과로 로봇을 움직이는 것(임무 BT 연결은 이후).
- 시스템 전역 pip/apt 설치. 필요하면 사용자에게 요청하고 `setup/ENVIRONMENT_SETUP.md`에 적는다.

## 제약
- Jetson 8 GB에 GNOME까지 떠 있다. 엔진 빌드와 측정은 `tools/diagnostics/memcap.sh`로 메모리 상한을 둔다.
- 기존 `cube_detector.py`(HSV)는 그대로 둔다.
- `vision_msgs` 설치 여부를 확인한다. 없으면 설치를 요청한다.

## 완료 기준
`prd/yolo-detection-test-plan.md`.
