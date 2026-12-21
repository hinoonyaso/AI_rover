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

## 2026-12-22 W1 상자 월드(`lap2_room_box_fetch.sdf`, 호스트 `Log/w1_box`) — 운반 확인 오판
- 3회 중 2회 통과(놓은 오차 7.69 / 9.05 cm).
- 2회차는 `carry check: cube not in the gripper` → `dropped_in_transit`로 실패했다. 그런데 끝 위치에서 큐브는 **z 0.268 m**에 있었다. 운반 확인은 팔을 움직이기 전에 하므로, 접어 둔 그리퍼에 붙은 채였다는 뜻이다. 실제로 떨어졌다면 바닥(z 0.015)에 있어야 한다.
- 원인(**추정**, 정황 근거): `cube_in_gripper`가 읽는 gz 자세 세 개 중 하나가 빈 응답이었다. 그러면 결과가 None이 되고, 문구에 거리가 없는 "not in the gripper"로 처리된다(로그 문구가 바로 그 형태였다). F5d에서 본 빈 응답과 같은 현상이다.
- 대응(6dbdae3):
  - `pick_detected.gz_pose`에 1 s 간격 4회 재시도를 넣었다.
  - 자세를 끝내 못 읽으면 `carry check: gz pose unavailable` → `sim_pose_unavailable`로 떨어뜨림과 구분한다(화면 문구 "Gazebo 위치를 읽지 못함").
- F5c 5회의 실제 낙하(큐브가 바닥에 있었음)와는 다른 경우다. 그 원인은 여전히 미확인이다.

## 2026-12-22 W4 한 월드 임무(`inspect_and_fetch`) — 순회 전 구간 실패
- 증상: 호스트 직접 세션(`Log/w4_dbg/20261222_013453`)에서 준비는 통과했다. 그런데 순회 4구간이 모두 실패했다(경광등 nav2_aborted, 밸브 timeout, 게이지 aborted, 통로 failed). 뒤이은 가져오기도 책상 앞 경로를 못 찾았다. nav.log에는 DWB `ObstacleFootprint/Trajectory Hits Obstacle` 445회, `no valid path`가 남았다.
- 폐기한 가설: 팔 모드(moveit)가 depth 거짓 장애물을 만든다 → 정지 상태 비교(`Log/w4_probe`, `w4_probe2`)에서 forward와 moveit의 depth 점 수(1764)와 costmap 값이 같았다. 같은 코드로 돌린 일반 순회(`Log/w4_tour`)는 성공했다.
- 원인(**확정**): gz `DetachableJoint`는 시작할 때 **붙은 상태**로 만들어진다. 그래서 `grasp_attach:=true`인 combo 월드에서 방 밖 (8, 11~12)에 둔 큐브 3개가 순회 내내 link5에 10 m 넘게 고정돼 있었다. `fetch_trials.py`도 시작할 때 큐브를 떼지만, 그 시점은 순회가 끝난 뒤다.
- 해결(e965471): `gazebo_managed_session.detach_parked_cubes`를 추가했다. combo에서 Gazebo가 뜬 직후, 점검 모형을 띄우기 전에 큐브마다 detach를 3번 보낸다. 재시험(`Log/w4_dbg/20261222_020737`) 결과 순회 4곳은 모두 판정(실패 0)됐고, 가져오기 7단계도 모두 ok였다.
- 남은 것: 같은 재시험에서 놓은 오차가 10.32 cm로, 기준 10 cm를 넘어 `fetch_place_unconfirmed`가 됐다. 상자 월드의 놓은 오차는 W1 7.69 / 9.05 cm, 이번 10.32 cm로, 메쉬 월드 G(평균 약 5 cm)보다 크다. 관리 모드 시험 행(정답 위치 기록 포함)을 세션 로그 `fetch_trial.log`에 남기도록 했다(cd6b005). 원인 조사는 아래에 이어 적는다.
- 2차 재시험(`Log/w4_dbg/20261222_022713`, cd6b005):
  - 순회 4곳 판정·실패 0. 가져오기 7단계 ok, 놓은 오차 8.45 cm.
  - 마지막 복귀 구간이 `NameError: buffer`로 멈췄다(`interrupted`). `--return-only`가 건너뛰는 위치 맞추기 블록 안에서 TF 버퍼를 만들었기 때문이다 → 복귀 전용에서도 버퍼를 만든다(90ef5a8).
- 놓은 오차의 원인(**확정**, `fetch_trial.log` 정답 기록):
  - 사용자 지점 (0.40, 0.60, π)에서 실제 로봇은 (0.485, 0.597)에 멈췄다. 같은 때 AMCL은 (0.409, 0.592)로 추정했다. 정밀 접근은 AMCL 기준 1.7 cm로 "도착"했다.
  - 팔은 로봇 앞 0.221 m에 놓아 설계값 0.22 m와 같았다. 즉 오차는 거의 전부 **AMCL의 x 방향 약 7.6 cm 치우침**이다(로봇이 서쪽 벽을 보고 서는 자리).
  - 상자 월드(lap2 지도)에서 10 cm 근처 오차(W1 7.69·9.05, 1차 10.32)가 나는 이유도 같은 것으로 **추정**한다.
  - 개선 후보(미적용, 사용자 결정 필요): 정밀 접근 `relocalize` 켜기, 사용자 지점 옮기기, AMCL 설정 조정. W5 기록으로 분포를 먼저 본다.

## 2026-12-22 위치 추정 개선: 정밀 접근 전 스캔 매칭 재위치(사용자 승인)
- 정답 위치 측정(`Log/w4_probe3`): 로봇을 정답 위치에 놓으면 AMCL도 정답에 머문다(1 cm 미만). 즉 지도와 월드가 어긋난 것이 아니라, 주행 중에 치우침이 쌓인다. 정답 위치의 스캔 매칭 점수는 0.81~0.83, margin은 0.28~0.33이었다.
- 1차(`relocalize:=true`, a940ae6): 8곳 모두 "not confident"였다. 임무 중에는 지도에 없는 점검 모형·책상·태그 때문에 점수가 기준 0.80 아래로 떨어진다(이후 로그 0.73~0.80) → 효과 없음, 오차 10.36 cm.
- 2차(최소 점수 0.70, 8cda6ed): 재위치는 작동했다(1~9 cm 보정). 대신 태그 정렬이 `NOT_CONVERGED`로 실패했다. 태그 정렬은 fine 정밀 접근을 반복하는데, 그 사이마다 재위치가 AMCL을 1~2.4 cm씩 옮겼다.
- 3차(`relocalize:=normal` = fine 전에는 하지 않음, ed491bc): 성공했다. 놓은 오차 3.73 cm, 실제 정지 위치는 목표와 3.8 cm(이전 8.5 cm). 사용자 지점에서 재위치가 AMCL을 8.4 cm 바로잡았다. 순회 4곳 판정·실패 0.
- 실기 기본값은 바뀌지 않았다(`relocalize` auto = 실기 켬, `relocalize_min_score` 0.80, `relocalize_fine` true). 대시보드 sim 임무 중 `inspect_and_fetch`만 바꾼다.
