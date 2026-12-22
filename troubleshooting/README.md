# 트러블슈팅 기록

**오류나 예상 밖의 동작이 생길 때마다** 이 폴더에 파일 하나를 추가한다. 해결이 안 됐어도 적는다(상태만 `미해결`).
파일명은 `NNN-짧은-제목.md`(번호는 이어서), 아래 목록에도 한 줄 추가한다.

## 작성 형식
```
# 제목
- 날짜: YYYY-MM-DD
- 상태: 해결 / 우회 / 미해결
- 관련: 파일, 명령, 로그

## 증상
(무엇이 어떻게 보였나. 로그 원문은 짧게 인용)

## 원인
(확인된 원인. 추정이면 "추정"이라고 쓰고 근거를 적는다)

## 해결 또는 우회
(실제로 한 조치와 결과)

## 확인/재발 방지
(같은 문제인지 알아보는 방법, 다시 안 생기게 한 것)
```

## 목록

| # | 제목 | 상태 |
|---|---|---|
| 001 | [STM32 펌웨어 hang](001-stm32-firmware-hang.md) | 미해결 |
| 002 | [base_node가 `open : No such file`로 시리얼을 못 엶](002-base-node-empty-port.md) | 해결 |
| 003 | [teleop으로 조종하면 0.5초 만에 멈춤](003-teleop-stops-after-half-second.md) | 우회 |
| 004 | [시험 후 노드가 남아 포트/파이프를 점유](004-leftover-processes.md) | 해결 |
| 005 | [`src/` 안에 build/install/log 생성](005-colcon-build-inside-src.md) | 미정리 |
| 006 | [손으로 90° 돌렸는데 yaw가 절반만 나옴](006-hand-rotation-half-yaw.md) | 해결(측정법) |
| 007 | [펌웨어 ZIP에 소스가 없고 .hex뿐](007-firmware-zip-hex-only.md) | 정보 |
| 008 | [재부팅하면 /tmp의 시험 스크립트가 사라짐](008-tmp-wiped-on-reboot.md) | 해결 |
| 009 | [rclpy Twist에 정수를 넣으면 assertion으로 죽음](009-rclpy-int-vs-float.md) | 해결 |
| 010 | [옆 이동이 1.45배로 보였음 (눈대중 측정 오차)](010-mecanum-strafe-scale.md) | 해결(가설 폐기) |
| 011 | [robot_state_publisher에 URDF를 `-p`로 넘기면 죽고 시험은 exit=0](011-rsp-urdf-cli-param.md) | 해결 |
| 012 | [CH340이 있는데 `/dev/ttyUSB*`가 없음 (`ch341` 모듈 없음)](012-ch341-module-missing.md) | 해결 |
| 013 | [Orbbec DaBai DCW: depth 센서 시리얼 없음 → SDK v2 열거 실패](013-orbbec-sdk-v2-no-serial-bug.md) | 해결 (SDK v1 소스 빌드) |
| 014 | [colcon build -j6 + 스왑 0B로 SSH가 끊기고 시스템이 멈춤](014-oom-during-build.md) | 해결 (스왑 4G 추가 + -j2) |
| 015 | [LiDAR USB가 운영 중 재연결되고 rplidar_composition이 스스로 복구 안 됨](015-lidar-usb-reconnect-no-recovery.md) | 우회 (재시작으로 회복) |
| 016 | [host RViz에서 base_link 메쉬만 "Could not load mesh resource" 에러](016-urdf-mesh-file-find-not-package.md) | 해결 (벤더 xacro의 `file://$(find)` 한 줄을 `package://`로 수정) |
| 017 | [Nav2 첫 통합 launch: 설정 오류 3개 + 재시도 중 좀비 프로세스 누적](017-nav2-bringup-hidden-nodes-zombies.md) | 해결 (플러그인 이름/누락 설정 수정, `ros2 node list`로 좀비 정리) |
| 018 | [호스트 RViz의 Nav2 Goal/2D Pose Estimate가 Jetson에 전혀 안 닿음](018-host-rviz-nav2-goal-not-reaching-jetson.md) | 해결 (Jetson+호스트 양쪽 다중 NIC로 인한 Fast-DDS 디스커버리 비대칭 + "Nav2 Goal" 툴이 Navigation 2 패널 없이는 아무것도 안 쏘는 설계) |
| 019 | [RGB-D 카메라가 Nav2 풀스택과 같이 돌 때 IR+PointCloud 켜면 조용히 멈춤](019-camera-hang-ir-pointcloud-with-full-stack.md) | 해결(우회) (재부팅까지 해도 안 풀렸는데 `enable_ir`/`enable_point_cloud`를 끄니 바로 해결 — USB가 아니라 자원 경합으로 추정) |
| 020 | [Nav2 반복 주행이 매번 같은 지점에서 "Start occupied"로 막힘 — 실제론 의자, inflation_radius도 안전 최소값 미만이었음](020-nav2-remap-chair-and-inflation-radius.md) | 해결 (의자 반영된 새 지도로 재매핑 + inflation_radius를 Nav2가 요구하는 안전 최소값(inscribed radius) 이상인 0.2로 조정) |
| 021 | [Nav2 자율주행 중 의자 다리와 충돌 — 2D LiDAR 사각지대로 추정](021-nav2-collision-with-chair-leg.md) | 우회 (근본 원인 미해결, 의자 피하는 경로로 재시도해서 성공) |
| 022 | [Nav2 후진 중 로봇 뒤쪽 완전 사각지대에서 물체를 밀고 지나감](022-nav2-rear-blind-spot-backup-collision.md) | 해결 (DWB min_vel_x=0으로 후진 차단 + BT에서 BackUp recovery 노드 제거) |
| 023 | [self-filter가 로봇 앞 35cm 물체를 "자기 자신"으로 오인해서 지워버림](023-depth-self-filter-ate-real-obstacle.md) | 해결 (풋프린트 사각형 방식 → 기준 depth 이미지와의 차이 비교 방식으로 교체) |
| 024 | [micro-ROS 라이브러리 빌드가 sudo 없는 환경에서 rosdep/libstdc++ 헤더 때문에 막힘](024-microros-build-env-no-sudo.md) | 해결 (rosdep install no-op shim + libstdc++ 헤더를 사용자 로컬 툴체인에 추가) |
| 025 | [디컴파일 재구성 패키지의 TIM8/핀 이름 오류, 부저 핀 문서 충돌](025-stm32-gpio-decompile-name-map-errors.md) | 해결 (TIM9로 정정, PA8 채택, PINMAP.md에 정리) |
| 026 | [depth로만 보이는 장애물 앞에서 DWB가 멈추고 회피 못 함](026-depth-obstacle-not-in-global-costmap.md) | 해결 (global costmap에도 depth_cloud 추가, 카메라 감지거리가 짧은 한계는 남음) |
| 027 | [로봇팔 토크 ON/OFF 서브커맨드(0x0B/0x0C)가 뒤집혀 있어 OFF해도 안 풀림](027-arm-torque-subcommands-swapped.md) | 해결 (0x0B=해제, 0x0C=걸기 확인, 호스트 코드/순서 수정) |
| 028 | [depth 장애물(상자) 회피 시험: 멈춤/충돌/대각선 종료, collision_monitor 과민 반응](028-nav2-obstacle-avoidance-tuning-session.md) | 대부분 해결 (설정 정리, 반복 시험 필요) |
| 029 | [NaN/Inf 명령이 std::clamp와 팔 step 검사를 통과](029-cmd-nan-passes-clamp-and-arm-step-check.md) | 해결 (L0, 실기 미검증) |
| 030 | [MoveIt2 설정/Setup Assistant 충돌 매트릭스(TRAC-IK 5자유도 실패, 그리퍼 쌍 누락 등)](030-moveit-setup-and-srdf-collision-matrix.md) | 해결 (plan_only 검증) |
| 031 | [Nav2 직진 중 좌우 흔들림(DWB 후보가 매 주기 vy 전 범위), min_speed_xy 무효, depth 기준이 팔 자세에 종속](031-nav2-lateral-wobble-and-depth-reference-gate.md) | 조치함, 실기 미검증 (LimitedAccelGenerator, 홈 자세 게이트, 진단 도구) |
| 032 | [Nav2 시험 후 정지 상태에서 바퀴 "웅" 소리(탭하면 멈춤)](032-wheel-hum-after-nav2-stop.md) | 관찰상 재발 없음(2026-10-11, 자체 펌웨어 이후, 측정 확정은 아님) (이전: 정지 프레임 0x03 효과 없음, 펌웨어 속도 루프 미세진동 추정, 탭하면 멈춤) |
| 033 | [팔을 움직인 뒤 팔 관절 TF·카메라 color TF가 안 나옴](033-arm-tf-stops-after-arm-moves.md) | 미해결 (launch 재시작으로 복구, 재발 없음) |
| 034 | [상자 회피 시험: DWB·MPPI 모두 상자 앞에서 진행 못 함(shim 반복 회전, global에 상자 없음, 좁은 통로)](034-box-avoidance-stuck-dwb-mppi.md) | 해결 (MPPI 3/3 성공), 우회 폭 조정 중 (footprint 실측 반영, inflation 0.25 미확인) |
| 035 | [자체 펌웨어 첫 flash: lockup(크리스털 16 MHz를 8 MHz로 가정 → 336 MHz) + 0.8초마다 IWDG 리셋(LCD 태스크 스택 넘침)](035-rrc-m4-first-flash-lockup-and-reset-loop.md) | 해결 (HSE 16 MHz/PLL vendor와 동일, LCD 버퍼 정적화, 실기 확인) |
| 036 | [자체 펌웨어 모터 첫 시험: 오른쪽 앞바퀴 엔코더 부호 반전 → PID(목표 0)가 최대 PWM까지 가속, e-stop도 못 멈춤](036-rrc-m4-right-wheel-runaway-encoder-sign.md) | 해결 (M2 PWM 짝 교체·부호 전부 +1, 부호 가드, e-stop 유지 — 4바퀴 실기 확인) |
| 037 | [자체 펌웨어: 전원 완전 차단 후 IMU 값이 멈춤(소프트 리셋 누락)](037-rrc-m4-imu-frozen-after-cold-boot.md) | 해결 (QMI8658 소프트 리셋, 멈춘 값 감지, 냉간 부팅 확인) |
| 038 | [자체 펌웨어: 배터리 값이 부팅 직후 첫 측정값으로 고정(ADC DMA 재시작 거부)](038-rrc-m4-battery-value-frozen.md) | 해결 (매번 Stop 후 Start, 실기 확인) |
| 039 | [자체 펌웨어: 게임패드 HID 해석이 한 칸씩 밀려 중립인데 버튼이 눌린 것으로 보고(리포트 ID 누락)](039-rrc-m4-gamepad-hid-layout.md) | 해결 (실측 레이아웃, 호스트 시험), flash 후 확인 남음 |
| 040 | [host: Gazebo 로딩 중 멈춤(GZ_IP), gz 서버 고아, Open3D 0.20 빈 TSDF, 스캔 glb 미표시/Y-up, 회색 → 텍스처 굽기, Intel GUI, 로봇 메쉬 경로·LiDAR 자기 덮개](040-host-gazebo-freeze-and-scan-mesh-pipeline.md) | 해결 (host 확인), 멈춤 근본 원인 미확인 |
| 041 | [팔 서보 위치 읽기가 범위 밖(펄스 −16)인데 /joint_states에 그대로 나감](041-arm-servo-out-of-range-reading.md) | 방어 추가(범위 밖 버림), 원인 미확인 |
| 042 | [팔 서보가 가만히 있어도 뜨거워짐: 명령과 실제 위치가 몇 펄스 어긋난 채 헌팅](042-arm-servo-heat-hunting.md) | 해결 (보정 뒤 relax, 실기 확인) |
| 043 | [Gazebo 카메라 검출 집기: 큐브를 못 들었는데 "PICKED"(손끝 높이·그리퍼 effort 1000·성공 판정 없음)](043-sim-detected-pick-false-success.md) | 해결 (시뮬레이션 6/6), 실기 미시험 |
| 044 | [실기 카메라 검출 집기: 팔·카메라가 모델보다 3.4 cm 높고 4.9° 더 숙임, 손끝 IK 목표, 바닥에 걸려 멈춘 닫힘이 큐브로 판정](044-real-detected-pick-offsets.md) | 해결 (교시 보정 후 자동 집기 3/3, 045·`arm_teach_20261018.md`) |
| 045 | [실기 집기 2일차: 아침 햇빛에서 빨간 큐브 미검출(H 167), 게임패드 조그 도구 결함 9개, 든 큐브를 바닥 큐브로 오판](045-real-pick-daylight-red-and-jog.md) | 해결 (실기 확인) |
| 046 | [Gazebo 스캔 월드에서 자동 위치 추정이 37 cm·35° 틀림](046-sim-scan-world-auto-localize-wrong.md) | 미해결(우회: 정답으로 초기화) |
| 047 | [Gazebo 메카넘이 옆이동을 못 함: 롤러 마찰 방향(fdir1)의 기준 프레임 base_link가 합쳐져 없음](047-sim-mecanum-friction-frame.md) | 해결 (옆이동·대각·회전 비율 1.00) |
| 048 | [Gazebo 시험에서 Nav2 목표가 1초 안에 취소: 설정의 use_sim_time: false 고정](048-sim-nav2-wall-time.md) | 해결 (sim일 때 launch가 다시 씀) |
| 049 | [시험 회차 2부터 정지·떨림: 순간이동 뒤 odom 프레임 local costmap의 유령 장애물](049-sim-teleport-ghost-obstacles.md) | 해결 (회차마다 costmap 비움) |
| 050 | [깊이 장애물 오검출·상자 일부만 찍힘·옆을 지나면 지워짐·팽창 반경 < 내접 반경](050-sim-depth-obstacle-box-visibility.md) | 해결 (sim 전용) |
| 051 | [상자 정면(S4)에서 DWB가 제자리 회전에 갇혀 정지](051-dwb-rotation-local-minimum-s4.md) | 해결 (sim 변형, 실기 미검증) |
| 052 | [상자 간격 3 cm 안팎(몸 뒤 모서리), ObstacleFootprint 5 s 정지, collision_monitor 감속이 계획 간격을 덮음](052-sim-avoid-corner-clearance-and-slowdown.md) | 해결 (sim 변형, 실기 미검증) |
| 053 | [동적 장애물 sim 준비: 바닥 아래로 숨긴 모델이 LiDAR에 남음, 지나간 장애물 흔적이 코스트맵에 남음(depth는 장애물 점만 보냄), timeout으로 끊긴 시험의 잔여 프로세스](053-sim-dynamic-obstacles-setup.md) | 해결 (시야 끝 너머 3칸 남음) |
| 054 | [동적 장애물 반응형: 사람 모델이 로봇 쪽으로 걸어 들어간 시험 결함, 2D 지우기가 낮은 상자를 지움(VoxelLayer), 새 장애물 앞 87° 회전, BT 대기 두 번](054-sim-dynamic-obstacle-reactive.md) | 해결 (sim 변형, 실기 미검증) |
| 055 | [실기 회피·사람 시험: 카메라 바닥 시야 끝 오검출로 큰 우회, 진행 방향 8~9 cm 지나침, 사람 앞 정지-출발 반복, 처음부터 있던 사람엔 대기 없음](055-real-avoid-test-findings.md) | 일부 해결(오검출: 공식 반영, 8~9 cm: 정밀 접근 전 스캔 매칭 재위치로 −2 cm), 나머지 미해결 |
| 056 | [depth_scan_filter가 사람 발 점을 지워 로봇이 사람 발을 밟음 (안전 사고, 실기 dir3 D01)](056-depth-filter-removed-feet.md) | 공식 반영 되돌림; 필터 수정 sim 통과·사고 재현으로 확인(실기 대기), 발 옆 간격 대책(padding 0.05 제안) 결정 대기 |
| 057 | [MySQL 소켓 잠금으로 서비스 반복 재시작](057-mysql-stale-socket-lock.md) | 복구 및 시작 전 오래된 파일 보존 처리; 실제 재부팅 검증 대기 |
| 058 | [Gazebo 재기동 후 위치 갱신 지연과 점검 표본 부족](058-gazebo-clock-reset-and-inspection.md) | 위치 시계 역행 처리 수정·시뮬레이션 검증; 간헐적 영상 표본 부족과 과거 주행 시간 초과 원인은 미확정 |

- [059 팔 보정 자세 수집 서보 응답 미확인](059-arm-observation-snapshot-age.md) — 스냅샷 2초 주기와 1.5초 신선도 제한 충돌; 0.5초로 변경 후 실제 TF 수집 3회 확인.

- [060 GitHub Actions 정적 검사와 ROS 서식 실패](060-ci-python-and-uncrustify.md) — Python 구문 및 C++ 서식 수정, GitHub Actions 세 작업 통과.

- [061 바닥 필터 TF 지연과 깊이 장애물 데이터 중단](061-floor-filter-tf-stalls.md) — 미해결; 실기 주행 준비 미완료.

- [062 관제 센서 복구와 깊이 장애물 데이터 미수신](062-dashboard-sensor-recovery.md) — 카메라 복구 확인, LiDAR 첫 재시작 초기화 정체 원인 미확정.  2026-11-22 감시기로 시작 정체 자동 복구.

- [063 음성 호출어 오인식](063-voice-wake-recognition.md) — 보드 호출어 `hello hi wonder`로 해결, 로봇 마이크 경로 연결·비프 잔향 오인식 수정. 오탐률·소음 인식률은 남음.
- [064 RAG 조사 붙은 질문 유보](064-rag-korean-particle-abstain.md) — "라이다가…"가 근거 없음 처리; 끝 조사 제거 + 일반어 제외로 해결.
- [065 Jetson Gazebo 임무 시간 초과](065-gazebo-jetson-slow-realtime.md) — 과부하로 Gazebo 약 1/5 실시간; 구간 제한을 시뮬 시간으로, START_OCCUPIED 1회 재시도.
- [066 MoveIt Servo 5축 팔 정지](066-moveit-servo-5dof.md) — twist 입력은 특이점 계산이 6축 가정이라 불가(구조적), 홈 자세 손가락-카메라 받침 6.5 mm로 근접 감속; 근접 0.005로 해결, Cartesian은 자체 변환 → 관절 조그.
- [067 Gazebo 설비 점검 임무 실패 원인](067-gazebo-inspection-missions.md) — 낡은 MPPI 점검 설정, DWB 도착 근처 거리 교착, 통로 지점이 월드 상자와 겹침, 영역 이탈; 이상 시나리오 카메라 방향 조사 중.
- [068 카메라 TF 약 5~7° 기울어짐](068-camera-tf-tilt.md) — 깊이 바닥 평면 vs TF: 기울기 5~7°·높이 +2 cm, 단일 관절 영점으로 설명 안 됨, 장착 자세 의심(조사 중).
- [069 Jetson 재부팅(SSH 끊김) — SVD 메모리 폭주](069-jetson-oom-reboot-svd.md) — `svd` 기본 full_matrices로 N×N 행렬 약 7 GB → OOM 후 재부팅 2회; full_matrices=False, 분석은 `tools/diagnostics/memcap.sh`로.
- [070 mission_bt_runner 종료 멈춤](070-mission-bt-runner-exit-deadlock.md) — detach한 `std::getline(cin)` 스레드가 stdio 잠금을 쥐어 결과 출력 후 exit 데드락; poll 읽기 + join으로 해결.
- [071 Gazebo 집기: 든 큐브가 옮기는 중 떨어짐](071-sim-grasp-slips-after-lift.md) — 큐브가 덜 들린 채 "다시 보기" 중 낙하, 손가락이 명령값까지 닫힘(mimic 침투 추정), 10-18 코드도 1/3; sim DetachableJoint 부착으로 우회(7/7, 쥐는 힘은 미시험).
- [072 기존 Firefox 임무 시험 Gazebo 단계 실패](072-mission-browser-test-gazebo-step.md) — `test_mission_browser.py`가 Gazebo 단계에서 실패. 원인은 시험 코드: 대기 조건이 안내문 문구로 바로 통과한 경쟁 상태와, a6524d2 단계 이름 변경('경광등 점검'→'점검 중') 미반영. 시험 수정, 3/3 통과. 해결.
- [073 태그 정렬 sim 출발점 5·10회 Nav2 시간 초과](073-tag-trial-nav2-stuck-near-goal.md) — 10회: 시험 도구가 벽과 겹친 출발점(FootprintStop 계속 정지) → 겹침 검사로 해결. 5회: 목표 옆에서 RotationShim이 로봇을 돌려 상자 옆에 갇힘(대조 실험 3/3로 확정) → 접근점을 상자에서 13 cm 옮겨 해결(5회 3/3, 전체 10/10).
- [074 Gazebo FetchObject 빨간 큐브 대신 메시 붉은 면 검출](074-sim-red-cube-mesh-false-detection.md) — 넓힌 빨강 HSV 범위(채도 하한 80)에 방 메시 적갈색 벽이 들어가 가장 큰 blob으로 선택됨(벽 3201 px vs 큐브 1726 px). sim 시험은 초록 큐브로 우회, 범위 변경은 하지 않음.
- [075 Gazebo FetchObject 큐브를 든 뒤 출발 못함](075-fetch-carry-depth-gate-stop.md) — 확인 단계가 팔을 look_floor에 둔 채 끝나 depth 홈 자세 게이트가 발행을 멈추고 collision_monitor가 정지(360 s 무이동). 주행 전 팔을 홈으로(`--stow`). 해결.
- [076 대시보드 물건 가져오기 세션에서 tag_align 노드 생성 실패](076-cyclone-participant-index-fetch-session.md) — Cyclone 루프백 탐색의 참가자 번호 0~9가 모자람 → fetch 세션만 60으로 늘려 해결.
- [077 HMI 키오스크(Firefox snap) 서비스 즉시 종료·인증서 경고](077-hmi-kiosk-snap-firefox.md) — `NoNewPrivileges`가 snap의 setuid snap-confine을 막음 → 줄 제거. 자체 서명(CA:FALSE) 인증서는 certutil 신뢰로 안 됨 → 프로필 cert_override.txt에 지문 예외. 해결.
- [078 대시보드 Gazebo 세션 강제 종료 시 고아 프로세스·끝나지 않는 임무](078-session-hard-kill-orphans.md) — 세션 SIGKILL 시 새 세션으로 띄운 Gazebo·Nav2·bag이 고아로 남고 경로 중계가 ssh 채널을 잡아 임무가 안 끝남. PDEATHSIG는 launch가 노드보다 먼저 죽어 폐기 → 환경 표식 + 감시 프로세스(SIGINT→SIGTERM→SIGKILL)로 해결.
- [079 지식 검색 동시 요청 대부분 503](079-knowledge-concurrent-search-503.md) — 검색이 재색인과 같은 잠금을 기다리지 않고 거절 → 검색만 최대 3 s 대기. 4명 동시 941회 오류 0. 해결(운영 반영은 재시작 때).
- [080 MPPI controller_server 첫 목표에서 segfault](080-mppi-critic-xtensor-mismatch.md) — Nav2 MPPI는 xsimd xtensor(정렬 16/32), LateralRatioCritic은 std::allocator xtensor로 빌드돼 자료형 불일치 → CMake가 설치 라이브러리 심볼에서 정렬을 읽어 같은 매크로로 빌드. 해결.
