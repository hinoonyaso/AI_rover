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


MAX_BOXES = 30


def boxes(items):
    """[(label, score, cx, cy, w, h), ...] in image pixels -> bounded box dicts. / 영상 픽셀 상자 목록(최대 30개)."""
    out = []
    for label, score, cx, cy, w, h in items:
        values = (float(score), float(cx), float(cy), float(w), float(h))
        if not str(label) or not all(math.isfinite(v) for v in values) or values[3] <= 0 or values[4] <= 0:
            continue
        out.append({'label': str(label)[:64], 'score': round(values[0], 3), 'x': round(values[1] - values[3] / 2, 1),
                    'y': round(values[2] - values[4] / 2, 1), 'w': round(values[3], 1), 'h': round(values[4], 1)})
    out.sort(key=lambda b: -b['score'])
    return out[:MAX_BOXES]


def validated_boxes(value, now, max_age_s=3.0):
    """Fresh, well-formed {received_at, width, height, boxes} from the status file, else None. / 형식·신선도 검증."""
    try:
        stamp, width, height = float(value['received_at']), int(value['width']), int(value['height'])
        if not (0 <= now - stamp < max_age_s and 0 < width <= 8192 and 0 < height <= 8192):
            return None
        good = []
        for b in value['boxes'][:MAX_BOXES]:
            try:
                nums = [float(b[k]) for k in ('score', 'x', 'y', 'w', 'h')]
            except (KeyError, TypeError, ValueError):
                continue   # skip only the bad box / 잘못된 상자만 건너뛴다
            if isinstance(b['label'], str) and all(math.isfinite(v) for v in nums) and nums[3] > 0 and nums[4] > 0:
                good.append({'label': b['label'][:64], 'score': nums[0], 'x': nums[1], 'y': nums[2], 'w': nums[3],
                             'h': nums[4]})
        return {'received_at': stamp, 'width': width, 'height': height, 'boxes': good}
    except (KeyError, TypeError, ValueError, IndexError):
        return None
