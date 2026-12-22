# JetRover ROS2 Jazzy 전체 프로젝트 체크리스트

상태: `[x]` 완료 · `[~]` 부분 완료/추가 검증 필요 · `[ ]` 미완료
작업을 끝낼 때마다 이 파일의 해당 상태와 근거를 갱신한다. `README.md`의 진행률 표는 과거 스냅샷이다.
0번 섹션은 사용자가 알려준 환경 정보 기준이며, 1~3번은 실제 로봇에서 확인한 내용이다.

## 작업 지침 기록
- [x] 2026-11-11: 현재 `jetrover_ws`에서 작업 위치·검증·안전 지침을 정리하고 인수인계 문서를 작성함. 이전 환경의 인수인계 원본은 찾지 못함. 로컬 Claude 대화·메모리·파일 이력은 `/home/sang/claude_backup_20261111/README.md`에 백업(2026-11-11, 기록 범위·손상 내용 명시).

## 0. Jetson 개발환경
- [x] Jetson Orin Nano 8GB OS 설치
- [x] Ubuntu 개발환경 기본 설정
- [x] CUDA / nvcc 동작 확인
- [x] SSH 원격접속
- [x] VS Code Remote-SSH 사용
- [x] 자동 로그인
- [x] 화면 잠금/절전 해제
- [x] ROS2 Jazzy 설치
- [x] colcon, rosdep 개발환경
- [x] ~/jetrover_ws workspace 구성
- [ ] Docker 기반 재현 가능한 개발환경 — 보류(2026-10-29): micro-ROS Jetson 빌드가 docker 불가, 버전 스냅샷으로 대신 (`docs/environment/README.md`)
- [x] 전체 패키지 버전/환경 문서화 (2026-10-29: `tools/env/snapshot_versions.sh` → `docs/environment/`, Jetson + host 스냅샷과 요약표)
- 현재 단계에서는 Docker보다 로봇 기능 구현이 우선이다.

## 1. STM32 / Base Driver
### RRC / Serial
- [x] CH9102 USB-UART 확인 (`1a86:55d4`, `/dev/ttyACM0`)
- [x] STM32 UART2 확인
- [x] 1,000,000 baud 확인
- [x] 안정적인 `/dev/serial/by-id/usb-1a86_USB_Single_Serial_596F003889-if00` 경로 확인
- [x] RRC frame 분석 (`AA 55 FUNC LEN DATA CRC`)
- [x] CRC8-MAXIM 구현, 실제 프레임 607개 CRC 검증
- [x] Streaming parser 구현
- [x] termios serial driver
- [x] Serial 자동 reconnect
- [x] 공식 프로토콜 PDF 확보 (`firmware_source/`)

### Motor
- [x] Motor ID 0~3 확인 (펌웨어는 0부터, 공식 PDF 예제는 1부터라 문서와 다름)
- [x] 4개 바퀴 실제 mapping 확인 (모터 ID 0 왼앞, 1 왼뒤, 2 오른앞, 3 오른뒤 = 보드 포트 1~4; 오른쪽은 전진이 음수)
- [x] Mecanum inverse kinematics
- [x] /cmd_vel → motor packet
- [x] 최대 선속도 제한 (0.2 m/s), 최대 각속도 제한 (1.0 rad/s)
- [x] 실제 모터 구동 확인
- [x] 명령 timeout 0.5초 (host 측 watchdog)
- [x] 정상 종료 시 stop packet
- [x] crash signal(SEGV/ABRT/BUS/FPE/ILL/HUP/QUIT)에서 stop packet (SIGKILL은 불가)

### 남은 안전 문제
- [~] STM32 hang 진단 (**9회 발생**, 원인 미확정. 저전압 단독 가설은 폐기(9.47 V~완충 12 V 전 범위에서 발생). idle 지속이 가장 일관된 조건으로 추정. **2026-09-23: RST 버튼으로 hang 상태에서도 즉시 복구 가능함을 확인** — 이전 "전원 재시작만 복구" 기록은 정정됨. DTR/RTS 소프트웨어 자동 리셋은 4×4 조합까지 다 시험했지만 없음: `troubleshooting/001-stm32-firmware-hang.md`)
- [x] STM32 heartbeat monitor (1초 이상 packet 미수신 감지)
- [x] `/battery_state` 발행 (STM32 배터리 패킷 → `sensor_msgs/BatteryState`, 10 V 미만이면 경고) — hang 시점 전압을 남기기 위함
- [x] hang 진단 도구/기록 (`tools/stm32_diagnostics/`)
- [x] 펌웨어 `.hex` 정적 분석 (IWDG 약 20 ms, `app_task`가 먹이 → 다른 태스크만 막히면 못 잡을 수 있음)
- [x] UART1(ISP/flashing) 포트 특정 — 보드 라벨 "USB serial port 1/flashing download"로 확인, `/dev/ttyACM1`. **실제 ROM 부트로더 응답 검증 완료(2026-09-27)**: 0x7F→ACK, GET(부트로더 v0x31, Read/Write/Erase 등 지원), GET ID(`0x0413`=STM32F40x/41x, 예상과 일치)
- [x] RDP 상태 확인 + 전체 flash 백업 — RDP 없음(512KB 전부 읽기 성공), `firmware_source/RosRobotControllerM4_dumped_backup.bin`에 저장. **`firmware_source/RosRobotControllerM4.hex`와 79,857바이트(약 15%) 다름**(리셋벡터 SP부터 다른 빌드) — 사용자 요청으로 이 vendor hex로 재플래시(mass erase+write+검증 성공, 512KB 바이트 일치). RST로 재부팅 확인, 부저/OLED/IMU/배터리/바퀴 모터/로봇팔 서보 6개(관절1~5+그리퍼10) 전부 정상 동작 확인(2026-09-27)
- [ ] STM32 hang 근본 원인 규명 — 원인 규명 대신 **자체 펌웨어 재작성으로 방향 전환** (아래 참고)
- [x] MCU 자체 motor command timeout — vendor 펌웨어엔 없음(13초 확인). **자체 펌웨어 rrc_m4에 1,000 ms 구현·실기 E3 검증(2026-10-11)**, AGENTS.md 확정 사실 (2026-11-28 갱신)
- [~] task-health 기반 watchdog — rrc_m4 supervisor가 control/imu/comm_rx/ui heartbeat를 모두 확인할 때만 IWDG를 먹임(`firmware/rrc_m4/app/src/tasks.c`). 태스크 정지 주입 시험 기록은 아래 117행 항목 참고 (2026-11-28 갱신)
- [ ] UART DMA recovery
- [x] (2026-11-28 갱신: rrc_m4 확장 프레임 0x21로 바퀴 rps+누적 카운트 송신, 3,996 ticks/rev 실측 2026-10-10) encoder feedback packet (공식 프로토콜에 없음 → 펌웨어 개발 필요. 보드 사양상 모터는 물리적으로 "4채널 인코더 모터"라 엔코더 자체는 있고 펌웨어가 내부 폐루프 속도제어에 쓰고 있을 가능성이 높지만(추정), host로는 여전히 안 옴 — 재플래시 후에도 동일 확인)
- 가장 중요한 미해결 문제는 STM32 firmware hang이다. host 측은 감지·정지 시도까지만 가능하고,
  STM32 자체가 먹통이면 정지 명령을 처리하지 못하므로 완전한 fail-safe가 아니다. RST 버튼 복구는 사람이 있어야 한다.

### 자체 STM32 펌웨어 재작성 (2026-09-27 착수, 소스가 없어 원인 규명이 막혀서 방향 전환)
계획 전체: `~/.claude/plans/enchanted-chasing-sky.md`. 목표는 모터/IMU/배터리(현재 `jetrover_base`와 와이어 호환) +
보드 PDF에 문서화된 전 기능(LED/부저/PWM서보/버스서보/버튼/SBUS/게임패드)까지 새로 구현.
- [x] **SWD 디버거 확보** (2026-10-08 도착). 실제로는 ST-Link가 아니라 **J-Link OB 클론**(USB `1366:0101`, 펌웨어 "J-Link ARM-OB STM32" 2012) — openocd `interface/jlink.cfg`로 사용, SEGGER 툴 펌웨어 업데이트 금지(클론 벽돌 위험)
- [x] **SWD 연결 + 플래시 백업 (2026-10-10, 읽기 전용, halt 없음/모터 스위치 OFF)**: VTarget 3.3 V, DPIDR 0x2ba01477, device id 0x101f6413(STM32F40x), flash 512 KiB, RDP 0(읽기 가능).
  `swd_backup.sh`로 512 KB 2회 읽기 해시 일치(`450d63d0…936e`, 64 KiB/s), **앞 82,144바이트 = 09-27 재플래시 vendor 빌드와 동일, 나머지 전부 0xFF** → 현재 칩 펌웨어 확정.
  백업: `~/firmware_source/swd_backup_20261010_130702/` (host에도 복사 완료). 백업 후 base.launch 정상(IMU 111 Hz, 배터리 12.55 V, 관절 읽기, 오류 없음)
- [~] 툴체인 설치 — `arm-none-eabi-gcc`(13.2.1)/`objdump`, `STM32_Programmer_CLI`(2.23.0)는 사용자가 `~/.local/opt/stm32/`에 설치 완료(`setup/ENVIRONMENT_SETUP.md` 8번). `openocd`/`stlink-tools`는 ST-Link 도착 후 설치 예정
- [x] UART1 ROM 부트로더 응답 검증 (읽기 전용: 0x7F→ACK, GET, GET_ID) — 완료, 위 1번 섹션 참고
- [x] RDP 상태 확인 + 전체 flash 백업 — 완료, 위 1번 섹션 참고 (덤으로 vendor hex 재플래시까지 실행됨)
- [~] 정적 리버스엔지니어링으로 GPIO/페리페럴 핀 1차 가설 (`analyze_firmware.py` 확장, 2026-09-27) — MOVW/MOVT로 만들어지는 페리페럴 base 주소만 잡는 방식이라 **정확한 핀은 아직 모름**(1차 활동량 신호만). TIM3/4/5/7/8/9/10/11/12/13/14 다수 사용(PWM/타이밍 후보), USART1/2/3/6+UART5 참조, SPI2 1회(디스플레이 후보), ADC1 1회(배터리 후보), GPIOB/D/H만 잡힘(A/C/E/F/G/I는 이 방식으로 안 잡힘 — LDR 리터럴풀 방식일 가능성, 탐지 방법 한계). **재플래시한 빌드는 IWDG 초기화/refresh 패턴 자체가 안 잡힘**(이전 빌드와 태스크 스택 크기도 다름 — 15% 바이트 차이와 일치, 정말 다른 빌드였다는 재확인). 정확한 핀은 ST-Link 도착 후 SWD로 확정 예정
- [x] 프로토콜 코덱(CRC8-MAXIM + FUNC 0~9) 순수 C, 호스트 유닛테스트 — `firmware/rrc_m4/lib/protocol/` (완료: FUNC0~9 pack/unpack, 골든벡터=PDF 예제+오늘 실제로 로봇에 보낸 프레임, 호스트 테스트 전부 통과, Cortex-M4 타겟 프리스탠딩 컴파일도 확인. 버스서보 부가 서브커맨드·PWM서보 deviation upload 서브커맨드 값은 미확정으로 남겨둠)
- [x] `firmware/rrc_m4/` 프로젝트 뼈대 (CMake) — 코덱 라이브러리만 있음, ARM 링크/CMSIS/HAL vendor는 아직
- [ ] (ST-Link 도착 후) SWD로 정품 펌웨어 관찰하며 핀맵 확정
- [~] 신규 펌웨어 단계별 브링업 (LED→UART→프로토콜/IWDG 재설계→IMU→배터리→**모터**→부저/LED→버튼→SBUS→PWM서보→버스서보→OLED/블루투스/게임패드 USB Host)
  - [x] 2026-10-10 첫 flash(RRC, MOTOR_ENABLE=OFF, J-Link+openocd): 두 문제 수정 후 동작 — 크리스털 16 MHz(8 MHz 가정으로 336 MHz 오버클럭 lockup), LCD 태스크 스택 넘침(0.8초 IWDG 리셋). troubleshooting/035
  - [x] UART(USART3 1 Mbaud) 텔레메트리 CRC 오류 0, IWDG 감독 정상(uptime 연속), STATUS 10 Hz / WHEEL 50 Hz
  - [x] IMU(QMI8658 자동판별) 50 Hz, |a| 0.96 g, 자이로 bias가 vendor 시절 `base.yaml` 값과 일치
  - [x] 배터리 2 Hz 12.528 V(vendor 12.55 V와 일치)
  - [x] LED: PE10, 호스트 LED 명령(FUNC1)으로 깜빡임 확인(평소 꺼짐은 설계대로)
  - [x] 상태 화면: 실제는 **SSD1306 128×32 OLED(I2C 0x3C, IMU 버스 공유)** — SPI2 LCD 가정 폐기, 드라이버 교체 후 4줄 표시 확인, IMU 49.6 Hz 유지(troubleshooting/035)
  - [x] 버튼 2개(PE0/PE1, 2026-10-11): PRESSED / CLICK / LONGPRESS / DOUBLE_CLICK 모두 두 버튼에서 수신(SWD로도 누르면 핀이 0). **번호 실측**: 보드의 K1을 누르니 id 2가 와서 K1 = PE1 = id 1로 맞바꿈 → flash 후 재확인 완료(K1 누름 → id 1, 눌림·CLICK 2회씩)
  - [x] 부저(FUNC2, 2026-10-11): 0.2초 × 3회 소리 확인(사용자)
  - [x] 버스 서보 쓰기(2026-10-11, 자체 펌웨어 직접 명령, base_node 없이): 관절 1(ID 1) +20 눈금(4.8°) 1초 → 읽은 위치 498 → 515(+17), 복귀 명령 후 499(+1 눈금 = 0.24°). 사용자 육안: 오른쪽으로 움직임(너무 작아 부드러움은 판단 불가). 방향 핀(PE7/PE8) 추정 조합이 쓰기에서도 맞음. 읽기: ID 1~5·10 모두 응답
  - [x] 그리퍼 전체 범위(2026-10-11, `rrc_m4_io_test.py gripper-range`, 10° 단계·막힘 감지, 빈 그리퍼): **닫힘 끝 693**(그 단계에서 명령 733인데 읽기 693 그대로 = 기계적 한계, 사용자: 손가락 끝이 서로 닿음), **열림 끝 ≤ 125**(안전 한계 100 직전까지 막힘 없이 따라옴, 사용자 육안: 끝까지 열린 듯 — 실제 끝값은 100~125 사이로 추정), 시작 506은 중간 위치. 두 방향 복귀 ±1. 파지 목표 값은 8단계에서 블록 크기로 결정
  - [x] 그리퍼(ID 10) 쓰기(2026-10-11, 직접 명령): 507 → +20/+30/+40 눈금 → 복귀 오차 0~1 눈금. **눈금 증가 = 닫힘**(사용자 육안: "닫혔다가 열림"), 507 근처가 열린 상태 — 8단계 파지 값 설정 때 사용
  - [x] 그리퍼 파지 값(2026-10-11, 3×3×3 cm 큐브, `rrc_m4_io_test.py grasp-levels`, 접촉 감지 step 12·dead band 8): **접촉 위치 519~527**(닫힘 방향, 약 5.8 눈금/mm 선형 추정), 접촉 후 추가 조임 눈금별 비교 — +5: 관절 1 ±10° 흔들기 버팀·살짝 당기면 약함, +10: 흔들림, +20: 당겨도 안 움직임, **+16: 흔들기 버팀(채택, 사용자 확인 — 3 cm 큐브 시험값, 다른 물체는 다시 정함)**. 조임이 클수록 힘↑·서보 발열↑(그리퍼 35→53 ℃, 관절 1 34→61 ℃, 반복 시험 후). 온도 안전 기준은 사용자 지시로 80 ℃(60→75→80; 서보 자체 과열 차단이 85 ℃로 설정돼 있어 — 읽어서 확인 — 토크가 풀리기 5 ℃ 전에 멈춤)(시험 도구가 시작/종료 시 읽고 초과 시 냉각 대기). 딸깍 소리는 모터 막힘이 아니라 시험 신호 부저였음. 관절 1이 명령 498에서 5~6 눈금 어긋난 채(493) 유지 → **서보 데드밴드로 확인(해결 불필요)**: 접근 방향과 상관없이 목표 못 미쳐 3~4 눈금 앞에서 멈춤(470→498: 494, 530→498: 499~501, 498→480: 483, 480→520: 516), 읽기 흔들림 ±1. 이전 5~6은 데드밴드 3~4 + 읽기 오차. **데드밴드 보정(관절 1, 8회씩 측정): 이동 방향으로 목표를 N 눈금 넘겨 명령** — N=0: 오차 −4~+1, N=4: ±3(과보정), N=3: −3~+1, **N=2: 오차 −1~+1(채택)**. **전체 팔 측정(`servo_deadband.py`, 서보별 8회씩 N=0~4)**: 관절1 N=2, 관절2 N=1, 관절3 N=2, 관절4 N=2, 손목5 N=1(오차 ≤1), 그리퍼10 N=2(≤3, 기어 유격). **읽기 피드백 보정 구현·실기 검증(2026-10-11)**: `arm/command`와 `command_timed` 둘 다(같은 함수) — 이동이 멈춘 뒤 다시 읽어 2 눈금 이상 모자라면 (모자란 만큼 + 데드밴드 N)을 더 얹어 재명령, 최대 3회, 15 눈금 넘게 어긋나면 막힘으로 보고 포기, 그리퍼 제외(`arm_feedback_trim_*`, `tools/stm32_diagnostics/arm_trim_check.py`로 측정). 관절 ±2.3° 번갈아 4회: 보정 전(고정 N만) → 후 최대 오차 관절3 5.5 → 1.5, 관절2 5.5 → 1.5, 관절4 1.5 → 2.5(비슷, 읽기 흔들림 수준). 재시도 폭이 데드밴드보다 작으면 서보가 안 움직여서 N을 같이 얹도록 고침(처음 판은 관절3이 −3.5에서 안 움직임). **홈 자세 정밀도(2026-10-11)**: 홈 램프가 끝나면 홈 자세를 일반 명령 경로로 한 번 더 보내 두 보정이 적용되게 함 — 실기: 홈 목표 대비 관절1 −1, 관절2 +1, 관절3 −1, 관절4 −1, 손목5 0, 그리퍼 0 눈금(전부 ±1). 홈에 도착한 직후 온도는 관절3·4가 34 ℃로 낮음(홈 자세에선 버티는 힘이 작음, 앞서 74 ℃는 접힌 시험 자세에서) — 홈 자세 장시간 유지 시 온도는 E6 때 확인. **관절 3 홈 자세 발열(2026-10-11 E6 v2, 약 1시간)**: 홈 자세(토크 걸림)를 유지한 채 시험한 뒤 74 ℃(도착 직후 34 ℃) — 80 ℃ 기준·85 ℃ 차단까지 여유 6 ℃. 홈 자세 유지 방식(자세 변경/기대어 쉬기/시험 사이 토크 해제) 재검토 필요. **관절 3 발열 주의**: 접힌 홈 자세에서 토크를 걸고 버티면 몇 분 만에 74 ℃까지 올라감(토크 해제 시 1분에 −24 ℃) — 장시간 주행/대기 중 팔을 이 자세로 붙잡고 있을 때의 온도를 E6 때 같이 기록할 것. 관절 2~4는 방향과 무관한 일정한 처짐(중력)이 있음: 홈 근처 자세에서 평균 −1.5/−4.5/−1.4 눈금 — 자세마다 달라 `arm_deadband_overshoot: [2,1,2,2,1,2]`(base.yaml, `arm/command` 경로에서 이동 방향으로 적용, 단위 테스트 포함)에는 넣지 않았고, 정밀 조작 때는 읽기 피드백 보정/카메라가 맡아야 함. **발열**: 토크를 건 채 가만히 있어도 관절 1이 57→74 ℃까지 계속 오름(토크 해제하면 74→53 ℃ 1분). 관절 1은 시험 사이에 토크를 풀어 식히고(0x0B, 재기동 전 현재 위치 고정 후 0x0C), 장시간 대기 자세 유지 중 온도는 확인 필요 관절 1은 시험 중 57→61 ℃로 올랐지만 75 ℃ 기준 아래
  - [~] 토크 해제/걸기(관절 5, 2026-10-11, 3회): 해제 명령은 동작(사용자: 손목이 손으로 돌아감), 걸기도 정상(현재 위치 497에서 고정, 이후 −1 눈금 유지). **풀린 동안 위치 읽기가 갱신되지 않음**(0.3 s 간격 23회 모두 497, 손으로 돌린 구간 포함) — 서보가 토크 해제 중 위치 응답을 갱신하지 않는 vendor 서보 특성으로 추정(미확인). 티칭용 기능이고 MoveIt2는 걸린 상태의 값을 쓰므로 보류
  - [-] PWM 서보 4채널: **해당 없음** — 사용자 확인(2026-10-11): 로봇에 바퀴 모터와 팔 버스 서보 외 서보 없음(9/27 vendor 시험에서 움직임이 안 보인 이유). 펌웨어 경로(FUNC4)는 L0 시험만
  - [-] SBUS: **해당 없음/보류** — 수신기 없음(10초 청취에 프레임 0). 수신기 연결 시 `rrc_m4_io_test.py sbus`로 확인
  - [x] USB 게임패드(2026-10-11): L1 마스크 0x4000(문서 0x0400은 오타로 추정) flash 후 출력 확인. L3/R3(0x0020/0x0040)와 오른쪽 스틱 좌우도 FUNC8로 확인 — 버튼 14개·방향키 4방향·스틱 2개 전부 실기 확인(대각선만 미시험). 중립에서 버튼이 눌린 것으로 읽던 버그 수정(HID 리포트 ID 때문에 한 칸씩 밀림, 레이아웃 실측 확정) → 전 버튼·방향키·스틱 FUNC8 정상(troubleshooting/039)
  - [x] 모터 fault 핀(PD3) 극성 확정(2026-10-10): 모터 스위치 OFF → fault [1,1,1,1](드라이버 무전원), ON → [0,0,0,0]. **High = fault 확정**. uptime 331 s 동안 리셋 없음
  - [x] base_node(호스트, 수정 없이)와 연동(2026-10-10): `/imu/data_raw` 50 Hz(vendor 111 Hz), 자이로 bias 보정 후 ≈0.01 rad/s, |a| 9.43 m/s²; `/battery_state` 12.528 V; `/joint_states` 5 Hz 6관절(버스 서보 FUNC5 읽기 동작 → PE7/PE8 방향 핀 조합 OK); `/odom` 30 Hz(EKF). 오류/silent 로그 없음. 팔·모터 명령은 미시험
  - [x] 태스크 스택 여유(2026-10-11): 진단 프레임 0x24 + `rrc_m4_diag.py`, 8시간 유휴 뒤 최소 여유 255/384(`bt`), 감독 350/384, idle 102 — 모두 안전
  - [x] **장시간 안정성(유휴, 2026-10-11)**: 새 펌웨어 연속 8.00시간(01:37~09:37), 리셋·멈춤·정지 0, IMU 142만 샘플 오류 0, MCU 시계 오차 0.007 %. vendor 펌웨어가 유휴 20~50분에 멈추던 것과 대조(원인 규명은 아님). 부하 상태 장시간은 E6 병행 기록으로(`soak_log.py`)
  - [x] 배터리 값 갱신(2026-10-10): 부팅 첫 값으로 고정되던 ADC DMA 재시작 거부 수정, 실제 11.05 V 확인(troubleshooting/038)
  - [x] 냉간 부팅(전원 완전 차단 후) IMU 동작(2026-10-10): 처음엔 QMI8658 값이 멈춤 → 소프트 리셋 + 멈춘 값 감지 추가 후 정상(troubleshooting/037)
  - [x] 모터 PWM 핀 짝·방향·엔코더 부호(2026-10-10, 바퀴 띄움, RAW_PWM ±400): 4바퀴 확정 — 왼쪽 +PWM 전진, 오른쪽 +PWM 후진(vendor 규약), 엔코더 전부 +1. M2 PWM 짝이 추정과 반대였음. 중간에 M2 폭주 → 부호 가드·e-stop 유지 추가(troubleshooting/036)
  - [x] PID 속도 제어(FUNC3): 목표 0.5/1.0(구 단위) → 후반 평균 0.506/1.002, std 0.07~0.08(진동 있음, 튜닝 여지). **한 바퀴 = 3,996 카운트 실측**(30초 10바퀴+10°, 이전 1320 추정은 약 3배 틀림) → 펌웨어 반영, `MOTOR_RPS_LIMIT` 3.0. **새 값으로 4바퀴 확인(2026-10-10)**: 실제 0.5 rps 6초씩 → 후반 평균 0.496~0.509, std 0.019~0.024(진동이 이전 0.07에서 크게 줄어 게인이 실제 rev/s 단위였음을 뒷받침), 정지 포함 3.13~3.19바퀴 = 사용자 육안 "3바퀴 조금 더" 일치
  - [x] base_node(수정 없음) `/cmd_vel` 바퀴 띄움 시험(2026-10-10): 전진 vx 0.05, 왼쪽 옆이동 vy 0.05, 반시계 wz 0.3 각 2초 → 4바퀴 방향 모두 메카넘 기대대로(사용자 육안), 오류 로그 없음, 배터리 12.50 V
  - [x] 바닥 저속 주행(2026-10-10, base_node 경유, 0.05 m/s·3초): 전진 15 cm(바퀴 기준 14.4~15.1 cm, 사용자 실측 15~16), 왼쪽 옆이동 15 cm(사용자 실측), 반시계 0.3 rad/s·3초 → **자이로 51.5°(명령 51.6°), 육안 약 55°** — vendor 펌웨어에서 회전이 명령의 81%였던 것이 약 100%로(폐루프 속도 제어 효과로 추정). 직접 명령 시 바퀴 속도는 0.3~0.5초에 목표 도달. 첫 2초 시험의 "1 cm"는 재시험에서 재현 안 됨(가속 구간 + 표시 없는 눈대중으로 추정)
  - [~] 엔코더 피드백(FUNC 0x21) → base_node `wheel_twist`(2026-10-10, **RRC 경로로 결정**): `decode_wheel_feedback`, `wheel_twist_source: command|encoder|auto`(기본 command, launch 인자, encoder는 끊기면 0+경고, auto는 명령으로 폴백), 단위시험(디코드 1 + 선택 4), colcon test 119개 통과. 실기 바닥 전진 3초 2회: 엔코더 odom 14.3 / 14.7 cm, 실측 약 15 / 15.0 cm(−2 %). **E4 완료(2026-10-10, 각 5회)**: 직진 1 m 엔코더 +0.24 ± 0.41 cm(명령값 −0.68 ± 0.50), 옆이동 1 m −0.48 ± 0.16(명령값 −1.08 ± 0.13), 회전 360° 자이로 +0.5 ± 0.4°·엔코더 −7.4°·명령값 −6.1° → 이동은 엔코더, yaw는 자이로 유지(`docs/benchmarks/navigation/encoder_odom_e4_20261010.md`). **회전 보정(2026-10-10)**: wheelbase/track 0.216/0.195 → 0.2120/0.1914 → 360°×5 실측 359.6°, 명령값 +0.38°, 엔코더 −0.12°, 자이로 +0.28°(보정 전 −6.1/−7.4/+0.5). **공분산(E5)**: 엔코더 twist 분산 vx 1e-4·vy 2e-4(`wheel_twist_covariance_encoder`, 바닥 vx 순간 표준편차 0.004 m/s 근거), 명령값 모드는 0.05 유지. **E5 왕복(사각형 4 m, 3회)**: 실제 어긋남 3~5 cm·최대 4°(롤러 미끄러짐), 엔코더 단독 3.4~5.0 cm 오차, **EKF 0.1~0.4 cm**(자이로 bias 재측정 [0.2075, 0.1660, −0.0162] 후). **E6 v2 완료(2026-10-11, 30회, `docs/benchmarks/navigation/e6v2_20261011.md`)**: 스캔 매칭 출발 초기화·시험 전 costmap 비우기·통로 점검, 최종 자세는 A는 줄자, B·C는 스캔 매칭(`set_measured_scan.py`). 성공 command 6/15 대 encoder 5/15, 위치 오차 A 15.6/15.2, B 11.5/13.5, C 18.1/16.7 cm — 차이가 표준편차(1~3 cm)보다 작아 **Nav2 폐루프 시험에서 두 조건은 구분되지 않음**(종료 판정이 목표 허용 오차 0.15 m/0.4 rad와 AMCL 편향에 지배). 엔코더 odom의 이점은 개루프(E4/E5)에서만 입증됨. 다음 후보: 허용 오차를 줄이거나 AMCL 없이 odom만으로 주행하는 시험. **기본값 `wheel_twist_source` command → auto 적용(2026-10-11)**: 엔코더가 더 정확하고 비용이 없어서, 피드백이 끊기면 명령값으로 폴백(+전환 경고 로그, 첫 판단도 로그). 실기: 평상시 공분산 0.0001·속도 0.1000 ± 0.0034 m/s(측정값), 끊김 흉내 시 0.05·정확히 0.1(명령값), 빈 경고 없이 조용히 전환되던 첫 판을 고침
  - [~] (micro-ROS 실기 브링업 전 선행 조건, 2026-10-10 외부 검토로 확인) ~~① `CMD_VEL_MAX_*` 0.2·1.0으로 통일~~ ~~② NaN/Inf 거부(코어 `robot_set_*`·`enc_motor_set_speed`)~~ ~~③ 단일 활성 제어원(`robot_ctrl` owner)~~ — ①~③ 코드·호스트 시험 완료(2026-10-10, 실기 미확인) ④ `jetrover_microros`에 팔(서보·`/joint_states`) 기능 없음 ⑤ RAM 사용률·스택 여유 실측, agent 재연결 반복 시험


#### RRC 완성 + micro-ROS 적용 (2026-10-05 착수, PRD `prd/rrc-microros-firmware.md`, 시험 계획 `prd/rrc-microros-firmware-test-plan.md`)
Hiwonder 공식 문서 저장소 + 사용자가 준 디컴파일 팩을 근거로 코드/빌드까지 진행. **flash와 모터 시험은 하지 않았다(별도 승인).** 아래 `[~]`는 L0(빌드·호스트 시험)까지.
- [x] 핀맵 확정/추정 구분 — `firmware_source/PINMAP.md` (모터 PWM 8핀=TIM1/9/10/11, 호스트=USART3 PD8/9, IMU 소프트 I2C PB10/11, 배터리 ADC PB0+Vrefint 등. 재구성 패키지의 "TIM8" 오기 정정, 부저 PA4/PA8 문서 충돌은 바이너리 기준 PA8 채택). 추출 도구 `tools/firmware_re/extract_gpio.py`
- [~] core 라이브러리 `lib/core` (PID, 엔코더 모터+runaway 래치, 메카넘, robot_ctrl 안전, IMU 자동판별, 버스·PWM 서보, SBUS, 게임패드, 버튼, 부저·LED, 배터리, local_drive) — 호스트 단위 시험 통과
- [~] 프로토콜 미구현분 — 모터 서브커맨드 0x00/0x02/0x03, PWM 서보 deviation 0x07, 버스 서보 부가 서브커맨드 전부(0x07/09/0B/0C/10/12/20/22/24/30/32/34/36/38/3A), 확장 FUNC 0x20~0x23(상태/엔코더 피드백/진단/원시 HID)
- [~] RRC 어댑터 `lib/comm` — PDF 예제 프레임 골든 시험, 쓰레기/플러드/바이트 단위 입력 복구 시험
- [~] ARM 펌웨어 `app/` (HAL + FreeRTOS 정적 태스크, USB 호스트 게임패드, LCD 상태 화면, 블루투스, 버스 서보 자동 극성 탐색, 감시 태스크 IWDG) — **RRC 모드 빌드 성공**(flash 56 KB, RAM 50 KB, 경고 0), flash 안 함
- [~] 벤더에 없던 안전기능: MCU 자체 명령 timeout, e-stop 래치, 저전압 차단, task-health watchdog (위 "MCU 자체 motor command timeout / task-health watchdog" 항목의 구현본, 실기 검증 전)
- [~] 엔코더 피드백(FUNC 0x21 / `/rrc/wheel_rps`) — 위 3번 "wheel RPS feedback 추가" 항목의 펌웨어측 구현. 호스트가 이걸 읽는 쪽은 `jetrover_microros`의 `rrc_bridge`(micro-ROS 경로)만 있음, `jetrover_base`는 아직 FUNC 0x21을 안 읽음
- [~] micro-ROS: `micro_ros/build_microros_lib.sh`(Jetson 네이티브 빌드, docker 불가), 펌웨어 노드 `app/src/comm_microros.c`, 호스트 패키지 `src/jetrover_microros`(브리지+launch). 상태는 `firmware/rrc_m4/micro_ros/README.md`
- [x] 브링업(별도 승인): L2 IMU/배터리/통신만(MOTOR_ENABLE=0) → 바퀴 띄운 모터 극성/엔코더 부호 확인 → PID 튜닝 → 바닥 주행. 확인할 "추정" 목록은 `firmware/rrc_m4/README.md` — 2026-10-10~11 완료: 모터 극성·엔코더 부호·3,996 카운트/회전·PID ±0.01 rps·바닥 주행(`docs/benchmarks/firmware_bringup_20261010.md`) (2026-12-20 정리)

## 2. IMU
- [x] 0x07 packet decoding
- [x] sensor_msgs/msg/Imu, `/imu/data_raw` (약 111 Hz)
- [x] g → m/s², deg/s → rad/s
- [x] 실제 센서 축 확인 (센서 X 오른쪽, Y 뒤, Z 아래)
- [x] STM32 sensor frame → base_link 방향 변환 (x=−y, y=−x, z=−z)
- [x] gyro bias 측정, gyro bias YAML 적용, bias 자동 측정 tool (`tools/imu_calibration/`)
- [x] 3자세 축 검증, 360° 회전 검증
- [~] gyro scale 약 97%
- [~] accel magnitude 약 3% 오차 (축별 배율 차이)
- [ ] temperature별 bias 변화 분석
- [ ] 장시간 Allan variance 분석
- 마지막 두 개는 연구 목적이 아니면 우선순위가 낮다.

## 3. Odometry / State Estimation
- [x] /wheel_twist (TwistWithCovarianceStamped)
- [x] /odom_raw (command 기반 open-loop, 디버깅용)
- [x] Mecanum vx, vy, wz 처리
- [x] robot_localization 설치
- [x] EKF 설정 (`config/ekf.yaml`)
- [x] vx, vy + IMU wz 융합, open-loop 위치는 EKF에 넣지 않음 (twist 전용 입력)
- [x] /odom, odom → base_link TF
- [x] 가상 시리얼 전체 경로 검증 (`tools/stm32_diagnostics/ekf_pipeline_test.py`)
- [x] 정지 상태 실제 로봇 검증 (yaw 드리프트 약 0.8°/분)
- [~] 실제 이동 /odom 검증(왕복 3세트 후 원위치 오차 약 1 cm 이내): 바닥에서 전진/후진/좌/우/회전 완료(0.05~0.1 m/s, STM32 정상). 전진·옆 이동은 명령과 일치(0.99). 1 m 이상 직진과 속도별 반복은 남음

STM32가 encoder feedback을 보내지 않으므로 실제 이동거리가 아니라 명령 속도를 적분한 open-loop odom이다.
- [~] 실제 직진 거리 측정: 0.1 m/s × 3초 명령 30.4 cm → 실측 약 30 cm (1회). 1 m 이상은 아직
- [~] 전진 scale (`odom_linear_scale`): 0.99 → 1.0 유지 (측정 1회, 반복 필요)
- [x] 횡이동 scale: 재측정(줄자)에서 명령 30.4 cm → 실측 30 cm = 0.99 → 1.0 유지. 처음의 "44 cm"는 눈대중 오차였음(troubleshooting/010). 코드에 `odom_lateral_scale` 파라미터는 남겨 두었고 기본 1.0
- [~] angular scale (`odom_angular_scale`): 명령 적분 60° → 자이로 +48.9° (81%, 눈대중 약 45°). EKF는 자이로 yaw를 쓰므로 `odom_raw`에만 영향
- [~] 여러 속도 구간에서 오차 측정: EKF(명령 적분)는 0.05/0.1/0.2 m/s에서 일관(0.301/0.602/0.608 m). 실측(줄자)은 0.2 m/s 등 아직
- [ ] 바닥 종류별 slip 측정
- [x] (가능하면) STM32 firmware에서 wheel RPS feedback 추가 → encoder 기반 wheel odometry 전환 — rrc_m4 0x21 + base_node `wheel_twist_source: auto`(E6 폐루프 차이 없음) (2026-12-20 정리)
  - **2026-10-06 구체화(계획)**: PRD `prd/encoder-odometry.md`, 시험 `prd/encoder-odometry-test-plan.md`(E0~E6). 선행: Nav2 baseline(`prd/nav2-baseline-test-plan.md`). 현재 순서/게이트는 `docs/ROADMAP.md`.
  - [x] E0 `mecanum_forward` C++(`jetrover_base`)↔Python(`jetrover_microros/rrc_bridge.py`) 교차검증 (L0): 골든 벡터 5건을 양쪽 단위시험이 공유(2026-10-06). 두 구현의 수식 일치도 대수적으로 확인
  - [x] E1 엔코더 부호·ticks/rev 실측 (L2, ST-Link·flash 승인 필요) — 부호 확정·3,996 ticks/rev(2026-10-10 펌웨어 브링업) (2026-12-20 정리)
  - [x] E3 MCU 자체 정지 시험 (L3, 바퀴 띄움, 배터리 12.54 V, 2026-10-11, `rrc_m4_e3_test.py`): A 명령 timeout — 4바퀴 0.5 rps 중 명령만 끊으면 **1.04 s에 정지**(CMD_TIMEOUT_MS 1000), B NaN 속도 명령 3개 → rejected_cmds 0→3·바퀴 정지 유지, C e-stop — 주행 중 e-stop **0.86 s에 정지**, e-stop 중 명령이 계속 와도 0 rps 유지, 해제 후 다시 구동. **호스트 강제 종료**: base_node가 0.1 m/s로 구동 중 `kill -9`(정지 프레임 없음) → **1.30 s에 바퀴 정지**. 소유권 중재(게임패드 ↔ 호스트)는 호스트 단위 시험만(게임패드 동시 입력 실기는 안 함). 이전 시도가 `ros2 run` 래퍼만 죽여 base_node가 살아 있던 것을 확인 후 폐기하고 실제 PID로 재시험
  - [~] E2 바퀴 띄운 속도 응답 (L3) — 속도 PID 시험(troubleshooting/035~038)으로 사실상 완료, 표로 정리하지 않음
  - [ ] E4/E5 바닥 직선·회전에서 open-loop vs encoder odom 비교, EKF 공분산 근거 설정 (L4)
  - [x] E6 Nav2 Before/After 30회(v2, 2026-10-11): 결과는 위(엔코더 odom 항목)와 `docs/benchmarks/navigation/e6v2_20261011.md` — 폐루프에서 차이 없음

## 4. Robot Description / TF
목표 TF: map → odom → base_footprint → base_link → {imu_link, lidar_link, camera_link(color/depth optical), arm_base_link → arm}
- [x] **JetRover URDF 실제 메쉬로 교체 (2026-10-03)**: `~/AI_secretary_robot`(사용자의 다른 로컬 프로젝트)에
  Hiwonder 공식 `jetrover_arm_moveit` 패키지 전체(xacro+메쉬)가 있는 걸 발견, `src/jetrover_description/`로
  가져옴(`$(find jetrover_arm_moveit)`→`$(find jetrover_description)`로 치환). 손으로 쓴 박스/실린더
  placeholder(`jetrover_placeholder.urdf`로 보관)는 더 안 쓰고, `description.launch.py`가 이제
  `jetrover.xacro`를 직접 처리한다(`xacro` 설치돼 있음 확인, 패키지 의존성 추가). 상세: `src/jetrover_description/README.md`
- [x] base_footprint (EKF 프레임 = `odom → base_footprint`), [x] base_link (이제 실제 차체 메쉬)
- [x] IMU frame 개념 확정
- [x] imu_link (실제 메쉬 적용. **벤더 xacro의 `imu_joint` rpy(원시 센서축 회전)는 `0 0 0`으로 되돌림** —
  `base_node`가 이미 소프트웨어로 변환하므로 벤더 회전을 그대로 쓰면 이중 변환이 됨. translation은 벤더값=기존값과 일치 확인)
- [x] lidar_link (실제 메쉬, 벤더 xacro 값이 기존 값과 거의 동일(소수점 정밀도만 다름) — 교차 검증됨). 장착 위치 실측은 아직
- [x] **camera_link, depth_cam_link/frame — TF 트리에 들어감** (`link4`에 연결, optical 변환까지 벤더 xacro에 있음). **실제 카메라 드라이버의 frame_id와 일치 확인 완료(2026-10-04)**: `base_link→link4→camera_connect_link→depth_cam_link→depth_cam_color_optical_frame` 전부 실측 lookup_transform 성공
- [x] **arm_base_link → 5축 팔(link1~5)+그리퍼(gripper_link+손가락) 전체가 TF 트리에 들어감** (`check_urdf`로 트리 확인 완료, `joint1`~`joint5` + fixed 조인트들). 실제 서보(bus servo ID 1~5+그리퍼10)와 연결하는 컨트롤러/조인트 상태 publish는 아직 없음(14번 섹션)
- [x] robot_state_publisher (`jetrover_description/launch/description.launch.py`, `base.launch.py`에 포함) — xacro 처리로 전환 후 재검증 완료(`/robot_description` 정상 발행, 에러 없음)
- [~] RViz RobotModel 검증 — host Ubuntu 24.04 + RViz2(ROS_DOMAIN_ID=25)로 띄움, 실제 메쉬 반영 확인은 사용자 몫
- [x] TF tree 검증: `check_urdf`로 전체 트리(29개 링크) 확인 완료. `odom→lidar_link`, `odom→imu_link`, `base_link→link1~5`(실제 서보 각도), `base_link→depth_cam_*`(2026-10-04) 전부 실측 확인됨
- [x] 실측 footprint(바퀴/차체 치수를 줄자로 재검증) — 2026-10-09 완료(`docs/ROADMAP.md` 1-3). (2026-11-28 체크리스트 갱신)

## 5. LiDAR (RPLIDAR A1, 사용자 확인)
- [x] USB/serial 인식 — `drivers/ch341/`의 모듈을 설치해서 `/dev/ttyUSB*` 생성, **재부팅 후에도 자동 로드 확인**. `ttyUSB0/1` 번호는 재부팅마다 바뀌므로 by-path(`...usb-0:2.1.4:1.0-port0`)로 지정 (GET_INFO로 A1M8 fw 1.29 확인, 헬스 Good)
- [x] Jazzy driver: `ros-jazzy-rplidar-ros` 설치됨 (A1은 115200 baud 예상, 실제 시험은 포트가 생긴 뒤)
- [x] /scan (`jetrover_bringup/launch/lidar.launch.py`), frame_id `lidar_frame` (URDF에서 `lidar_link` 기준 yaw 180°)
- [x] scan frequency 약 14 Hz = **실제 회전 속도**(time_increment×720 = 74.7 ms와 일치; 이 어댑터가 A1 모터를 최대 속도로 돌리는 것으로 추정, 드라이버에 속도 파라미터 없음). 각도 해상도 약 0.64°, 720 bin(0.5°), 범위 0.15~12 m
- [x] 유효 포인트 50%의 원인: **스캔 −72°~+90°(로봇 기준 뒤쪽 약 160°)가 로봇팔 기둥/몸체에 가려짐**. 나머지 구간은 빈틈 거의 없음 → SLAM은 앞쪽 약 200°만 본다. 범위 정확도 검증은 아직
- [~] RViz(사용자 환경은 VS Code SSH라 화면 없음 → `tools/viz/snapshot.py`로 PNG 저장해서 확인, 실시간은 Foxglove 권장): `jetrover_bringup/rviz/jetrover.rviz`(Grid, RobotModel, TF, LaserScan, Odometry; 고정 프레임 odom)와 `rviz.launch.py`. 로봇 화면(:0)에서 12초 시작해 설정 오류 없음 확인, 실제 화면 확인은 사용자 몫
- [x] base_link → lidar_link → lidar_frame TF (URDF, 실제 스캔으로 방향 검증: 정면 물체 +9°(배치 오차 추정), 왼쪽 물체 +90°/+89° → 좌우 반전 없음, 재부팅 후 재확인)
- [ ] 로봇 회전하면서 scan 정합 확인
- [~] 장시간 USB 안정성 시험 — **2026-09-28: 약 30분 운영 중 USB 재연결 1회 발생**(`ttyUSB0`→`ttyUSB2`), `rplidar_composition`이 자동 복구 안 되고 `/scan` 완전히 끊김(재시작으로 회복). 원인 미확정, `troubleshooting/015` 참고. 재발하는지 계속 관찰 필요
- 완료 기준: RViz에서 RobotModel + /scan + /odom + TF 모두 정상

## 6. SLAM (SLAM Toolbox: 2D scan matching + pose graph + loop closure)
- [x] slam_toolbox 설치 (사용자 sudo로 설치 완료). 설정/launch: `jetrover_navigation`
- [x] async mode 결정 (online async, `config/slam_toolbox_online_async.yaml`: base_footprint, 12 m, 작은 움직임에도 갱신)
- [x] /scan, /odom 연결: 정지 상태에서 `slam_toolbox` active, `/map` 발행(0.05 m), `map→base_footprint` TF 정상, 경고 없음
- [x] map 생성: **키보드 조종 한 바퀴 완주, hang 없이 사각형 방 지도 완성** (`tools/viz/out/lap1_final.png`), 로봇이 출발 지점으로 복귀
- [ ] loop closure
- [x] map 저장: `slam_toolbox serialize_map`으로 `~/jetrover_ws/maps/lap1_20260922.{posegraph,data}` 저장 성공. **`nav2_map_server` 설치 완료(2026-09-22 22:31) 후 표준 `.pgm/.yaml`도 저장 성공**(`/slam_toolbox/save_map` result=0, `setup/ENVIRONMENT_SETUP.md` 참고) — 이전 기록의 "실패"는 stale이었음(2026-09-28 정정). map 재로드(`deserialize_map`으로 계속 매핑 또는 AMCL용 로드)는 아직
- [ ] 긴 복도 테스트, 반복 주행 map distortion 확인
- [ ] 성능 기록: loop closure error, 벽 직선성, 재방문 위치 오차, CPU/RAM

## 7. Localization (map_server + AMCL, Mecanum이므로 OmniMotionModel 검토)
- [x] Map Server — `src/jetrover_navigation/launch/localization.launch.py`. **2026-09-28: 단독 실행으로 확인**: `maps/lap1_20260922.yaml` 로드(67×67 @ 0.05m/cell, yaml과 일치), configure→activate lifecycle 전환 성공
- [x] AMCL — `config/amcl.yaml`(`robot_model_type: nav2_amcl::OmniMotionModel`), 빌드 성공. **2026-09-28 실제 로봇(base+LiDAR)으로 소프트웨어 연동 검증 완료**: `ros2 launch jetrover_navigation localization.launch.py`로 map_server+amcl+lifecycle_manager 전부 정상 activate, `/scan` 구독·`/amcl_pose` 발행·`map→odom` TF 전부 확인
- [x] Omni motion model — 실제 activate까지 확인(정지 상태 기준, 회전/횡이동 중 particle filter 반응은 로봇을 움직여야 확인 가능 — 아직)
- [~] Initial Pose — `amcl.yaml`의 (0,0,0) 기본값으로 정상 설정됨(`Setting pose: 0.000 0.000 0.000` 로그 확인). 이게 실제 로봇 시작 위치와 맞는지는 물리적으로 검증 안 함
- [x] /amcl_pose — 발행 확인(x=0,y=0, covariance 0, 정지 상태라 당연한 값). **주의**: 이 토픽은 `TRANSIENT_LOCAL` durability라 기본 QoS로 구독하면 조용히 아무것도 안 받는다(`troubleshooting/015` 참고)
- [x] map → odom — TF 확인(거의 identity, 로봇이 초기 pose에서 안 움직인 상태라 당연)

### AMCL 물리 검증 (PRD: `prd/slam-nav2.md`, 2026-10-04 Task 분해)
- [x] 7.1(2026-10-05): RViz "2D Pose Estimate"로 초기 pose 수동 지정, 여러 번 반복 확인함(새 지도 `lap2_20261005` 기준)
- [x] 7.2(2026-10-05, Trial 1): `NavigateToPose`로 1m 이동 후 줄자 실측과 비교 — 이동거리 amcl 89.1cm vs 실측 85cm(오차 4.1cm, 4.8%), yaw amcl 12.5° vs 실측 7.2°(오차 5.3°). 거리는 양호, **각도 오차가 상대적으로 큼** — 원인 미조사(자이로 스케일/바퀴 슬립 등 후보)
- [x] 7.3(2026-10-05): 사용자가 로봇을 손으로 들어서 다른 위치로 옮긴 뒤 `/initialpose`로 재설정 — 이건 AMCL이 "스스로" kidnap을 감지하고 재수렴한 게 아니라 **수동으로 알려준 것**이라 완전한 자동 kidnap 복구 시험은 아님. 자동 복구(`global_localization` 서비스 등)는 아직 안 함
- [x] 7.4(2026-10-05): Trial 1 수치 기록됨(위 7.2). 반복 시험(2회 이상 더)은 8.9와 함께 진행 예정이었으나 충돌로 중단(아래 8.9 참고)

## 8. Nav2 (PRD: `prd/slam-nav2.md`, 2026-10-04 Task 분해)
이번 단계는 **DWB까지만**(MPPI는 최종 단계, `prd/jetinspect-m-pipelines.md` 3절).
- [x] 8.1 Nav2 패키지 설치 확인(2026-10-04): `ros-jazzy-navigation2`+`ros-jazzy-nav2-bringup` 설치, 11개 패키지(`nav2_bringup`/`planner`/`controller`/`costmap_2d`/`behaviors`/`bt_navigator`/`dwb_core`/`smac_planner`/`regulated_pure_pursuit_controller`/`velocity_smoother`/`collision_monitor`) 전부 확인됨. `setup/ENVIRONMENT_SETUP.md` 기록
- [x] 8.2 Costmap 설정(2026-10-04): `jetrover_navigation/config/nav2_params.yaml`에 local/global costmap(static+obstacle+inflation) 작성. footprint는 바퀴 중심(±0.0975/±0.1121)+바퀴반경(0.0485)+여유로 `[[0.16,0.18],[0.16,-0.18],[-0.16,-0.18],[-0.16,0.18]]` 사각형(로봇팔은 주행중 안 움직인다는 전제로 2D footprint엔 미포함)
- [x] 8.3 Global Planner(2026-10-04): `nav2_smac_planner::SmacPlanner2D`(순수 격자 A*, mecanum이라 회전반경 제약 불필요). **플러그인 이름 오타(`/`아니라 `::`) 한 번 잡음**(troubleshooting/017)
- [x] 8.4 Local Controller(DWB, 2026-10-04): `vy_samples: 10`으로 옆이동 샘플링 열어둠(홀로노믹 활용). 속도 상한은 `jetrover_base`의 `max_linear`(0.2)/`max_angular`(1.0)과 동일하게 맞춤. **실제 옆이동이 나오는지는 아직 실주행으로 확인 안 함**(8.8에서)
- [x] 8.5 BT Navigator(2026-10-04): 기본 BT XML, `odom_topic: /odom`(EKF 출력과 일치)
- [x] 8.6 Recovery(2026-10-04): `spin`/`backup`/`wait` 설정. 실제 발동 확인은 8.11
- [x] 8.7 `jetrover_navigation/launch/nav2.launch.py`(2026-10-04): 우리 `localization.launch.py`(map_server+amcl) + `nav2_bringup`의 `navigation_launch.py`(params_file로 `nav2_params.yaml` 전달) 조합. **실제 로봇으로 전체 스택 기동 성공**(map_server/amcl/controller_server/planner_server/bt_navigator/behavior_server/smoother_server/velocity_smoother/collision_monitor/docking_server/route_server/waypoint_follower 전부 active, 중복 노드 없음 확인). `collision_monitor`/`docking_server`는 `nav2_bringup`이 끄는 옵션 없이 하드코딩으로 띄워서 공식 예시값으로 플레이스홀더 설정 추가해야 했음(docking_server는 실제 충전 도크 없음, 미사용) — troubleshooting/017
- [x] 8.8 실제 로봇으로 `NavigateToPose` 1회 성공 시연(2026-10-04): 호스트(원격 PC)의 RViz에서 "2D Nav Goal"로 짧은 거리 주행 성공. 가는 길에 호스트→Jetson DDS 디스커버리가 Jetson/호스트 양쪽의 다중 네트워크 인터페이스 때문에 비대칭으로 깨져 있던 것과, RViz의 기본 "Nav2 Goal" 툴이 Navigation 2 패널 없이는 애초에 아무 토픽/액션도 안 쏘는 설계였던 것, 두 가지를 같이 고쳐야 했음 — troubleshooting/018
- [~] 8.9 목표 위치/yaw 오차 측정, 반복 시험(3회 이상): **3회 시도, 2회 성공 + 1회 실패(충돌 없음).** 의자 경로였던 Trial 2 첫 시도는 충돌(troubleshooting/021) → 피해서 재시도해 성공. 거리오차 Trial1 4.1cm(4.8%)/Trial2 4.3cm(3.8%) — 안정적으로 양호. yaw오차 Trial1 +5.3°(과대추정)/Trial2 -6.7°(과소추정) — 방향이 매번 달라서 고정 바이어스보다는 노이즈성으로 추정. Trial 3은 장애물 없이도 목표 15.6cm 앞에서 "Goal failed"(progress checker가 근거리 미세조정을 "정체"로 오판한 것으로 추정, `required_movement_radius: 0.3`이 너무 큼 — 추가 조사 필요). 의자/저상 장애물 근처 자율주행은 8.12 해결 전까지 보류
- [~] **8.13(2026-10-06) depth 장애물 회피 + 직선 복귀 시험**: 상자(LiDAR에 안 보임)를 depth로 인식해 우회하고 `tools/nav/line_goal.py`(직선 웨이포인트)로 원래 선으로 돌아오는 동작. 로봇팔 홈 자세 변경(손목을 들어 카메라가 앞 18~51 cm를 연속으로 봄, `base.yaml`, 기준 depth 재촬영, margin 60 mm), global/local/collision_monitor 모두에 depth 소스, 상자 몸통 연장(0.3 m, 이후 0.15 m), 속도 0.12 m/s·가속 0.5, footprint 0.40×0.48(이후 0.36×0.50, 안전망은 실제 크기), BT 웨이포인트 반경 0.12. 사용자 육안: 요란함 감소·미세조정 개선·상자 안 침(마지막 RViz 시험 "얼추 됨"). 정량 시험(반복 횟수, 우회 폭, 도착 오차)은 아직 안 함 — 원인과 설정은 `troubleshooting/028`. **(2026-10-07 정정/추가)** footprint 실제 값은 0.36×0.50, 연장은 현재 0.15 m. DWB 생성기를 LimitedAccelGenerator로 바꿔 회피 동작도 달라졌으므로 회피 재시험 필요 — troubleshooting/031.
  - [~] 8.13.1 Nav2 직진 흔들림: `LimitedAccelGenerator`(후보를 현재 속도 ±0.05로 제한), `min_speed_xy` 무효 확인(0.0으로 정리). L0만, 실기 미검증
  - [x] 8.13.2 직진 A/B 실기(2026-10-09): shim + Twirling + DWB acc_lim_theta 3.0 적용 후 A(LimitedAccel) 6/6, C(Standard) 6/6. 직진 중 몸 방향 오차 중앙값 A 4.5° vs C 29.1° → **LimitedAccel 채택**. 시험 전용 BaseObstacle 0.02 조건 — troubleshooting/031 하단
  - [~] 8.13.10 DWB `xy_goal_tolerance` 0.12 추가(기본 0.25가 goal checker 0.15보다 커서 목표 앞 정지). 기본 설정 반영, 실기에서 B→A 성공으로 확인
  - [~] 8.13.11 AMCL 초기 위치 자동 추정(`jetrover_navigation/scan_match_init.py`, localization/nav2 launch에서 자동, `auto_localize:=false`로 끔). 실기 4회 사용(0.97~0.99), 모호할 때 거부 확인
  - [~] 8.13.12 DWB 데드존 가드 `min_speed_xy` 0.04 + `min_speed_theta` 0.1 (목표 앞 0.006 m/s 정지·A 끝 출발 실패 대책). A 조건 3/4 성공, 회전 4/4. 0.2는 LimitedAccel에서 회전 후보 0개라 실패
  - [x] 8.13.13 RotationShim + Twirling(10) + DWB acc_lim_theta 3.0: 지그재그(shim이 회전 중 넘김 + DWB 자체 회전) 해결, 직진 구간 방향 오차 ±2.5° 실측(2026-10-09)
  - [~] 8.13.7 local costmap scan/depth 레이어 분리(오래된 LiDAR 점이 안 지워져 통로가 막히던 문제). 실기에서 막힘 해소 확인, global은 아직 한 레이어
  - [x] 8.13.8 좁은 방 비용 균형: 원인은 가중치가 아니라 허용오차 충돌·데드존(수정됨). 기본 BaseObstacle 0.1로 직진 3/3 성공, 횡이탈 4~6 cm(2026-10-09). 회피 시 적정값은 회피 시험에서 다시 본다
  - [~] 8.13.9 정지 후 바퀴 울림(2026-10-11 사용자: 자체 펌웨어 이후 처음 한 번 잠깐 있었고 재발 없음, SWD 측정 확정은 안 함 — 다시 울리면 swd_motor_probe.sh. 이전 기록): 정지 프레임(0x03)은 바닥에서 효과 없음 → 기본 끔. 근본 대책은 자체 펌웨어에서 정지 시 PWM 0/적분 리셋 — troubleshooting/032
  - [~] 8.13.3 회피 재시험(2026-10-09, troubleshooting/034): 정면 상자 5회 실패(원인 수정) → 상자 오른쪽 20 cm 옮겨 **MPPI 3/3 성공**(15~17 s, collision_monitor 개입 없음). 우회 폭 37~42 cm로 과대(이상적 ~15) → inflation 0.40→0.25 적용, 주행 확인 전(배터리). DWB 같은 조건 비교도 남음
  - [~] 8.13.4 depth 기준 영상 홈 자세 게이트(`sparse_point_cloud`, ±0.08 rad + 1초 debounce, 벗어나면 발행 중지 → CM 정지). 실기: 팔 접힘(0.65 rad) 차단 확인, 0.04는 주행 중 백래시로 열림/닫힘 반복해서 완화함
  - [x] 8.13.5 카메라 감지거리 재설계(2026-10-09): 손목 joint4 1.6043 → 1.45, 바닥 시야 0.21~0.62 → **0.26~0.81 m**, 자기 바퀴 시야 밖, LiDAR 가림 변화 없음. 기준 depth 재촬영(이전 백업), 빈 바닥 거짓 점 0, 상자 범퍼 10/30/60 cm 모두 검출(60 cm는 아래 4 cm만). 기록 `docs/benchmarks/perception/home_pose_20261009.md`
  - [~] 8.13.14 depth 레이어 `raytrace_min_range`: 새 홈 자세의 사각지대(범퍼~8 cm)에 들어간 상자를 depth 광선이 지우지 않게(회피 단계). 2026-10-30 sim(`tools/sim/blind_zone_check.py`, 1회): 범퍼~상자 40→3 cm와 5 s 정지 내내 상자 칸 비용 100 — sim에선 지워지지 않아 대책 불필요로 보임. 실기 홈 자세 확인 대기(`docs/benchmarks/navigation/foot_clearance_sim_20261030.md` 4절)
  - [x] 8.13.15 footprint 줄자 실측(2026-10-09): 36×26 cm → 플래너 0.38×0.28(+1 cm), collision_monitor 정지 0.40×0.30 / 감속 0.56×0.44. 이전 0.36×0.50은 미실측 과대값
  - [~] 8.13.16 MPPI(Omni) 설정 `config/mppi_followpath.yaml` + `make_variants.sh`로 `nav2_params_mppi.yaml` 생성. 로드맵 4단계를 앞당김(2026-10-09 사용자 승인). 2회 시험, 튜닝 전
  - [~] 8.13.17 회피 방식(정면 유지 + 대각 이동, 회전은 큰 방향 전환에서만): MPPI 목표 근처 기준 0.35 m 적용 후 **왕복 3/4 성공**(옆 이동 15~18 cm, 몸 방향 2~11°, 2026-10-09). 실패 1회(F2-4, 48 cm 우회 후 진동): **2026-10-10 bag 분석** — 회전 직후 전역 경로가 41 cm 우회로 바뀌고, 목표가 몸 기준 왼쪽 ~75°인 지점에서 40 s 정체(경로 정상, MPPI 출력 ≈0, 몸 옆 8 cm 안 센서 점). 막은 물체는 bag에 costmap이 없어 미확정 → `straight_trial.py --bag`에 scan/depth 점/costmap 추가(troubleshooting/034). M3~M8 접촉 없음
  - [~] 8.13.18 MPPI LateralRatioCritic(메카넘 대각 45° 제한, PRD `prd/mppi-lateral-ratio-critic.md`)
    - [x] 계산 함수 + 단위시험 6개(45° 경계, slack, 후진, 배치 독립, 30° 변형) — `src/jetrover_nav_plugins`
    - [x] 플러그인 등록·로드 확인(`Critic loaded : mppi::critics::LateralRatioCritic`), colcon test 22개 통과
    - [x] MPPI 연결(weight 50, PathAlign 14→6, PathFollow 5→3)
    - [x] 판정 지표 `diag50_frac`(`tools/nav/trial_metrics.py`, 단위시험 5개, CI) → `straight_trial.py` v3 CSV. 실기 bag 재계산: 성공 회차 0~1%, F2-4 정체 40%
    - [x] 시뮬레이션 비교 시나리오 S1/S2/S3 × dwb/mppi/mppi_nolr(`tools/sim/run_scenarios.sh`, `make_variants.sh`가 `nav2_params_mppi_nolr.yaml`도 생성) — 준비만, host 실행 대기 — **2026-12-22 실행**(`docs/benchmarks/navigation/dwb_vs_mppi_sim_20261222.md`, 지금 도구 `sim_avoid_run.sh`/`avoid_trials.py`, S1·S2·S3·S4 × 5): dwb 30/30(가장 빠름, 상자 옆 몸 회전 없음), mppi 28/30(S4 AB 시간 초과 2, 상자 옆 몸 90~105° 회전·시간 약 2배), mppi_nolr 30/30. 공식 DWB 유지. 시험 중 LateralRatioCritic xtensor 불일치 segfault 수정(troubleshooting/080)
    - [ ] 실기 회피 왕복 4회: 명령 각도 > 50° 시간 비율 < 5%, 성공 ≥ 3, 최대 옆 속도/우회 시작점 비교(배터리 ≥ 10.3 V)
  - [~] **DWB 대 MPPI A/B 15회씩(2026-10-11, `docs/benchmarks/navigation/dwb_vs_mppi_20261011.md`)**: 직선 A 성공 5/5 대 2/5(MPPI 우세, 7.5 대 8.9 s), 정면 상자 우회 B 시간 37.5 대 18.7 s·방향 오차 17.5 대 8.1°(MPPI 열세, 상자 앞 망설임·옆걸음 못 씀), 대각+회전 C 위치 오차 같음·MPPI 느림(14.0 대 10.3 s). 합계 성공 7/15 대 5/15는 허용 오차 판정에 걸린 값. DWB의 CPU·속도 프로파일 미측정
  - [ ] **주행(Nav2) 단계 종료 기준 (2026-10-11 결정, 외부 리뷰 반영 — 아직 미충족)**. 현재 기본값: DWB(+RotationShim), odom `auto`, goal 허용 오차 0.15 m/0.4 rad. MPPI는 변형 파일로만 보관.
    - [~] **정밀도 — 기본값 0.10/0.08 적용(2026-10-11, 줄자 독립 확인 3~5회 남음, `docs/benchmarks/navigation/goal_tolerance_20261011.md`)**: 0.10(+DWB 0.08)이 위치 오차를 약 3.5 cm 줄임(D 10.7 → 7.1 cm, C 12.7 → 9.5 cm, 스캔 매칭 추정), A+C 대응 10회 중 9회가 10 cm 안(0.15는 2회), 정체·진동 없음, 시간 +0.8 s. 시나리오 A는 BT `RemovePassedGoals` 0.12 m 때문에 허용 오차와 무관하게 12 cm 앞에서 끝나는 하니스 효과가 있어 D(NavigateToPose)로 시험함. 원래 항목: goal 허용 오차 0.15 대 0.10. **남은 검증**: ① 줄자 3~5회로 스캔 매칭 추정이 10 cm 기준 근처에서 편향되지 않는지(독립 확인) ② 시험 순서 효과(0.10 먼저 → 0.15 나중) 확인 ③ **최종 설비 접근은 `NavigateToPose` 사용**(A의 `NavigateThroughPoses`는 BT `RemovePassedGoals` 0.12 m 때문에 마지막 목표가 일찍 지워짐 — 쓰려면 마지막 목표 처리 검증 필요). 되돌리기: `tools/nav/ab_params/nav2_params_tol015.yaml`(DWB 내부 `xy_goal_tolerance`도 0.10보다 작게, 그 밖의 값 고정) 단일 비교. A+C 10회 중 9회 이상 최종 오차 ≤ 10 cm(독립 측정: 줄자 또는 신뢰 기준을 넘은 스캔 매칭 — AMCL 추정 아님). 정체·진동이 생기면 0.15로 되돌림. 9/10은 MVP 진행용 임시 기준이지 통계적 성능 입증이 아님. `stateful: true`라 방향 정렬 중 XY를 다시 검사하지 않으므로 최종 오차는 따로 잰다
    - [ ] 방향: 허용 범위 충족 + 다음 정렬 단계(AprilTag)와 호환
    - [ ] 장애물 안전: 충돌 0, 회피 불가능하면 안전 정지/실패로 끝남(감지된 장애물로 계속 다가가지 않음). 오늘 B 25회 충돌 0(사용자 확인). 정면 상자 우회는 **알려진 한계**(느림·우회 큼·몸 회전, 원인 후보: 전역 계획 좌우 뒤집힘·shim 회전 — 추정)로 뒤로 미룸
    - [ ] 정체: 제한 시간 초과 시 목표 취소·정지가 확실한지(시험 도구는 60 s에 취소 — Nav2 자체 동작 별도 확인)
    - [~] AprilTag 연계: Nav2 도착 위치에서 태그 인식·정렬 가능(체크리스트 10) — sim 10.5 통과(정렬 단계), 실기 미시험
    - [x] 팔 발열(2026-10-17 해결): 원인은 중력이 아니라 **명령과 실제 위치가 몇 펄스 어긋난 채 헌팅** — 보정 뒤 목표를 실제 위치로 다시 명령(relax, `arm_relax_max_error` 8). 홈 4분 유지에서 전 서보 40~43 → 32~35 ℃(이전 servo 3 70~80 ℃), 처짐 없음(`troubleshooting/042`)
  - [x] 시험 도구 판정 보완(2026-10-11, `tools/nav/benchmark/trial_judge.py` + 단위시험 12개, CI 포함): 자세 출처 분리(TF/AMCL·스캔 매칭·줄자), 스캔 매칭 신뢰 기준을 초기화와 통일, 충돌 미확인은 성공 아님(`pending_collision`), 경로 잘림은 `invalid`, Nav2 실패(`abort`)와 측정 실패(`unmeasured`) 분리, 실패한 측정이 이전 값을 덮지 않음, 줄자 값 덮어쓰기 금지, `run_trial.py`가 정지 확인 후 bag 녹화 중 스캔 매칭(최종 스캔 보존), 다음 회차 시작 시 이전 회차 '충돌 없음' 확정, TF 궤적에 초기화 전 자세가 섞이던 버그 수정. 기존 기록 재판정: 6회가 신뢰 기준 미달로 판정 불가(결론 불변). **2차 리뷰 반영(같은 날)**: 정지 확인 실패면 목표 취소 + 0 속도 명령 후 재확인하고 스캔 매칭은 하지 않음(`not_stopped`, 판정 보류), MVP 접근 판정(`mvp`: Nav2 성공·정지·충돌 없음·위치 ≤ 10 cm·방향)을 15 cm 시험 판정과 따로 기록, 세션 마지막 회차 충돌 확정 `confirm_last_trial.py`. 단위시험 16개. 기존 기록의 MVP 통과는 0회(10 cm 안 3회는 정지 기록이 없어 판정 불가)
  - [ ] 8.13.6 장기: 기준 영상 차분 대신 TF/URDF self-filter + 바닥 제거(서보 백래시에 둔감하게)
  - [~] 8.13.6a 실험 바닥 필터 TF 지연: 정지 센서 시험에서 장애물 점 최대 3.621초 공백. 스레드 분리 및 입력 프레임 제한 실패; 기존 floor_aware=false 대조 50초 최대 공백 0.202초, 5cm 물체 검출 미검증 ([061](../troubleshooting/061-floor-filter-tf-stalls.md)) → 2026-11-28 재작성(최신 TF + 바닥 평면 기준 높이 + 정적 `depth_floor_origin` 발행): 실기 정지 40초 최대 공백 0.476 s, TF 누락 0, 빈 바닥 0점, 5 cm 상자 5.5 cm(공식 9.3 cm). 켜기 전 코스트맵 반영·주행 확인 남음.
- [ ] 8.10 성능 지표 기록 (**2026-10-06: 계획 `prd/nav2-baseline-test-plan.md`, 3시나리오×5회=15회, 도구 `tools/nav/benchmark/`(지표 단위시험 통과, **2026-10-10 실기 bag 4개로 analyze.py 검증**: 시간 0.1 s 이내 일치, 목표 오차는 마지막 /amcl_pose가 3~8 cm 과대 → /tf 기반으로 수정, `prd/nav2-baseline-test-plan.md`), 시험 자체는 미실시. 엔코더 odom 적용 전 baseline 용도**): CTE RMS, Goal Position/Yaw Error, Success Rate, Planning/Replanning Latency (표본 2개, 3회차 이후 집계)
- [x] 8.11 (여유 있으면) 직선/90도 코너/좁은 통로/장애물 회피 개별 시나리오 — LiDAR 뒤쪽 160° 사각지대(로봇팔에 가려짐)가 costmap에서 오탐지 안 하는지 확인 — 2026-12-22(`prd/offline-remaining-plan-20261222.md` T): 좁은 통로는 7.1(N45/N50 3/3)로 대신함. **뒤쪽 사각지대: 실기 bag 97개·costmap 3,893프레임에서 사각(실측 152~156°) 깊숙한 곳에 새 표시 0**, 경계 7° 안쪽 가장자리 37칸뿐(`docs/benchmarks/navigation/rear_blind_20261222.md`, `tools/nav/rear_blind_costmap.py`). 남은 위험은 반대 방향(사각은 지우지도 못함·후진 시 못 봄). 직선 S1(dwb) 5/5. **90° 코너 C90(벽 끝을 돌아 왼쪽으로 꺾기, 새 시나리오) 5/5, 접촉 0, 벽 최소 간격 6.7 cm, 27 s**
- [~] **8.12(2026-10-05) 2D LiDAR가 못 보는 얇은 장애물(의자 다리 등) 대응** — troubleshooting/021.
  팔을 카메라-전방 home pose로 두고(14번 참고) `sparse_point_cloud`가 `/depth_cam/depth/points_sparse`를
  local costmap의 두 번째 `observation_sources`(`depth_cloud`, PointCloud2, min/max_obstacle_height=-0.1/2.0,
  raytrace/obstacle_max_range=3.0)로 들어가도록 `nav2_params.yaml` local_costmap의 `obstacle_layer`만 수정
  (global_costmap은 그대로 — 짧은 range라 static global에 넣을 가치 없음). 홈 포즈가 로봇 자신의 바퀴를
  근접 시야에 일부러 보이게 하므로, `sparse_point_cloud.py`에 TF 기반 self-filter(`_drop_self_points`,
  `base_footprint` 기준 footprint 사각형 밖 포인트만 통과, TF 안 준비되면 그 프레임은 publish 안 함)를
  추가해 로봇 자신을 장애물로 오인(troubleshooting/020 재발)하지 않게 함.
  **실기 검증(2026-10-05)**: self-filter 단독 — raw ~3196pt→필터 후 ~2947pt, 독립 검증 스크립트로
  publish된 포인트 전부(2946개) footprint 밖임 확인. Nav2 전체 스택 기동 후 `/local_costmap/costmap`에서
  로봇 자신의 footprint 셀 값=0(free, 오탐지 없음) 확인, `observation_sources`에 `scan depth_cloud` 둘 다
  반영됨 확인, map→base_footprint TF 정상. (재시작 중 `rplidar_composition`이 `/scan`을 못 내는 채로 멈춰
  있던 걸 발견해 재시작으로 해결 — Nav2와는 무관한 별개의 행잉, 원인 미확정.)
  **실제 저상 장애물 회피 재현 시험(2026-10-05) 결과: 실패.** 물체를 로봇 앞에 두고 목표를 보냈는데,
  근접 목표 부근에서 recovery가 4회 발동했고 그중 **후진(BackUp recovery로 추정)하면서 물건을 그대로
  밀고 지나감** — troubleshooting/022. 전진 방향 얇은 장애물 대응을 위해 넣은 depth_cloud가 **후진
  방향에는 전혀 도움이 안 됨**(카메라가 전방 고정, LiDAR는 원래부터 팔에 가려 후방 160도 사각) —
  로봇 뒤쪽이 통째로 센서 사각지대라는 구조적 문제를 새로 발견. 8.12는 "전진 중 얇은 장애물"만
  부분 해결된 상태이고, 후진 충돌 문제는 미해결로 `[~]` 유지.
  **후진 안전 조치(2026-10-05, 사용자 승인 후 적용)**: DWB `min_vel_x: 0`(원래 -0.2, 후진 완전 차단) +
  `bt_navigator`의 기본 BT XML에서 `<BackUp/>` 노드를 제거한 커스텀 XML(`config/behavior_trees/
  navigate_{to_pose,through_poses}_no_backup.xml`)로 교체, `behavior_server`의 `backup` 플러그인도
  제거. 재기동해서 `backup` action server 없이 전체 lifecycle이 깨끗이 active됨 확인(troubleshooting/022).
  **두 번째 전진 재시험 결과: 또 실패 (다른 원인) — troubleshooting/023.** 후진은 더 안 했지만, 이번엔
  **아예 회피 시도 자체가 없이 물체를 비비고 지나감.** raw depth를 직접 뒤져서 원인 확인: depth_cloud는
  물체를 정확히 보고 있었는데(바닥보다 뚜렷이 가까운 depth, base_footprint 변환 시 높이 4.5~8.8cm),
  8.12에서 넣은 self-filter가 이걸 "로봇 자기 자신"으로 오인해서 지워버리고 있었음 — 풋프린트 사각형
  (x<0.16, |y|<0.18)과 바퀴 높이(~9.7cm)가 이번 물체의 위치/높이와 겹쳐서 구조적으로 구분이 안 됐음.
  **self-filter를 교체함**: XY/높이 비교 대신, 홈 포즈에서 아무것도 없을 때 미리 찍어둔 기준 depth
  이미지(`config/depth_background_ref.npy`)와 지금 depth를 픽셀별로 비교해서, 30mm 이상 더 가깝게
  찍힌 픽셀만 "새로 생긴 물체"로 판단(`tf2_ros` 의존성도 제거됨 — 더 이상 TF 변환 불필요).
  **실기 재검증(2026-10-05)**: 물체 치운 상태로 기준 캡처(유효 91.4%) → 물체 없을 때 발행 0개(바퀴
  오탐지 없음) → 물체를 다시 35cm 앞에 둠 → 397개 포인트 발행, 높이/거리 일치 → local costmap에서
  로봇 전방 0.1~0.5m가 점유(94~100)로 찍히고 로봇 자신의 풋프린트 셀은 그대로 free(0) 확인.
  **아직 안 한 것**: 이 상태로 실제 `NavigateToPose` 재시험해서 진짜로 멈추거나 돌아가는지(코스트맵
  반영까지만 확인했고, 주행 중 회피 동작 자체는 아직 재시험 안 함) — 다음에 이어서.

### 8.14 Gazebo 시뮬레이션 (PRD `prd/gazebo-sim.md`, 2026-10-09 착수, 실행은 host)
- [x] 8.14.1 `jetrover_description` `sim_mode` 인자: 기본 false 출력이 변경 전 URDF와 동일(diff), true면 바퀴 4개 continuous(y축)+구 충돌
- [x] 8.14.2 지도 → 월드 생성기(`map_to_world.py`): 점유 737칸 → 벽 167개(덮는 칸 일치), `gz sdf -k` Valid(상자 있음/없음 2종)
- [x] 8.14.3 sim xacro(ros2_control 바퀴 속도·팔 위치, 메카넘 이방성 마찰, LiDAR/RGB-D/IMU): `gz sdf -p` 변환 성공(센서 3, 플러그인 1, fdir1 4, 회전 바퀴 4)
- [x] 8.14.4 launch/브리지/EKF/보조 노드(cmd_vel→stamped, depth float→16UC1 mm, 팔 홈 유지), Nav2/localization `use_sim_time` 인자. colcon test 12개 통과
- [ ] 8.14.5 host 실행(L5-sim): 데모 → JetRover 키보드 전후좌우·회전 방향, 센서 토픽, Nav2 A→B·상자 회피를 실기 좌표로 재현
- [x] 8.14.6 방 스캔용 팔 자세: 후보 A(손목만, 0.43 m/10.7°)·B(팔 세움, 0.52 m/5.9°) 실측 비교 → **B 채택**, 이동 순서 FK 확인·실기 왕복 확인(`docs/benchmarks/perception/scan_pose_20261010.md`, `tools/scan/README.md`). `arm_set_joint.py`: 첫 명령 유실(DDS 매칭 전) 수정, 실측 기준 0.25 rad 단계
- [x] 8.14.7 방 RGB-D 스캔 녹화(`tools/scan/record_room_scan.sh`, B 자세) → host 재구성/정합 → Gazebo `room_lap2.sdf` (2026-10-14: 371 s 녹화, 정합 잔차 중앙값 4.4 cm PASS, 헤드리스·GUI에서 로봇+방 확인 — `docs/benchmarks/sim/room_scan_20261014.md`. 자동 1차본: 충돌 메쉬 자동 감량)
  - [x] 텍스처 굽기(2026-10-14: 10만 삼각형 + 2048², 카메라·PRIME GUI에서 색 확인, RTF 0.94)
  - [x] 물체 월드 `room_lap2_objects.sdf`: Nav 상자 33×22×11 cm(A→B 경로) + 팔 시험 큐브 R/G/B(스폰 0.45, 0.75, 90°), 로봇 메쉬 경로·바닥 높이·LiDAR 자기 덮개 수정(2026-10-14)
  - [x] 시뮬레이션 그리퍼 mimic 관절: ros2_control 상태 인터페이스로 등록, 큐브 집기 3/3(`tools/sim/sim_pick_check.sh`, 2026-10-14)
  - [x] 빈 곳 채움(2026-10-16, 합성): 메쉬 구멍 메우기 + 텍스처 바닥 판(`room_lap2_fill`, LiDAR에는 안 보임 — LiDAR 지표 그대로). 벽 채움은 사용자 검토로 뺌
  - [x] 새 2D 지도(같은 bag으로 slam_toolbox) + 낮은 벽 섞기(가구 아래) — LiDAR-지도 거리 중앙값 ≤ 5 cm 목표 — 2026-12-15: `bag_to_slam_map.sh`로 room1 bag 지도 → sim LiDAR 거리 중앙값 **2.2 cm**(p90 4.1, 기존 지도 9.3 cm), 목표 통과. 낮은 벽은 불필요해짐. 발견: 메쉬와 새 지도가 같이 휘어 있음(실제 방과 기하 다름, bag 회전 표류 추정). 사용자 결정으로 교체: 메쉬 world(`room_lap2*`)만 `sim_avoid_run.sh`가 새 지도 사용(상자 world·점검 순회·실기는 lap2 유지 — 상자 world가 lap2로 만들어졌고 새 지도에선 valve_t 자세가 점유 칸). 회귀 S1/S2/S4 50/50(S4 간격 5.4→6.1 cm), D 54/55·접촉 0, D10~D13 실패는 lap2 대조와 동일(지도 무관) (`docs/benchmarks/sim/new_map_20261215.md`).
  - [ ] Blender 수작업 정리(단순 충돌 형상) — 사용자
  - [x] return_to_start 왕복 지점 (1.00, 1.25) "no valid path" 간헐 실패 — 2026-12-14 원인: 지점이 낮은 상자 `object_0` 모서리에서 0.15 m라 로봇 외곽이 상자와 겹침(깊이 카메라가 상자를 그린 회차만 실패). 사용자 결정으로 **(0.70, 1.40)**(벽 0.50·상자 0.48 m)로 옮김 → 호스트 10/10 성공(97~115 s, 재기동 0). [065](../troubleshooting/065-gazebo-jetson-slow-realtime.md) 끝

### 8.15 Gazebo 회피 주행 정밀도 (PRD `prd/sim-avoidance-precision.md`, 시험 계획 `prd/sim-avoidance-precision-test-plan.md`, 2026-10-18 착수, 결과 `docs/benchmarks/sim/avoidance_precision_20261020.md`)
목표: 메카넘 옆이동으로 상자를 망설임 없이 짧게 돌아가고, 정밀 접근으로 목표 5 cm 이내 도착. 상자 = `room_lap2_objects.sdf`의 33×22×11 cm(`object_0`).
- [x] 1. 시뮬레이션 준비 (L0 + L5-sim) — 깊이 기준 영상, 정답 기록(`avoid_trials.py` GroundTruth), 지표 `avoid_metrics.py` + 단위시험 10개, 반복 실행기 `avoid_trials.py`/`sim_avoid_run.sh`/`run_variants.sh`
- [~] 2. baseline 재현 — 계획한 "DWB·MPPI × S1/S2/S4 각 10회" 표는 만들지 않았다. 대신 sim 자체의 결함(048~051, 047)을 먼저 고치며 변형별 4~6회 시험으로 진행. MPPI는 시험 안 함, 실기 B와의 비교표 없음(미완)
- [x] 3. 회피 개선 (sim, 변형별 4~6회) — 채택: 팽창 0.30, depth 지우기 끔, BaseObstacle 0.05, Twirling 30(sim 변형 `nav2_params_sim_avoid.yaml`). 폐기한 가설과 수치는 벤치마크 문서 4절. H2(경로 뒤집힘)는 최종 40회 0, H4(MPPI)는 미시험
- [x] 4. 정밀 접근 노드 — `precise_approach.py`(단위시험 8개), sim 도착 오차 1.7~1.9 cm(정답 기준), `avoid_trials.py --approach`로 연결
- [x] 5. 최종 시뮬레이션 검증 — **최종(2026-10-21, 2차 설정 + depth 지우기 다시 켬): 모든 기준 동시 만족 S2 20/20, S4 18/20, S1 10/10, 간격 최소 5.0 cm, 시간 최대 24.6 s** (벤치마크 0절). 그 전 2차(depth 지우기 끔, `nav2_params_sim_avoid.yaml`: ObstacleFootprint, local 해상도 2.5 cm, failure_tolerance 1.0, collision_monitor 감속 영역 몸 + 5 cm, troubleshooting/052): S2·S4 각 왕복 10회씩 20회, S1 10회 — 성공 50/50, 도착 오차 ≤ 1.9 cm, 간격 최소 S2 5.7 / S4 4.9 cm(5 cm 미만은 S4 1회), 시간 최대 13.4 / 21.3 s, 몸 방향 최대 9°, 뒤집힘·정지·상자 밀림 0 → 모든 기준을 함께 만족한 시행 S2 20/20, S4 19/20, S1 10/10. (1차 2026-10-20 BaseObstacle 설정은 간격 5 cm 미만 12/40으로 미달 — 벤치마크 문서 1절)
- [x] 6. 실기 검증(L4, 2026-10-25, `docs/benchmarks/navigation/real_avoid_20261025.md`): 실기 B 5회 **성공 5/5, 상자 접촉 0** (시험 변형 `nav2_params_real_test.yaml` + 정밀 접근, 출발은 사용자가 정한 자리). 3~5회차 18.6~21.3 s, 우회 42~47 cm. B02는 카메라 바닥 시야 끝 바닥 오검출로 68 cm 우회 → depth 최소 높이 0.06 m(시험 변형). **실제 위치는 진행 방향 +8~9 cm(줄자), AMCL은 1.5 cm라고 판단 — 미해결**(troubleshooting/055). 공식 설정 반영은 별도 결정
- [x] 7. (후속) 좁은 통로(폭 0.45 m 등)에서 팽창·여유가 통과를 막는지 sim 시험, S4 시간·몸 방향 이탈 꼬리 줄이기, sim 속도(RTF 0.45) 병목 측정
  - [x] 7.1 좁은 통로(2026-12-09, 공식 설정, 정답 위치, 기본 RMW(Fast DDS), 시나리오 `dyn_obstacles.py` N40/N45 추가, 각 3회): **N45 3/3**(최소 간격 7.6 cm, 11.9~14.2 s, 접촉 0), N50 3/3(7.8 cm, 11.8 s), **N40 0/3** — 전역 계획기 "no valid path"로 문 앞 약 20 cm에서 31 s 대기 후 중단(외곽 0.28 + `footprint_padding` 0.05×2 = 0.38 m에 5 cm 격자가 겹쳐 막힘, 물리적으로는 양옆 6 cm). 통과 한계는 0.40~0.45 m. 모든 성공이 목표 12.6~12.9 cm 앞에서 끝남 → 9.7. 로그 호스트 `Log/narrow_20261209`
  - [x] 7.2 S4 시간·몸 방향 이탈 꼬리, sim 속도(RTF 0.45) 병목 — 2026-12-14 병목 측정: GPU 7~21 %(병목 아님), `gz sim` 150~165 % CPU, `/clock` 벽시계 약 260 Hz(물리 1 ms)로 일 없는 노드(`cmd_vel_to_stamped` 41 %, `arm_hold` 38 %, Nav2 서버 각 15~29 %)까지 부하 — `/clock` 수신 부하로 추정(노드별 대조는 안 함). 개선 후보(clock 솎기·물리 2 ms·깊이 노드 C++) 결정 필요, 미적용(`docs/benchmarks/sim/rtf_profile_20261214.md`). **12-14 A/B(S2/S4 ×3)**: RTF base 0.40 → clock 100 Hz 0.54(벽시계 −27 %) / 물리 2 ms 0.68(−34 %), 주행 지표 동일 12/12. 사용자 결정으로 **clock_hz 기본 100 반영**(물리 2 ms는 미반영). **12-14~15 S4 20회×2(clock 100/0)**: 80구간 성공, 시간 최대 24.1/21.1 s, 이탈 최대 9.1° → 꼬리 재현 0, 닫음. 상자 간격 평균 5.40/5.66 cm(5 cm 미만 9/7) — 기존 기준선 근처 성질(8.15), clock 영향은 작음(추정).

### 8.16 Gazebo 동적 장애물 대응 — 반응형, 멈추고 기다리기 (PRD `prd/sim-dynamic-avoidance.md`, 시험 계획 `prd/sim-dynamic-avoidance-test-plan.md`, 2026-10-21 착수)
목표: 사람·굴러오는 낮은 상자·갑자기 나타난 상자에 부딪히지 않고, 멈춰서 기다렸다가 다시 출발해 도착. 기본 설정 = 8.15 최종 `nav2_params_sim_avoid.yaml`(depth 지우기 켬).
- [x] 1. 동적 장애물 시뮬레이션 (L0 + L5-sim, 2026-10-22, troubleshooting/053)
  - [x] 1.1 `room_lap2_objects.sdf`에 `person_0`(다리 r 6 cm 두 개 + 몸통), `dyn_box`(33×22×11 cm) — 일반 모델 + 중력 끔, 방 밖 (8, 8)에 세워 둠(바닥 아래로 숨기면 LiDAR에 남았음). 갑자기 나타나는 상자는 `dyn_box`를 씀
  - [x] 1.2 `tools/sim/dyn_obstacles.py`(움직임 순수 함수 + D1~D4 + `ObstacleDriver`, 단위시험 5개): ros_gz_bridge로 연결한 `set_pose`를 sim 시간 20 Hz로 호출(5.9 ms/회), 시작 조건 = 목표 후 초 또는 로봇 진행 거리. `avoid_trials.py --scenario D1..D4|dyn`, 래퍼가 브리지를 띄움
  - [x] 1.3 `check_dyn_obstacles.py`: 속도 오차 D1 1.7 % · D3 0.8 %, 사람 다리 /scan 20/20, 낮은 상자 depth 7/7. 흔적 지움은 depth 지우기 전용 점(`publish_clearing` + `depth_clear` 관측원, sim 변형 `nav2_params_dyn_clr.yaml`)을 넣어 D1 80→3칸, D3 154→0칸(즉시). **남은 3칸은 카메라 바닥 시야 끝(0.76 m) 너머라 2 s 기준 미달** — 로봇이 다가가면 지워질 것으로 추정, 3단계에서 영향 확인
  - [x] 1.4 (발견) `sim_avoid_run.sh`가 바깥 `timeout`에 끊기면 Gazebo·Nav2·브리지가 남아 다음 Nav2 기동 실패 → trap 정리·잔여 검사·서브셸 wait로 수정
- [x] 2. 시험 도구 확장 (L0 + L5-sim, 2026-10-22)
  - [x] 2.1 `avoid_metrics.dynamic_summary`: 장애물과 최소 간격·접촉(사람 = 다리 원 두 개, 상자 = 직사각형), 처음 멈춘 순간 간격, 대기 시간, 재출발 지연(장애물이 로봇 앞 통로를 벗어난 뒤 0.03 m/s까지), 통로 막힘 시간 + 단위시험 3개(전체 13개 통과)
  - [x] 2.2 `avoid_trials.py --scenario D1..D4|dyn`, CSV 열 추가, 동적 요약 표. D1 1회 스모크: 성공, 간격 24.8 cm(사람이 먼저 지나가 정지 없음)
- [x] 3. baseline (2026-10-22, `dyn_clr` = 8.15 최종 + depth 지우기 관측원, 각 10회): D1~D3 10/10씩 간격 12~33 cm지만 **정지 0회**(장애물이 0.6 m 넘게 앞에서 먼저 지나감), D4 간격 2.4~4.4 cm·대기 없음. → 멈춰야 하는 D5(사람이 바로 앞을 천천히)·D6(경로 위에 4 s 서 있다 물러남) 추가. D6 첫 설계는 사람이 비켜 가는 로봇 쪽으로 걸어 들어가 시나리오 수정(troubleshooting/054)
- [x] 4. 반응형 개선 (각 6~8회, 벤치마크 3절): 채택 H1 BT `PathLongerOnApproach`, H3 collision_monitor `TallStop`(LiDAR 전용 정지 영역), H4 depth VoxelLayer(2D 지우기가 낮은 상자를 지워 S4 간격 6.0→3.9 cm였던 회귀 해결), H4f TallStop 앞 16 cm, H5 BT 1.2배·3 s, H6 RotationShim 1.4→1.65. 폐기 H2 `approach`. 최종 변형 `tools/nav/ab_params/nav2_params_sim_dyn.yaml`
- [x] 5. 최종 검증 (2026-10-22, `docs/benchmarks/sim/dynamic_obstacles_20261022.md`): 모든 기준 동시 만족 D1 10/10, D2 10/10, D3 10/10, **D4 9/10**(1회 간격 4.8 cm, 정지 상자 기준 5 cm 적용), D5 10/10, D6 10/10 — 접촉 0, 사람 간격 최소 11.1 cm, 재출발 ≤ 1.8 s, D4 대기 5.0~5.3 s, 도착 오차 ≤ 1.9 cm. 회귀 S1 10/10, S2 20/20, S4 18/20
- [x] 6. 실기 검증(L4, 2026-10-25, `docs/benchmarks/navigation/real_avoid_20261025.md`): 사람 가로지르기 5회 접촉 0. 절차 `prd/real-avoidance-test-procedure.md`
  - [x] 6.1 준비(2026-10-25): 실기 시험 변형 `tools/nav/ab_params/nav2_params_real_test.yaml`(sim 최종 + 방향별 정지 영역 `DirStop` — `TallStop`은 sim 좁은 통로 0.50/0.60 m 0/6·실기 B 녹화에서 벽 옆 정지 위험, troubleshooting/054 6절), 카메라 launch 인자 `depth_publish_clearing`·`depth_extrude_m`(기본값 불변), `run_trial.py --approach`, 녹화 재생 부하 측정 `tools/nav/replay_load.sh`(컨트롤러 CPU 31→45 %, 10 Hz 유지), 실기 B 녹화로 정지 영역에 로봇 자신이 안 잡힘 확인. sim B'(DirStop) D5 사람 간격 평균 9.0 cm로 10 cm 기준 미달 — 실기에서 확인
  - [x] 6.2 실기(2026-10-25): B 5/5(위 8.15 6번). 사람 가로지르기 5회(D03~D07) **접촉 0, 매번 DirStop 정지 후 재출발**, 최소 간격 5.8~15.3 cm (6~7 cm는 사람이 앞면 7 cm 앞을 지나간 경우, 정지 거리 2~3 cm). 서 있다 물러남 2회: 출발 직후 잡히면 38 cm 앞 정지·3 s 대기 후 회피, 처음부터 서 있으면 대기 없이 회피(반응형 한계). 발견: 사람 앞 정지-출발 반복, 8~9 cm 지나침(troubleshooting/055)
  - [x] 6.3 공식 설정 반영(2026-10-25, 사용자 승인): 회피·안전 설정을 `nav2_params.yaml` 기본값으로(목표 허용 오차 0.10/0.08 유지), 카메라 launch 기본값 지우기 점 켬·연장 0.25 m. 변경 목록 tuning-history
  - [x] 6.4 8~9 cm 위치 치우침(2026-10-25): 스캔 매칭(줄자와 1 cm 안)은 맞고 AMCL이 이동을 5~7 % 짧게 잡음 → 정밀 접근 전 스캔 매칭 재위치(`run_trial.py --relocalize`)로 직선 1.00 m 3회 줄자 0.98 m씩(+8~9 → −2 cm)
  - [x] 6.6 재위치를 `precise_approach` 노드에 넣음(`relocalize` 기본 켬, sim 실행기는 끔, 단위시험 9개). 새 공식 설정으로 실기 B 2회·직선 2회: 줄자 1.31/1.31/1.00/0.97 m(목표 1.30/1.30/1.00/1.00), 상자 접촉 0
  - [x] 6.7 (후속) 정밀 접근(재위치 포함)을 Navigation BT(9번)/미션에 붙이기 — 지금은 노드를 따로 띄우고 따로 호출해야 함. 붙인 뒤 목표 허용 오차 재검토 — 2026-12-13 완료: 정밀 BT(9.2)를 Gazebo 미션 점검 지점·복귀에 연결, 허용 오차 재검토 9.7(공식값 유지). 실기 미션 연결은 실기 미션 단계에서
  - [~] 6.5 DirStop 정지-출발 반복 (2026-10-28 실기 D01은 필터 사고로 판정 제외, 중단): sim 시나리오 D7 추가, 재현 약함(기존 6회 중 1회). 수정안 dir3(옆으로 갈 때도 앞 몸 + 8 cm) 회귀 없음 → **실기 확인 후 공식 반영 결정**. 사람 구분은 2단계
  - [~] 6.8 (발견) 사람이 목표 근처에 서 있으면 목표 30 cm 앞에서 성공으로 끝남(Smac `tolerance` 0.25 — 막힌 목표 대신 0.25 m 안 빈 곳까지 경로). 0.25 → 0.05 sim: D7 6/6 목표 도착(1.8 cm, 사람이 비킬 때까지 대기), S2 8/8·S4 8/8·D4 4/4·D6 3/3 회귀 없음. 실기 2회 원래 목표 도달. 단 사람이 비킨 뒤 20~25 s 기어감(depth 흔적이 카메라 바닥 광선 위 높이에 남음) → `depth_scan_filter.py`(LiDAR가 보는 점을 depth에서 뺌) sim 통과, 실기 확인 대기(`camera.launch.py depth_lidar_filter:=true` + `nav2_params_real_low.yaml`) — troubleshooting/055 5절. 2026-10-26 실기 2회는 절차 문제(비킨 뒤 LiDAR 범위 안에 서 있음 / 안 비킴)로 판정 못 함, 접촉 0 — 2026-10-28 실기 D06/D07 통과(비킨 뒤 약 3 s 출발, 기어감 20~25 s→0 s, 줄자 1.02/0.99 m, 접촉 0) → 공식 반영했다가 **같은 날 필터 되돌림**: 필터가 발 점을 지워 사람 발을 밟음(troubleshooting/056). Smac 0.05만 공식 유지. 2026-10-29 필터 수정(z < 0.13 점은 항상 남김) + sim 발·옆 사람 시나리오 D8~D10: 접촉 0/27, 회귀 없음(D7 6/6·D3·D4·S2·S4·N50). 단 sim은 발 지움을 재현 못 하고, 필터 없어도 D10 발 간격 약 1 cm(056) → 2026-10-30 sim: 발이 짧은 사람 D11/D12로 사고 재현(옛 필터 1~2 cm, 새 필터·필터 없음 7~8 cm), 여유 대책 비교 local `footprint_padding` 0.05가 발 ≥ 8.2 cm·회귀 없음(`docs/benchmarks/navigation/foot_clearance_sim_20261030.md`) → 다음: 대책 사용자 결정, 실기 상자+막대 확인

## 9. Navigation BT (PRD `prd/navigation-bt.md` 확정 2026-10-28, TEST PLAN `prd/navigation-bt-test-plan.md`)
결정: C++ BT 노드 / 목표마다 지정(`NavigateToPose.behavior_tree`로 정밀 BT 선택) / 정밀 접근 실패 시 1회 재시도 후 실패 보고.
- [x] Nav2 BT 구조 이해 (기본 BT `navigate_to_pose_wait_obstacle.xml`: PathLongerOnApproach 1.2배·3 s 대기, 2026-10-22~25)
- [x] 기본 NavigateToPose BT (`navigate_to_pose_no_backup.xml` → `navigate_to_pose_wait_obstacle.xml`, 공식 기본)
- [x] Recovery BT (후진 없는 복구, 대기·costmap 비우기)
- [x] 9.1 BT 액션 노드: Nav2 내장 `NavigateToPose` 노드를 `server_name="precise_approach"`로 사용(새 C++ 불필요, PRD 설계 참조). 2026-10-29 sim에서 목표마다 정밀 접근 호출 확인
- [x] 9.2 `navigate_to_pose_precise.xml`: 주행 성공 → PreciseApproach, RecoveryNode 1회 재시도(사이에 Wait 2 s, costmap은 안 비움 — PRD). sim 강제 실패: 정밀 접근 정확히 2번 뒤 실패
- [x] 9.3 `nav2.launch.py`가 `precise_approach.py`를 함께 띄움(인자 `precise_approach`, sim은 relocalize false). 내장 노드라 플러그인 등록 불필요
- [x] 9.4 실패 이유를 결과 `error_code`에: 9101 시작 거리 초과/9102 시간 초과/9103 위치 없음, 막힘은 계획기 코드. sim: 강제 시간 초과 → 결과 9102 (`error_msg`는 비어 옴). 2026-10-30 막힌 목표(D13, 사람이 목표 위): 기본 BT 34.8 s·정밀 BT 68.6 s(1회 재시도) 뒤 208(ComputePathToPose NO_VALID_PATH), 접촉 0. 정밀 접근은 costmap을 안 봐서 목표가 사람 옆이면 발 간격 8 → 2 cm(D11) — 경로 비용 검사 후보(새 기능, 결정 대기)
- [x] 9.5 sim 검증: 정밀 BT로 직선·S2·S4·D7 각 10회 40/40, 오차 1.7~1.9 cm, 회귀 없음(S4 최소 간격 1회 4.1 cm 관찰), 강제 실패 → 2번 시도 후 9101/9102 (`docs/benchmarks/navigation/navigation_bt_sim_20261029.md`, 2026-10-29)
- [~] 9.4a 정밀 접근 안전 검사: [PRD](../prd/precise-approach-safety.md)·[시험 계획](../prd/precise-approach-safety-test-plan.md) 초안(2026-11-11). 구현·시뮬레이션·실기 미검증.
  - [x] 현재 제어 흐름과 costmap 설정 확인, 설계·시험 계획 초안 작성.
  - [x] Jazzy costmap/footprint 인터페이스와 지연 확인, 충돌 검사 방식·수치 확정 — 2026-12-14 sim(`tools/nav/costmap_latency.py`): local costmap odom·0.025 m·3 m 창, 발행 sim 0.51~0.65 s(벽시계 0.8~1.0 s), 수신 stamp 나이 ≤ 0.06 s, published_footprint ±0.22×±0.17. 표시 지연 sim 0.27 s(n=1). **지우기는 20 s 안에 안 됨**(떠난 사람 자리 lethal 잔존 — D7 오탐과 같은 현상, 053 계열). 확정: 나이 제한 1.5 s(sim)/8 s(벽시계) 유지, 쓸림 사각형+정확한 셀 겹침+margin 0.01. 1차 측정은 목표가 상자 0.17 m라 무효(기준 확인 추가). `docs/benchmarks/navigation/precise_guard_sim_20261214.md`.
  - [x] 시뮬레이션 메시 복구: 사용자 계정에 Ubuntu arm64 git-lfs 3.4.1 설치, LFS 객체 3개 checkout 및 fsck 통과(2026-11-11).
  - [~] D11 기존 동작 1회: 정밀 접근 시간 초과 2회, 목표 미도달·발 간격 3.33 cm·접촉 0. 느린 Jetson 환경으로 기존 성공 시험과 비교 불가. `docs/benchmarks/navigation/precise_safety_baseline_20261111.md`.
  - [~] D11 기준 재현: tol05 + 정밀 접근 벽시계 120초, 성공 1/1·간격 2.31 cm·접촉 0. 같은 설정 20초 재시험도 성공 1/1·간격 2.22 cm. 오프라인 swept-disc 합성 시험 5개와 읽기 전용 costmap 관찰; 제어 미연결·신선도/오탐/회귀 미검증. 상세 `docs/benchmarks/navigation/precise_safety_baseline_20261111.md`.
  - [~] sim 가드 사각 footprint 검사(12-14 사용자 결정, 988c2de): S2 BA·S4 30/30으로 회복. S2 AB 0/10, D11/D12 0/20, D7 3/10은 여전히 차단되어 회귀 미통과. 진단(40a92e6): 차단 셀은 모두 차체 뒤 모서리 바로 밖(차체 기준 −0.21, ±0.175)의 lethal 셀 하나 → self_cells.py 확인 결과 자기 관측이 아니라 실제 장애물(상자·발)이 뒤 모서리 옆에 있는 것(추정 폐기). 가드 여유 3.8 cm ≥ 실제 간격이라 차단. **사용자 결정: 정확한 셀 겹침 + margin 1 cm(bd37ce0)** → S1/S2/S4 50/50(오차 ≤1.8 cm, 회귀 해소), D7 7/10(왼쪽 1 cm 셀, 미달), D11/D12 0/20(발 2→7.2~7.7 cm·접촉 0, 목표 미도달). 12-14 판정(권장안 위임): D11/D12 통과 기준 확정(접촉 0·간격 ≥5 cm·9104) → 통과. D7 실패 3회는 Nav2가 15~19 cm 비켜 넘긴 위치에서 사람이 떠난 자리의 depth 흔적에 막힘(추정, 053 계열) → fail-safe 오탐으로 기록, 흔적 지우기는 범위 밖. 가드 기본 꺼짐 유지, 실기·공식 반영은 별도 승인. `docs/benchmarks/navigation/precise_guard_sim_20261214.md`. → **이후(12-14~15) 5차 겹침 가드와 D10으로 sim 판정 완료, 아래 [x] "발·장애물 시나리오와 정상 주행 회귀" 줄 참고. 남은 것은 실기 검증만**
  - [x] 정밀 접근 종료 시 ROS context 무효 publish 예외 조사(2026-11-11 시뮬레이션 종료 중). 868429d로 수정, 12-14 sim 70여 회 로그에서 Traceback/RCLError 0.
  - [~] sim 가드(반경 0.30 m 원) 반복 시험(2026-12-14): 발 간격 2→7~8 cm, 접촉 0이지만 D11/D12 0/20 도달, 정상 회귀 S2 0/20·S4 2/20·D7 2/10(가드 끔은 전부 성공) → **회귀 실패**, 원 외접 과보수(추정). 다음 방향(사각 footprint/반경 축소/감속) 사용자 결정 대기. `docs/benchmarks/navigation/precise_guard_sim_20261214.md`. → **이후(12-14~15) 5차 겹침 가드와 D10으로 sim 판정 완료, 아래 [x] "발·장애물 시나리오와 정상 주행 회귀" 줄 참고. 남은 것은 실기 검증만**
  - [~] 시뮬레이션 전용 기본 꺼짐 가드 구현: D11/D12 각각 1회 차단(9104), 간격 8.23/7.59 cm·접촉 0; S1 1회 성공(오차 1.80 cm); 지도 누락 9105 + 0 속도 ROS 시험 통과. 반복·시간/TF 오류·동적 장애물 및 정상 회귀 미완료.
  - [x] 발·장애물 시나리오와 정상 주행 회귀 시뮬레이션, 결과 기록 — 2026-12-15: 남아 있던 D10(가드 켬 ×5)도 9104 정지·발 간격 6.4~7.7 cm(가드 끔 0.9~3.4)·접촉 0으로 D11/D12 기준 통과. 정상 회귀 S1/S2/S4 50/50(12-14·12-15 새 지도). D7 흔적 오탐(새 지도 가드 켬 1~2/10, 막는 칸이 차체 뒤 모서리 센서 사각)은 12-16 사용자 결정으로 fail-safe 오탐 수용(troubleshooting/053 4절). 실기·공식 반영은 별도 승인. `docs/benchmarks/navigation/precise_guard_sim_20261214.md` 6차.
  - [ ] 별도 승인 후 실기 검증과 공식 반영 여부 결정.
- [ ] 9.6 실기 검증: 직선 3·상자 3, 줄자 ≤ 3 cm, 접촉 0
- [x] 9.7 Nav2 목표 허용 오차(0.10/0.08) 재검토 → 끝나면 8.16 6.7도 닫기 — 2026-12-09 sim(S1·N45 각 3회, 정답 위치): official 12.5~13.0 cm / goal05(0.05/0.04) 7.8~8.2 cm(+1 s) / 정밀 BT 1.7~1.9 cm(+2~4 s), 18/18 성공·간격 차이 없음. 오차 ≈ 허용 오차 + 약 3 cm(추정: 경로 끝이 목표 앞) → 허용 오차만 줄여서는 5 cm 이내 불가. 미션 세션은 정밀 BT 미사용(`precise_approach:=false`). **2026-12-13 사용자 결정: 공식 허용 오차 유지, 정밀 도착 BT는 점검 지점·출발점 복귀(집기 위치는 미션 생기면)에, 단순 이동·왕복 지점은 기본 BT** → `gazebo_nav_trial.py` 구간별 선택(`--no-precise`로 끔), 순회 러너 `--nav-bt`(gtest 1 추가), 관리 세션 정밀 접근 노드 켬(fe0b92a). 호스트 관리 세션 11개(이동 1·게이지 2·밸브·통로·경광등 2·복귀 2·순회 4지점) 전부 성공, 정밀 접근 12/12 오차 1.3~1.8 cm(AMCL 기준, sim은 스캔 재위치 꺼짐)·0.5~6.9 s, 재기동 0(`docs/benchmarks/navigation/goal_tolerance_sim_20261209.md` 추가)

## 10. 정밀 위치 정렬 (AprilTag + PnP + TF2) — PRD `prd/apriltag-alignment.md`(2026-12-16 결정 확정: 작업대·OpenCV aruco 36h11·±2 cm·2°·10 cm 태그), TEST PLAN `prd/apriltag-alignment-test-plan.md`
- [x] 10.1 AprilTag detector·Tag pose — `jetrover_perception/scripts/apriltag_detector.py`: aruco 36h11 검출 → **검은 사각형 바깥 경계 직선 맞춤 모서리 보정**(cornerSubPix는 안쪽 칸에 끌려 모서리가 0.2~0.4 px 안쪽, 1 m에서 각도 1.7°) → IPPE PnP(정면 태그가 π 회전이 되지 않게 y 아래 좌표로 풀고 되돌림 — OpenCV 4.6 rvec 변환이 π 근처에서 뒤집혀 6° 어긋남) → 재투영 오차 2 px 이하만 채택. 단위시험 9개: 4배 초표본 합성 영상 0.3~1.0 m·±30°에서 위치 최대 1.1 mm·각도 최대 0.59°(기준 1 cm·1°), 흐림+잡음 σ4에서도 기준 내
- [x] 10.2 ROS 노드·TF — TF `depth_cam_color_optical_frame → tag_<id>` + `apriltag/detections`(Detection3DArray). sim 고정 자세 8.5~13.7 poses/s(sim 영상 11 Hz — 실카메라 30 Hz면 max_rate 15), 태그 없으면 발행 안 함, Jetson 실카메라로 기동 확인
- [ ] 10.3 camera_info 확인(실기, 움직임 없음) — 태그 인쇄·부착 필요, 카메라 RGB 전부 0 문제(12-16) 먼저 확인
- [x] 10.4 장소 표·정차 자세 — `jetrover_navigation/config/tag_places.yaml`(workstation: tag 0, 0.10 m, 정차 0.40 m, 접근 자세; sim 값), `tag_align.py`의 standoff_goal·mean_tag·goal_error, 단위시험 7개
- [x] 10.5 Nav2 coarse approach → AprilTag fine alignment (sim 10회 ±2 cm·2°) — `tag_align.py`: Nav2 → 태그 8장 평균 → 정차 자세 → `precise_approach` → 다시 보고 허용오차 밖이면 반복(최대 3회), 실패 코드 TAG_NOT_SEEN/NAV_FAILED/APPROACH_FAILED/NOT_CONVERGED. sim 도구 `tools/sim/apriltag_fixture.py`(형상으로 만든 태그 모형), `tools/sim/tag_align_trials.py` — 2026-12-20 호스트 sim(lap2_room_box, AMCL): **정렬까지 간 회차는 전부 기준 안** — A(기본 2 cm·2°) 7/7 최대 2.00 cm·1.70°, B(정밀 접근 1 cm·1°, 태그 0.08 m) 8/8 최대 0.98 cm·0.60°. 태그 측정 오차 0.1~0.3 cm. 끝까지 간 비율 A 7/10·B 8/10 — 실패는 같은 출발점 2곳의 Nav2 접근 실패(+A 1회 태그 시야 밖). 1 cm·1°는 정렬 전용 액션 `precise_approach_fine`으로 적용(기존 2 cm·2° 액션은 그대로, bf835c6). C(기본 설정 그대로) 8/8 최대 0.90 cm·0.68°, 끝까지 8/10(실패는 같은 출발점 2곳의 Nav2 시간 초과). Nav2 시작점 실패 2곳과 실기는 남음. `docs/benchmarks/sim/apriltag_align_20261220.md`
  - 2026-12-20 출발점 5·10회 실패 원인 확정(troubleshooting/073): 10회는 시험 도구가 벽과 겹친 출발점을 고른 탓으로, 겹침 검사를 넣어 해결. 5회는 목표 옆에서 RotationShim(1.65 rad)이 로봇을 돌려 상자 옆에 갇힌 탓으로, shim 기준 3.0 rad 대조 실험에서 3/3 성공. 사용자 결정으로 접근점을 옮겨(y 1.30 → 1.43) 재시험: 5회 3/3, **전체 10회 10/10, 최대 1.08 cm·0.40°**(`Log/tag_all10fix`). 실기는 10.6
- [ ] 10.6 실기 정차 오차 5회(사용자 입회) / Desk·Charging marker는 작업대 뒤에

## 11. RGB-D Camera
- [x] 카메라 확인: **Orbbec DaBai DCW** (RGB `2bc5:0559`+시리얼 있음, Depth `2bc5:0659`+**시리얼 없음**, legacy OpenNI/SDK v1 장치)
- [x] `jetrover_perception` 패키지, udev 규칙 설치로 USB 권한 문제는 해결
- [x] ~~막힘: OrbbecSDK v2 버그~~ **해결**: `ros-jazzy-orbbec-camera`(SDK v2, apt)는 이 장치를 못 찾는 업스트림 버그가 있음
  (`orbbec/OrbbecSDK_v2#51`). **`OrbbecSDK_ROS2`의 `main` 브랜치(SDK v1.10.37)를 소스로 빌드해서 apt 버전을 오버레이**하여 해결 (troubleshooting/013)
- [x] Jazzy driver: 소스 빌드(SDK v1) `orbbec_camera` 정상 동작, `Device DaBai DCW connected`
- [x] RGB topic(`color/image_raw` 640×360 rgb8, 약 23 Hz), Depth topic(`depth/image_raw`, 약 24 Hz), IR(약 23 Hz), CameraInfo, point cloud 모두 발행 확인
- [x] RGB 영상 실측 확인(2026-10-04): 픽셀 값 정상(평균 124, 97% non-zero), 직접 캡처로 시각 확인(그리퍼+바닥, 이후 사람 발+가구 — 팔 자세와 일치)
- [x] Depth 실측 확인(2026-10-04): 팔이 접힌 최초 자세에서는 유효 픽셀 0%(카메라가 그리퍼에 너무 가까워 최소 측정 거리 미만으로 추정)였으나, **사용자가 팔 각도를 수동으로 바꾼 뒤 유효 픽셀 89%, 거리 범위 293~914mm로 정상 측정 확인** — 최소 측정 거리(~29cm) 가설이 맞았음. 최소/최대 측정 거리 정확한 스펙값은 아직 미확인
- [x] RGB/Depth alignment(2026-10-04): depth 영상에서 깊이 불연속(물체 경계, gradient>15mm) 픽셀을 뽑아 RGB 위에 겹쳐보니 신발/가구/천 등 실제 물체 경계와 픽셀 단위로 정확히 일치(오프셋 없음). 스크립트 결과: `src/jetrover_perception/verification/rgb_depth_alignment_20261004.png`. `depth_registration: true` 설정이 실제로 작동함을 확인
- [x] Camera calibration 확인(2026-10-04): `/depth_cam/{color,depth}/camera_info`의 K 행렬이 640×360 해상도에 맞는 현실적인 공장 출하값(fx=fy≈362.5, cx≈318.5, cy≈177.4, distortion 비0) — placeholder/identity 아님. color/depth가 동일 K와 `frame_id: depth_cam_color_optical_frame`을 공유(registration 확인)
- [x] TF 연결(2026-10-04): `base_link → link4 → camera_connect_link → depth_cam_link → depth_cam_color_optical_frame` 전부 `lookup_transform`으로 실측 확인됨. 카메라 드라이버가 발행하는 실제 frame_id(`depth_cam_color_optical_frame` 등)가 URDF의 프레임 이름과 정확히 일치함(Hiwonder 벤더 URDF가 Orbbec 드라이버 네이밍에 맞춰 설계됨)
- [x] RGB/Depth 이미지 직접 캡처로 시각 확인 완료(2026-10-04, 둘 다 정상)
- [x] PointCloud 시각 검증(2026-10-05): `/depth_cam/depth/points` 203,916개 포인트, Z범위 0.29~0.92m(depth 이미지와 일치). top-down/front 투영 scatter plot으로 확인 — 바닥면이 평평하게 이어지고 노이즈/이상치 없음(`src/jetrover_perception/verification/pointcloud_20261005.png`). **섹션 11 완료**
  - **주의(2026-10-05, troubleshooting/019)**: Nav2 풀스택이 같이 떠 있는 상태에서 `enable_ir`+`enable_point_cloud`를 동시에 켜두면 카메라 드라이버가 에러 없이 조용히 멈추는 현상 발견(재부팅으로도 안 풀림, USB가 아니라 Jetson 자원 경합으로 추정). 그래서 `dabai_dcw.yaml` 기본값을 `enable_ir: false`/`enable_point_cloud: false`로 바꿈 — **지금은 RGB+Depth만 상시 켜짐**
  - **대체 수단(2026-10-05)**: `sparse_point_cloud.py` 노드 추가 — depth 이미지를 8픽셀 간격으로 성기게 샘플링한 뒤 camera_info로 XYZ 투영해서 `/depth_cam/depth/points_sparse`로 상시 발행(약 2,900개 포인트, CPU 9%, Nav2 풀스택과 동시에 돌려도 문제없음 확인). PRD의 실제 depth 사용처(3D XYZ 피킹, Safety Manager)는 애초에 dense cloud가 필요 없어서 이걸로 충분
  - Depth를 눈으로 보려면 `depth_colorizer.py`가 `/depth_cam/depth/image_colorized`(JET 컬러맵, bgr8, ~7Hz로 rate-limit)로 발행 — `web_video_server`(`jetrover_perception web_video.launch.py`)로 브라우저에서 스트리밍 확인 가능

## 12. Vision AI
- Detection (YOLO nano급 → ONNX → TensorRT FP16) — PRD `prd/yolo-detection.md`, 시험 `prd/yolo-detection-test-plan.md` (2026-12-16 사용자 결정: YOLO11n COCO 사전학습)
  - [x] Y1 모델 선택·ONNX export(호스트 uv, opset 17, 정적 640) — 2026-12-16 `tools/perception/yolo/export_onnx.sh`·`verify_onnx.py`: PyTorch 대비 점수 6.4e-6·상자 2.7e-3 px
  - [x] Y2 TensorRT FP16 engine(Jetson trtexec), 엔진 단독 지연·ONNX 대조 — 빌드 6.5분(상한 3 GB), GPU 3.87 ms(p99 4.31), ONNX와 검출 동일·IoU 0.999(`verify_engine.py`)
  - [x] Y3 ROS2 inference node `yolo_detector.py`, `/detections`(vision_msgs), 단위시험 9개, 고정 사진 30 Hz 입력에서 bus·person 4 검출·예외 0. 실제 카메라 RGB가 전부 0이라 실물 장면 검출은 미확인(렌즈 가림 또는 RGB 문제, 확인 필요)
  - [x] Y4 latency, FPS, GPU/RAM/온도 측정 — 카메라 5분: 22.6 fps·버림 0, 전체 14.5/16.7 ms(추론 7.1), RSS 817 MiB(시스템 +350 MiB), GPU 11 %, tj 54.8 °C. 고정 사진(810×1080) 21.6/30.5 ms. `docs/benchmarks/perception/yolo_20261216.md`
- Segmentation (Manipulation 단계)
  - [ ] instance segmentation, mask
  - [ ] Depth ROI, invalid depth filtering, median depth
- Tracking (ByteTrack)
  - [ ] Person tracking, Object ID 유지, lost/reacquire

## 13. 3D Perception (Detection/Mask → 픽셀(u,v)+Depth → 카메라 내부 파라미터 → XYZ_camera → TF2 → XYZ_arm_base)
(2026-12-08 정리: 기존 `src/jetrover_perception/scripts/cube_detector.py`가 이미 1~3을 하고 있어 확장. 결과 `docs/benchmarks/perception/cube_3d_sim_20261208.md`)
- [x] Pixel + Depth — HSV 영역 무게중심 픽셀 + 정렬 depth(16UC1 mm), 색·깊이 프레임/시각 일치 확인
- [x] Back-projection, XYZ — `pixel_to_point`(camera_info K), 단위시험
- [x] TF2 transformation — 광학 프레임 → base_footprint, 영상 시각 TF 없으면 최근 TF(지연 ≤ 3 s)
- [x] object PoseStamped — `cubes/<색>_pose`(위치 + 윗면 yaw, 방향을 잰 프레임에서만 발행). 기존 `cubes/<색>`(PointStamped)·`cubes/<색>_yaw` 유지
- [x] depth noise filtering — 가장자리 2 px 깎기(배경 깊이 섞임), 유효 픽셀 비율 ≥ 0.3, 중앙값 ± 3σ(MAD) 밖 제거 후 중앙값. 파라미터 `depth_erode_px`·`depth_min_valid_ratio`, 단위시험 5개 추가(17개 통과)
- [~] 반복 측정 표준편차 — Gazebo 9자리 × 20회 표준편차 0(sim 깊이 카메라 잡음 없음 → 의미 없음). 실기 측정 필요(팔 관찰 자세, 승인 후)
- [~] 실제 물체 위치 오차 측정 — Gazebo 정답 대비 9자리: 평면 오차 평균 4.5·최대 7.6 mm, 방향 ≤ 0.5°, 높이 ≤ 2.1 mm. 오차가 거리에 비례해 로봇 쪽으로 치우침(옆면이 무게중심을 끄는 것으로 추정). 실기 오차는 미측정(10-18 교시값은 12-06 카메라 보정으로 무효) — **2026-12-14 윗면 중심(`top_face_centre`, 윗면 띠 백분위 2·98 % 가운데, 기본값)으로 바꿔 같은 9자리: 평면 평균 0.8·최대 1.6 mm, 높이 ≤ 0.2 mm, 거리 비례 치우침 사라짐**(`docs/benchmarks/perception/cube_3d_sim_20261214_topface.md`). sim 기준은 충족, 실기 측정 남음

## 14. Robot Arm / MoveIt2 (MoveIt2 + OMPL + RRTConnect)
- [~] **버스 서보 ID 확인(2026-09-27, raw 프로토콜 레벨, ROS2 드라이버는 아직 없음)**: FUNC5로 ID 1~5 응답(관절, pulse 0~1000↔0~240°), **ID10 = 그리퍼**(ID 6~9,11~15는 무응답). PWM 서보(FUNC4) 채널 1~4는 응답은 하지만(전부 1500 기본값) 실제로 움직여도 육안으로 아무 변화 없음 — 미사용이거나 연결 안 된 채널로 추정. 각 서보 소폭 이동(±40~60 pulse)→원위치 왕복으로 실제 로봇에서 확인함
- [x] **Arm driver — 서보 위치 읽기 (2026-10-03~04)**: `jetrover_base`(`base_node`)에 FUNC5 read-position 폴링(5Hz round-robin, ID 1~5+10)과 `sensor_msgs/JointState` publish(`/joint_states`, 그리퍼는 `r_joint`만 — 나머지 5개 손가락 조인트는 URDF `<mimic>`으로 자동 계산됨)를 추가함. 변환식 `(ticks-center)*rad_per_tick*sign+offset`은 `~/AI_secretary_robot`의 `arm_servo_state_bridge.py`(Hiwonder 공식 jetrover_arm_moveit 부속)에서 가져옴.
  sign=+1 기본값은 틀렸었다(동어반복 검증이었을 뿐 물리 방향 미확인) → `~/AI_secretary_robot`의 실제 캘리브레이션(`config/servo_calibration.yaml`)대로 **sign=-1(전 관절)로 교체, 2026-10-04 사용자가 host RViz에서 실물 팔을 직접 움직이며 최종 확인함(잘 따라옴)** — center=500/offset=0/sign=-1로 확정.
  파라미터는 `config/base.yaml`에 노출(재조정 시 재컴파일 불필요).
- [x] **Arm driver — 쓰기(이동) 명령 (2026-10-05)**: `rrc_protocol`에 FUNC5 move(sub 0x01)/torque on-off(sub 0x0B/0x0C) 프레임 빌더 추가, `base_node`에 `arm/command`(JointState, rad)·`arm/torque`(Bool) 토픽 추가. **이 로봇 첫 소프트웨어 팔 이동**(그 전까진 전부 손으로 돌림). 기본 `arm_command_enabled: false`로 꺼둠(안전).
  안전장치: 모르는 관절/읽기 없는 관절/`arm_max_step_rad`(0.35) 초과 스텝이면 **명령 전체를 거부**(부분 실행 없음), pulse를 `arm_pulse_min/max`(100~900)로 클램프, 서보 프레임 간 150ms 큐잉(연속 프레임 유실 확인됨).
  실기로 알아낸 것: 서보 load_state 응답은 ~~`1=힘빠짐/0=걸림`~~ **(2026-10-05 정정: 1=걸림/0=풀림, 토크 서브커맨드도 0x0B=해제/0x0C=걸기, troubleshooting/027)**이고, **토크만 켜면 서보가 자기 내부에 저장된 옛 목표값으로 튀어버려서** 토크 ON 직후 반드시 "현재 위치로 이동" 명령을 보내야 한다(hold). 참고: `~/AI_secretary_robot`의 `ros_robot_controller_cpp/src/board.cpp`(Hiwonder 공식, FUNC5 서브커맨드 전체 표).
- [x] **Home pose(주행용 자세) 확정 (2026-10-05)**: joint1~5 = `[0.0, -0.553, 1.688, 1.671, 0.017]` rad, 그리퍼 닫힘. 카메라가 로봇 자기 바퀴(14.5cm)부터 바닥까지 끊김없이 보여서, 기존에 안 보이던 로봇 바로 앞 구간(troubleshooting/021의 저상 장애물 사각지대)을 depth로 커버함. `/scan` 가림은 기존과 동일(약 49%, 악화 없음). joint2/3를 더 접어보기도 했으나 `arm_pulse_min`/`arm_pulse_max` 안전 클램프에 걸리고 근접 거리도 오히려 나빠져서 기각 — 지금 값이 탐색 범위 내 최선.
  `base.yaml`의 `arm_home_pose_rad`에 기록, `arm_move_home_on_start`(기본 false)를 켜면 기동 시 처진 자세에서 0.3rad/스텝으로 서서히 복귀 — 실기 2회 종단 검증함(토크 ON+hold 후 스텝 이동, "arm reached home pose" 로그 확인). 평소엔 꺼둠(그림 8.12/Safety Manager에서 실제로 쓸 때 켜는 걸로).
  **아직 안 한 것**: depth를 Nav2 costmap 관측 소스로 실제로 연결하는 것(8.12), MoveIt2/IK
- [x] **URDF 실제 메쉬/조인트 반영 (2026-10-03)**: `jetrover_description`에 Hiwonder 공식 메쉬+xacro 통합 완료(4번 섹션 참고). `joint_limits.yaml`은 `~/AI_secretary_robot/src/control/jetrover_arm_moveit/config/joint_limits.yaml`에 이미 있음(가져오기는 아직 안 함). ID3은 pulse=5로 끝단 근접 — 안전 pulse 범위 확정은 아직
- [x] IK — 자체 URDF IK `tools/sim/arm_ik.py`(위치 + 그리퍼 축, 홈 자세 시작값)를 `tools/manipulation/pick_detected.py`가 써서 sim 집기·13 큐브에 사용. MoveIt kinematics 플러그인(TRAC-IK/pick_ik)은 Servo에서만 (2026-12-20 정리)
- [~] MoveIt Setup Assistant (2026-10-06): `src/jetrover_manipulation/`에 SRDF/kinematics(TRAC-IK)/joint_limits/OMPL/controllers/launch(plan_only|real)를 Humble 참고 설정에서 Jazzy용으로 작성, SRDF-URDF 일치 검증·빌드까지. **MoveIt 설치 후 plan_only 계획 시험 통과(관절/위치 목표, 실행 없음). 5자유도라 TRAC-IK 대신 KDL position_only_ik 사용.** 충돌 매트릭스는 host Setup Assistant로 재생성해 합침(그리퍼 연동부는 수동 보존), host RViz 연동·충돌 검출 확인.
- [x] PlanningScene, Collision model — SRDF 충돌 행렬(Setup Assistant 병합), `pick_detected.py`가 바닥을 CollisionObject로 `apply_planning_scene`에 추가 (2026-12-20 정리)
- [~] RRTConnect, Pose goal — RRTConnect가 기본 플래너(`ompl_planning.yaml`)로 관절 목표 계획: T7 실기 12/12, sim 집기. **MoveIt pose goal은 안 씀**(IK로 관절 목표를 만들어 보냄) (2026-12-20 정리)
- [~] 실제 arm trajectory (2026-10-06): 실행 브리지 + base_node `arm/command_timed` 구현, 단위 7개·dry_run 종단 시험 통과. **실기 왕복 시험 통과**(joint1 ±0.10, joint2 ±0.15 rad, 4/4 SUCCESS, 배터리 9.97 V). RViz 큰 목표/그리퍼/충전 후 반복은 아직.
- [x] Gripper (ID10으로 확인됨)
- [x] **팔 제어 경로 확정 + 접촉 파지 (로드맵 5단계, PRD `prd/arm-control-path.md`, TEST_PLAN `prd/arm-control-path-test-plan.md`, 2026-10-11 PRD 작성 — 구현 전)**
  결정: 제어 경로 A 확정(`trajectory_bridge.py → arm/command_timed → base_node`), ros2_control은 MVP 이후 PoC. 접촉 파지는 base_node 통신 경로 + 취소·피드백 Action, 파지 중 ID 10 배타 제어, 접촉 감지 신뢰성 확인 전에는 3 cm 큐브 프로파일(+16)만 제한 사용(다른 물체로 일반화 금지). **측정 안 한 값은 "미정(측정 후)"이며 확정값이 아니다.** 순서: 폴링 벤치마크 → 접촉 감지 검증 → 파지 Action → MoveIt 실기 통합.
  - [x] T1 폴링 벤치마크 완료(2026-10-11, 읽기 전용, `docs/benchmarks/arm_poll_bench_20261011.md`): 5·12·20·30 Hz + 5 Hz 재측정을 로봇 정지·base_node 단독과 실운용 부하(로봇+카메라+Nav2)에서 60 s씩. IMU 50.5 Hz·base_node 루프 불변, 프레임 유실 0, 지연 3~5 ms, 서보 무응답 5~8 %가 모든 속도에서 비슷(성공률 92~95 %, 같은 5 Hz의 구간 간 잡음 약 3점) → **20 Hz를 기본값으로 채택**(서보당 갱신 0.3 s, 최대 공백 0.9 s). 팔이 움직이는 동안은 미측정(T7에서 확인). 구현: `arm/servo_stats`(서보 응답 프레임 실제 도착 시각 기준)·`arm/servo_stats_reset`·`arm_poll_hz` 실행 중 변경·`ServoStats` 단위시험 7개·벤치 판정 규칙 단위시험 10개. 원래 항목: `arm/servo_stats`(서보별 응답 시각·누락) + `arm_poll_bench.py`. 5·12·20(·30) Hz에서 서보별/그리퍼 응답 주기, 누락, IMU 수신률, 시리얼 부하, `cmd_vel` 지연 기록. (`arm_poll_hz`는 서보 하나씩 읽는 타이머 주기라 서보당 갱신 = 6/Hz. 12 Hz는 2026-10-06 실기에서 사용(manipulation README)했으나 정량 측정 없음. 읽기 전용이라 `arm_command_enabled:=false`·홈 이동 끔. `arm/servo_stats`는 서보 응답 프레임이 실제 도착한 시각 기준)
  - [ ] T2 그리퍼 우선 폴링 — **보류**(T1 결과로 20 Hz면 그리퍼 0.3 s 갱신·최대 공백 0.9 s; 접촉 감지에 필요한 주기는 T3에서 정함. 파지 상태 기계가 ID 10을 직접 읽는 방식도 후보, 그리퍼 단독 20~50 Hz는 미측정. 필요 없으면 만들지 않음)
  - [x] T3 접촉 감지 검증 실기 완료(2026-10-11, `docs/benchmarks/arm_contact_validate_20261011.md`): 큐브 **25/25** 감지(놓는 자리·기울기를 바꾼 10회 포함; 제안 창 [505, 545] 안 23/25, 접촉 520~535, 많이 기울인 2회는 382·492로 창 밖 = 안전 분류; 기울기 약 10°는 영향 없음·25°는 −5·45°는 −33), 빈 닫기 5/5 오판 0, 손가락 4/4 창 밖(438~486, 창 아래 끝과 10~15 펄스), 읽기 30 % 주입 시 잘못된 접촉 0·4/5 안전 중단, 조임 +16 유지 14/15(1회 4 펄스 변동). 제안: 창 [505, 545] 임시, 유지 확인을 파지 성공 조건에 포함. 기울기 각도는 눈대중. 원래 항목: 큐브 위치 반복, 빈 닫기(끝점 693) 오판, 손으로 막기, 응답 누락 주입
  - [x] T4 브리지 안전성 완료(2026-10-11, 실로봇 없이): ① 관절별 신선도 — `arm/servo_stats`의 서보별 실제 응답 경과 시간(`joint_age_limit_s` 1.5 s, 20 Hz 최대 공백 0.9 s 기준), 한 서보만 침묵해도 중단 ② `BusyGate`로 목표 수락 원자화(동시 20 요청 50회 반복에서 매번 1개만 수락), 예외 후 해제, 120 s 오래된 토큰 인수 ③ 그리퍼 hold 금지(팔 관절만 hold). 단위시험 13개 추가(총 20, CI 포함) + 실제 노드 스모크(팔·그리퍼 동시 목표 1개만 수락, joint3만 9 s 침묵 → 코드 -1로 중단, 복구 후 재수락). 팔이 실제로 움직이는 동안의 동작은 T7. 원래 항목: 관절별 신선도(오래된 개별 관절 거부), 목표 수락 경쟁 조건(`_busy` 잠금 없음)·예외 시 해제, 파지 중 그리퍼 hold 금지
  - [x] T5 `GraspStateMachine` 완료(2026-10-11/14, 순수 C++, **시뮬레이션 증거이며 하드웨어 증거가 아님** — 실기는 T6): `include/jetrover_base/grasp_state_machine.hpp` + `src/grasp_state_machine.cpp` + `test/test_grasp_state_machine.cpp`(시나리오 26개, 시뮬레이션 그리퍼). 정상 파지→HOLDING 유지·소유권 유지, 빈 닫기/창 밖/시작 위치 불량→FAILED·조임 안 함, 읽기 누락·150시드×30 % 무작위 누락에서 가짜·잘못된 접촉 0, 온도 ≥ 80 ℃ 시작 거부(명령 0)/진행 중 중단, 타임아웃, 상태별 취소 정책(CLOSING→처음 위치, SQUEEZE→접촉 위치), HOLDING 이상은 지면 근처에서만 열기·**공중(들어 올림/모름/어긋남 6가지 × 취소·통신 장애·고온 3가지)에서는 어떤 명령도 보내지 않고 `needs_user`**, 닫힘 끝 너머 조임 금지, Release는 HOLDING에서만(공중 이상 뒤에도 가능), R6 상태별 제어권 표. 결정: 들어 올림 판정=호출자 플래그+자세 병행(모르거나 어긋나면 들어 올림), Release=HOLDING 전용 동작(T6에서 서비스 `arm/release`로 노출). 전체 `jetrover_base` 172개 통과(회귀 0). **임시값(실기 전 확정 아님)**: 접촉 창 [505, 545](T3 n=25), 조임 +16(3 cm 큐브만), 유지 ±3(T3: 24/25), 제한 시간 30 s(PRD 초안 8 s는 T3 닫기 12.6~15.1 s라 항상 시간 초과), 통신 두절 1.5 s(T1 최대 공백 0.9 s). 원래 항목: 정상/빈 닫기/접촉 창 밖/타임아웃/응답 누락/온도 80 ℃/취소
  - [x] **T7 MoveIt 실기 통합 완료(2026-10-15)**: 관절 목표 12/12(≤ 0.025 rad), 이름 자세 10왕복 20/20, 그리퍼 10/10, IMU 끊김 0, **집기 시퀀스 4/5**(실패 1 = 큐브 위치 어긋남), 서보 최고 79 ℃(온도 중단은 사용자 결정으로 끔). 고침: 브리지 신선도 오판(`servo_stats` 1 s → 0.2 s), `pick_ik` 미설치. 추가: 관절 온도 감시, 쉬는 자세 `rest_upright`(servo 3 80→45 ℃/4분, servo 2는 안 식음). `docs/benchmarks/moveit_t7_20261015.md`
  - [x] `cube3cm` 임시값 확정(2026-10-15): 창 [505, 545]·조임 +16·통신 두절 1.5 s·80 ℃ 유지, 유지 허용 ±3→±4, 제한 시간 30→20 s(빠른 접근 전제). HoldNotStable 때 실제 흔들림을 로그·피드백에 남김. L0 196/196, L1 22/22(기본값·확정값). 근거 `prd/arm-control-path.md` 7절
  - [x] 파지 속도: 빠른 접근(465까지 0.8 s + 멈춤 감시) — 실기 큐브 10/11, 닫기 중앙값 7.8 s(이전 19~21 s), 빈 닫기 12.7 s(이전 23 s). 큰 물체 막힘은 L0/L1만(`docs/benchmarks/arm_grasp_speed_20261015.md`, 2026-10-15)
  - [x] **T6 완료(2026-10-15): L2 2부(취소·배타 제어·이상) 실기 통과 — 닫는 중 취소 3/3(시작 위치 복귀), 조이는 중 취소 2/2(접촉 위치 유지), HOLDING 중 그리퍼 명령 20회 거부(대조: Idle에선 움직임), 타임아웃 2/2, 고온 시작 거부 2/2(`docs/benchmarks/arm_grasp_l2_faults_20261015.md`). 실기 미실시: HOLDING 중 고온·통신 두절(안전하게 못 일으킴, L1만), 지면 열기 경로(자세 기반 들어 올림 판정 미구현 → 항상 열지 않음). 남은 별도 항목: `GraspProfile` 임시값 확정, 닫기 속도(19~21 s vs 제한 30 s), 서보 범위 밖 읽기(troubleshooting/041).** 이하 2026-10-14 기록: c1 `GraspController` 어댑터(허용 판정 표 R6, 단위시험 10개) · c2 base_node 연결(`arm/grasp` Action, `arm/release` 서비스, `arm/grasp_state`/`arm/object_lifted` 토픽, ID 10 배타 제어·팔 가드·토크/홈 이동 거부·보정 재시도 중지, 파지 중 ID 10 직접 읽기 25 Hz와 온도 1 Hz, `jetrover_interfaces` 신설) · 온도 읽기 코덱 · c3 브리지 파지 중 목표 거부. **L1(가짜 RRC 장치 pty, `tools/stm32_diagnostics/grasp_l1_test.py`) 22/22**: 파지 성공(접촉 523), 알 수 없는 프로파일·두 번째 파지·HOLDING 중 그리퍼 명령 20개 거부(대조 시험으로 가드 때문임을 증명), HOLDING 중 팔 허용, 공중 고온에서 명령 0, Release 후 Idle, NoContact·Cancelled·TempHigh. **L1이 찾은 결함 2개를 고침**: ① 시작 전에 받아 둔 낡은 온도·위치로 Check를 통과(82 ℃인데 5 s 전 40 ℃ 값으로 시작) → `start()`에서 버리고 새 응답을 기다림(회귀 시험 추가), ② 제 시험이 스텝 제한(0.35 rad)을 가드 거부로 착각 → 대조 시험으로 교정. **시뮬레이션/가짜 장치 증거이며 하드웨어 증거가 아님.** 남은 것: L2 3 cm 큐브 파지(HOLDING 유지, 관절 1 흔들기, 취소·고온), `GraspProfile`의 임시값 확정, 파지 속도. **L2 1차 실기(2026-10-14, `docs/benchmarks/arm_grasp_l2_20261014.md`): 파지 5회 중 4회 성공**(실패 1회는 사용자가 큐브를 놓지 않아 빈 닫기 → `NoContact`, 의도된 동작), 접촉 525~526, 유지 변동 2~3 펄스, Release·Idle 복귀 매회 성공, 닫기 19~21 s(제한 30 s에 여유 10 s뿐), 그리퍼 온도 40→50 ℃. **2차: 파지 3/3 + 관절 1 ±10° 흔들기 중 그리퍼 변화 0~1 펄스, 큐브 유지**(HOLDING 중 팔 이동 허용이 실기에서 동작). 합계 8회 중 7회 성공. HOLDING 중 취소/고온 실기는 남음(가짜 장치 L1에서만 확인). 원래 항목: 전용 `arm/grasp` Action(기존 FJT 그리퍼는 유지, `GripperCommand`는 쓰지 않음) + 상태별 제어권(HOLDING에서만 팔 이동 허용, 성공 후에도 ID 10 소유권 유지, 명시적 Release로 반환) + 상황별 해제 정책(지면 근처만 자동 열기, 들어 올린 상태는 열지 않고 사용자 개입) + 피드백 보정과 비충돌 회귀
  - [x] T7 MoveIt 실기 통합: 관절 목표 10회 연속 성공(≤ 0.05 rad), 그리퍼 10/10, 시리얼/IMU 오류 0, 서보 온도 < 80 ℃ — 위 "T7 완료(2026-10-15)" 줄과 같은 항목 (2026-12-20 정리)

## 15. Grasp (1차: Segmentation + Depth + Geometry + Rule-based)
- [~] **카메라로 찾아 집기, Gazebo(2026-10-17~18)**: Gazebo MoveIt 연동(`arm_mode:=moveit`, moveit_t7 14/14) → 색 큐브 검출
  `cube_detector.py`(오차 xy 0.2~0.4 cm, 단위시험 5개) → `pick_detected.py`(look_floor → IK → MoveIt → 닫기 → 들기 → 바닥 재확인).
  **3자리 3/3 × 2회**(로봇 기준 (0.27, 0.12)·(0.18, 0.05)·(0.18, −0.11), 들어 올린 큐브 z 0.227). 고침: 손끝 높이(목표 링크가 손끝보다
  3.5 cm 위 → `--grasp-z` 0.045), 시뮬레이션 그리퍼 effort 1000 → 2(큐브가 튕겨 나감), 거짓 "PICKED"(troubleshooting/043).
  `docs/benchmarks/sim/pick_detected_20261018.md`. **실기 남음**: 실제 큐브 HSV 확인, `--gripper real`, 사용자 입회
- [x] **카메라로 찾아 집기, 실기 자동 집기 3/3(2026-10-18 오후)**: 게임패드 조그(`tools/manipulation/gamepad_jog.py`)로 4자리 교시 → 카메라 검출과 잡힌 그리퍼 중심의 차이로 보정(실기 기본 `--offset −0.035 +0.026`, `--tip-z 0.034`) → 왼쪽·오른쪽·가운데 각 1회 성공(사용자: 가운데 잡음, 가운데 자리 미세하게 뒤쪽). 고침: 아침 햇빛 빨강(H 167) 범위, 든 큐브 오판(x < 0.18 제외), 조그 결함 9개(`troubleshooting/045`). 남음: 반복 횟수·다른 조명, `--place` 실기, 팔 자세 오차 근본 원인. `docs/benchmarks/arm_teach_20261018.md`
- [~] **카메라로 찾아 집기, 실기(2026-10-18 오전, 모델 보정만으로는 미성공)**: 검출은 실기에서 동작(TF 지연 3~7 s → 0.06 s로 고침). 실기 팔·카메라가 모델보다 **+3.4 cm 높고 카메라 +4.9° 더 숙임**(바닥 평면 7자세 + 손끝 줄자) → `--floor-z −0.034`·`pitch_offset_deg 4.9` 적용, IK 목표를 손끝으로(`tool=0.036`). 집기 5회 시도 모두 실패(위치는 맞고 손가락이 닫히며 바닥에 닿음, 서보 82 ℃). 내일: 큐브를 0.24~0.26 m로 당겨 기울기 3° 자세에서, 벌림/닫힘 손끝 높이를 줄자로 실측. `docs/benchmarks/arm_floor_calib_20261018.md`, `troubleshooting/044`
- [x] Object centroid, orientation estimate(2026-10-18): 색 큐브 중심 + 윗면 각도(`cubes/<색>_yaw`, 최소 면적 사각형, 시뮬레이션 오차 0.0°, 실기 ±45° 근처는 흩어짐), 손목을 큐브 면에 맞춰 집기(|joint5| ≤ 0.45, 카메라 장착부 충돌). Gazebo 8/8, 실기 4/6(실패 2는 위치 1 cm·밀린 큐브). `docs/benchmarks/arm_cube_yaw_20261018.md`
- [~] pre-grasp / grasp / retreat pose: 위 0.15 m → `--grasp-z` → 위 0.15 m(시뮬레이션)
- [x] top grasp, side grasp(2026-12-14): top grasp는 위 항목들로 동작. side grasp는 **해당 없음**(사용자 결정) — 5축 팔로 손끝 축을 수평·방사로 두고 바닥 큐브(z 0.015)에 닿는 해가 없음(오차 11~75 mm, joint2 한계 1.65), 수평 집기는 x 0.32~0.38·z ≥ 0.10에서만 가능. `tools/sim/side_grasp_reach.py`
- [x] collision check(2026-12-14): `pick_detected.py`가 MoveIt planning scene에 바닥 상자를 넣음(4985166). 바닥 아래 목표(neg_floor)는 IK/계획 거부로 확인(Gazebo). 큐브 자체 충돌 객체와 실기는 미적용
- [~] grasp success verification: 들어 올린 뒤 바닥을 다시 봐서 큐브가 남아 있으면 실패(시뮬레이션에서 실패 2/2·성공 6/6 판정 일치). 2026-12-14: 몸 쪽으로 밀린 큐브(x 0.177) 거짓 PICKED → 기준 0.18→0.16 m. sim 집기 신뢰도 하락(약 4/23, 든 큐브 낙하, troubleshooting/071) → sim DetachableJoint 부착(사용자 결정, `grasp_attach:=true`·`--attach`, 손가락 사이일 때만)으로 7/7. 12-15 맨손가락 A/B 30회(bullet·effort 0.5·마찰 2/5): 1/30 — 마찰은 원인 아님, mimic 손가락 위치 구동 추정 → 부착 유지(troubleshooting/071). 쥐는 힘은 실기에서
- [ ] (고도화) AnyGrasp / GraspNet 계열 비교 — 우선순위 낮음

## 16. MoveIt Servo / Visual Servoing (PRD `prd/moveit-servo.md` 승인 2026-11-28, TEST PLAN `prd/moveit-servo-test-plan.md`. Gazebo 먼저, 키보드 → 시각 서보, 제어 축 x·y·z·pitch)
- [~] S1 설치·설정·launch — S1.1 완료, S1.2·S1.3은 [~](아래) (2026-12-20 정리)
  - [x] S1.1 호스트에 `ros-jazzy-moveit-servo` 설치(sudo, 사용자) + `setup/ENVIRONMENT_SETUP.md` 기록 — 2026-11-28 호스트·Jetson 모두 2.12.4. 호스트에 `pick_ik`도 필요(없으면 "No IK solver"로 안 움직임)
  - [~] S1.2 (작성·Jetson 단독 기동 확인, Gazebo 미검증) `jetrover_manipulation/config/servo.yaml`(planning frame base_link, 끝점 end_effector_link, 출력 `/arm_controller/joint_trajectory`, use_sim_time)
  - [~] S1.3 `servo.launch.py`(robot_description·SRDF·kinematics 공유) + 0 명령 정지 확인 — 0 명령 10 s 끝점 이동 0(2026-11-28 Gazebo). 홈 자세 코드 4(근접 감속) 원인 = 그리퍼 손가락 `r_link`↔카메라 받침 6.5 mm → `self_collision_proximity_threshold` 0.005로 해결(관절 조그 0.257/0.3 rad, troubleshooting/066). 실행 `tools/sim/servo_trial_run.sh`(호스트)
- [~] S2 5축 x·y·z·pitch 축 제한 방식 결정 — 2026-11-30: **Servo twist 입력은 5축 팔에서 구조적으로 불가**(특이점 계산이 6축 가정, 범위 밖 읽기 → 항상 비상정지, 임계값 무관, troubleshooting/066). 관절 조그 입력은 동작 → 후보: 자체 4행 야코비안 변환 → Servo 관절 조그(안전 기능은 Servo 유지). **2026-11-30 구현·측정**: `servo_cartesian_bridge.py`(4×4 야코비안 DLS → joint1~4 관절 조그, 단위시험 6) + Gazebo 컨트롤러 끝점 속도 허용. 시작 자세 joint2 −0.4/joint3 1.3/joint4 1.2에서 16회: 이탈 ≤ 7.2 mm 16/16, 정지 ≤ 0.5 s, 이동 비율 x·y 0.71~0.74 / **z·숙임 0.50~0.68(미달)** — 원인 확인 남음(`docs/benchmarks/sim/moveit_servo_20261130.md`) — **2026-12-09 재시험(방향별 시작 자세, 사용자 결정)**: 손실 원인은 관절 한계 정지(코드 6, `servo_timeline.py`로 확인), 한 자세로 8방향 불가(격자 탐색). 방향별 자세 + z+ 0.025 m/s·숙임+ 0.1 rad/s로 24회: 한계 정지 0, 이탈 ≤ 4.8 mm 24/24, 정지 ≤ 0.5 s 24/24, 이동 0.73~0.82(x·y·z) / 숙임 0.69~0.71 → **22/24**(숙임 2회 1 % 미달). 남은 고른 ~25 % 부족 = Servo 궤적 창 `max_expected_latency` 0.2 s 지연(소스·타임라인 확인) → 0.1 A/B: x+ 0.89~0.92, 숙임− 0.84~0.87(기준 통과). **2026-12-13 사용자 결정으로 `servo.yaml` 0.1 반영**(시뮬 기준, 나머지 6방향·S4는 0.1로 미측정, 실기 연결 시 재측정)
- [x] S3 키보드 Cartesian 조작 노드(`servo_keyboard.py`): 키→TwistStamped, 놓으면 0, 속도 상한, 단위시험 — 2026-12-09 L0: w/s·a/d·r/f·t/g = x·y·z·숙임 ±, 스페이스 정지, ]/[ 속도 배율, `/servo_cartesian_bridge/cmd`(base_link) 50 Hz. 터미널은 키 놓음 사건이 없어 자동 반복이 끊기면 놓은 것으로 봄(첫 입력 뒤 0.55 s, 반복 중 0.15 s), 상한 0.05 m/s·0.3 rad/s, 끝날 때 0 명령. 단위시험 9 통과, 빌드·설치 확인. Gazebo(`servo_keyboard_trial.py`, pty 키 주입, 32회): 방향 32/32, 상한 초과 0, 이탈 ≤ 2.9 mm, 놓음→0 명령 0.11 s, **놓음→관절 정지(0.01 rad/s) 시뮬 0.9~1.0 s — 0.5 s 미달**(지연 0.1에서 0.8~0.9 s). **2026-12-13 사용자 결정: 정지 = 끝점(숙임) 속도 < 명령의 10 %, latency 0.1 반영 후 재측정 24회 — 방향 24/24, 상한 초과 0, 이탈 ≤ 2.1 mm, 놓음→10 % 미만 시뮬 0.05~0.3 s(통과)**, 관절 0.01 rad/s까지는 0.7~0.9 s(참고). `docs/benchmarks/sim/moveit_servo_20261209.md` 추가 3 — **2026-12-14 정정: 12-13 "0.05~0.3 s"는 같은 TF를 두 번 읽은 측정 착시**. 사용자 결정(정지 = Servo 출력 관절 속도 < 직전 10 %, 브리지 timeout 0.1)으로 재측정 24/24 **0.279~0.315 s 통과**, 방향 24/24·이탈 ≤ 2.1 mm. 끝점은 Gazebo 위치 추종 꼬리로 0.8 s 안팎(참고). `docs/benchmarks/sim/moveit_servo_s4_s6_20261214.md`
- [x] S4 안전: 관절 한계 여유·특이점 감속/정지·충돌(자기·바닥)·명령 timeout·작업 영역 상자 — 2026-12-14 sim 21회 전부 통과: 브리지 가드(`servo_cartesian_bridge.py` `GUARD_DEFAULTS`, 런타임 파라미터, `~/guard` JSON, 단위시험 14) — 바닥(손끝 기준 +3 cm) 3.06~3.15 cm, 몸 상자 진입 0(x 0.1716), 작업 상자 x 0.378, 특이점 조건수 204~207에서 정지(조건수 기준, 사용자 결정), 관절 최대 1.668(Servo 코드 6), 가드 끈 자기 충돌은 Servo 근접 감속으로 차체 5 mm 앞 정지, timeout Servo 출력 0.283~0.291 s. 도구 `tools/manipulation/servo_safety_trial.py`
- [x] S5 시각 서보 노드(`cube_servo.py`): `cubes/<색>` → 큐브 위 ~~0.12~~ **0.16 m**(2026-12-14 사용자 결정, 깊이 최소 0.2 m) 목표 비례 제어, 포화, 도착 판정, 검출 끊김 정지, 시간 제한, 단위시험 + Gazebo 3자리×3회 — 2026-12-14: 단위시험 9, **도착 9/9, 정답 대비 0.6~2.1 mm, 3.1~5.7 s**. 가림 정지: Servo 출력 10 % 미만 0.37~0.45 s(6/6 ≤ 0.5 s), 끝점 0.8~0.88 s → Servo 출력 기준을 S5에도 적용(사용자 결정 2026-12-14) → 통과. 끝점 꼬리는 실기에서 다시 잼. 이전 0.58~0.72 s는 시험 도구의 /clock 정체(f36f93e로 고침). 윗면 중심 검출 사용
- [x] S6 시각 서보 도착 → `pick_detected.py` 집기 단계 연결 1회 이상 성공 — 2026-12-14 Gazebo 3자리: 도착 3/3(0.8~2.3 mm), 집기 1/3(PICKED z 0.226). 실패 2는 sim 그리퍼 낙하(troubleshooting/071, 서보 무관). `docs/benchmarks/sim/moveit_servo_s4_s6_20261214.md`
- [ ] (다음 PRD) 실기 팔 Servo: 짧은 이동 시간 스트리밍 명령 경로, 관절 읽기 주기, 지연 측정, L3

## 17. Mission Behavior Tree (BehaviorTree.CPP)
- [x] **점검 순회 BT** — PRD `prd/mission-bt.md`(2026-12-06, 사용자 결정: 점검 순회 / BT.CPP + Python 액션 / 대시보드 임무 종류 / 지점 실패는 기록 후 다음), TEST PLAN `prd/mission-bt-test-plan.md`
  - [x] B1 `jetrover_mission` 패키지(BT.CPP 4.10) + `jetrover_interfaces/action/InspectStation.action` + CI 목록·apt 의존성 — 2026-12-06 Jetson 빌드(-j1) 통과, behaviortree_ros2는 없어 자체 `RosActionNode` 템플릿
  - [x] B2 BT 노드(C++): NavigateToStation(Nav2 액션), InspectStation(점검 액션), Record 결과/실패, CheckRobotReady, AbortRequested + gtest(가짜 액션 서버) — 실패 사유 nav2_aborted/nav2_timeout/inspection_unavailable 등, unknown은 판정으로 기록
  - [x] B3 트리 `trees/inspection_tour.xml` + `mission_bt_runner`(stdin cancel/pause/resume, `/mission/abort`, MISSION_STAGE/RESULT 출력) + 시나리오 시험 — gtest 9개(전부 판정·주행 실패 1회 재시도 후 기록·재시도 성공·주행 시간 초과 목표 취소·점검 불가·취소·비상 중단·일시정지 후 중단 지점 재실행·준비 안 됨) 5회 반복 전부 통과(2026-12-06)
  - [x] B4 Python 점검 액션 서버(`station_observer.observe`·경광등 판정 감쌈) + 단위시험 + Gazebo 단일 지점 1회 — `tools/mission/inspection_action_server.py`(경광등은 `observed`, 판정 불가는 unavailable), 단위시험 9, 2026-12-07 Gazebo 정지 로봇 액션 호출 4/4 정답(`tools/sim/tour_station_check.sh`)
  - [x] B5 순회 전용 점검 지점 3~4곳 등록·모형 배치(goal_clearance + 낮은 물체 겹침 확인), 정지 로봇 판정 정답 — gauge_t(0.35, 1.05, 서쪽 벽, 여유 0.49 m)·valve_t(1.80, 0.20, 남쪽 벽, 0.46 m) + 기존 stack_light_a·aisle_a. 정지 판정 게이지 3.2/7.5·밸브 0°/90° 4/4 정답, 눈금판 중심 기존과 같음(320, 180)
  - [x] B6 관리 세션 `inspect_tour`(시나리오 프리셋) — 호스트 3회 연속 성공, 주행 불가 지점·취소·비상 중단 — 2026-12-07 호스트: 정상 3회 연속 성공(판정 4/4씩, 회당 약 3.5분), 이상 1회(밸브 닫힘·게이지 7.59·통로 막힘 전부 이상 정답), 도달 불가 1회(blocked_t `nav2_aborted` 기록 후 gauge_t 계속), 주행 중 취소 2.2 s·비상 중단(발행 후 약 2 s) 즉시 종료, 남은 프로세스 0(`tools/sim/tour_interrupt.py`). 오판 0. 발견·수정: 실행기 종료 데드락(070), Fast DDS 상태 전환 응답 유실 → 두 lifecycle 관리자 대기 + 최대 2회 재실행(067)
  - [x] B7 대시보드 임무 종류·지점별 결과·기억 저장 + 기존 단일 지점 임무 회귀 — 2026-12-08 대시보드 재시작(사용자 승인) 후, 같은 백엔드의 격리 시험 서버(`browser_test_server.py`, 실제 Gazebo 작업자 → SSH → 호스트)로: `inspect_tour unreachable` 성공 (준비→주행→점검→주행→점검 단계 표시, stack_light_a 관측·blocked_t nav2_aborted 실패·gauge_t 3.254 bar 정상), 기억 4줄(임무·경광등·실패·게이지) 1회씩, Firefox 상세 화면에 순회 결과표·단계 이력 확인. 단일 임무 회귀: 게이지 3.198·밸브 열림·통로 정상·경광등 관측·navigate_demo 성공. **return_to_start는 1회 nav2_aborted**(호스트 재현 1/2) — 왕복 지점 "no valid path", 이번 변경과 무관한 기존 경로 문제로 065에 미해결 기록. 운영 대시보드(로그인)로 직접 돌린 것은 아님
- [~] Gazebo 경광등 점검: `prd/gazebo-stack-light.md`, 시험 `prd/gazebo-stack-light-test-plan.md` (2026-11-16 사용자 승인).
  - [x] 대시보드 Gazebo 자동 준비 (`prd/dashboard-gazebo-auto-start.md`, 2026-11-17): 격리 환경·가상 경광등 자동 생성 및 임무 완료/취소 시 정리. 사전 수동 실행 없는 API→주행→점검 1회 성공, 준비 중 취소 1회 및 잔여 프로세스 없음. 반복·강제 종료 검증은 남음. **2026-12-22 반복·강제 종료 완료(`prd/offline-remaining-plan-20261222.md` R)**: 경광등 점검 5회 연속 5/5. 주행 중 강제 종료 3종 — Jetson 작업자 ssh SIGKILL(2 s 만에 interrupted, 8 s 안에 잔여 0), 호스트 관리 세션 SIGKILL(수정 전 임무가 끝나지 않고 Gazebo·Nav2·bag 고아 → 세션 표식 + 감시 프로세스로 4 s·잔여 0, troubleshooting/078), 시험 서버 SIGKILL 후 재시작(4 s 만에 manager_restarted, 10 s 안에 잔여 0). 시험 `test_dashboard_auto_gazebo.py --kill-navigation ssh|session|server`
  - [x] RGB 영상의 색별 점등·소등·깜빡임 판정과 불충분 관측 처리, 합성 영상 L0 시험 4건 통과(2026-11-16). 임계값은 시뮬레이션 시험용이며 Gazebo 영상 검증·연동은 이후 작업.
  - [~] 별도 Gazebo 시험 월드·모형과 실제 가상 카메라 영상 검증: 고정 카메라에서 세 색 점등·소등과 초록 깜빡임 확인. 주행 후 로봇 카메라로 on/off/on과 off/on/off 조합 확인(2026-11-16). 로봇 카메라 깜빡임 및 실기는 미검증.
  - [~] Gazebo 주행 뒤 점검 실행 및 결과·실패·취소 처리: 브라우저 점검 중 취소, Gazebo 점검 중 관리자 재시작·영상 브리지 중단 시험 각 1회 통과(2026-11-16). 반복 기동 오류 재현 시 라이프사이클 서비스 응답 전송 시간 초과 확인; 시험 준비 판단 오류 수정 후 전체 임무 3/3 성공. 응답 전송 실패의 근본 원인·장시간 안정성은 미확정.
    - 격리 기동 대조: 같은 탐색 조건에서 공유 메모리 사용 0/3, 미사용 3/3. Gazebo 전용 루프백 UDP로 우회 후 대시보드→주행→점검 3/3 성공, 대시보드 서비스 재시작 및 API 확인. SHM 내부 원인과 장시간 안정성은 미확정(`prd/gazebo-stack-light-test-plan.md`).
  - [~] 관제 화면의 점검 종류·단계·색별 결과 표시: 임무 생성, 주행/점검 단계 및 결과·미확인·실패 사유 구현. 격리 Firefox→Gazebo 주행→카메라 결과 표시 1회와 점검 중 취소 1회 통과(2026-11-16). 더 많은 조합과 반복 검증은 남음.
- [~] 임무 생성·실행·관제: `prd/mission-management.md`, 시험 `prd/mission-management-test-plan.md` (2026-11-15 사용자 승인). 처음에는 하드웨어 없는 모의 임무, 실제 로봇 연결과 시험은 별도 게이트.
  - [x] 모의 전용 요청 검증과 상태 전이 순수 로직 구현 및 L0 시험 (`tools/ops/backend/mission_contract.py`, `tools/ops/test_mission_contract.py`, 2026-11-15). 실제 모드 거부, 취소 경쟁과 종결 불변성 확인. DB 중복 처리·API·실제 ROS 계약은 이후 작업.
  - [x] 중복 요청, 임무/이력 스키마·API 계약 및 실패·복구 규칙 구체화: `prd/mission-management-contract.md` (2026-11-15, 설계 대조). 해당 DB·API·동시성 검증은 미구현이며 다음 작업에서 수행.
  - [x] 격리 DB 기반 모의 임무 관리자와 원자적 상태·이력 저장, 단일 실행 및 재시작 복구: `/tmp` SQLite 전용 `tools/ops/backend/mission_simulator.py`, 격리 시험 7건(2026-11-15). 명시적 단계 진행 시제품이며 MySQL·서비스·API 연결은 이후 작업.
  - [x] 모의 임무 생성·실행·취소, 현재 단계와 이력 API 및 대시보드 연결: 임시 SQLite 시제품·API·화면 구현, 격리 API 시험과 Firefox 조작 확인(2026-11-15). MySQL 영속화와 키셋 페이지 조회는 2026-11-17 완료(19번 웹 관제 보완). 2026-12-20 정리: 기존 Firefox 임무 시험의 Gazebo 단계 실패는 시험 코드가 낡은 탓이었다. 대기 조건 경쟁과 a6524d2 단계 이름 변경을 고쳐 3/3 통과(troubleshooting/072, 해결).
  - [x] 격리 SQLite 모의 장애·동시성·취소·재시작 및 Firefox UI 검증과 문서화 (2026-11-15): 관련 단위/ASGI 23건 통과, Firefox 격리 생성·성공·이력·취소 2회 통과. MySQL 및 실기 검증은 별도.
  - [~] 실제 임무 시나리오·권한·안전 게이트 확정 후 BT/ROS 어댑터와 시뮬레이션: 대시보드 API→격리 Gazebo 주행 연결 및 시작점 반복 2/2 성공(2026-11-16, `docs/benchmarks/sim/mission_dashboard_gazebo_20261116.md`);  주행 단계 후보의 격리 가짜 Action 시험(2026-11-15) 및 Gazebo/Nav2 직접 목표 시험(2026-11-16): 첫 목표는 90초 취소, 목표 부근 재시도 29.4초 성공(`docs/benchmarks/sim/mission_navigation_20261116.md`). 실제 임무/권한·안전 게이트, BT·관리자 연동, 반복 성능 및 실기는 미구현·미검증.
  - [ ] 별도 승인과 안전 준비 후 L2~L5 실기 및 통합 검증.
목표: FetchObject = CheckRobotReady → NavigateToDesk → AlignToDesk → DetectObject → EstimatePose → Pick → VerifyGrasp → NavigateToUser → Deliver
- [x] BehaviorTree.CPP — `jetrover_mission`(BT.CPP 4.10, 위 B1~B3) (2026-12-20 정리)
- [x] Mission Manager — `mission_bt_runner` + 대시보드 임무 관리자(`mission_simulator.py`/MySQL, B6·B7) (2026-12-20 정리)
- [~] Navigate / Detect / Grasp Action wrapper — NavigateToStation·InspectStation 완료(B2), Detect·Grasp BT 노드는 아직(FetchObject 단계) (2026-12-20 정리)
  - FetchObject Gazebo: PRD `prd/fetch-object.md`, 시험 계획 `prd/fetch-object-test-plan.md`(2026-12-20 사용자 결정: 색 큐브를 사용자 지점에 내려놓기)
    - [x] F1 인터페이스(`AlignToTag`·`FetchSkill` action), 트리 `fetch_object.xml`, BT 노드, gtest — 2026-12-20: `mission_bt_runner --mission fetch`, 노드 `AlignToTag`·`DetectObject`·`PickObject`·`VerifyGrasp`·`PlaceObject`·`CheckFetchReady`·`RecordStep`. 한 단계라도 실패하면 임무 실패(`failed_step`·`reason`), 집기 재시도는 검출부터, 일시정지는 무시. gtest 10개(전체 성공·정렬 실패 시 팔 정지·재시도·확인 실패·사용자 구간 실패·시간 초과 취소·비상 중단·취소·일시정지·서버 없음), 기존 순회 12개도 통과
    - [x] F2 스킬 서버 `tools/mission/fetch_action_servers.py`(`align_to_tag`·`fetch_skill`), 단위 시험 — 2026-12-20: 기존 스크립트를 하위 프로세스로 실행(`tag_align.py --skip-nav`, `pick_detected.py`에 단계 옵션 `--detect-only`·`--target`·`--no-check`·`--verify-only`·`--place-at` 추가, 옵션 없으면 기존 동작 그대로). 취소·시간 초과 시 `move_action`·정밀 접근 목표를 먼저 전부 취소하고 하위 프로세스를 SIGINT→SIGTERM→SIGKILL. 단위 17개 통과, 도메인 77에서 기동·잘못된 목표 거부 3종·정렬 취소(2.7 s, 남은 프로세스 0) 확인. Jetson에서 LOCALHOST 탐색 범위를 쓰면 Fast DDS Wi-Fi 전용 설정 때문에 노드끼리 못 찾는다(시험할 때 주의)
    - [x] F3 sim 동시 기동(Nav2 + MoveIt + 태그 + 큐브), RTF 측정 — 2026-12-20 호스트 `Log/fetch_f34_check`: 액션 서버 준비, 태그·초록 큐브 검출(base_footprint 기준), RTF 평균 0.53(F5c 5회 동안 평균 0.42). 메쉬 월드는 빨강 오검출이 있어 sim은 초록(troubleshooting/074)
    - [x] F4 단계별 1회씩 — 2026-12-20: 첫 시도는 집기 시간 초과(제한 늘림), 운반 중 depth 게이트 정지는 stow로 해결(075). F5c 5회 모두 전 단계 ok(`fetch_completed`)
    - [x] F5 끝단 5회 중 4회 이상 성공 — 2026-12-20 F5d(`Log/fetch_f5d_one`, 놓기 전 쥠·놓은 뒤 10 cm 확인 포함): **4회 연속 통과**(놓은 오차 9.93 / 3.74 / 9.15 / 5.01 cm, 회당 333~359 s) → 5회째 결과와 무관하게 4/5 이상. 5회째는 시험 도구의 gz 위치 읽기가 빈 응답을 받아 도구가 멈춰 기록 못 함 → 재시도 추가(b31e85d). 1·3회가 10 cm에 가까워 놓기 정밀도 여유는 작다. 이전 기록: 2026-12-20 F5c(precise BT) 3/5(놓은 오차 1.8/12.1/7.6/3.8/59.4 cm): detach 유실 1회, 운반 중 낙하 1회(원인 미확인)는 성공으로 잘못 보고됐다 → 놓기 전 쥠 확인·놓은 뒤 10 cm 확인 추가(ab5b198, 시험 계획 기준). 
    - [x] F6 취소·비상 중단 — 2026-12-21 호스트 sim(`Log/fetch_f6f_cancel`, `fetch_f6f_abort`): 집기 중 팔이 실제로 움직일 때(직전 1 s 관절 1.2~1.4°) 취소 → MoveIt 궤적 정지까지 0.14 s, 비상 중단 → 0.07 s, 두 번 모두 팔은 0.6 s 안에 정지(기준 2 s), 상태 canceled·aborted. 앞선 시도는 측정이 틀렸다: 고정 지연은 MoveIt 계획 중(팔 정지)에 걸렸고, gz CLI는 한 번에 약 2 s라 1 s 확인 불가 → `/joint_states`로 측정하고 팔이 움직이기 시작하면 보낸다. `ros2 topic pub` CLI로 중단을 보낸 시도는 팔이 4 s 더 움직였다(CLI 기동 지연으로 추정, 떠 있는 노드에서 보내면 0.07 s)
    - [x] F7 대시보드 `fetch_object` 임무 — 2026-12-21: 임무 종류·큐브 색 선택·팔 작업 단계(`gazebo_manipulation`)·결과(단계별·Gazebo 큐브 위치·오차)·기억(물체 위치) 구현, 시험 9개. 관리 세션을 대시보드 작업자와 같은 SSH 명령으로 직접 실행: 처음 2회는 Cyclone 참가자 번호 부족으로 정렬 실패(troubleshooting/076) → 고친 뒤 **7단계 모두 성공, 놓은 오차 6.06 cm**. 12-21 대시보드 화면 배포(백업 `dist-backup-20261221-070008`)·재시작. **끝단 시험** `tools/mission/test_dashboard_auto_gazebo.py --kind fetch_object`(격리 대시보드 서버 → 실제 작업자 → 호스트 Gazebo): 준비 → 주행 → 팔 작업 → 주행 → 팔 작업 → 성공, 7단계 ok, 오차 6.32 cm, 기억에 물체 위치 저장 검사 추가. Firefox `tools/ops/test_mission_browser.py`: 큐브 색 선택 → parameters, 팔 작업 단계 표시, 결과 카드(실제 결과) 통과. G 1회차에서 기억 `cube_green (0.22, 0.63) … 5.1 cm` 확인
- [x] Retry, Timeout, Fallback, Recovery, Cancel — B3 gtest: 주행 실패 1회 재시도 후 기록·다음 지점, nav2_timeout, stdin cancel/pause/resume, B6 취소 시험 (2026-12-20 정리)
- [x] Emergency abort — AbortRequested 노드 + `/mission/abort`, B6 비상 중단 시험(대시보드에는 failed·emergency_abort로 전달) (2026-12-20 정리)

- [~] 관제·기록·운영 개발 환경(2026-11-12 착수): `prd/operations-environment.md`, 시험 `prd/operations-environment-test-plan.md`. 읽기 전용 FastAPI/React, 사용자 MySQL, 지표/시작 이벤트 기록, ROS 센서 모니터, 백업·수동 rosbag·안정성 시험 도구, 부팅 사용자 서비스 구성. DB 중단·복구·백업 복원 및 격리 ROS 시험 통과, 1분 12표본 오류 0. 실기 센서/재부팅/장시간 부하 및 로봇 제어 연결 미검증. `tools/ops/README.md` 참조.

## 18. FastAPI Backend (React → REST/WebSocket → FastAPI → ROS2 Bridge → Robot)
관제 대시보드 백엔드로 운영 중(아래). 상세: `prd/jetinspect-m.md` 17절, `prd/jetinspect-m-pipelines.md` 18절.
- [x] FastAPI project — `tools/ops/backend/app.py`(관제 대시보드 서비스 `jetinspect-dashboard`, 로그인·권한 포함) (2026-11-28 갱신)
- [~] /api/status·/api/missions(생성·취소·일시정지·재개·이벤트)·/api/events·/api/metrics 구현(모의·Gazebo만). **실기 `/api/navigation/goal`·`/api/robot/stop` 없음** — 실기 임무 모드 자체가 없음(`mission_contract.py`는 simulation·gazebo만) (2026-11-28 갱신)
- [x] WebSocket — `/api/ws`(2026-12-20, `ops_routes.py`): 경보·이벤트·검출 변경 요약을 2초 주기로 확인해 바뀌면 푸시. 연결 시 접속 주소·출처(항상)·세션을 검사하고 주기마다 세션을 재확인(로그아웃·만료 시 닫음). 화면은 푸시 때 다시 읽고, 끊기면 5초 폴링 + 3초 뒤 재연결. 시험: 거부 3종·변경 푸시·로그아웃 닫힘(`test_ops_routes.py`), Firefox 폴링 대체(`test_ops_browser.py`). 운영 반영 완료(2026-12-20 19:12, 사용자 승인): dist 재빌드(이전 dist는 `~/.local/share/jetinspect-ops/dist-backup-20261220-191226`) + dashboard·ros-monitor 재시작. 운영 DB에 alerts·locations·detections가 생성됨: 위치 6건, 꺼 둔 LiDAR의 오류 경보 1건, 검출 0건(센서 전용 기동이라 YOLO 없음). 로그인하지 않은 접속은 `/api/alerts` 401, `/api/ws` 403으로 거부됨. 로그인한 상태의 실시간 알림 표시는 사용자가 브라우저에서 확인
- [~] ROS2 bridge — `ros_monitor.py`(읽기 전용 센서 구독). 실기 Nav2/팔 Action Client 없음, Gazebo는 SSH 작업자(`gazebo_worker.py`) (2026-11-28 갱신)
- [x] Diagnostics aggregation — `ros_monitor`가 여러 발행자의 /diagnostics를 이름별로 병합, 대시보드 진단 패널·이벤트(27 D4). 2026-12-20 운영 배포·실데이터 8항목 확인
- FastAPI가 직접 PWM이나 motor packet을 보내지는 않는다.

## 19. React 관제 UI (React + TypeScript + Vite)
- [~] 2026-11-17 사용자 승인·전원 스위치 옆 및 공간 확인 후 팔 joint2~4 홈 이동(3초, 그리퍼·토크·비상정지 변경 없음): 배터리 12.52 V, 실제 joint2 -0.6618/joint3 1.6671/joint4 1.4535 rad, 읽기 전용 모드 복귀. 카메라 홈 게이트 열림, 기존 깊이 장애물 토픽 약 7.4 Hz 수신. RGB-D 보정값 미적용·실제 보정 입력 검증은 별도.
- [~] 통합 캘리브레이션 11종: `prd/dashboard-calibration-workspace.md`, `prd/dashboard-calibration-workspace-test-plan.md`.
  - [x] 11종 공통 목록·후보 이력 및 과거 후보 복원. 조회자 읽기/운영자 쓰기 분리.
  - [~] IMU 자이로/6자세 가속도·컬러 체커보드 후보와 설치 설정 백업·검토·별도 적용·복원; 가속도 소비 노드 빌드와 센서 전용 서비스 반영, 격리 가짜 시리얼 시험. 실제 자세·체커보드 정확도와 실기 설정 변경은 미검증.
  - [~] footprint 기본 양쪽 costmap 보수적 확대, LiDAR 설치 위치 적용·복원 및 스캔/TF 방향 관찰. 배터리는 다점 보정 후 대시보드 표시 전용, 원본 안전값 유지. LiDAR는 독립 실측한 lidar_link 장착 yaw도 제한·백업·복원 적용 가능(격리 파일 시험). 실제 각도 실측과 비용지도 실기 확인은 남음.
  - [~] 휠 포트 피드백/기준 비교 및 raw odom 자동 기록, 명령 적분 기반 다회 시험 배율 적용·복원. 포트별 외부 속도계 다점 비교·비율과 잔차 계산 추가; 휠 펌웨어 속도 보정과 엔코더/EKF 보정은 미구현; 실제 구동 검증 별도.
  - [~] RGB·깊이 동일 프레임의 시간 차 제한 영상쌍 및 대응점 오차 비교. 설치 설정의 HW/SW 깊이→컬러·정합 끔 선택과 백업·복원 추가(임시 파일 및 API 시험); 독립 3D 대응점 기반 깊이→컬러 변환 후보 계산 추가; 공장 외부 파라미터는 변경하지 않음; 미정합 깊이에 후보 변환을 적용하는 별도 ROS 토픽·후보 적용/복원 추가(합성 및 격리 ROS 시험), 큐브 인식·장애물 클라우드에서 보정 입력 선택 추가, 배경/보정 해시 검사 및 변경 시 발행 중단; 대시보드 기준 촬영·출처 선택과 격리 ROS 장애물 발행/차단 시험 통과; 실제 원본 영상·성능·정밀 실측과 Nav2 안전 연동은 미검증.
  - [~] 관절 오프셋 적용·복원, 그리퍼 폭 2점 표시 보정, 다중 자세 핸드아이 및 TCP 접점 후보·모델 적용/복원; 체커보드와 시각 일치 팔 TF 핸드아이 캡처 추가(합성 보드 시험, 실제 영상/TF는 보드 미발견까지 확인). 팔 읽기 전용 센서 서비스 및 TCP TF 캡처 추가: 격리 ROS/가짜 시리얼 6관절 수신, 구동 프레임 0. 실제 읽기 전용 관측에서 6관절 응답과 TCP TF 수집 3회 확인; 그리퍼 외부 힘 측정은 사용자 요청으로 UI·API에서 제외(기존 저장 데이터 보존). 실제 다중 자세 측정·설정 검증과 폐루프 파지력 보정은 남음. 모니터 2초 스냅샷과 서보 1.5초 신선도 충돌은 0.5초 주기로 수정(troubleshooting/059).
  - [~] 2026-11-17 핸드아이 연결: 카메라 드라이버는 고정 광학 변환을 설정에 따라 /tf에 주기 발행하므로 /tf_static만 구독하면 체인이 누락됨. 두 채널에서 제한된 프레임을 수집해 실제 변환 조회; 임시 모델 백업·복원 및 충돌 감지 시험. 실제 카메라/팔 보정값 변경은 하지 않음.
- [~] 센서 드라이버 연결 관제: `prd/dashboard-sensor-connection.md`, `prd/dashboard-sensor-connection-test-plan.md`. 카메라 및 sensor_only base_node 개별 서비스와 UI 구현. 가짜 시리얼에서 구동 프레임 0, 실기 센서 수신 IMU 약 50Hz·카메라 약 29Hz 확인; 실기 구동 시험은 수행하지 않음.
- [~] 카메라·IMU 보정 관제: 요구사항·시험 계획 초안 `prd/dashboard-sensor-calibration.md`, `prd/dashboard-sensor-calibration-test-plan.md`. 카메라 내부·IMU 자이로 후보 측정/저장 화면과 읽기 전용 센서 작업 구현. 합성 체커보드, 격리 ROS IMU, 후보 저장·권한 및 Firefox 화면 확인. 실제 설정 적용 및 실기 검증은 별도. 가속도계 여섯 자세 후보 계산 및 격리 시험 추가; 실기 자세·정확도 미검증.
- [~] 읽기 전용 운영·센서 대시보드: `prd/dashboard-monitoring.md`, 검증 `prd/dashboard-monitoring-test-plan.md`. 로봇 동작이 어려워 하드웨어 없이 가능한 관제 작업을 우선 진행(2026-11-15 사용자 승인). 실기 센서 검증은 별도.
  - [~] 웹 관제 보완(2026-11-17, `prd/web-control-completion.md`): MySQL 임무/이력 및 SQLite 원본 보존 이전·페이지 조회, Gazebo TF 지도 표시, 임무 DB 읽기 탐색, 로컬 로그인과 조회자/운영자 권한 구현. Firefox 로그인·모의 임무, Gazebo TF와 점검 재시험 1회, MySQL 재시작 후 API 복구 및 백엔드 44건 통과. 이전 Gazebo 시험은 180초 주행 실패 1회 후 기록 빈도 축소 재시험 성공 1회이며 원인 미확정. 실제 재부팅·장시간 안정성·실기 검증은 남음.
    - LAN 직접 접속: `prd/dashboard-lan-https.md`. Wi-Fi IP 전용 HTTPS·인증·권한·출처 검사 및 Jetson 자체 LAN 주소와 Firefox 확인. 다른 물리 PC에서의 접속·인증서 신뢰 확인은 남음.
    - 2026-11-17 후속: 목록·DB 임무/이력을 키셋 커서로 변경하고 새 기록 추가 중 페이지 안정성 확인. Gazebo 재기동 시 시계 역행으로 위치 갱신이 지연되는 문제를 수정하고 새 Gazebo 2회 주행·시계 역행 후 위치 갱신 확인. 관제 47건·관측기 4건·Firefox 모의 임무 시험 통과. 추가 점검 시험의 카메라 표본 부족 1회와 과거 주행 시간 초과 원인은 미확정.
  - [x] API·화면·ROS 스냅샷 데이터 계약과 오류·신선도 기준 정리: `tools/ops/DATA_CONTRACT.md` (2026-11-15, L0 문서 대조).
  - [~] 운영 상태와 센서별 데이터·시간·미확인 상태 표시: API 및 화면 구현, 가상 스냅샷과 React 렌더링 시험·UI 빌드 통과(2026-11-15). 실제 브라우저 상호작용 미검증.
  - [x] 서버·ROS 모니터·DB 장애와 복구 및 빈 기록 구분: 화면 구현 및 가상 렌더링·API DB 실패 시험 통과(2026-11-15). 2026-12-20 `test_ops_failure_recovery.py`(실제 app 모듈, 임시 SQLite·임시 상태 경로): DB 중단 시 status `unavailable`·운영 API 503·기록 루프 계속, 늦게 뜬 DB는 다음 주기에 스키마 재시도, 상태 파일 오래됨·깨짐 시 `monitor_unavailable`, 복구 후 정상. Firefox(`test_ops_browser.py`): DB 중단 시 오류 문구 → 복구, 서버 재시작 후 화면 자동 복구.
  - [~] 기존 시스템 지표 이력과 운영 이벤트 표시: 화면 및 가상 이력 렌더링 구현·시험 완료(2026-11-15). 브라우저 상호작용 미검증, DB 기록 시각 시간대 미확인.
  - [x] 하드웨어 없는 검증 및 README 기록: API 단위 시험 4건, React 서버 렌더링, UI 빌드, 서비스 적용 및 localhost API 확인(2026-11-15). 2026-12-20 브라우저(경보 확인·검출·이벤트 검색·더 보기·폴링 대체·DB 중단·서버 재시작)와 서비스 장애 통합 시험 통과, `tools/ops/README.md` 운영 데이터 절.
  - [ ] 장비 사용 가능 시 구동 없이 실제 센서 L2 대조 및 결과 기록.
- [x] Dashboard, Robot online/offline — 센서·ros_monitor 신선도(미확인/오래됨) 표시 (2026-12-20 정리)
- [~] Battery, STM32 heartbeat — 배터리·나이 표시, STM32 생존은 IMU 신선도·진단 패널(배포 대기)로 간접 (2026-12-20 정리)
- [~] Map, Robot pose, Global path — 지도·로봇 자세·장소 표시(Gazebo TF). 2026-12-20 전역 경로 추가: 호스트 세션의 `tools/mission/mission_view_relay.py`가 `/plan`을 60점 이하로 줄여 `MISSION_PATH` 줄로 보내고(순회는 `MISSION_POSE`도), worker가 `gazebo-live.json`에 저장 → `GET /api/gazebo/live` → 로봇 관제 지도에 주황 점선. 단위(중계 4·worker 3)·Firefox(`test_live_view_browser.py`) 통과. Gazebo 임무 화면 확인은 대시보드 반영(승인 필요) 뒤
- [~] Camera, Detection — 카메라 영상·비교 화면. 2026-12-20 YOLO 상자 겹쳐 그리기 추가: ROS 모니터가 `/detections` 상자(최대 30개, 영상 픽셀)와 컬러 영상 크기를 상태 파일에 넣고, 화면은 같은 viewBox의 SVG로 미리보기 위에 그림(최근 3초 검출, 영상과 시점이 다를 수 있음 표시). 단위·Firefox(상자 위치가 표시 영상과 2.5 px 안) 통과. 실기 YOLO 화면 확인은 남음
- [~] Current Mission, BT current node — 임무 단계(MISSION_STAGE) 표시. 2026-12-20 BT 노드 추가: `ActiveNodeLogger`(BT.CPP StatusChangeLogger)가 액션 노드가 RUNNING이 될 때 `MISSION_BT_NODE <이름>`을 출력(순회·FetchObject 공통), worker 저장 → 임무 상세 "BT 노드"와 로봇 관제 지도 설명에 표시. gtest 23/23, Firefox 통과. Gazebo 임무 화면 확인은 대시보드 반영 뒤
- [~] CPU/GPU/RAM, Temperature — 시스템 지표·온도 이력 + 진단 패널(27 D4, 배포 대기) (2026-12-20 정리)
- [x] Errors, Mission history — 운영 이벤트·임무 이력(키셋 페이지) (2026-12-20 정리)
- [~] Emergency stop / mission cancel — Gazebo 임무 취소·비상 중단 있음, 실기 정지 API 없음 (2026-12-20 정리)

## 20. Robot Screen UI (본체 HMI, kiosk mode — 2026-12-20 Firefox 키오스크 파일, Chromium 미설치)
- [~] 키오스크 서비스 등록 — 2026-12-22 사용자 승인으로 `jetinspect-hmi-kiosk.service` 설치·enable. snap Firefox가 `NoNewPrivileges`로 즉시 종료·자체 서명 인증서 경고 → 줄 제거·프로필 `cert_override.txt`로 해결(troubleshooting/077). 현재 X 화면(모니터 없음, 640×480)에서 HMI 표시를 캡처로 확인. 남은 것: 본체 1024×600 화면을 연결해 기본 화면(DP-1)에 전체 화면으로 뜨는지 확인
2026-10-10 확인: 본체 디스플레이는 **1024×600(DP-1), 터치 없음** → **출력 전용 화면**. 조작(Home/Cancel/Stop, Auto/Manual)은
게임패드·웹(13단계 관제 페이지)·음성으로. 비상정지는 화면에 의존하지 않는다. 현장 시험 모니터링은 host RViz로 해결(별도 화면 불필요).
- [~] Battery, Robot state, Current mission — 2026-12-20 `/hmi/` 페이지·`GET /api/hmi`(`backend/hmi_summary.py`): 배터리 전압·단계(11.0/10.0 V 표시 규칙), 진단 집계 상태와 문제 항목, 현재 임무 이름·단계·경과. 끊김 3회 뒤 모두 미확인. H1 단위 4건·H2 Firefox 1024×600 통과. 인증은 결정 (a): 로봇 자신에서 온 `GET /api/hmi`만 로그인 없이 허용(시험 통과). 본체 화면 확인은 대시보드 반영·서비스 등록 승인 뒤(`prd/robot-screen-hmi-test-plan.md`)
- [ ] Camera / 점검 결과(게이지 사진+판정값, Stack Light 상태) — 2026-12-20 지난 임무 이름·결과만 표시, 사진·경광등 색은 아직
- [~] Auto / Manual **표시**(전환은 게임패드/웹) — 2026-12-20 자동(임무 실행 중)/대기 표시. 수동(게임패드)은 신호가 없어 "미확인" 고정
- [~] Home / Cancel / Stop **상태 표시**(입력은 게임패드/웹/음성) — 2026-12-20 복귀 중·취소 중·일시정지·지난 임무 취소·비상 중단 배너(Firefox 통과)
- [~] 간단한 음성 상태 표시(듣는 중/말하는 중) — 2026-12-20 로봇 마이크 작업자 단계 7가지 표시(대화 내용은 응답에 넣지 않음)
- [~] (데모용, 선택) 로봇 표정 화면 — 2026-12-20 SVG 얼굴(대기·듣기·말하기·오류)

## 21. Database (초기 MySQL → 최종 PostgreSQL + VectorDB — 2026-09-28 확정, `prd/jetinspect-m.md` 17절)
**신뢰수준: 계획.** SQLite 단일DB안(직전 결정)은 폐기. 초기 개발은 MySQL + SQLAlchemy로 빠르게 가고,
최종 단계에서 PostgreSQL로 이전 + RAG용 별도 VectorDB를 붙인다(제품 미정 — 24번 섹션).
- [x] MySQL로 초기 스키마 구현: missions·mission_events·robot_events·system_metrics **구현**(`jetinspect-mysql` 서비스). 2026-12-20 alerts·detections·locations 추가(`ops_store.py`, 시작 시 없으면 생성·DB가 늦으면 재시도). 임시 MySQL DB에서 DDL·전이·확인·장소·검출 확인 후 삭제, SQLite 단위시험 9 + API 13. 운영 DB에는 서비스 재시작 때 생성됨(사용자 확인 대기)
- [~] locations, documents, document_chunks — locations는 2026-12-20 `semantic_map.yaml`에서 60초마다 동기화(원본은 yaml, 해시가 같으면 쓰지 않음, `/api/locations`). 2026-12-20 documents·document_chunks 메타 표 추가(`backend/knowledge_meta.py`): 벡터는 Qdrant, 표에는 문서별 해시·청크 수·색인 세대와 청크별 점 id·위치·본문 해시. 재색인 성공 뒤 자동 동기화, `POST /api/knowledge/meta-sync`(운영자), `GET /api/knowledge/meta-check`(누락·변경·세대 불일치 개수). 시험: SQLite·MySQL(임시 DB) 각 12/12, API 2/2, 실제 색인 백업 복원본 9문서·195청크 동기화 후 일치. 운영 MySQL 반영은 대시보드 재시작 뒤
- [~] (최종 단계) PostgreSQL로 마이그레이션 — 2026-12-20 호환 코드: `ops_store`·`knowledge_meta` DDL에 PostgreSQL 분기(BIGSERIAL, DOUBLE PRECISION, 새 행 id는 RETURNING), `test_ops_store.py`가 `OPS_TEST_DB=sqlite|mysql|postgresql`로 같은 시험을 돌림. **2026-12-22 PostgreSQL 16.16 설치(사용자 sudo) 후 같은 12개 시험이 PostgreSQL·SQLite·MySQL에서 모두 통과**(psycopg 3.3.10, 운영 venv). 임무 저장소(`mission_mysql.py`, pymysql 직접 사용)는 아직 MySQL 전용. 운영 전환은 나중(사용자 결정 3)
  - 운영 전환(2026-12-22 사용자 결정: 데이터 옮기고 MySQL 보관) — PRD `prd/postgresql-switch.md`, 시험 `prd/postgresql-switch-test-plan.md`
    - [x] P1 `JETINSPECT_DB` 설정 분기 + `mission_postgres.py`(advisory lock) — 2026-12-22: `backend/db_config.py`(엔진 URL·임무 관리자·드라이버 예외), PostgreSQL 임무 관리자(`pg_try_advisory_lock`, 재연결 금지). `test_mission_postgres.py` 7개(MySQL 시험과 같은 시나리오, 시험 DB의 일회용 스키마) 통과, 기존 백엔드 시험 회귀 없음. 기본값은 전환(P5) 전까지 mysql
    - [x] P2 대시보드 SQL 방언 분리·스키마·평가 스크립트 — 2026-12-22: 지표 7일 정리 SQL 방언 분기, `init_db.py` 양쪽 DDL, 평가 스크립트 DB 확인을 설정 따라가게. PostgreSQL 시험 DB에서 표 생성·정리·앱 로드 확인
    - [x] P3 이전 도구 `migrate_mysql_to_postgres.py`(행 수·지문 대조) — 2026-12-22: 앱 DDL로 대상 표 생성 → 대상에 행 있으면 거부 → id 유지 복사·시퀀스 재설정 → 표별 행 수·SHA-256 지문. 시험 1개(한글·id 연속·두 번째 실행 거부·PostgreSQL 관리자로 열림). **운영 데이터 리허설: 표 11개 모두 일치**(지표 3,805행 등)
    - [x] P4 `backup.sh` pg_dump — 2026-12-22: `JETINSPECT_DB`에 따라 `pg_dump --format=custom`(표 12개 확인)·`mysqldump`
    - [ ] P5 운영 전환(사용자 확인)·되돌리기 문서

## 22. Semantic Map (desk, charger, door, delivery_station, storage) — PRD `prd/semantic-map-memory.md`(2026-12-04 초안, 가정 5개 사용자 확인 필요), 시험 `prd/semantic-map-memory-test-plan.md`. 로봇 동작 없음
- [x] 장소 이름, x, y, yaw, type, description — 아래 S1~S3 (2026-12-20 정리)
  - [x] S1 `semantic_map.yaml` + 검증(중복·종류·지도 안·LiDAR 여유 ≥ 0.40 m, 점검 지점은 등록 자세 참조) + 이름 해석(공백 뺀 질문 속 이름, 두 장소면 모호) — 2026-12-04 장소 6곳(여유 0.47~0.62 m), `tools/ops/backend/semantic_map.py`
  - [x] S2 API `/api/places`, `/api/places/resolve`(`places_routes.py`) + 대시보드 로봇 관제 지도에 장소 표시·목록(같은 자세는 표시 하나)
  - [x] S3 음성 "X 어디야" → `place_query`(복귀 의도보다 먼저, 이동 동사 있으면 제외) → 장소 안내. 단위시험 7(`tools/ops/test_semantic_map.py`)
- 목표: "책상으로 가" → LLM → desk → DB(x,y,yaw) → Nav2

## 23. LLM / VLM
- LLM: [ ] 자연어 명령 분석 · [ ] Structured JSON · [ ] Mission 생성 · [ ] Tool calling · [ ] BT에 parameter 전달
- VLM: [ ] Scene understanding · [ ] Target disambiguation · [ ] 이미지 질의응답 · [ ] object semantic 판단
- 원칙: VLM → What?, YOLO + Depth → Where?

## 24. RAG (Document → Chunk → Embedding → VectorDB → Top-K → LLM)

- [~] **지식 검색·벡터 DB 관제**: Qdrant 로컬 DB·다국어 검색·로컬 답변·대시보드 기본 구현. 실제 색인 9개 문서/195청크, 표본 검색·격리 API 시험; 실제 로그인→검색·답변 확인; 기본 답변 원문 방식으로 변경, 30개 고정 질문 출처 Hit@5 25/25·거부 5/5. 생성형 정확도/동시 부하 및 음성/이력 연계 미완료 (`prd/rag-knowledge-workspace.md`).
  - [x] 로컬 벡터 DB 및 다국어 임베딩 호환성·자원 측정 (Jetson에서 작동 확인; 동시 부하 미검증) — 2026-12-22 동시 부하(V): 실제 저장소 복사본·격리 서버에서 4명 60초 동시 검색. **수정 전 94 %가 503**(검색이 잠금을 기다리지 않고 거절) → 검색만 잠금을 최대 3 s 기다리게(`SEARCH_WAIT_S`, 재색인 중엔 그대로 실패) → 941회 오류 0, 중앙값 0.25 s·p95 0.28 s. 겹친 답변 요청은 설계대로 200/409. **운영 반영은 다음 대시보드 재시작 때**
  - [~] 자료 허용목록·신뢰 메타데이터·안전한 색인과 복구 (9개 지정 문서, 재색인 실패 시 기존 유지 검증; 백업 복원 미검증)
  - [~] 검색·출처 기반 답변 API 및 권한·오류 처리 (격리 API 시험과 로컬 LLM 단일 응답 확인; 실제 HTTPS 로그인·검색·답변 확인. 2026-12-21 로컬 LLM 생성 정확도: 문서 밖 질문 거부 9/9, 정답 핵심어 포함 10/20(문단에 답이 있을 때 10/15), 기대 출처 인용 11/20, 지연 중앙값 150 s → 생성은 보조로만, 기본은 원문 발췌 유지(`docs/benchmarks/rag/generation_accuracy_20261221.md`))
  - [~] 대시보드 질의·벡터 DB 탐색·색인 관리 (빌드 통과; 브라우저 실사용 검증 대기) — 2026-12-22 Firefox 자동 시험 `tools/ops/test_knowledge_browser.py`(저장소 복사본, 외부 전송 버튼은 누르지 않음): 색인 상태·문단 탐색·근거만 검색·로컬 근거 답변·이어서 질문·무관 질문(근거 없음 표시) 통과. 남은 것: 사용자의 운영 대시보드 직접 사용 1회
  - [~] 대표 질의·통합·동시 부하 평가: 30개 고정 질문 출처 및 거부 평가 완료, 문맥 확장·부분 일치 이후 기존 15개 질문의 엄격 문구 포함 12/15, 새 질문 7/8; 이전 생성형 2건 부정확, 센서 동시 약 159초 관측; 독립 평가·장시간 부하·음성/이력 연계 미완료
자료: JetRover manual, STM32 protocol, STM32 hang NOTES, Nav2 config, MoveIt setup, Camera/LiDAR manual, Troubleshooting, Calibration 기록
- [x] Document loader, Chunker, Embedding — `tools/ops/backend/knowledge.py`, 허용목록 9개 문서/195청크, 다국어 임베딩 (2026-11-28 갱신)
- [x] (2026-11-28 갱신: **Qdrant 로컬로 구현·운영 중**, pgvector 통합은 PostgreSQL 이전 때 재검토) **VectorDB 제품 조사·결정** — PostgreSQL `pgvector` 확장으로 21번 DB 안에 통합할지, Qdrant/Milvus/Chroma 등 독립 VectorDB로 분리할지 미정(계획)
- [x] Metadata, Retrieval — 출처·신뢰 메타데이터, 조사 제거 검색(troubleshooting/064) (2026-11-28 갱신)
- [x] Reranking 필요 여부 검토 — 2026-12-20 188문항(`docs/benchmarks/rag_eval_20261220.md`): hit@1/3/5 100/137/138, MRR 0.856, top-5 안이지만 1위 아님 27.5 %(PRD 기준 20 % 초과). 하지만 답변 두 경로 모두 상위 3문단을 쓰고 hit@3 99.3 %이므로 **도입하지 않는 것을 권장**(교차 인코더 내려받기·CPU 비용 대비 이득 작음). 대신 같은 문서 안 문단 고르기·없는 장치 질문 거부를 개선 후보로. 채택은 사용자 결정
- [x] RAG API — `/api/knowledge/search|answer|ask`, EXAONE 우선·로컬 대체(`knowledge_routes.py`) (2026-11-28 갱신)
- [~] 관제 UI 질의 화면(`Knowledge.jsx`, 단발 질의·출처 표시). 2026-12-20 이어서 묻기 추가: `backend/knowledge_followup.py` 규칙(지시어로 시작하거나 주제어 1개 이하면 이전 질문 하나의 주제어 최대 6개를 앞에 붙여 검색), `/api/knowledge/{search,answer,ask}?prev=`, 화면 "이전 질문에 이어서 묻기"·"새 대화". 평가 `evaluation/evaluate_followup.py`(백업 복원, 운영 색인 안 엶): 후속 16개 상위 5 출처 적중 단독 6 → 문맥 16, 대조 새 질문 4개는 문맥 미사용·4/4 유지. 세트는 규칙과 같이 만든 것이라 독립 평가 아님. 음성 대화 연계는 아직 (2026-11-28 갱신)

## 25. Robot Memory — PRD `prd/semantic-map-memory.md`(2026-12-04 초안), 로봇 동작 없음
- [~] Mission memory, Detection memory, Object-location memory — 임무·점검 결과·통로 물체 위치는 M1로 기록. 2026-12-20 검출 요약 `detections` 테이블(YOLO `/detections`·AprilTag `/apriltag/detections`, 라벨별 개수·최고 점수, 바뀔 때·라벨마다 5초에 한 번·같으면 1분에 한 번, `/api/detections`). 실카메라 검출 기록은 운영 반영 후 확인, 검출을 기억 질의로 답하는 것은 아직
  - [x] M1 기억 저장소(`robot_memory` 테이블, MySQL·SQLite 같은 코드) + 임무 종료 시 같은 트랜잭션에서 자동 기록(지점 점검·경광등·통로 물체 위치·실패·임무 결과), 출처(gazebo/simulation/real), 최근 5,000개 보관 — 2026-12-04 단위시험 4 + MySQL 1(`tools/ops/backend/robot_memory.py`)
- [x] Error history, Robot event history — 2026-12-20 `GET /api/memory/events`(검색어·심각도·출처·기간·커서), 경보 이력 `/api/alerts`(열림·해제·확인자). `/api/memory/ask`·음성: 장치+증상('라이다 오류 언제 났어?')·경보·진단 질문은 robot_events 경보·오류로 답함(임무 실패는 기존 기억). 원인·방법 질문은 문서(RAG)로 감
- [~] 자연어 검색 — M2 규칙 기반 `/api/memory/ask`(고정 질문 20개). 2026-12-20 한국어 키워드 검색 추가: 조사·불용어·증상 낱말 제거, 장치 이름 대응(라이다→lidar 등), 기억에 답이 없으면 관련 이벤트 3건을 키워드(OR)로 덧붙임. 임베딩/LLM 기반 검색은 아직
  - [x] M2 구조화 조회 `/api/memory` + 규칙 기반 자연어 `/api/memory/ask`(`memory_routes.py`, 기록 근거 id 인용, 출처 표시) — 2026-12-04 고정 질문 20개 20/20(장소만 있고 점검 지점이 없으면 다른 지점 결과로 답하던 문제 수정), 기록 없으면 값을 지어내지 않음
  - [x] M3 대시보드 기억 화면(임무 페이지 '로봇 기억': 최근 30건·질문) + 음성 `memory_query`("게이지 마지막 점검 결과", "물체 어디 있었어" — 장소 질문·지식 질문과 구분) — 2026-12-04 단위·화면 시험 통과

## 26. Voice AI (Mic → VAD → STT → LLM/Intent → BT → Robot → TTS)
- [x] **하드웨어 확인(2026-09-28)**: 마이크 어레이 = USB `card 0` (XFM-DP-V0.0.18, iFlytek 원거리 마이크 어레이 보드, `arecord -D hw:0,0`), 스피커 = USB `card 1` (GeneralPlus USB Audio Device, `aplay -D plughw:1,0`, mono는 `plughw` 필요 — `hw`는 채널 수 불일치로 실패). 4초 녹음 후 재생 왕복으로 실사용 확인(목소리 들림, 무음 아님)
- [~] 한국어 스피커 환경(2026-11-11): Jetson 사용자 가상환경에 Piper 1.8.0 + KSS medium 설치, USB `plughw:CARD=Device,DEV=0`로 한국어 합성·재생, 사용자 청취 확인. 사용·복구 `tools/audio/README.md`. KSS 학습 데이터는 비상업 라이선스, 실제 서비스/상용 사용 전 조건 확인. TTS 통합 기능은 미구현.
- [~] 모노 소음 억제(2026-11-11): 처음 2초 배경 소음 프로필을 이용하는 오프라인 억제 및 메모리 내 마이크 비교 재생 도구 구현. 합성 신호 시험 6개 통과. 실제 마이크 20초 녹음 및 원본·처리본 재생 완료, 초기 2초 RMS 0.004261 → 0.003698; 사용자는 억제본이 더 선명하다고 평가. `tools/audio/README.md` 참조. 실시간 처리와 DOA는 별개.
- [~] 실시간 모노 소음 억제(2026-11-11): 고정 소음 프로필·32ms 창/8ms 간격 처리와 ALSA 저음량 모니터링 구현, 합성·회귀 시험 9개 통과. 실기 20초 처리 완료, 최대 연산 0.78ms/8ms, 입력 피크 0.9888. 사용자 청취 결과 울림만 들림(스피커-마이크 재유입 추정, 미확인). 입력 종료 후 재생 시험 15초 완료(최대 연산 0.75ms/8ms), 사용자는 목소리가 잘 들리지만 음량이 작다고 평가하여 후재생 기본 음량 0.25→0.5 조정(변경 후 청취 미검증). 전체 입출력 지연 미측정, 에코 제거·음성 인식 통합 미구현. `tools/audio/README.md` 참조.
- [~] 6채널 집음(2026-11-11): 보드 설정에서 `mic6_circle`, `cae_enable=1`, `beam=1`, `ivw_enable=1` 확인(실제 성능 미검증). 보정된 6채널 WAV용 오프라인 지연합 빔포머 구현 및 합성 시험 통과. 실제 독립 채널·배치 및 AEC 참조 연결 미확인, 실기 집음·AEC 미완료. `prd/audio-doa.md`와 `tools/audio/README.md` 참조.
- [~] 6채널 실기 캡처(2026-11-11): 보드 캡처 점유 프로세스를 일시 중단하고 16kHz 8채널 12초 확보, 0~5번 신호 확인 및 미보정 좌표로 집음·DOA 계산 실행. 좌표·슬롯 의미·실제 방향 정확도·실시간 경로 미검증. 보드 프로세스와 USB 모노 입력 복구 확인, 재시작으로 초기화된 기존 로그는 `demo.log.before-array-probe`에 보존. `prd/audio-doa.md` 참조.
- [~] 6채널 방향 보정 탐색(2026-11-11): 사용자 준비 확인 후 정면·좌·우·후면 10초씩 캡처, 0~5번 채널 시간차의 유효 좌표 추정(`experimental_geometry_20261111.json`, 미보정). 별도 후면 10초 시험: 기본 신뢰도 기준 추정 0/10, 문턱 0으로 낮춘 탐색에서는 10/10이 후면 ±30°이나 오탐 검증 없어 실사용 불가. 4방향 독립 정확도·실시간 경로 미완료. 상세 `prd/audio-doa.md`.
- [~] R818 8채널 ADB 스트리밍(2026-11-11): 기존 음성 프로세스 일시 중단 후 8채널을 ADB 16진 인코딩으로 Jetson에 전송, 4방향 실기 시험. 1초 블록 약 1초 간격, 동시 사용 불가·종단간 지연 미측정. 초기 2초 억제 및 시험 문턱(RMS 100/공간 일치도 0.35) 적용 후 독립 시험에서 조용한 구간 후보 및 후면 각도 변동 발생. 미검증 후보만 출력, 로봇 제어 금지. `prd/audio-doa.md` 참조.
- [~] 8채널·기존 음성 동시 접근 조사(2026-11-11): dsnoop 8채널 동시 캡처 2개 성공. 제조사 프로세스 dsnoop 전환 시 USB 모노 미약, 원래 실행 상태의 발화에서도 미약하여 원인 미확정. 제조사 mmap 입력을 FIFO로 비차단 복사하는 임시 실험에서 8채널 데이터 수신했으나 SIGPIPE·손실·음성 품질 미검증으로 상시 적용 금지. 보드 프로세스는 복구됐으나 정상 음질 재확인 필요. `prd/audio-doa.md` 참조.
- [~] 동시 입력 복사·방향 재시험(2026-11-11): 기존 `demo` mmap 입력을 비차단 UNIX 데이터그램으로 복사하는 실험 구현. 200패킷×2 연속 수신 각 누락 0, ADB 강제 단절 시 기존 프로세스 생존 및 소켓 정리 후 재접속 확인. 정면·좌·우·후면 실기 주요 후보 각각 344~348°/90~94°/250~268°/148~154°(미보정, 오추정 존재), 각 22초 누락 0. 조용한 22초 RMS 45.3~50.9·공간 일치도 0.25~0.28. 장시간/음질/다양한 소음·지연·실제 좌표 미검증, 상시 운용·로봇 제어 금지. `prd/audio-doa.md` 참조.
- [~] 음원 방향(DOA, 2026-11-11): R818 내부 ALSA는 16 kHz 8채널로 실제 실행 중(demo_vtn이 단일 캡처 장치 점유). Jetson USB 출력은 모노여서 8채널 실시간 전달 경로와 채널 배치는 미확인, 아직 GCC-PHAT 불가. 미확인 CH340에서 R818 핸드셰이크 수신·확인 응답 성공; 사용자 발화 중 각도 이벤트 미수신. `tools/audio/r818_doa.py` 진단·합성 프레임 5개 통과, 기기 각도/방향 보정 및 모든 소리의 연속 DOA 미검증. PRD `prd/audio-doa.md`, 시험 `prd/audio-doa-test-plan.md`. USB 커넥터 쪽이 로봇 후면(사용자 확인).
  - [~] 다채널 SRP-PHAT 계산기·WAV/ALSA 입력 구현, 합성 방향·무음·8채널 매핑 등 16개 테스트 통과. 독립 잡음의 허위 방향(수정 전 92/100)을 공간 일치도 문턱 도입 후 별도 200회에서 억제. 합성 조건만 검증됨. 현재 보드의 채널 순서·실시간 전달·보정 및 실기 검증은 미완료(`prd/audio-doa.md`, `tools/audio/README.md`).
- [~] 로컬·무료 클라우드 음성 개발 환경(2026-11-12): 사용자 폴더에 whisper.cpp base 다국어 CPU·Qwen3 1.7B Q4 CPU·Groq 호환 SDK 및 Git 제외 `.env` 준비, 기존 Piper 재사용. 합성 한국어 STT 단일 문장 일치(2.33초, 최대 RSS 약 284MiB), 로컬 인사 응답(5.87초, 약 2.28GiB), 클라우드 모의 검증 4개 통과. 실제 마이크 8초 녹음에서 인사 인식→로컬 LLM 응답→Piper 재생 명령 완료(사용자가 스피커 청취 확인). 실제 클라우드 호출은 사용자 키 필요, ROS/Nav2/DOA 동시 부하·VAD 및 로봇 통합은 별도 검증. `tools/voice/README.md`, `prd/voice-local-cloud.md` 참조.
- [~] LangGraph 로컬/클라우드/VLM 자동 분기(2026-11-12): 규칙·로컬 모델 분류, 선택적 사진 업로드와 ROS 카메라 단발 캡처, 전송 허용 게이트 구현. 오프라인 회귀·분기 시험 9개 통과. Groq 텍스트 실제 응답 및 합성 이미지 VLM 빨간색 인식 확인(qwen/qwen3.8-27b); 실제 카메라 전송·음성 왕복·동시 부하 미검증. 로봇 구동 연결 없음. `tools/voice/README.md` 참조.
- [ ] VAD, STT, Intent Router, LLM 및 음성 기능 통합 — 미착수. Piper 외 STT 엔진은 설치 여부 재확인 필요.
- 안전 명령 STOP / CANCEL / HOME은 LLM 없이 deterministic하게 처리한다.

## 27. Diagnostics / Monitoring — PRD `prd/diagnostics.md`, 시험 `prd/diagnostics-test-plan.md` (2026-12-16 사용자 결정: 새 패키지 `jetrover_diagnostics`)
- [x] STM32 heartbeat, 배터리 전압(`/battery_state`)
- [x] D1 `system_diagnostics.py` → /diagnostics: IMU Hz, LiDAR Hz, Camera FPS(camera_info로 측정 — 영상 구독은 부하로 수신율이 낮게 나옴), Battery, Jetson RAM·CPU·GPU·Temperature(EMC 미포함), Nav2 State + 단위시험 11개. 첫 창 워밍업·WARN 히스테리시스 0.1
- [~] D2 실제 센서 확인(L2, 센서만) — 2026-12-16 base 센서 모드·카메라: IMU 48.8 Hz·배터리 12.52 V·카메라 21.6 Hz OK, 카메라 끄면 4.0 s 뒤 ERROR·켜면 약 7 s 뒤 OK, 흔들림 없음. **LiDAR는 드라이버가 스캔 모드 진입 후 /scan을 안 내 감시기가 3회 재시작 후 포기**(진단은 ERROR로 맞게 표시) → LiDAR 항목 미확인
- [x] D3 Nav2 상태 sim 확인 — 2026-12-16 호스트 sim: 노드 모두 active 뒤 nav2 OK(기동 후 49.7 s), Nav2 종료 후 STALE. sim LiDAR·카메라는 RTF 때문에 수신율이 낮아 WARN(sim 한정, 실기 기준값 유지)
- [~] D4 대시보드 연결: 상태 변화 이벤트·화면 표시, Mission State는 대시보드 임무 기록에서, Error alert — 2026-12-20 운영 대시보드 배포(dist 빌드·서비스 재시작, 사용자 승인), 실제 진단 8항목 수신 확인. ros_monitor가 여러 발행자의 /diagnostics를 이름별로 합치고 `jetrover/` 항목만 WARN/ERROR/복귀 이벤트로 기록, 진단 패널 추가. 단위시험·격리 monitor(domain 185) 병합·test_ops 11·렌더 시험·vite 빌드 통과. 
- 웹 관제와 연결한다.

## 28. Logging / Rosbag — PRD `prd/mission-rosbag.md`, 시험 `prd/mission-rosbag-test-plan.md` (2026-12-16 사용자 결정: 임무 전체 + 오류 60 s 스냅샷, 20 GB/14일)
- [~] R1 rosbag 자동 recording (Mission 시작/종료 시), DB에는 rosbag path만 저장 — 호스트 세션이 Gazebo 진입 직전 MCAP 기록 시작, finally에서 결과와 무관하게 SIGINT 종료, `MISSION_INFO bag=` → `mission_recordings`. sim: 성공(navigate_demo) 24 s·5,086개, 취소 4.3 s·441개, 지점 실패가 섞인 순회(inspect_tour unreachable, blocked_t 실패) 293 s·61,550개 — 모두 metadata·`ros2 bag info` 정상. **임무 전체가 failed로 끝나는 경우는 sim에서 재현 못 함**(종료 경로는 같은 finally)
- [~] R2 오류 발생 전후 기록(snapshot mode) — 대시보드가 rosbag2 snapshot 모드(캐시 64 MiB) 녹화기를 상시 두고 진단 ERROR 30 s 뒤 1회 저장. 격리 시험(domain 185, 가짜 IMU): 이전 68.5 s·이후 31.7 s, 중복 0 → 통과. 실제 주행 데이터율에서 버퍼 길이는 추정(미측정), 배포 대기
- [x] R3 Log rotation, disk usage 관리 — `bag_recorder.select_deletions`: 14일 초과 먼저, 그다음 20 GB 초과분을 오래된 순으로 삭제(직속 하위만, 진행 중 bag 보호), 여유 10 GB 미만이면 녹화 안 함. 단위시험 6개
- [~] R4 임무 상세 화면에 경로·크기 — `mission_recordings` 테이블 + GET /api/missions/{id}/recordings + 임무 상세 "rosbag 기록" 목록. 경로만 표시(bag이 호스트에 있어 크기는 미표시), 배포 대기
- 권장 토픽: /cmd_vel /odom /imu/data_raw /scan /tf /tf_static /detections /diagnostics

## 29. Deployment (개발: SSH + tmux)
- [x] 포트폴리오 README 갱신(2026-11-18): 관제·Gazebo·RAG·로봇 구현과 검증 범위, 샘플 화면·기존 포인트클라우드 이미지 및 실행 안내 정리. 디지털 트윈 재구성 메쉬 시각화·실측 SLAM 이미지와 출처 추가.
- [x] GitHub Actions 실패 복구(2026-11-18): Python 문법과 ROS C++ 서식 수정, 로컬 검사 및 GitHub `72acff4`의 세 작업 통과 (`troubleshooting/060-ci-python-and-uncrustify.md`).
- [x] systemd, 자동 ROS bringup — 2026-12-20(사용자 승인) `jetinspect-robot-ready.target` enabled: 센서 전용 base·TF·LiDAR 감시기·카메라·진단 서비스, 기동 후 대시보드 진단 8항목 수신(배터리 12.53 V·IMU 49.6 Hz·카메라 29.6 Hz OK, LiDAR ERROR=수신 없음). 모터 bringup은 자동 아님. `tools/ops/README.md`
- [x] FastAPI 자동 실행, DB 자동 실행, React serving — `jetinspect-dashboard`·`jetinspect-mysql`·`jetinspect-ros-monitor`·`jetrover-whisper` 사용자 서비스 enabled + linger, FastAPI가 빌드된 React 제공 (2026-12-20 정리)
- [~] watchdog/restart policy, log rotation — 상시 서비스는 Restart=on-failure 5 s, LiDAR 감시기, rosbag 보존(28 R3). 센서 서비스도 Restart=on-failure(12-20). journald 용량 제한은 sudo 필요로 아직 (2026-12-20 정리)
- [~] boot 후 자동 로봇 준비 — 위 타깃으로 센서·진단 준비 상태까지(즉시 시작으로 확인, **실제 재부팅 후 확인은 안 함**). 주행 가능 상태(Nav2·모터)는 사람이 켬
- Docker: [ ] FastAPI container · [ ] PostgreSQL container · [ ] React build · [ ] ROS2 container 적용 여부 검토 (로봇 제어까지 Docker화는 후순위)

## 30. Edge AI 최적화 (Jetson Orin Nano 8GB)
- [x] YOLO PyTorch baseline → ONNX → TensorRT FP16 → (필요 시 INT8) — 12장 Y1~Y4(2026-12-16). INT8은 FP16으로 충분해 안 함
- [x] FPS, latency, peak RAM, GPU utilization, temperature, power — YOLO 단독 22.6 fps·16.7 ms·RSS 817 MiB·GPU 11 %·tj 54.8 °C(`docs/benchmarks/perception/yolo_20261216.md`), 동시 부하 시 VDD_IN 평균 8.48 W·최대 10.14 W
- [~] 여러 노드 동시 실행 stress (Nav2 + Camera + YOLO + MoveIt + FastAPI + DB) — PRD `prd/jetson-stress.md`, `tools/diagnostics/stress_run.sh`(MemAvailable < 300 MiB 자동 중단). 2026-12-16 10분(L2, 모터 정지): 종료 0, MemAvailable 최소 1,498 MiB, tj 56.8 °C, IMU 49.6 Hz, 카메라 29.7 Hz 통과. **YOLO 11.3 fps로 기준 15 미달** — 노드가 영상을 11 Hz만 받음(처리 15 ms는 그대로; Python 영상 구독 3개 중 AprilTag 빼면 13.1). LiDAR /scan 0이라 Nav2 부하는 과소. `docs/benchmarks/jetson_stress_20261216.md`

## 31. 최종 시스템 통합
"책상에서 빨간 캔 가져와" → Voice/React → LLM → Structured Mission → BehaviorTree.CPP → NavigateToDesk(Nav2) → AprilTag Align → YOLO → RGB-D → 3D XYZ → TF2 → MoveIt2 → Grasp → Verify → NavigateToUser → Deliver → DB/Web 관제에 결과 기록
- [ ] 전체 시나리오 통합 및 반복 시험
  - [x] G sim 임무 연속 실행(2026-12-21, `prd/offline-remaining-plan-20261220.md` G): 대시보드 임무 관리자로 점검 순회 → 물건 가져오기 → 출발점 복귀를 임무마다 Gazebo를 새로 띄워 연달아 실행(`tools/mission/sim_chain_trials.py`, 월드·지도가 달라 사용자 결정). **5/5 회차 모두 성공**, 회차당 약 12분, 놓기 오차 3.17~8.57 cm(`docs/benchmarks/sim/sim_chain_20261221.md`)
  - [x] 한 월드 통합(2026-12-22 사용자 결정: 상자 월드 + 새 대시보드 임무 `inspect_and_fetch`, W1~W5 완료 — 재위치 후 연속 5/5, 놓기 평균 2.9 cm) — PRD `prd/sim-one-world-fetch.md`, 시험 `prd/sim-one-world-fetch-test-plan.md`
    - [x] W1 상자 월드 가져오기 단독(lap2 지도, 태그·큐브는 순회 뒤 배치) — 2026-12-22: 원래 상자 월드엔 큐브 모델이 없어 큐브 3개를 방 밖에 둔 사본 `lap2_room_box_fetch.sdf`를 만듦(두 월드는 원점·방이 같음). `fetch_trials.py` 3회(기본 Nav2 설정) 2회 통과, 놓은 오차 7.69·9.05 cm. 실패 1회는 운반 확인이 gz 빈 응답을 '그리퍼에 없음'으로 오판(큐브는 z 0.268로 손에 있었음) → 재시도·별도 사유(troubleshooting/075)
    - [x] W3 계약·작업자·관리 세션·화면 — 2026-12-22: `inspect_and_fetch`(큐브 색 선택), 성공은 순회·가져오기 결과 모두 유효해야, 실패는 유효한 부분 보존. 세션은 순회 → `fetch_trials --from-here`(로봇 이동·초기 위치 없음, 태그·큐브는 이때 배치) → `gazebo_nav_trial --return-only`(정밀 BT 한 구간). 시험: 계약·저장 6, 세션 연결 4(가짜 하위 실행), Firefox 결과 카드
    - [x] W2 moveit 팔 모드에서 정상 순회 — 2026-12-22: 처음엔 4구간이 모두 실패했다(DWB 장애물·경로 없음). 팔 모드 가설은 폐기했다(정지 상태 depth 점·costmap이 forward와 같음). 원인은 DetachableJoint가 시작할 때 붙은 채로 만들어져 방 밖 큐브 3개가 link5에 고정돼 있던 것 → 순회 전에 detach(e965471, troubleshooting/075). 재시험 2회 모두 4곳 판정·실패 0
    - [x] W4 대시보드 끝단 1회 — 2026-12-22: `test_dashboard_auto_gazebo.py --kind inspect_and_fetch --colour green` 통과(`Log/w4_e2e`). 순회 4곳 판정·실패 0, 놓은 오차 7.4 cm, 복귀 완료, 기억 점검 4 + 물체 1. 고친 것: 큐브 detach(e965471), 복귀 구간 TF 버퍼(90ef5a8). 상자 월드 놓은 오차는 사용자 지점 AMCL x 치우침 약 7.6 cm가 원인(075)
    - [x] W5 연속 5회 — 2026-12-22: 임무 성공 3/5(`docs/benchmarks/sim/sim_one_world_20261222.md`). 실패 2회는 모두 놓기 오차 초과(14.05·12.27 cm) — 큐브가 5회 모두 목표보다 +x에 놓여 사용자 지점 AMCL x 치우침이 원인으로 추정(075). 순회 지점 실패 2건(경광등 nav2_aborted, 밸브 inspection_unconfirmed)은 다음 지점으로 넘어가 결과에 남음. 가져오기 단계·복귀 실패 0. 사용자 승인으로 정밀 접근 전 스캔 매칭 재위치(`relocalize:=normal`, 최소 점수 0.70, ed491bc)를 켠 뒤 다시 5회: **5/5 성공, 순회 20곳 판정, 놓기 오차 2.22~3.76 cm(평균 2.9)**
  - [ ] 실기 없는 남은 작업 2(2026-12-22 사용자 지시 "다 해줘 계획 세우고") — 계획 `prd/offline-remaining-plan-20261222.md`: Q PostgreSQL 전환(createdb 대기) · R 대시보드 Gazebo 자동 준비 반복·강제 종료 · S DWB/MPPI sim 비교 · T 8.11 개별 시나리오 · U HMI 실화면 · V RAG 브라우저·동시 부하

## 32. 설비 점검·웹 관제·음성·RAG 우선 작업 (2026-11-19)

기존 17~19·24·26번의 현재 구현을 이어서 진행한다. 계획: `prd/inspection-web-voice-rag-plan.md`, 시험: `prd/inspection-web-voice-rag-test-plan.md`.

- [~] 공통: 경광등 합성 테스트 4건, 웹 인증·임무·검색 격리 테스트 22건, 음성 전용 환경 테스트 9건 통과(2026-11-19). 실제 센서 및 통합 기준선은 남음.
- [~] 설비 점검: 녹화 영상 수동 영역 관측·선택적 근거 이미지·출처별 정답 비교 도구와 가상 임무 실패 진단 저장/화면 표시 추가. 격리 ROS·DB·Firefox와 합성 영상 시험 통과(2026-11-19). 녹화 영상의 운영자 전용 대시보드 분석·영역 지정·임시 근거 이미지 표시 추가 및 합성 영상 API/Firefox 시험 통과. 실제 영상·녹화 영상 결과 이력 연결·실제/가상 분리 평가는 남음.
  - [~] **게이지·밸브·안전통로 확장** (PRD `prd/equipment-inspection.md` 승인 2026-12-03, TEST PLAN `prd/equipment-inspection-test-plan.md`. 로봇 동작 없음: Gazebo·합성만, 등록 영역 + 고전 CV, 통로는 깊이 바닥 평면)
    - [~] I1 점검 지점 등록 파일 `config/inspection_stations.yaml` + 스키마 검증(`inspection_stations.py`, 단위시험 5) — 2026-12-03, 영역·통로 좌표 I5에서 확정. 경광등 실제 사용처 이전은 I7에서
    - [x] I2 게이지 판독 `gauge_reader.py`: 원 검출 → 테두리 타원 원근 보정 → 바늘 각도 → 눈금 보정 → 값·정상범위 — 합성 600장 2 % 이내 97.0 %·최대 3.17 %, 단위시험 4(`docs/benchmarks/sim/inspection_gauge_20261203.md`)
    - [x] I3 밸브 상태 `valve_state.py`: 손잡이 색 분할(레버형 후보만, 모호하면 unknown) → 주성분 방향 → 배관과 각도 → OPEN/CLOSED/unknown — 합성 400장 판정 정확도 100 %(313장 오판 0), 부분 열림 판정 0, unknown 2.2 %, 단위시험 4(`docs/benchmarks/sim/inspection_valve_20261203.md`)
    - [x] I4 안전통로 `aisle_check.py`: 깊이 → 지도 → 통로 다각형 → 가장 낮은 면 기준 바닥 평면 → 2 cm 이상 물체(5 cm 격자) → BLOCKED/CLEAR/unknown(관측 비율 0.9는 CLEAR에만) — 합성 400장 5·10 cm 검출 100 %, 빈 통로 오검출 0, CLEAR 오보 0, 단위시험 8(`docs/benchmarks/sim/inspection_aisle_20261203.md`). `fit_floor_plane`을 `floor_plane.py`로 분리(깊이 필터와 공용)
    - [x] I5 Gazebo 모형(`make_inspection_fixture.py`, 도형만) + 정지 로봇 카메라 확인(`check_inspection_station.py`, `tools/sim/inspection_station_run.sh`) — 2026-12-03 11/11 정답(게이지 5값 최대 0.11 %, 밸브 3상태, 통로 3상황). 등록 영역·통로 자세 실측 반영. 발견: 스캔 방 월드에서 밸브 판정기가 방의 빨간 물체를 손잡이로 봄(`docs/benchmarks/sim/inspection_gazebo_20261203.md`)
    - [x] I6 로봇 시점 점검(점검 자세 ±5 cm·±5°) — 2026-12-03 최종 40/40(통로는 명목 자세 최악 조건). 1차 통로 CLEAR 오보 1건 → 바닥 후보 상대화 + 맞춤 품질 검사, 밸브 영역 확대 + 허브 조건(`docs/benchmarks/sim/inspection_gazebo_20261203.md`)
    - [x] I7 공통 점검 결과 형식 + Gazebo 임무 종류 + 관리 세션·작업자·저장 + 대시보드 표시, 경광등 회귀 — 2026-12-06 대시보드 끝단(호스트 재부팅 후): 게이지 정상 3.26·3.26 / 이상 7.52·7.57, 밸브 정상 2 / 이상 4(닫힘), 통로 정상 2 / 이상 1(5 cm 물체), 경광등 3/3 — **판정 오판 0**. 실패는 Nav2·Gazebo 기동 간헐 문제(목표 거부·시작 시간 초과)뿐(troubleshooting/067)
    - [~] I8 실영상 확인(인쇄물) — 2026-12-06 준비: `tools/perception/make_inspection_printouts.py`(A4 PDF 4장: 게이지 3.2·7.5 bar 지름 15 cm, 밸브 열림·닫힘 폭 20 cm, 합성 시험 비율로 그려 확대, 5 cm 눈금자), `tools/perception/inspection_live_check.py`(컬러 영상 → 판정기, `--roi`·`--image`·주석 영상). PDF를 카메라 해상도로 래스터화한 영상(거리 ±20 %)에서 4/4 × 3 정답(게이지 3.19·7.52). 남은 것: 인쇄 후 홈 자세 카메라 앞 약 45 cm 실영상 판정(로봇 동작 없음)
- [~] 웹 관제: 실제 IMU·LiDAR·카메라·배터리 대조, 센서 중단, 카메라 복구, DB/서버 재시작, 다른 PC HTTPS 로그인 및 1분 동시 부하 시험 완료(2026-11-19). 4개 인증 세션 5분 부하와 DB 중단 중 API 표시·복구 완료. 팔 홈 복귀 후 깊이 점 수신 약 7.4Hz. LiDAR 재시작 3회 중 1회 드라이버 시리얼 응답 대기 무한 정체 재현, 일부 응답만 수신한 원인 및 수정은 미완료. 팔 관절 매핑 요청 정체 수정 및 실제 서비스 재시작 후 복구 확인. 운영 서버 원격 장시간 부하 미시험.
  - [x] LiDAR 드라이버 시작 정체 자동 복구(2026-11-22): `tools/lidar/lidar_watchdog.py` + 서비스 적용, 실기 정체 1회 자동 복구·재시작 5회 복구·정상 종료 확인. 근본 원인(응답 1바이트 부족)은 미확정.
- [~] RAG·Vector DB: 독립 질문 17건에서 문단 근거 4/12·무관 거부 5/5, 195청크 백업·별도 복원·17질문 결과 일치, 동일 근거 로컬/EXAONE 2건 비교 및 EXAONE 동의 기반 선택 연결 검증(2026-11-19). 문단 희소 어휘 순위·영어 LiDAR 실시간 유보를 개선하고 별도 질문 및 생성 2건과 실센서 동시 부하 94.6초 검증. 최종 별도 근거 8/10 유지, 추가 관련 문단 포함 조정 질문은 8/12, 별도 질문은 6/8; 추가 60문항 평가와 실시간 이동·충전량/무일치 유보 보완, 실제 센서·DB·HTTPS와 로컬 생성 10분 시험 완료(3회 완료, 종료 시 1회 중단). 최종 별도 문단 8/10·유보 5/6, 더 큰 외부 블라인드 평가·수 시간 생성 부하는 남음. 2026-12-20 오프라인 평가(`docs/benchmarks/rag_eval_20261220.md`, 188문항, 백업 복원본 사용): 무관 거부 45/50, 출처 일치 112/113, 핵심어 모두 88/113(재현율 0.79), **백업 복원본과 운영 사본 결과 188/188 일치**(복구 절차 확인). LLM 생성 모드 정확도는 여유 메모리 부족(1.5 GB < 3 GB)으로 미측정.
  - [x] EXAONE 우선 답변 전환(2026-11-22, 사용자 결정): `/api/knowledge/ask`, 근거 있을 때만 전송·실패 시 로컬 대체, 대시보드 기본 버튼·로봇 음성 연결. 조사 붙은 질문 유보 버그 수정([064](../troubleshooting/064-rag-korean-particle-abstain.md)), 평가 세트 정답 44/60·유보 28/31 유지.
- [~] 음성·LLM: 브라우저 상시 청취·VAD·전사 기반 호출어, 제한된 명령·상태/RAG/모의 임무 연결과 확인 절차 구현 및 검증 진행 (`prd/inspection-web-voice-rag-plan.md`).
  - [~] 호출어를 R818 내장 "Hello Hiwonder"로 전환(2026-11-22): 보드 키워드 `hello hi wonder`·문턱 500으로 설정, 깨우기 이벤트·각도 수신 확인(원래 중국어 小幻小幻, 백업 보관). 오탐/미탐 측정·각도 보정·웹 음성 관제 연결은 남음([063](../troubleshooting/063-voice-wake-recognition.md)). 브라우저 경로의 리샘플 앨리어싱·`제트 로버` 띄어쓰기 수정 완료.
  - [~] 로봇 마이크 음성 관제(2026-11-22): Hello Hiwonder → 비프 → 보드 마이크 녹음 → Whisper(명령 어휘 힌트) → 상태·문서·모의 임무(확인 필요) → 로봇 스피커 응답. 대시보드 패널·운영자 전용 API, 가짜 장치 시험 10건·API 권한 시험, 실기(가짜 임무 저장소) 왕복 통과. 운영 대시보드 사용자 시험·오탐률·소음 인식률 남음. 깨우기 방향 4방향 보정(기기 − 146°, 잔차 ≤ 약 15°) 반영.
  - [x] STT 교체(2026-11-22): whisper.cpp CUDA 빌드 + small 모델 상시 서버(`jetrover-whisper` 사용자 서비스, 루프백), 서버 실패 시 CPU base CLI 대체. 전사 2.0초 → 0.25~0.46초, 정확 일치 4/13 → 6/13(힌트 시 10/13). 실기 Hello Hiwonder → 상태·문서(EXAONE)·모의 시작·확인 4단계 통과(가짜 임무 저장소). 메모리 약 1.2GB.
  - [ ] (보류, 2026-11-25 사용자) STT 개선: `large-v3-turbo` q8_0/q5_0(ggml 블록 양자화, 공개 파일 사용)과 small을 정확도·속도·RSS로 비교, 사용자 목소리 평가 세트(30문장) 먼저. 계획(`prd/jetinspect-m-pipelines.md` 20절)대로 STT는 상시가 아니라 필요할 때만 올리도록 변경 검토. Qwen 로컬 LLM은 운용 경로에서 쓰지 않으므로 통합 메모리 계산에서 제외(오프라인 자연어 임무 요구가 생기면 재검토). 파인튜닝은 그 결과로도 프로젝트 용어가 틀릴 때(turbo 기준, 외부 GPU).
- [~] 음성 → 실제 임무 연결: `prd/voice-mission-control.md`(2026-11-22 승인: 첫 임무 출발점 복귀, 확인은 버튼·음성, 운영자만, 정지→재개/종료), 시험 `prd/voice-mission-control-test-plan.md`.
  - [~] V1 Gazebo 출발점 복귀 + 음성 정지·재개·종료: 임무 종류·시험 스크립트·작업자·API·화면·음성 의도 구현, L0 시험 통과. 격리 Gazebo에서 일시정지→재개→두 구간 완료 `returned_to_start` 확인(시간 제한 수정 후 1회, [065](../troubleshooting/065-gazebo-jetson-slow-realtime.md)). 실제 마이크 음성 종단 시험 남음.
  - [x] Gazebo 주행 안정화(2026-11-23, [065](../troubleshooting/065-gazebo-jetson-slow-realtime.md)): 원인은 옛 시뮬 Nav2 설정 + 벽 옆 시작·목표의 DirStop 교착. 주행 임무를 `nav2_params_sim_tol05.yaml`로, return_to_start 시작점을 (1.30,0.40)으로 변경. 호스트에서 복귀 3/3(일시정지 2), navigate_demo 2/2. 이어서 대시보드 Gazebo 실행을 호스트 PC(SSH)로 이전(사용자 결정), 점검은 추적 MPPI 설정 + 모든 임무 여유 시작점 → 점검 2/2·주행 1/1·원격 복귀 1/1. 남은 것: 실기 DirStop 교착 확인(V2 전).
  - [~] DirStop 교착 조건(2026-11-25 sim): 벽 앞 출발 자체는 교착 아님(빈 목표 40.7초 도착). 시작점·목표가 장애물 0.3 m 이내일 때 발생 → LiDAR 기준 여유 확인 기능 `tools/nav/goal_clearance.py`(0.40 m, 저장 지도·현재 LiDAR, 단위 시험) 구현, V2 게이트에 연결 예정. 실기 확인은 승인 후. 도구 `tools/sim/wall_escape_run.sh`, `costmap_probe_run.sh`.
  - [~] 5 cm 낮은 장애물(061): 2026-11-25 실기 정지 측정 — 빈 바닥 오검출 0(1자리 30초), 5 cm 물체가 8~9 cm로 측정돼 공식 0.06 m로도 local costmap lethal. 061 주행 때는 2~6 cm → 카메라(팔) 자세에 따라 낮은 물체 높이가 수 cm 변하는 것이 유력 원인. 다음: floor-aware 필터 TF 정체 수정 또는 카메라 TF 갱신률 개선, 빈 바닥 표본 추가 후 기준 결정. 도구 `tools/perception/depth_height_survey.py`, `tools/nav/costmap_near_robot.py`. 2026-11-28: floor-aware 재작성 L2 통과(빈 바닥 0점, 상자 5.5 cm, TF 누락 0, 카메라 TF 약 7° 틀어짐 발견). Nav2 정지 코스트맵 확인(0.03 변형) 통과: 빈 바닥 0칸, 상자 lethal, 치운 뒤 lethal 0(수평 확장은 보이는 바닥 끝 0.81 m 너머에 흔적이 남아 시선 방향 확장으로 수정). 빈 바닥 두 번째 방향(테이프·반사) 0점. 다음: 승인 후 L4 저속 주행. 2026-12-06 카메라 TF 2자세 측정([068](../troubleshooting/068-camera-tf-tilt.md)): 홈 기울기 8.8°·높이 +2.4 cm, 관절3 11.7° 변화에 실제 끄덕임 8.2°(약 70 %) — 단일 장착 오차 아님, 자세 추가 필요. 줄자 렌즈 높이 약 0.38 m → 깊이(0.372)가 맞고 TF(0.349)가 약 3 cm 낮음(확정). 8자세 측정: **URDF 카메라 장착 오차로 확정**(pitch +7.7°, 위치 −24.5/+8.2 mm 보정 시 법선 1.7°·높이 2.8 mm), 실기 URDF 보정 적용(sim은 원래 값) → 홈 기울기 1.2°·높이 0.4 mm. 남은 것: 집기 보정값(`--offset`, `--tip-z`, `pitch_offset_deg` 4.9 → 0) 재보정, 5 cm 물체 높이 재측정. 보정 후 빈 바닥(테이프·반사) 30 s: 바닥 점 전부 2 cm 미만(최대 1.1 cm), 0.06·0.03 m 기준 오검출 0. 측정 도구 SVD 메모리 폭주로 Jetson 재부팅 2회 → 수정([069](../troubleshooting/069-jetson-oom-reboot-svd.md)). 정지 소크 2시간 완료(`docs/benchmarks/static_soak_20261206/`): yaw 자이로 잔여 bias 0.004 °/s·bias instability 2.2 °/h, y 잔여 bias 0.20 °/s(EKF 미사용, 재측정은 승인 후), LiDAR 13.8 Hz 공백 최대 0.12 s, 배터리 12.53→12.50 V.
  - [x] V2 실기 게이트(실기 허용 스위치 10분, 로봇 준비, 미해결 안전 이슈 차단) 구현과 거부 시험 — 2026-12-14 L0: `real_mission_gate.py`(스위치·준비·여유 0.40 m·이슈 061/056·전 사유 보고) + 음성 연결(스위치 켜짐일 때만 실기 요청, **확인은 버튼만**, 확인 시 재검사, 실행 경로 없음 → 실행 0회) + `/api/voice/real-arm` + 화면 스위치. 시험 13개(기존 포함 45 통과), vite 빌드·렌더링 시험 통과. 운영 서비스 재시작(반영)은 별도 확인 후. PRD `voice-mission-control.md` 끝.
  - [ ] V2 실기 출발점 저장·복귀: 061 해결과 별도 실기 승인 후.
- [ ] 모의/Gazebo 통합 검증. 실제 로봇 제어·실물 설비 연결은 주행 안전 대책과 별도 시험 이후.
