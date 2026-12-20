#!/usr/bin/env python3
"""Follow-up question retrieval check (checklist 24, plan E) on a restored backup; the live store is never opened.

For each pair (previous question, follow-up) it searches the follow-up alone and with the previous question's
context (knowledge_followup.contextual_query) and counts source hits in the top 5. Control pairs are full new
questions: the context must not be used and the hit must not be lost.
Run under memcap: tools/diagnostics/memcap.sh -- ~/.local/share/jetinspect-ops/venv/bin/python evaluate_followup.py OUT
한글: 최신 백업을 임시 경로에 복원해, 후속 질문 단독 검색과 이전 질문 문맥 검색의 상위 5개 출처 적중을 비교한다.
대조 사례(새 질문)는 문맥을 쓰지 않아야 하고 적중을 잃지 않아야 한다.
"""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'backend'))
from knowledge import Knowledge  # noqa: E402
from knowledge_archive import restore_index  # noqa: E402
from knowledge_followup import contextual_query  # noqa: E402

BACKUPS = Path.home() / '.local/share/jetinspect-ops/backups'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('workdir', type=Path, help='new scratch directory (must not exist)')
    parser.add_argument('--backup', type=Path, default=None)
    args = parser.parse_args()
    backup = args.backup or sorted(BACKUPS.glob('knowledge-*.json'))[-1]
    args.workdir.mkdir(mode=0o700, parents=True, exist_ok=False)
    restore_index(backup, args.workdir / 'restored')
    store = Knowledge(args.workdir / 'restored')
    cases = json.loads((HERE / 'knowledge_followup_20261220.json').read_text())
    rows = []
    for case in cases:
        alone = [r['source'] for r in store.search(case['q'])]
        query, used = contextual_query(case['q'], case['prev'])
        context = [r['source'] for r in store.search(query)]
        want = set(case['sources'])
        rows.append({'prev': case['prev'], 'q': case['q'], 'query_used': query, 'followup': used,
                     'control': bool(case.get('control')), 'alone_hit': bool(want & set(alone)),
                     'context_hit': bool(want & set(context)), 'alone': alone, 'context': context})
    follow = [r for r in rows if not r['control']]
    control = [r for r in rows if r['control']]
    summary = {'backup': backup.name, 'followups': len(follow),
               'alone_hits': sum(r['alone_hit'] for r in follow), 'context_hits': sum(r['context_hit'] for r in follow),
               'detected_followups': sum(r['followup'] for r in follow),
               'controls': len(control), 'control_context_used': sum(r['followup'] for r in control),
               'control_hits': sum(r['context_hit'] for r in control)}
    (args.workdir / 'followup_eval.json').write_text(json.dumps({'summary': summary, 'cases': rows}, ensure_ascii=False,
                                                                indent=1))
    print(json.dumps(summary, ensure_ascii=False))
    for r in rows:
        print(('C ' if r['control'] else '  ') + ('O' if r['alone_hit'] else 'x') + ('O' if r['context_hit'] else 'x'),
              r['q'], '=>', r['query_used'] if r['followup'] else '(no context)')


if __name__ == '__main__':
    main()
