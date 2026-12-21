# 환경 설정 기록

이 로봇(Jetson)에서 `sudo`나 시스템 전역 설치가 필요했던 작업을 모두 기록한다.
**새 Jetson이나 재설치 후 이 순서대로 실행하면 지금과 같은 환경이 된다.**
`apt install` 계열은 root 셸 하나에 모아서 한 번에 실행해도 된다.

새로운 sudo/apt/시스템 설정이 생기면 이 파일에 표와 함께 추가한다 (날짜, 명령, 이유, 확인 방법).

## 설치 순서

### 1. ROS2 패키지 (apt)
```bash
sudo apt install \
  ros-jazzy-robot-localization \
  ros-jazzy-xacro \
  ros-jazzy-joint-state-publisher \
  ros-jazzy-rplidar-ros \
  ros-jazzy-slam-toolbox \
  ros-jazzy-nav2-map-server \
  ros-jazzy-orbbec-camera
```

| 날짜 | 패키지 | 이유 | 확인 |
|---|---|---|---|
| 2026-09-20 | `ros-jazzy-robot-localization` | EKF (`/odom`, `odom→base_footprint` TF) | `ros2 pkg list \| grep robot_localization` |
| 2026-09-21 | `ros-jazzy-xacro`, `ros-jazzy-joint-state-publisher` | URDF 작업 대비 (xacro는 아직 실사용 안 함, 일반 URDF만 씀) | `ros2 pkg list` |
| 2026-09-21 | `ros-jazzy-rplidar-ros` | RPLIDAR A1 드라이버 (`rplidar_composition`) | `jetrover_bringup/launch/lidar.launch.py` 실행, `/scan` 확인 |
| 2026-09-21 | `ros-jazzy-slam-toolbox` | SLAM (`jetrover_navigation/launch/slam.launch.py`) | `ros2 lifecycle get /slam_toolbox` → `active` |
| 2026-09-22 | `ros-jazzy-nav2-map-server` | 표준 지도(`.pgm/.yaml`) 저장 (`map_saver_cli`, `slam_toolbox`의 `save_map` 서비스가 내부적으로 사용) | `/slam_toolbox/save_map` 서비스 호출 결과 `result=0`, `.pgm/.yaml` 생성 확인 |
| 2026-09-22 | `ros-jazzy-orbbec-camera` | Orbbec DaBai DCW(RGB-D) 카메라 드라이버 (`orbbec_camera::OBCameraNodeDriver`) | `jetrover_perception/launch/camera.launch.py` 실행, 이미지 토픽 확인 (진행 중) |
| 2026-09-28 | `ros-jazzy-nav2-amcl`, `ros-jazzy-nav2-lifecycle-manager` | AMCL localization (`jetrover_navigation/launch/localization.launch.py`) — 이때 기록을 빠뜨렸다가 2026-10-04에 뒤늦게 추가함 | 실제 로봇으로 `localization.launch.py` 실행, `map_server`+`amcl` lifecycle active 확인 |
| 2026-10-04 | `ros-jazzy-navigation2`, `ros-jazzy-nav2-bringup` | Nav2 전체(costmap/planner/controller/bt_navigator/behaviors/dwb/smac_planner 등, `prd/slam-nav2.md` 8번) | `ros2 pkg prefix nav2_bringup` 등 11개 패키지 전부 확인(`checklist` 8.1) |

### 2. ch341 커널 모듈 (out-of-tree 빌드)
Jetson 커널(`6.8.12-1021-tegra`)이 `CONFIG_USB_SERIAL_CH341`을 빼고 빌드돼서, LiDAR(CH340 USB-시리얼)가 `/dev/ttyUSB*`로 안 잡힌다.
mainline 커널 소스에서 직접 빌드해서 설치했다. 자세한 내용: `drivers/ch341/README.md`, `troubleshooting/012`.

```bash
cd ~/jetrover_ws/drivers/ch341
make            # 커널 헤더(nvidia-l4t-kernel-headers, 이미 설치돼 있음)로 ch341.ko 빌드
sudo ./install.sh   # /lib/modules/<kver>/extra/에 설치, depmod, modprobe, 부팅 시 자동 로드 설정
```
- 날짜: 2026-09-21
- 커널이 업데이트되면 모듈을 다시 빌드해야 한다(버전이 다르면 `install.sh`가 거부한다): `make clean && make && sudo ./install.sh`.
- 확인: `lsmod | grep ch341`, `ls /dev/ttyUSB*`.

## 검토했지만 설치하지 않은 것
| 항목 | 상태 | 이유 |
|---|---|---|
| `stm32flash` | 미설치 | STM32 펌웨어 재플래시를 검토하다 중단함(받은 파일이 이미 분석한 것과 동일, ISP 포트도 못 찾음). 필요해지면 이 zip처럼 이 파일에 추가한다. |
| `ros-jazzy-foxglove-bridge` | 미설치, 제안만 함 | VS Code SSH 환경에서 실시간 RViz 대안으로 제안했으나 아직 필요 요청 없었음. 필요해지면 `tools/viz/README.md` 참고. |

## 참고
- `sudo`가 필요한 명령은 이 세션(Claude/Codex)이 직접 실행하지 못한다. 항상 사용자에게 요청해서 실행한 뒤 결과를 알려달라고 한다 (`AGENTS.md` 안전 규칙 3).
- apt 패키지는 버전을 고정하지 않았다(설치 시점의 `candidate` 버전). 문제가 생기면 `apt-cache policy <패키지>`로 설치된 버전을 확인한다.

### 3. Orbbec 카메라 USB 권한 (udev 규칙)
`ros-jazzy-orbbec-camera`를 설치해도 USB 접근 권한이 없어서 드라이버가 카메라를 못 연다
(`Failed to open USB device: Access denied`). 패키지에 포함된 규칙 파일을 시스템에 설치해야 한다.

```bash
sudo cp /opt/ros/jazzy/share/orbbec_camera/udev/99-obsensor-libusb.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger
```
- 날짜: 2026-09-22
- 카메라 USB 케이블을 뽑았다 꽂거나 재부팅하면 규칙이 바로 적용된다(트리거만으로도 대개 즉시 적용됨).
- 확인: `ls -l /dev/dabai_dcw /dev/dabai_dcw_rgb` (규칙의 `SYMLINK`), 또는 카메라 launch 로그에 `Access denied`가 다시 안 나오는지.

### 4. OrbbecSDK_ROS2 `main` 브랜치(SDK v1) 빌드 의존성
DaBai DCW는 legacy OpenNI(SDK v1) 장치인데, apt로 설치한 `ros-jazzy-orbbec-camera`(2.9.3)는 SDK v2 기반이라
USB 열거 단계에서 실패한다(troubleshooting/013). `src/OrbbecSDK_ROS2`(main 브랜치, SDK v1)를 소스로 빌드해서
같은 이름(`orbbec_camera`)으로 apt 버전을 오버레이한다.

```bash
sudo apt install ros-jazzy-image-transport-plugins ros-jazzy-compressed-image-transport
```
- 날짜: 2026-09-22
- 나머지 의존성(`libgflags-dev`, `nlohmann-json3-dev`, `ros-jazzy-image-transport` 등)은 이미 설치돼 있었다.
- 확인: `cd ~/jetrover_ws && colcon build --packages-select orbbec_camera` 성공 여부.

### 5. OrbbecSDK_ROS2(소스, SDK v1)의 udev 규칙 재설치
소스로 받은 저장소 자체의 udev 규칙 스크립트로 다시 설치했다(3번 항목의 apt 버전 규칙 파일을 덮어씀, 내용은 동일한 것으로 보임).
```bash
cd ~/jetrover_ws/src/OrbbecSDK_ROS2/orbbec_camera/scripts
sudo bash install_udev_rules.sh
```
- 날짜: 2026-09-22

### 6. 스왑 파일 4 GB 추가
`colcon build`(네이티브 C++ SDK 컴파일)가 메모리를 다 써서 시스템이 멈추고 SSH가 끊기는 문제가 있었다
(스왑 0B, RAM 7.3 GiB, GNOME 데스크톱과 동시 사용: troubleshooting/014). 스왑을 추가해서
메모리 부족 시 멈추는 대신 느려지기만 하도록 했다.

```bash
sudo fallocate -l 4G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```
- 날짜: 2026-09-23
- 확인: `free -h`의 `Swap` 줄에 `4.0Gi`가 보여야 한다.
- 재부팅해도 `/etc/fstab`에 등록했으니 자동으로 다시 켜진다.

### 7. web_video_server (카메라를 VS Code SSH 환경 브라우저로 보기)
카메라(또는 다른 이미지 토픽)를 MJPEG로 웹에 띄워서, VS Code의 포트 포워딩 + 로컬 브라우저로 실시간으로 본다.
GUI가 필요한 `rqt_image_view`와 달리 순수 웹 서버라 SSH만으로 충분하다.

```bash
sudo apt install ros-jazzy-web-video-server
```
- 날짜: 2026-09-23
- 사용법은 `tools/viz/README.md` 참고.

### 8. STM32 펌웨어 재작성용 ARM 툴체인 + STM32CubeProgrammer
자체 STM32 펌웨어(`~/.claude/plans/enchanted-chasing-sky.md`)를 빌드/flash하기 위해 사용자가 직접 설치함.
`sudo apt`가 아니라 `~/.local/opt/stm32/`에 로컬로 설치됨 (설치 스크립트는 기록 안 됨 — 다음에 같은 걸 다시 하려면
`arm-none-eabi-gcc`, `STM32CubeProgrammer` 공식 배포본을 그 경로에 설치하면 됨).

```bash
export PATH="$PATH:/home/sang/.local/opt/stm32/bin"
arm-none-eabi-gcc --version     # 13.2.1
STM32_Programmer_CLI --version  # 2.23.0
```
- 날짜: 2026-09-27
- 확인: 위 두 명령이 버전을 출력하면 정상.
- **2026-10-10 설치(사용자, sudo)**: `sudo apt install openocd stlink-tools` → openocd 0.12.0-1build2, stlink-tools 1.8.0-1build2.
  이유: ST-Link(SWD)로 STM32 플래시 백업(`tools/stm32_diagnostics/swd_backup.sh`)·레지스터 읽기(`swd_motor_probe.sh`)·자체 펌웨어 flash.
  확인: `openocd --version`(0.12.0), `st-info --version`(v1.8.0). ST-Link 연결 시 `st-info --probe`(절차: `firmware/rrc_m4/README.md` "ST-Link 첫날 순서").
- PATH를 매번 export하지 않으려면 `~/.bashrc`에 추가하는 것을 고려.

### 9. Fast-DDS WiFi 전용 인터페이스 프로필 (`~/.bashrc`에 환경변수 추가)
Jetson에 WiFi(`wlP1p1s0`)/USB브리지(`l4tbr0`)/docker(`docker0`) 세 인터페이스가 동시에 있어서
호스트(원격 PC)→Jetson 방향 ROS2 디스커버리가 비대칭으로 깨지는 문제가 있었다(troubleshooting/018).
`~/.bashrc`의 `export ROS_DOMAIN_ID=25` 바로 아래에 추가:
```bash
export FASTRTPS_DEFAULT_PROFILES_FILE=/home/sang/jetrover_ws/setup/fastdds_wifi_only.xml
```
- 날짜: 2026-10-04
- 프로필 파일: `setup/fastdds_wifi_only.xml` (Fast-DDS를 `172.30.1.82`(실제 WiFi)로만 제한).
- 호스트 쪽에도 대칭으로 같은 종류의 프로필이 필요함(호스트가 유선+무선 동시 연결이면 특히) —
  호스트 설정은 이 저장소 밖(호스트 머신)에 있음, troubleshooting/018 참고.
- 확인: `echo $FASTRTPS_DEFAULT_PROFILES_FILE`로 경로가 뜨면 정상. 로봇 스택(`robot.launch.py`,
  `nav2.launch.py`)은 이 환경변수가 걸린 셸에서 다시 켜야 적용된다.

### 10. micro-ROS 펌웨어 빌드 환경 (sudo 없이, 2026-10-05)
STM32 펌웨어(`firmware/rrc_m4`)의 micro-ROS 정적 라이브러리를 Jetson에서 네이티브로 빌드하기 위한 환경. docker는 권한이 없어서(`permission denied ... docker.sock`) 쓰지 않았다.
- **C++ 표준 헤더 추가**: Jazzy의 `rosidl_typesupport_c`가 `.cpp` 파일을 생성하는데 기존 `~/.local/opt/stm32` 툴체인(`.deb`를 `dpkg -x`로 풀어 놓은 것)에는 libstdc++ 헤더가 없었다(`cstddef: No such file`).
  ```bash
  cd ~/.local/opt/stm32/debs
  apt-get download libstdc++-arm-none-eabi-dev libstdc++-arm-none-eabi-newlib   # sudo 불필요, 약 465 MB
  dpkg -x libstdc++-arm-none-eabi-dev_*.deb ../root
  dpkg -x libstdc++-arm-none-eabi-newlib_*.deb ../root   # (lib만 필요: 헤더는 -dev에 있음)
  ```
  `tool-wrapper`는 수정하지 않았고, `firmware/rrc_m4/micro_ros/toolchain.cmake`가 `-isystem .../newlib/c++/13.2.1`을 직접 준다.
- **rosdep 단계 건너뜀**: `micro_ros_setup`의 `create_firmware_ws.sh`가 `rosdep install -y`로 lint/test 도구(`python3-mypy`, `clang-tidy` 등)를 sudo apt로 깔려고 한다. 빌드에 필요 없는 것들이라 `micro_ros/shim/rosdep`(install만 no-op)을 PATH 앞에 둔다.
- 빌드: `firmware/rrc_m4/micro_ros/build_microros_lib.sh` (2 job, 약 수십 분, 저장소 40여 개 clone). 산출물 `micro_ros/firmware/build/libmicroros.a` + `include/`.
- micro-ROS agent(Jetson 쪽)는 `micro_ros_agent` 소스 빌드가 별도로 필요 — `firmware/rrc_m4/micro_ros/README.md`.

## 2026-10-09 — host PC: Gazebo 시뮬레이션 실행용 (Jetson 아님, 사용자가 host에서 실행 예정)
- 이유: `jetrover_gazebo`(prd/gazebo-sim.md) 실행. Jetson에는 설치하지 않음(빌드만 함, 실행은 host).
- 명령(host, sudo):
  `sudo apt install -y ros-jazzy-ros-gz ros-jazzy-gz-ros2-control ros-jazzy-gz-ros2-control-demos ros-jazzy-ros2-control ros-jazzy-ros2-controllers ros-jazzy-navigation2 ros-jazzy-nav2-bringup ros-jazzy-robot-localization ros-jazzy-xacro ros-jazzy-teleop-twist-keyboard python3-scipy`
- 확인: `ros2 launch gz_ros2_control_demos mecanum_drive_example.launch.py`가 뜨고 키보드로 옆이동.
- 디지털 트윈(Phase 2~3)용 추가(host): `sudo apt install ros-jazzy-rtabmap-ros git-lfs && git lfs install`, `pip install open3d`.
- 상태: **계획(host에서 미실행)** — 실행 후 결과를 여기 갱신.


### 한국어 스피커 개발 환경 (2026-11-11, 사용자 계정)
- USB GeneralPlus `1b3f:2008`, ALSA `plughw:CARD=Device,DEV=0`. `aplay`로 한국어 안내를 재생하고 사용자가 청취 확인했다. 시스템 기본 출력과 믹서 설정은 변경하지 않았다.
- `~/.local/share/jetrover-tts/venv`: Python 3.12 venv, Piper 1.8.0 및 `tools/audio/requirements-jetson.txt` 고정 버전. `~/.local/share/jetrover-tts/voices/ko_KR-kss-medium.onnx`와 JSON. 설치·재현 명령, 모델 해시 및 라이선스는 `tools/audio/README.md`. 시스템 Python에 설치하지 않았다.
- 음성 명령 파이프라인은 미구현; TTS 모델의 품질·지연과 상용 라이선스는 별도 평가가 필요하다.

## 2026-11-28 — host PC: MoveIt Servo (Jetson 아님)
- 이유: 체크리스트 16, `prd/moveit-servo.md` — Gazebo(호스트 전용)에서 팔 Cartesian 속도 제어·시각 서보.
- 명령(host `sang@172.30.1.50`, sudo — 사용자 실행): `sudo apt install ros-jazzy-moveit-servo`
- 확인: `ls /opt/ros/jazzy/share/moveit_servo` 존재, `ros2 pkg executables moveit_servo`에 `servo_node`.
- 상태: **Jetson에 먼저 설치됨(2026-11-28 사용자, `ros-jazzy-moveit-servo` 2.12.4, `servo_node` 확인)** — 실기 Servo PRD 때 쓰고, 지금은 설정 형식 확인·launch 단독 기동 시험용. **호스트는 요청(미실행)** — Gazebo가 호스트 loopback DDS로 격리돼 있어 Servo도 호스트에서 돌아야 한다.
- 2026-11-28 호스트 설치 완료(`ros-jazzy-moveit-servo` 2.12.4, 사용자가 Jetson 터미널에서 `ssh -t sang@172.30.1.50 'sudo apt install -y ros-jazzy-moveit-servo'`).
- 추가 요청(호스트): `sudo apt install -y ros-jazzy-pick-ik` — 팔 kinematics 설정(`kinematics.yaml`)이 pick_ik인데 호스트에 없어 Servo가 "No IK solver for planning group arm"으로 움직이지 않았다(Jazzy Servo는 IK 솔버로 관절 명령을 만든다). Jetson에는 이미 있음. 확인: `ros2 pkg prefix pick_ik`.

## 2026-12-06 — Jetson: earlyoom (조기 OOM 방지, 사용자 실행 대기)
- 이유: 분석 스크립트 메모리 폭주로 커널 OOM 후 Jetson이 두 번 재부팅(troubleshooting/069). 커널 OOM은 너무 늦게 동작하고, 커널에 PSI가 없어(`CONFIG_PSI` 미설정) systemd-oomd는 쓸 수 없다.
- 명령: `~/jetrover_ws/tools/diagnostics/earlyoom/install.sh` (sudo apt-get install -y earlyoom, `/etc/default/earlyoom` 교체(원본은 `.orig`로 백업), enable --now).
- 설정: 램 여유 6 % 미만 SIGTERM, 3 % 미만 SIGKILL, 스왑 무시(`-s 100,100` — `-s 100`만 주면 SIGKILL에 스왑 50 % 조건이 붙는다), 로봇 드라이버·SSH·DB·데스크톱은 `--avoid`.
- 확인: `systemctl is-active earlyoom`, `journalctl -u earlyoom -n 5`(시작 시 설정값 출력).
- 되돌리기: `sudo systemctl disable --now earlyoom` (또는 `sudo apt remove earlyoom`).

- 2026-12-06 설치 완료(사용자), 수정 설정 재적용 확인(SIGTERM ≤6 %, SIGKILL ≤3 %, 스왑 무시). 1차 설정의 `-p`는 패키지 유닛에 CAP_SYS_NICE가 없어 실패 → 제거.

## 2026-12-08 — host PC: Cyclone DDS (Gazebo 세션 비교 시험, Jetson 아님)
- 이유: 호스트 Gazebo 관리 세션에서 Fast DDS가 기동 직후 서비스 응답을 간헐적으로 잃는다(약 6/40 세션, troubleshooting/067 #5). 세션 안 노드만 `RMW_IMPLEMENTATION=rmw_cyclonedds_cpp`로 바꿔 비교한다. 세션은 루프백 전용이라 Jetson·실기 설정은 그대로.
- 명령(host `sang@172.30.1.50`, sudo — 사용자 실행): `sudo apt install -y ros-jazzy-rmw-cyclonedds-cpp`
  (Jetson 터미널에서: `ssh -t sang@172.30.1.50 'sudo apt install -y ros-jazzy-rmw-cyclonedds-cpp'`)
- 확인: `ls /opt/ros/jazzy/lib/librmw_cyclonedds_cpp.so`, `RMW_IMPLEMENTATION=rmw_cyclonedds_cpp ros2 doctor --report | grep middleware`.
- 되돌리기: 세션 환경 변수만 Fast DDS로 되돌리면 된다(패키지는 남겨도 무해).
- 상태: 2026-12-08 사용자 설치 완료(`ros-jazzy-rmw-cyclonedds-cpp` 2.2.4-1noble, `librmw_cyclonedds_cpp.so` 확인, 루프백 talker/listener·서비스 목록 정상). 비교 결과는 troubleshooting/067 끝.

## 2026-12-20 — Jetson: PostgreSQL 서버(호환 시험용, 2026-12-22 사용자가 설치함)
- 이유: 계획 F(체크리스트 21, 사용자 결정 3) — 운영 DB 코드(`ops_store`, `knowledge_meta`)가 PostgreSQL에서도 같은 시험을 통과하는지 확인한다. 운영 DB 전환은 하지 않는다.
- 명령(sudo — 사용자 실행): `sudo apt install -y postgresql`
- 설치 뒤 시험 DB(사용자 실행, 한 번):
  `sudo -u postgres createuser sang && sudo -u postgres createdb -O sang jetinspect_pgtest`
- Python 드라이버(시스템이 아닌 운영 venv, sudo 불필요): `uv pip install --python ~/.local/share/jetinspect-ops/venv/bin/python "psycopg[binary]"`
- 확인: `systemctl is-active postgresql`, `psql -d jetinspect_pgtest -c 'select version()'`,
  `OPS_TEST_DB=postgresql OPS_TEST_PG_URL=postgresql+psycopg:///jetinspect_pgtest ~/.local/share/jetinspect-ops/venv/bin/python -m unittest test_ops_store`(tools/ops에서).
- 메모리: PostgreSQL 기본 설정은 수십 MB. 시험이 끝나면 `sudo systemctl disable --now postgresql`로 꺼 둘 수 있다.
- 되돌리기: `sudo apt remove postgresql`(데이터 폴더 `/var/lib/postgresql`는 남음).

## 2026-12-22 — Jetson: libnss3-tools(키오스크 인증서 신뢰용, 2026-12-22 사용자가 설치함)
- 이유: HMI 키오스크(Firefox snap, `tools/ops/systemd/jetinspect-hmi-kiosk.service`)가 자체 서명 대시보드 인증서를 신뢰하도록 프로필에 등록하는 `certutil`이 필요하다.
- 명령(sudo — 사용자 실행): `sudo apt install -y libnss3-tools` (PostgreSQL 설치와 같이 실행).
- 등록(sudo 불필요): `certutil -A -d sql:$HOME/snap/firefox/common/hmi-profile -n jetinspect-dashboard -t P,, -i ~/.local/share/jetinspect-ops/tls/dashboard.crt`
- 확인: `certutil -L -d sql:$HOME/snap/firefox/common/hmi-profile`에 `jetinspect-dashboard  P,,`.
- 되돌리기: `sudo apt remove libnss3-tools`.
- 결과(2026-12-22): PostgreSQL 16.16 active, DB `jetinspect_pgtest`(소유자 sang). 운영 venv에 `psycopg[binary]` 3.3.10 — Jetson에 uv가 없어 venv의 pip로 설치. `certutil -t P,,` 신뢰는 CA:FALSE 자체 서명 인증서에 효과가 없어 키오스크는 `cert_override.txt`를 쓴다(troubleshooting/077). certutil은 프로필 DB 생성·확인에만 썼다.
