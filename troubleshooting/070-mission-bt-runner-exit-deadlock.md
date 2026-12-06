# 070 — mission_bt_runner가 결과 출력 후 종료하지 않음 (2026-12-07)

- 상태: **해결**
- 관련: `src/jetrover_mission/src/mission_bt_runner.cpp`, `tools/mission/gazebo_managed_session.py`(inspect_tour), PRD `prd/mission-bt.md` B6

## 증상
- 호스트 Gazebo 점검 순회 첫 실행: 4지점 모두 기록(`tour_recorded aisle_a normal`)됐는데 세션이 5분 넘게 끝나지 않음.
- `mission_bt_runner`는 살아 있고 스레드 3개뿐: 메인 `futex_do_wait`, 표준 입력 읽기 스레드 `anon_pipe_read`, 1개 대기. 실행기(executor) 스레드는 이미 종료.
- 세션은 실행기 프로세스가 끝나야 결과를 내보내므로 함께 멈춤. 실행기에 SIGINT → 이미 출력돼 있던 MISSION_RESULT로 세션 정상 종료(판정 4/4 정답).

## 원인
- 표준 입력을 `std::getline(std::cin)`으로 읽는 스레드를 detach해 두었다. 그 스레드가 읽기에서 막힌 채 stdio 잠금을 쥐고 있어서,
  `main` 반환 후 종료 과정의 stdio 정리(flush)가 그 잠금을 영원히 기다렸다(확정: 스레드 상태 + 수정 후 재현 안 됨).
- gtest(`test_inspection_tour`)는 `run_tour`만 부르고 표준 입력을 읽지 않아 이 경로를 잡지 못했다. 세션이 입력을 열어 둔 채 기다리는 실제 환경에서만 발생.

## 해결
- 읽기 스레드를 `poll(fd 0, 100 ms)` + `read()`로 바꾸고 종료 시 `stop_reader` 후 `join`(detach 안 함). EOF는 그대로 취소.
- 로컬 확인: 입력 열린 채 실패 종료·`cancel` 입력·EOF 세 경우 모두 결과 출력 후 정상 종료(rc 0).

## 재발 방지
- 장기 실행 C++ 노드에서 표준 입력을 막히는 방식으로 읽는 스레드를 detach하지 않는다. 종료 경로는 실제 부모(세션)처럼 입력을 열어 둔 채 시험한다.
