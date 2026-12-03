"""Read-only semantic map API (prd/semantic-map-memory.md S2). / 의미 지도 조회 API(읽기 전용).

GET /api/places               -> named places on the saved map
GET /api/places/resolve?q=... -> the place named in a question and a one-sentence answer
Nothing here commands motion. / 로봇을 움직이지 않는다.
"""
from functools import lru_cache

from fastapi import APIRouter, HTTPException, Query

import semantic_map

router = APIRouter(prefix='/api/places')


@lru_cache(maxsize=1)
def current_map():
    return semantic_map.load()


def public(place):
    keys = ('id', 'name', 'aliases', 'type', 'pose', 'description', 'station', 'clearance_m')
    return {k: place.get(k) for k in keys}


@router.get('')
def list_places():
    try:
        data = current_map()
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=503, detail=f'semantic_map_invalid: {str(exc)[:200]}') from None
    return {'map': data['map'], 'places': [public(p) for p in data['places']], 'motion': False}


def answer(question):
    """Place lookup result with a Korean sentence (shared with voice). / 장소 조회 결과와 답 문장."""
    data = current_map()
    found = semantic_map.resolve(question, data)
    if found.get('ambiguous'):
        names = [p['name'] for p in data['places'] if p['id'] in found['ambiguous']]
        return {'place': None, 'ambiguous': found['ambiguous'],
                'answer': f'여러 장소가 들어 있습니다: {", ".join(names)}. 하나만 말씀해 주세요.'}
    if found['place'] is None:
        known = ', '.join(p['name'] for p in data['places'])
        return {'place': None, 'answer': f'등록된 장소에서 찾지 못했습니다. 등록된 장소: {known}.'}
    return {'place': public(found['place']), 'answer': semantic_map.describe(found['place'])}


@router.get('/resolve')
def resolve_place(q: str = Query(min_length=1, max_length=200)):
    try:
        return answer(q)
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=503, detail=f'semantic_map_invalid: {str(exc)[:200]}') from None
