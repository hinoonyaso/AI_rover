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
