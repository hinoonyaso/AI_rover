# 075 Gazebo FetchObject: 큐브를 든 뒤 사용자 지점으로 출발하지 못함

- 날짜: 2026-12-20
- 상태: **해결**(F5 재시험으로 확인 중)

## 증상
- F5 1회(`Log/fetch_f5_one`, 호스트): 다음 단계는 모두 성공했다.
  - 책상 주행, 태그 정렬(잔차 0.45 / 0.84 cm, −0.67°)
  - 검출(0.274, −0.020)
  - 집기 117 s, 확인
- 그 뒤 `NavigateToStation user`에서 로봇이 (0.695, 1.204, 90°)에서 360 s 동안 전혀 움직이지 않았다. 결과는 `nav2_timeout`(2회 모두)이다.
- Nav2 로그 내용:
  - `controller_server`: `Failed to make progress` 7회
  - `collision_monitor`: `Robot to stop due to invalid source`, `[depth_cloud] ... timestamps differ on 79~235 s`
- Gazebo 로그: `sparse_point_cloud`가 `depth cloud withheld: arm off home pose: joint2 off by 0.316 rad`를 계속 냈다.

## 원인 (확정, 로그)
- 확인 단계(`pick_detected --verify-only`)는 팔을 `look_floor` 자세에 두고 끝난다.
- depth 장애물 노드의 홈 자세 게이트(troubleshooting/031)는 팔이 홈 자세가 아니면 발행을 멈춘다. 이것은 의도한 안전 동작이다.
- 그래서 collision_monitor는 depth 소스를 무효로 보고 로봇을 세운다.
- F4(2026-12-20 앞선 실행)에서는 집기 시간 초과로 이 단계까지 가지 못해 드러나지 않았다.

## 해결
- `pick_detected.py`에 `--stow` 옵션을 추가했다. `--verify-only` 또는 `--place-at`이 끝난 뒤 팔을 SRDF `home`으로 옮기며, 그리퍼는 그대로 둔다.
- `fetch_action_servers.py`의 verify·place 단계가 이 옵션을 붙인다. 실패 사유 코드는 `stow_failed`이다.
- 안전 설정(게이트, collision_monitor)은 바꾸지 않았다.

## 확인·재발 방지
- 단위 시험: `test_fetch_action_servers` 18건.
- F5 재시험: `Log/fetch_f5b_one`.
- 남은 확인: 홈 자세에서 든 큐브가 카메라에 장애물로 잡히는지. 재시험 결과를 여기에 덧붙인다.

## 2026-12-20 재시험 F5c (precise BT, `Log/fetch_f5c_one`, 호스트)
- 5회 모두 임무 완료(`fetch_completed`) — 운반 중 depth 게이트 정지는 다시 나오지 않았다(stow 수정 유효, **확정**).
  홈 자세에서 든 큐브가 장애물로 잡혀 멈춘 일도 없었다.
- 놓은 위치 오차 1.77 / 12.05 / 7.6 / 3.75 / 59.35 cm → 6 cm 기준 3/5.
  - 2회: sim detach 유실로 큐브가 다시 들렸다 → detach 3회 반복 + 놓은 뒤 z 확인 추가(65e99b1).
  - 5회: 책상에서 돌아 나오는 운반 중(282~309 s) 큐브가 그리퍼에서 떨어져 (0.574, 1.043)에 놓였는데,
    놓기 단계와 z 확인은 통과했다(이미 바닥에 있었으므로). 떨어진 원인은 **미확인**(av_gz.log에 attach/detach 기록 없음).
- 대응(ab5b198): 놓기 전 큐브가 link5 16 cm 안에 있는지 확인(`carry check` → `dropped_in_transit`),
  놓은 뒤 gz 위치가 목표 지점 10 cm(시험 계획 F5 기준) 안인지 확인(`place check` → `place_missed`). 이제 이런 경우는 성공으로 보고되지 않는다.

## 2026-12-20 F5d (`Log/fetch_f5d_one`, 096676b)
- 4회 연속 통과(놓은 오차 9.93 / 3.74 / 9.15 / 5.01 cm). 운반 중 낙하·detach 유실·depth 게이트 정지 모두 없었다.
- 5회째는 시험 도구(`fetch_trials.py`)가 끝 위치를 읽을 때 `gz model -p`가 빈 응답을 줘 `ValueError: no pose in: ''`로 멈췄다(전에 `fetch_f5_one`에서도 한 번).
  `cube_repeatability.model_pose`에 1 s 간격 5회 재시도를 넣었다(b31e85d).
- 운반 중 낙하(F5c 5회)의 원인은 여전히 **미확인**이다. 이제는 `carry check`로 성공 보고는 막힌다.
- 놓은 오차가 10 cm 근처(9.9·9.2 cm)인 회차가 있어, 놓기 위치 정밀도는 여유가 작다(원인 미조사: AMCL 오차 + 정밀 접근 허용오차로 추정).
