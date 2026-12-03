"""Semantic map: named places on the saved map (prd/semantic-map-memory.md S1, checklist 22).

Loads src/jetrover_navigation/config/semantic_map.yaml, fills inspection places from the inspection station
registry (pose by station id), validates everything (types, duplicate names, inside the map, LiDAR-visible
clearance >= 0.40 m on the saved map, tools/nav/goal_clearance.py) and resolves names in Korean questions.
Lookup only - nothing here commands motion.

한글: 저장 지도 위 장소 이름을 읽고 검증하며(종류·중복·지도 안·LiDAR 여유 0.40 m), 질문 속 장소 이름을 찾는다.
조회 전용 — 로봇을 움직이지 않는다.
"""
import math
from pathlib import Path
import re
import sys

import yaml

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / 'src/jetrover_navigation/config/semantic_map.yaml'
STATIONS = ROOT / 'src/jetrover_perception/config/inspection_stations.yaml'
TYPES = ('start', 'inspection', 'aisle', 'waypoint', 'charger')
TYPE_NAMES = {'start': '출발점', 'inspection': '점검 지점', 'aisle': '통로', 'waypoint': '경유지', 'charger': '충전 위치'}


def normalize(text):
    """Lower-case, spaces removed: '압력 게이지는' -> '압력게이지는'. / 소문자·공백 제거."""
    return re.sub(r'\s+', '', str(text)).lower()


def _finite(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def load(path=CONFIG, stations_path=STATIONS, check_clearance=True):
    """Return {'map': ..., 'places': [place, ...]} or raise ValueError listing every problem. / 읽고 검증."""
    data = yaml.safe_load(Path(path).read_text())
    stations = {s['id']: s for s in (yaml.safe_load(Path(stations_path).read_text()) or {}).get('stations', [])}
    errors = []
    if not isinstance(data, dict) or data.get('version') != 1 or not isinstance(data.get('places'), list):
        raise ValueError('semantic map needs version: 1 and a places list')
    places, names = [], {}
    for i, raw in enumerate(data['places']):
        where = f'place[{i}]'
        if not isinstance(raw, dict) or not isinstance(raw.get('id'), str) or not re.fullmatch(r'[a-z0-9_]+', raw['id']):
            errors.append(f'{where}: id must be lower-case letters, digits, _')
            continue
        where = f'place {raw["id"]}'
        place = {'id': raw['id'], 'name': raw.get('name'), 'aliases': list(raw.get('aliases') or []),
                 'type': raw.get('type'), 'description': raw.get('description', ''), 'station': raw.get('station')}
        if place['type'] not in TYPES:
            errors.append(f'{where}: type must be one of {TYPES}')
        if not isinstance(place['name'], str) or not place['name'].strip():
            errors.append(f'{where}: name missing')
            continue
        if place['station'] is not None:
            st = stations.get(place['station'])
            if st is None:
                errors.append(f'{where}: unknown inspection station {place["station"]}')
                continue
            if 'pose' in raw:
                errors.append(f'{where}: give either station or pose, not both (pose comes from the station)')
            place['pose'] = dict(st['robot_pose'])
            place['station_type'] = st['type']
        else:
            place['pose'] = raw.get('pose')
        pose = place['pose']
        if not isinstance(pose, dict) or not all(_finite(pose.get(k)) for k in ('x', 'y', 'yaw')):
            errors.append(f'{where}: pose needs numeric x, y, yaw')
            continue
        for label in [place['name'], *place['aliases']]:
            if not isinstance(label, str) or len(normalize(label)) < 2:
                errors.append(f'{where}: name/alias {label!r} too short')
                continue
            key = normalize(label)
            if key in names and names[key] != place['id']:
                errors.append(f'{where}: name {label!r} already used by {names[key]}')
            names[key] = place['id']
        places.append(place)
    if len({p['id'] for p in places}) != len(places):
        errors.append('duplicate place id')
    map_path = ROOT / data.get('map', '')
    if check_clearance and not errors:
        sys.path.insert(0, str(ROOT / 'tools/nav'))
        from goal_clearance import MapClearance, MIN_CLEARANCE_M
        clearance = MapClearance(map_path)
        meta = yaml.safe_load(map_path.read_text())
        x0, y0 = meta['origin'][:2]
        width = clearance.occupied[:, 0].max() if len(clearance.occupied) else x0
        height = clearance.occupied[:, 1].max() if len(clearance.occupied) else y0
        for place in places:
            x, y = place['pose']['x'], place['pose']['y']
            if not (x0 <= x <= width and y0 <= y <= height):
                errors.append(f'place {place["id"]}: ({x}, {y}) outside the map')
                continue
            ok, value = clearance.check(x, y)
            place['clearance_m'] = round(value, 2)
            if not ok:
                errors.append(f'place {place["id"]}: clearance {value:.2f} m < {MIN_CLEARANCE_M} m to LiDAR-visible obstacles')
    if errors:
        raise ValueError('; '.join(errors))
    return {'map': data.get('map'), 'places': places}


def resolve(question, semantic_map):
    """Place named in a question: {'place': ...} / {'place': None, 'ambiguous': [ids]} / {'place': None}.

    Each place's longest name or alias found in the space-free question counts, so particles ('게이지는',
    '게이지로') need no stripping and '압력 게이지' and '게이지' are the same place. Two different places
    named -> ambiguous (never guess). 한글: 공백을 뺀 질문 속 이름으로 찾는다. 서로 다른 장소가 둘이면 모호.
    """
    q = normalize(question)
    found = {}
    for place in semantic_map['places']:
        hits = [normalize(label) for label in [place['name'], *place['aliases']] if normalize(label) in q]
        if hits:
            found[place['id']] = (max(len(h) for h in hits), place)
    if len(found) > 1:
        return {'place': None, 'ambiguous': sorted(found)}
    return {'place': next(iter(found.values()))[1] if found else None}


def topic(word, with_final='은', without_final='는'):
    """Korean particle choice by the last syllable's final consonant. / 받침에 따라 은/는."""
    last = word.strip()[-1:]
    if '가' <= last <= '힣':
        return word + (with_final if (ord(last) - 0xAC00) % 28 else without_final)
    return word + without_final


def describe(place):
    """One Korean sentence for voice/dashboard. / 음성·화면용 한 문장."""
    p = place['pose']
    kind = TYPE_NAMES.get(place['type'], place['type'])
    head = topic(place['name']) + ('' if kind == place['name'] else f' {kind}이고,')
    return (f'{head} 지도 좌표 x {p["x"]:.2f}, y {p["y"]:.2f} m, '
            f'방향 {math.degrees(p["yaw"]):.0f}°입니다. {place["description"]}'.strip())
