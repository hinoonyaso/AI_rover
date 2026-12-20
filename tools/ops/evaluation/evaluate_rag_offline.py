#!/usr/bin/env python3
"""Offline RAG evaluation on a restored backup (prd/ops-data-completion.md P7-P9). No login, no live store.

The live Qdrant store is local-mode (one process only), so this never opens it: it restores the newest
`knowledge-*.json` backup into a scratch directory (P9), copies the live directory read-only for comparison,
then runs the fixed question sets through Knowledge.search/answer (default "evidence" answer mode):
  P7 answer accuracy: all key terms in the answer text, cited source matches, unrelated questions refused
  P8 ranking: hit@1/3/5, MRR, share of questions whose answer source is in the top 5 but not at rank 1
  P9 restore check: restored and live-copy results identical for every question
Run under memcap: tools/diagnostics/memcap.sh -- ~/.local/share/jetinspect-ops/venv/bin/python evaluate_rag_offline.py OUT
한글: 운영 색인을 열지 않고 최신 백업을 임시 경로에 복원해 답변 정확도·검색 순위·복원 일치를 잰다.
"""
import argparse
import json
from pathlib import Path
import shutil
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'backend'))
from knowledge import Knowledge, STORE  # noqa: E402
from knowledge_archive import restore_index  # noqa: E402

BACKUPS = Path.home() / '.local/share/jetinspect-ops/backups'
TERM_SETS = ('knowledge_passage_cases.json', 'knowledge_final_holdout_20261119.json', 'knowledge_independent_20261119.json',
             'knowledge_additional_holdout_20261119.json', 'knowledge_final_diverse_20261119.json',
             'knowledge_validation_20261119.json', 'knowledge_extended_20261119.json', 'knowledge_open_vocab_20261119.json',
             'knowledge_postguard_20261119.json', 'knowledge_holdout_cases.json')


def load_cases():
    """Unify the sets: {q, sources[], terms[] | None, set}. Duplicate questions keep the first. / 질문 세트 통합."""
    out, seen = [], set()
    for name in ('knowledge_cases.json',) + TERM_SETS:
        path = HERE / name
        if not path.exists():
            continue
        for case in json.loads(path.read_text()):
            if not isinstance(case, dict) or 'q' not in case or case['q'] in seen:
                continue
            sources = case.get('sources', [case['source']] if case.get('source') else [])
            out.append({'q': case['q'], 'sources': list(sources), 'terms': case.get('terms'), 'set': name})
            seen.add(case['q'])
    return out


def rank_of(results, sources):
    return next((i + 1 for i, r in enumerate(results) if r['source'] in sources), None)


def evaluate(knowledge, cases):
    rows = []
    for case in cases:
        t = time.monotonic()
        results = knowledge.search(case['q'])
        answer = knowledge.answer(case['q'], results)
        row = {'q': case['q'], 'set': case['set'], 'expected': case['sources'], 'found': [r['source'] for r in results],
               'rank': rank_of(results, case['sources']) if case['sources'] else None,
               'latency_ms': round((time.monotonic() - t) * 1000),
               'fingerprint': [(r['source'], r['text']) for r in results]}
        if case['terms']:
            low = answer.lower()
            row['terms_found'] = [term for term in case['terms'] if term.lower() in low]
            row['terms_total'] = len(case['terms'])
            row['terms_all'] = len(row['terms_found']) == len(case['terms'])
            row['cited_source_ok'] = any(r['source'] in case['sources'] for r in results[:3])
        if not case['sources']:
            row['refused'] = not results
        rows.append(row)
    return rows


def summary(rows):
    pos = [r for r in rows if r['expected']]
    ranks = [r['rank'] for r in pos]
    hit = lambda k: sum(1 for x in ranks if x is not None and x <= k)
    termed = [r for r in rows if 'terms_all' in r]
    neg = [r for r in rows if not r['expected']]
    top5_not1 = sum(1 for x in ranks if x is not None and 1 < x <= 5)
    return {'questions': len(rows), 'positives': len(pos), 'hit@1': hit(1), 'hit@3': hit(3), 'hit@5': hit(5),
            'mrr': round(sum(1 / x for x in ranks if x) / len(pos), 3) if pos else None,
            'top5_not_rank1': top5_not1, 'top5_not_rank1_share': round(top5_not1 / len(pos), 3) if pos else None,
            'term_questions': len(termed), 'terms_all': sum(r['terms_all'] for r in termed),
            'term_recall': round(sum(len(r['terms_found']) for r in termed) / max(1, sum(r['terms_total'] for r in termed)), 3),
            'cited_source_ok': sum(r['cited_source_ok'] for r in termed),
            'negatives': len(neg), 'negatives_refused': sum(r['refused'] for r in neg),
            'median_latency_ms': sorted(r['latency_ms'] for r in rows)[len(rows) // 2] if rows else None}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('workdir', type=Path, help='new scratch directory (must not exist)')
    parser.add_argument('--backup', type=Path, default=None)
    args = parser.parse_args()
    backup = args.backup or sorted(BACKUPS.glob('knowledge-*.json'))[-1]
    args.workdir.mkdir(mode=0o700, parents=True, exist_ok=False)
    restored_dir, live_dir = args.workdir / 'restored', args.workdir / 'live_copy'
    restore = restore_index(backup, restored_dir)
    shutil.copytree(STORE, live_dir, ignore=shutil.ignore_patterns('.lock'))
    cases = load_cases()
    restored = Knowledge(restored_dir)
    rows = evaluate(restored, cases)
    live = Knowledge(live_dir, embedder=restored.embedder)
    live_rows = evaluate(live, cases)
    same = sum(a['fingerprint'] == b['fingerprint'] for a, b in zip(rows, live_rows))
    out = {'backup': str(backup), 'restore': restore, 'live_collection': live.active(), 'summary': summary(rows),
           'restore_identical': same, 'restore_compared': len(rows),
           'rows': [{k: v for k, v in r.items() if k != 'fingerprint'} for r in rows]}
    (args.workdir / 'result.json').write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(json.dumps({k: out[k] for k in ('backup', 'restore', 'live_collection', 'summary', 'restore_identical',
                                           'restore_compared')}, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
