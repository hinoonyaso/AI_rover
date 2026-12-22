# 078 대시보드 Gazebo 세션 강제 종료 시 고아 프로세스·끝나지 않는 임무

- 날짜: 2026-12-22
- 관련: `prd/offline-remaining-plan-20261222.md` R, `tools/mission/gazebo_managed_session.py`, 시험 `tools/mission/test_dashboard_auto_gazebo.py --kill-navigation ssh|session|server`
- 상태: 해결

## 증상
격리 시험 서버로 경광등 점검 임무를 돌리고, 주행 중에 호스트의 관리 세션(`gazebo_managed_session.py`)을 `kill -9`했다.
- 대시보드 임무가 `running / gazebo_navigation`에 계속 머물렀다. 시험은 420 s에 시간 초과로 끝났다.
- 호스트에는 `ros2 launch` 2개(sim·nav2), Gazebo, 브리지, Nav2 노드 전부, `ros2 bag record`, `mission_view_relay.py`가 고아로 남았다.
- Jetson 쪽 작업자 ssh도 끝나지 않았다.

같은 시험에서 Jetson의 작업자 ssh를 `kill -9`한 경우는 정상이었다. 2 s 만에 `interrupted / gazebo_result_unconfirmed`로 끝났고, 8 s 안에 호스트 잔여가 0이 됐다. 이때 세션이 입력 종료를 취소로 받아 정상 정리 순서를 탔다.

## 원인
1. 세션은 하위 프로세스를 모두 `start_new_session=True`로 띄운다. 평소 정리가 프로세스 그룹 단위로 되도록 한 것이다. 그래서 세션이 SIGKILL을 받으면 정리 코드가 돌지 못하고, 하위 그룹은 부모가 죽은 것을 모른다.
2. 경로 중계 `mission_view_relay.py`는 일부러 세션의 표준 출력, 곧 ssh 채널에 `MISSION_PATH` 줄을 직접 쓴다. 중계가 살아 있으면 sshd가 채널을 닫지 않는다. 그러면 Jetson의 ssh도 끝나지 않고, 작업자는 결과를 기다리며 임무를 끝내지 못한다.

## 1차 시도 (폐기)
하위 프로세스마다 `prctl(PR_SET_PDEATHSIG, SIGTERM)`을 걸었다. 세션이 죽으면 직계 자식이 SIGTERM을 받는다.
- 효과가 있었던 것: 중계가 죽어 ssh 채널이 닫혔고, 임무가 4 s 만에 `interrupted`로 끝났다.
- 남은 것:
  - `ros2 launch`는 SIGTERM을 받고 자기 노드들(Gazebo, 브리지, Nav2 일부)을 다 정리하기 전에 먼저 끝났다.
  - `ros2 bag record`는 다른 모듈(`bag_recorder.py`)이 띄워서 설정이 걸리지 않았다.
- 판단: 각 하위 프로세스가 SIGTERM을 어떻게 처리하는지에 기대면 믿을 수 없다. 되돌렸다.

## 해결
- 세션이 첫 하위 프로세스를 띄우기 전에 환경 변수 `JETINSPECT_SESSION_TOKEN=<uuid>`를 하위 환경에 넣는다. 그리고 같은 스크립트를 `--watchdog <세션 pid> <표식>`으로 별도 프로세스로 띄운다.
  - 감시 프로세스는 새 세션으로 뜨고, 표준 입출력은 `/dev/null`이다. ssh 채널을 잡지 않는다.
  - 감시 프로세스의 환경에는 표식이 없다. 그래서 자기 자신은 찾지 않는다.
- 감시 프로세스는 1 s마다 세션이 살아 있는지 본다. 세션이 사라지면 `/proc/*/environ`에서 표식을 가진 프로세스를 모두 찾는다. 자식·손자 모두이고, bag 기록처럼 다른 모듈이 띄운 것도 포함된다. 그 프로세스 그룹들에 SIGINT(10 s) → SIGTERM(5 s) → SIGKILL 순서로 신호를 보낸다. 평소 정리와 같은 순서다.
- 세션이 정상으로 끝날 때는 이미 다 정리된 뒤라 감시 프로세스가 아무것도 찾지 않고 끝난다.
- 단위 시험 `WatchdogTests`: 가짜 세션을 SIGKILL하면, 표식을 가진 보통 프로세스는 SIGINT로, SIGINT·SIGTERM을 무시하는 프로세스는 SIGKILL로 정리되는지 본다. 세션이 살아 있는 동안에는 건드리지 않는지도 본다.

## 확인
- Jetson ssh SIGKILL: 2 s 만에 `interrupted`, 8 s 안에 호스트 잔여 0 (수정 전에도 통과).
- 호스트 세션 SIGKILL:
  - 수정 전: 임무가 끝나지 않음(420 s 시간 초과), 잔여 17개
  - PDEATHSIG 뒤: 임무 4 s, 잔여 13개
  - **감시 프로세스 뒤: 임무 4 s(`interrupted / gazebo_result_unconfirmed`), 5 s 안에 호스트·Jetson 잔여 0**
- 시험 서버(대시보드 백엔드 역할) SIGKILL 후 재시작: 4 s 만에 `interrupted / manager_restarted`, 10 s 안에 잔여 0. 서버가 죽으면 작업자 ssh의 입력 파이프가 닫힌다. 호스트 세션은 이를 취소로 받아 정상 정리 순서를 탄다(수정 전에도 같은 경로).
- 정상 취소(시험 도구 오류로 시험 서버를 끈 경우): 호스트 잔여 0, 감시 프로세스도 스스로 끝남.
- 시험 뒤 남은 호스트 프로세스는 내가 띄운 그룹만 SIGINT → SIGKILL로 정리했다.

## 재발 방지
- 세션에 새 하위 프로세스를 추가할 때 세션의 `env`를 넘기면 감시 대상이 된다. 다른 환경으로 띄우면 빠진다.
- 강제 종료 시험: `python3 tools/mission/test_dashboard_auto_gazebo.py --kill-navigation ssh|session|server`. 호스트 잔여 패턴에는 `ros2 launch`·`ros2 bag`·`tools/mission/*.py`가 들어 있다.
