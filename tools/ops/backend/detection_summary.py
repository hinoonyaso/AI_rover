"""Detection message summaries for the ops monitor (prd/ops-data-completion.md P5). No ROS, no DB.

한글: 검출 메시지를 라벨별 개수·최고 점수로 요약한다. ROS·DB 의존 없음(ros_monitor가 시스템 python3로 돈다).
"""
import math


def summarize(pairs):
    """[(label, score), ...] of one message -> {label: [count, max_score]}. / 한 메시지의 검출 요약."""
    out = {}
    for label, score in pairs:
        label = str(label)[:64]
        if not label:
            continue
        count, best = out.get(label, (0, 0.0))
        out[label] = [count + 1, max(best, float(score))]
    return out


def fresh_detections(latest, now, max_age_s=3.0):
    """latest = {source: (received_time, summary)} -> {source: summary} of recent messages only. / 최근 것만."""
    return {source: summary for source, (stamp, summary) in latest.items() if 0 <= now - stamp < max_age_s}


def validated(value):
    """Keep only well-formed {source: {label: [count >= 0, finite score]}} from the status file. / 형식 검증."""
    out = {}
    if not isinstance(value, dict):
        return out
    for source, labels in value.items():
        if not isinstance(source, str) or not isinstance(labels, dict):
            continue
        good = {}
        for label, pair in labels.items():
            if (isinstance(label, str) and isinstance(pair, list) and len(pair) == 2 and isinstance(pair[0], int)
                    and not isinstance(pair[0], bool) and pair[0] >= 0 and isinstance(pair[1], (int, float))
                    and math.isfinite(pair[1])):
                good[label[:64]] = [pair[0], float(pair[1])]
        out[source[:32]] = good
    return out
