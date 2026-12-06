# 069 — Jetson이 두 번 재부팅됨(SSH 끊김): 분석 스크립트의 SVD 메모리 폭주 (2026-12-06)

- 상태: **해결**
- 관련: `tools/perception/camera_floor_check.py`, `tools/manipulation/arm_floor_calib.py`, `tools/diagnostics/memcap.sh`

## 증상
- 2026-12-06 정지 센서 측정 중 SSH가 두 번 끊김. 실제로는 **Jetson 재부팅**(`last -x`: 20:57, 21:17). 백그라운드 static_soak도 함께 사라짐.

## 원인 (확정)
- 21:16 부팅 로그 끝: 커널 `Out of memory: Killed process ... (python3) anon-rss 5.6~5.8 GB` 2회(21:15:42, 21:16:10). 죽은 프로세스는 홈 자세에서 실행한 `camera_floor_check.py`(`timeout 90` 아래). OOM 직후 시스템이 멈춰 재부팅됨.
- 코드: RANSAC 재맞춤의 `np.linalg.svd(inl - centre)`가 기본값 `full_matrices=True`로 **N×N U 행렬**을 만든다. 바닥 inlier 약 3만 점 → 약 7 GB. 홈 자세에서는 카메라가 바닥을 더 많이 봐서 점이 늘어 터졌다(관절3 1.868 자세에서는 통과).
- 20:57 재부팅: 20:56에 같은 스크립트를 처음 실행한 직후. 부팅 로그는 20:53에서 끊겨 OOM 기록이 없다 — 하드 멈춤으로 마지막 로그가 디스크에 못 써진 것으로 **추정**.
- 로봇(STM32)·전원·온도와는 무관(해당 로그 없음).

## 해결
- `svd(..., full_matrices=False)`: 6만 점에서 최대 RSS 40 MB(합성 시험). 같은 패턴인 `tools/manipulation/arm_floor_calib.py`도 수정.
- 재발 방지: Jetson에서 일회성 분석·측정 스크립트는 `tools/diagnostics/memcap.sh [--max 3G] -- <명령>`(사용자 cgroup `MemoryMax`, 스왑 0, sudo 불필요)으로 실행 — 상한을 넘으면 그 프로세스만 죽는다(300 MB 상한으로 강제 종료 확인).

## 시스템 전체 방지 (earlyoom)
- 커널 OOM은 프로세스를 죽이긴 했지만(21:15:42, 21:16:10) 그 뒤 Jetson이 멈춰 재부팅됐다 — 커널 OOM이 동작할 때는 이미 늦다.
- 커널에 PSI가 없어(`CONFIG_PSI` 미설정) Ubuntu 기본 systemd-oomd는 비활성 상태로 못 쓴다 → **earlyoom**(램 여유 6 % 미만이면 가장 큰 프로세스 SIGTERM, 3 % 미만 SIGKILL, 로봇 드라이버·SSH·DB·데스크톱 제외). 설치 `tools/diagnostics/earlyoom/install.sh`(sudo, 사용자 실행), 기록 `setup/ENVIRONMENT_SETUP.md`.

## 확인·재발 방지
- 점 구름 평면 맞춤에서 `np.linalg.svd(점 N×3)`는 항상 `full_matrices=False`(또는 3×3 공분산의 고유분해).
- Jetson 메모리 7.3 GB 중 데스크톱·ROS 서비스가 약 4 GB를 쓴다 — 여유는 약 3 GB.
