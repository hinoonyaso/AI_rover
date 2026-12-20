#!/usr/bin/env python3
"""Local LLM generated-answer accuracy (checklist 24, plan E decision 4). Two phases so the generator gets the memory:

  retrieve OUT   restore the newest backup into OUT (the live store is never opened), search every question,
                 save OUT/retrieval.json, exit (frees the embedding model)
  generate OUT   for each saved question run Knowledge.answer(..., 'generated') (llama.cpp Qwen3-1.7B, needs 3 GB
                 free: stop the camera service first), append OUT/generated.jsonl (resumable)
  report OUT     print the table

Positive questions: key terms in the generated text (all / recall), a [n] citation that points at the expected
source, and "모른다/근거 부족" answers. Negatives: refused (no evidence -> fixed refusal, no model call).
Run phases under memcap: tools/diagnostics/memcap.sh -- ~/.local/share/jetinspect-ops/venv/bin/python THIS PHASE OUT
한글: 로컬 LLM 생성 답변 정확도. 검색(임베딩 모델 해제 후 종료)과 생성(3 GB 필요, 카메라 서비스를 멈추고 실행)을 나눈다.
"""
import json
from pathlib import Path
import re
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'backend'))
BACKUPS = Path.home() / '.local/share/jetinspect-ops/backups'
SETS = (('knowledge_final_holdout_20261119.json', 14), ('knowledge_independent_20261119.json', 10))
UNKNOWN = ('모른', '모릅', '부족', '찾지 못', '알 수 없', '확인할 수 없')


def cases():
    out = []
    for name, count in SETS:
        for case in json.loads((HERE / name).read_text())[:count]:
            out.append({'q': case['q'], 'source': case['source'], 'terms': case['terms'], 'set': name})
    for case in json.loads((HERE / 'knowledge_cases.json').read_text()):
        if not case['sources']:
            out.append({'q': case['q'], 'source': None, 'terms': None, 'set': 'knowledge_cases.json'})
    return out


def score(case, results, answer):
    """Row of the accuracy table for one generated answer. / 생성 답변 하나의 채점."""
    row = {'q': case['q'], 'set': case['set'], 'positive': case['source'] is not None,
           'retrieved': [r['source'] for r in results[:3]]}
    if not row['positive']:
        row['refused'] = not results
        return row
    low = answer.lower()
    found = [t for t in case['terms'] if t.lower() in low]
    evidence = '\n'.join(r['text'] for r in results[:3]).lower()
    cited = {int(n) for n in re.findall(r'\[(\d)\]', answer)}
    row.update({'source_in_top3': case['source'] in row['retrieved'],
                'evidence_terms_all': all(t.lower() in evidence for t in case['terms']),
                'terms_found': len(found), 'terms_total': len(case['terms']), 'terms_all': len(found) == len(case['terms']),
                'cites_expected': any(0 < n <= len(row['retrieved']) and row['retrieved'][n - 1] == case['source']
                                      for n in cited),
                'cited_any': bool(cited), 'says_unknown': any(w in answer for w in UNKNOWN)})
    return row


def retrieve(out):
    from knowledge import Knowledge
    from knowledge_archive import restore_index
    backup = sorted(BACKUPS.glob('knowledge-*.json'))[-1]
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    restore_index(backup, out / 'restored')
    store = Knowledge(out / 'restored')
    rows = [{**case, 'results': store.search(case['q'])} for case in cases()]
    (out / 'retrieval.json').write_text(json.dumps({'backup': backup.name, 'rows': rows}, ensure_ascii=False))
    print(f'retrieved {len(rows)} questions from {backup.name}')


def generate(out):
    import psutil
    from knowledge import Knowledge
    rows = json.loads((out / 'retrieval.json').read_text())['rows']
    path = out / 'generated.jsonl'
    done = {json.loads(line)['q'] for line in path.read_text().splitlines()} if path.exists() else set()
    answerer = Knowledge.__new__(Knowledge)      # no vector store, no embedder / 저장소·임베딩 없이
    for case in rows:
        if case['q'] in done:
            continue
        free = psutil.virtual_memory().available
        start = time.monotonic()
        try:
            answer, error = answerer.answer(case['q'], case['results'], 'generated'), None
        except Exception as exc:   # memory guard, timeout, llama failure / 메모리 부족·시간 초과 등
            answer, error = '', str(exc)[:200]
        row = {**score(case, case['results'], answer), 'answer': answer, 'error': error,
               'latency_s': round(time.monotonic() - start, 1), 'available_gb': round(free / 1024 ** 3, 2)}
        with path.open('a') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
        print(f"{row['latency_s']:6.1f}s {'ERR ' + error if error else ''} {case['q'][:40]}", flush=True)


def report(out):
    rows = [json.loads(line) for line in (out / 'generated.jsonl').read_text().splitlines()]
    pos = [r for r in rows if r['positive'] and not r['error']]
    neg = [r for r in rows if not r['positive']]
    lat = sorted(r['latency_s'] for r in pos if r['latency_s'] > 1)
    table = {
        'positives': len(pos), 'errors': sum(1 for r in rows if r['error']),
        'source_in_top3': sum(r['source_in_top3'] for r in pos),
        'evidence_terms_all': sum(r['evidence_terms_all'] for r in pos),
        'generated_terms_all': sum(r['terms_all'] for r in pos),
        'generated_terms_all_when_evidence_has_them': f"{sum(r['terms_all'] for r in pos if r['evidence_terms_all'])}"
                                                      f"/{sum(r['evidence_terms_all'] for r in pos)}",
        'term_recall': round(sum(r['terms_found'] for r in pos) / max(1, sum(r['terms_total'] for r in pos)), 3),
        'cites_expected_source': sum(r['cites_expected'] for r in pos), 'cited_any': sum(r['cited_any'] for r in pos),
        'says_unknown': sum(r['says_unknown'] for r in pos),
        'negatives': len(neg), 'negatives_refused': sum(r['refused'] for r in neg),
        'latency_median_s': lat[len(lat) // 2] if lat else None, 'latency_max_s': lat[-1] if lat else None,
        'min_available_gb': min(r['available_gb'] for r in rows)}
    print(json.dumps(table, ensure_ascii=False, indent=1))
    (out / 'report.json').write_text(json.dumps(table, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    phase, target = sys.argv[1], Path(sys.argv[2])
    {'retrieve': retrieve, 'generate': generate, 'report': report}[phase](target)
