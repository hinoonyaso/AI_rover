# 076 대시보드 물건 가져오기 세션에서 tag_align이 노드를 못 만듦 (Cyclone 참가자 번호 부족) — 해결 (2026-12-21)

## 증상
- 대시보드 관리 세션(`gazebo_managed_session.py fetch_object green`, 호스트, Cyclone DDS)에서 2회 연속 정렬 단계가 `ALIGN_ERROR`로 실패했다.
- 같은 구성을 Fast DDS(`sim_avoid_run.sh`)로 돌린 F5·F6 시험에서는 정렬이 모두 됐다.
- 스킬 서버 로그에는 `align fetch_desk: False ALIGN_ERROR` 한 줄뿐이었다(하위 프로세스 출력은 남기지 않았다).

## 원인 (확정)
- 실패할 때 출력 끝을 남기게 하자(`fetch_action_servers.py`) 원인이 보였다:
  `Failed to find a free participant index for domain 31` → `rmw_create_node: failed to create domain` → `tag_align.py` 노드 생성 실패.
- 대시보드 세션은 Cyclone을 루프백 탐색(`ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`)으로 쓴다. 이때 Cyclone은 참가자 번호를 자동으로 0~9 안에서만 배정한다(`MaxAutoParticipantIndex` 기본값).
- 물건 가져오기 세션은 Gazebo 브리지·컨트롤러, Nav2, move_group, 큐브·태그 검출기, 스킬 서버, BT 실행기, 위치 중계 등 프로세스가 많아 10개를 넘는다. 정렬 단계에서 새로 뜨는 `tag_align.py`가 들어갈 번호가 없었다.
- 순회 임무는 프로세스가 적어 이 한도에 닿지 않았다.

## 해결
- `gazebo_managed_session.py`: `fetch_object`이고 RMW가 Cyclone일 때만 세션 전체 환경에 `CYCLONEDDS_URI`로 `MaxAutoParticipantIndex` 60을 준다. 다른 임무는 그대로.
- 재시험(세 번째 세션): 7단계 모두 성공, 큐브가 목표에서 6.06 cm(기준 10 cm).

## 확인·재발 방지
- Cyclone 루프백 세션에 프로세스를 더 붙이면 이 한도를 먼저 생각한다(증상은 "노드 생성 실패"로만 보일 수 있다).
- 하위 프로세스를 실행하는 서버는 결과 줄이 없을 때 출력 끝을 로그에 남긴다.
