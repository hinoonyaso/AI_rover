"""Classify a narrow, non-actuating set of voice commands.

한글: 실제 구동 명령을 포함하지 않는 제한된 음성 요청만 분류한다.
"""
import re

# STT may insert a space inside the compound name ("제트 로버").
# 한글: STT가 복합 호출어 사이에 띄어쓰기를 넣을 수 있다("제트 로버").
WAKE = re.compile(r'^\s*(?:제트\s*인스펙트|제트\s*로버|로버야|로버)(?:[\s,.!?]+|$)', re.IGNORECASE)


def interpret(transcript):
    """Require a wake prefix and return a deterministic intent. / 호출어와 제한된 의도만 인정한다."""
    if not isinstance(transcript, str) or len(transcript) > 300:
        raise ValueError('invalid_transcript')
    match = WAKE.match(transcript)
    if not match:
        return {'intent': 'sleep', 'command': ''}
    return classify(transcript[match.end():])


MEMORY_TOPICS = ('물체', '장애물', '이물질', '실패', '오류', '에러', '기록', '기억')
MEMORY_ASK = ('마지막', '최근', '결과', '값', '몇번', '이상있', '이상없', '상태어땠', '어땠')


def _names_place(compact):
    """True when a semantic-map place name is in the question (cached). / 질문에 장소 이름이 있는지."""
    global _PLACE_NAMES
    if _PLACE_NAMES is None:
        try:
            import semantic_map
            data = semantic_map.load(check_clearance=False)
            _PLACE_NAMES = [semantic_map.normalize(n) for p in data['places'] for n in [p['name'], *p['aliases']]]
        except Exception:  # noqa: BLE001 - voice keeps working without the map / 지도 없이도 동작
            _PLACE_NAMES = []
    return any(name in compact for name in _PLACE_NAMES)


_PLACE_NAMES = None


def classify(raw_command):
    """Classify a command whose wake word was already detected (e.g. by the R818 board).

    한글: 호출어가 이미 확인된 명령(예: R818 보드 깨우기 후 발화)을 분류한다.
    """
    if not isinstance(raw_command, str) or len(raw_command) > 300:
        raise ValueError('invalid_transcript')
    raw_command = raw_command.strip()
    question = raw_command.endswith('?')
    text = raw_command.strip(' .,!?')
    compact = re.sub(r'\s+', '', text.lower())
    if not text:
        return {'intent': 'wake', 'command': text}
    if compact in ('확인', '네', '예', '진행', '실행해', '맞아'):
        return {'intent': 'confirm', 'command': text}
    if compact in ('아니', '아니요', '취소', '취소해', '안해', '그만'):
        return {'intent': 'dismiss', 'command': text}
    # Mission motion control. Stopping words are checked first so "멈춰" always wins.
    # The execution mode (Gazebo now, real robot later) is chosen by the server, never by voice.
    # 한글: 임무 주행 제어. 정지 단어를 먼저 검사해 "멈춰"가 항상 우선한다. 실행 모드는 음성이 아니라 서버가 정한다.
    if any(word in compact for word in ('멈춰', '멈추', '정지', '스톱', 'stop', '잠깐')):
        return {'intent': 'pause', 'command': text}
    if any(word in compact for word in ('종료', '끝내', '그만가')):
        return {'intent': 'end', 'command': text}
    if any(word in compact for word in ('계속', '재개', '다시가', '다시출발')):
        return {'intent': 'resume', 'command': text}
    # Where-is questions about named places (semantic map) before the return intent: "출발점 어디야" must not
    # start a return. 한글: 장소 질문은 복귀 의도보다 먼저 본다("출발점 어디야"가 복귀가 되면 안 된다).
    if ((('어디' in compact) or any(word in compact for word in ('위치알려', '위치는', '위치가', '위치좀', '좌표')))
            and not any(word in compact for word in ('돌아가', '이동', '가자', '가줘', '복귀해', '데려가'))
            and not any(word in compact for word in MEMORY_TOPICS)):
        return {'intent': 'place_query', 'command': text}
    if (any(word in compact for word in ('출발점', '처음위치', '원래위치', '복귀'))
            and not any(word in compact for word in ('실제', '실기', '로봇팔', '그리퍼'))):
        return {'intent': 'return_home', 'command': text}
    # Never turn an ambiguous real-world motion request into a simulated one.
    # 한글: 실기 이동·팔 동작이 섞인 요청은 모의 요청으로 바꾸지 않는다.
    if any(word in compact for word in ('실제', '실기', 'gazebo', '가제보', '주행', '전진', '후진', '로봇팔', '그리퍼', '바퀴', '모터', '운전')):
        return {'intent': 'unsupported', 'command': text}
    simulated = any(word in compact for word in ('모의', '시뮬레이션'))
    if simulated and any(word in compact for word in ('취소', '중단')):
        return {'intent': 'simulation_cancel', 'command': text}
    if simulated and any(word in compact for word in ('점검', '임무')) and any(word in compact for word in ('시작', '실행', '생성')):
        return {'intent': 'simulation_start', 'command': text}
    if (simulated or '임무' in compact) and any(word in compact for word in ('상태', '진행', '결과')):
        return {'intent': 'mission_status', 'command': text}
    # Questions about what missions saw (robot memory, prd/semantic-map-memory.md M3). / 로봇 기억 질문
    if ((any(word in compact for word in MEMORY_TOPICS) or (any(word in compact for word in MEMORY_ASK)
                                                           and ('점검' in compact or _names_place(compact))))
            and not any(word in compact for word in ('문서', '방법', '어떻게', '원인', '왜'))):
        return {'intent': 'memory_query', 'command': text}
    # Fault history ("라이다 오류 언제 났어?") is answered from robot_events (prd/ops-data-completion.md P2);
    # cause/how questions stay with the documents. 한글: 장치 오류 이력 질문은 이벤트 기록으로, 원인·방법은 문서로.
    if (any(word in compact for word in ('라이다', '라이더', 'lidar', '카메라', '배터리', 'imu', '진단', '경보', '알람'))
            and any(word in compact for word in ('오류', '에러', '고장', '경고', '경보', '알람', '끊겼', '멈췄'))
            and any(word in compact for word in ('언제', '이력', '기록', '최근', '몇번', '몇회', '났었', '났어', '있었'))
            and not any(word in compact for word in ('원인', '어떻게', '왜', '방법', '문서'))):
        return {'intent': 'memory_query', 'command': text}
    if any(word in compact for word in ('문서', '방법', '원인', '어떻게', '설명')):
        return {'intent': 'knowledge', 'command': text}
    if any(word in compact for word in ('배터리', '전압', '센서', '라이다', 'lidar', '카메라', 'imu')) and any(word in compact for word in ('상태', '얼마', '몇', '수신', '연결', '알려')):
        return {'intent': 'status', 'command': text}
    if any(word in compact for word in ('어떻게', '무엇', '뭐야', '뭐냐', '왜', '알려', '설명', '방법', '원인')) or question:
        return {'intent': 'knowledge', 'command': text}
    return {'intent': 'unsupported', 'command': text}
