"""Conversational follow-up questions for the knowledge search (checklist 24, plan E). No ROS, no DB, no model.

A follow-up such as "그럼 그건 어떻게 확인해?" has no topic words of its own, so searching it alone finds nothing
useful. When the new question looks like a follow-up, the topic words of the previous question are put in front of
it for retrieval. Only one previous question is used; the dashboard decides whether to send it ("이어서 질문").

한글: "그럼 그건 어떻게 확인해?" 같은 후속 질문은 주제어가 없어 단독 검색이 빗나간다. 후속 질문으로 보이면
이전 질문의 주제어를 앞에 붙여 검색한다. 이전 질문은 하나만 쓰며, 보낼지는 화면(이어서 질문)이 정한다.
"""
import re

# Openers that refer back to the previous turn. / 앞 대화를 가리키는 첫머리.
OPENERS = ('그럼', '그러면', '그렇다면', '그거', '그건', '그게', '그걸', '그것', '그때', '거기', '이거', '이건', '이게',
           '이걸', '저거', '그래서', '그리고', '그런데', '근데', '또', '다음', '그다음', '그 다음', '그 ', '이 ', '왜')
PARTICLES = ('에서', '으로', '에게', '한테', '부터', '까지', '처럼', '이랑', '하고',
             '이', '가', '은', '는', '을', '를', '에', '의', '로', '도', '만', '와', '과', '랑')
# Question words, pronouns and generic verbs: never topic words. / 의문사·대명사·일반 동사는 주제어가 아니다.
NOT_TOPIC = {'그럼', '그러면', '그렇다면', '그거', '그것', '그때', '거기', '이거', '이것', '저거', '그래서', '그리고',
             '그런데', '근데', '다음', '그다음', '어떻게', '어떤', '무엇', '뭐야', '뭐가', '언제', '어디', '얼마',
             '확인', '확인해', '해야', '하면', '되면', '돼', '해요', '있어', '없어', '알려줘', '설명', '이유', '방법',
             '대책', '원인', '로봇', '제트로버', 'jetrover', '시스템', '기능', '사용', '경우', '그건', '그게', '이건',
             '이게', '이면', '다시', '정도', '가능', '나요', '인가', '할까', '하나', '했어', '했나', '거야'}
MAX_TOPIC_TERMS = 6


def _strip_particle(token):
    if re.fullmatch(r'[가-힣]+', token):
        for p in PARTICLES:
            if token.endswith(p) and len(token) - len(p) >= 2:
                return token[:-len(p)]
    return token


def topic_terms(text):
    """Topic words of a question, in order, without duplicates. / 질문의 주제어(순서 유지, 중복 제거)."""
    out = []
    for token in re.findall(r'[A-Za-z][A-Za-z0-9_./-]*|[0-9]+[A-Za-z_]+[A-Za-z0-9_]*|[가-힣]{2,}', text):
        token = _strip_particle(token)
        key = token.lower()
        if key in NOT_TOPIC or token in NOT_TOPIC or any(t.lower() == key for t in out):
            continue
        out.append(token)
    return out


def is_followup(question):
    """True when the question refers back or has at most one topic word. / 앞을 가리키거나 주제어가 1개 이하."""
    q = question.strip()
    return q.startswith(OPENERS) or len(topic_terms(q)) <= 1


def contextual_query(question, previous=None):
    """(retrieval query, used previous?) for a question and the previous question. / 검색 질의와 이전 질문 사용 여부."""
    question = question.strip()
    if not previous or not previous.strip() or not is_followup(question):
        return question, False
    own = {t.lower() for t in topic_terms(question)}
    carried = [t for t in topic_terms(previous) if t.lower() not in own][:MAX_TOPIC_TERMS]
    if not carried:
        return question, False
    return ' '.join(carried) + ' ' + question, True
