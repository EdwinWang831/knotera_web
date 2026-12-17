"""Read-only live-book evaluation; provider calls are explicit, ask history is untouched.
Example: PYTHONPATH=. python tools/eval_book_qa.py --data-root .classroom-data \
  --out /tmp/book-qa-eval --existing-provider
Review each output answer against the fixture rubric; automatic checks do not prove math correctness.
"""
import argparse
import asyncio
import json
import os
import re
import sqlite3
import time
from pathlib import Path

from dotenv import load_dotenv
from fastapi import HTTPException


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-root', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--cases', type=Path, default=Path(__file__).resolve().parents[1]/'tests/fixtures/book_qa_eval.json')
    parser.add_argument('--env-file', type=Path)
    parser.add_argument('--existing-provider', action='store_true')
    parser.add_argument('--workflow', action='store_true', help='Evaluate deployed grounding/routing/review/task pipeline in a scratch database')
    parser.add_argument('--limit', type=int, default=0)
    args = parser.parse_args()
    if args.env_file:
        load_dotenv(args.env_file, override=False)
    asyncio.run(run_workflow(args) if args.workflow else run(args))


async def run(args):
    from classroom.book_qa import BookHarness, SYSTEM, check_citations, parse_answer, normalized
    from classroom.providers import Spark
    from classroom.store import Store
    args.out.mkdir(parents=True, exist_ok=True, mode=0o700)
    work = args.out/'scratch'; work.mkdir(exist_ok=True, mode=0o700)
    (work/'documents').mkdir(exist_ok=True)
    store, spark = Store(work), Spark()
    if args.existing_provider:
        spark.managed = False
    harness, done, reports = BookHarness(store), {}, []
    source = sqlite3.connect(f'file:{args.data_root.resolve()}/classroom.sqlite3?mode=ro', uri=True)
    source.row_factory = sqlite3.Row
    try:
        for case in json.loads(args.cases.read_text()):
            row = source.execute('SELECT * FROM documents WHERE id=?', (case['document_id'],)).fetchone()
            if not row:
                raise ValueError('Missing evaluation document: '+case['document_id'])
            document = dict(row); document['pages'] = json.loads(document['pages'])
            if not Path(document['path']).is_absolute():
                document['path'] = str(args.data_root.resolve()/document['path'])
            if case['variant'] == 'retypeset':
                path = args.data_root.resolve()/'documents'/(document['id']+'.retypeset.pdf')
                target = work/'documents'/path.name
                if not target.exists(): target.symlink_to(path)
            parent = done.get(case.get('parent'))
            history = [{'q': parent['question'], 'a': parent['answer']}] if parent else []
            start = time.monotonic()
            report = {'id': case['id'], 'question': case['question'], 'rubric': case['review']}
            try:
                sources, grounding = await harness.evidence(document, case['variant'], case['page'], case.get('rect'), case['question'], history)
                checks = {'selection_terms_present': all(t.casefold() in normalized(grounding['selected_text']).casefold() for t in case.get('selection_terms', [])),
                          'exact_edition': all(s['variant'] == case['variant'] for s in sources),
                          'blank_selection_rejected': not case.get('expect_unreadable', False)}
                context = {'document': document['name'], 'edition': case['variant'], 'page': case['page'],
                           'selected_source': 'selection' if case.get('rect') else None, 'sources': sources,
                           'selection_warning': grounding['warnings'], 'history': history, 'history_omitted': 0, 'question': case['question']}
                raw = await spark.analyze(SYSTEM, context)
                result = parse_answer(raw)
                cites, rejected = check_citations(result.get('cites', []), sources)
                checks['all_generated_cites_match'] = not rejected
                report.update(answer=result['answer'], cites=cites, rejected_cites=rejected, grounding=grounding, context=context, checks=checks)
                done[case['id']] = report
            except HTTPException as exc:
                report.update(error=exc.detail, checks={'blank_selection_rejected': bool(case.get('expect_unreadable')) and exc.status_code == 422})
            report['elapsed_seconds'] = round(time.monotonic()-start, 2)
            path = args.out/(case['id']+'.json'); path.write_text(json.dumps(report, ensure_ascii=False, indent=2)); path.chmod(0o600)
            reports.append({k: report[k] for k in ('id', 'checks', 'elapsed_seconds')})
            print(json.dumps(reports[-1], ensure_ascii=False), flush=True)
        (args.out/'summary.json').write_text(json.dumps(reports, ensure_ascii=False, indent=2))
    finally:
        source.close()
        if spark.proc:
            spark.proc.terminate()
    if not all(all(r['checks'].values()) for r in reports):
        raise SystemExit('An evaluation check failed; inspect the artifacts before deployment.')


async def run_workflow(args):
    import httpx
    args.out.mkdir(parents=True, exist_ok=True, mode=0o700)
    work = args.out/'workflow-data'
    # Set before importing app: evaluation writes only this isolated database.
    os.environ.update(CLASSROOM_DATA_DIR=str(work), CLASSROOM_TAILSCALE_LOGIN='', CLASSROOM_ALLOWED_HOSTS='')
    from classroom import api
    if args.existing_provider: api.memory_runtime.spark.managed = False
    cases = json.loads(args.cases.read_text())
    if args.limit: cases = cases[:args.limit]
    with sqlite3.connect(f'file:{args.data_root.resolve()}/classroom.sqlite3?mode=ro', uri=True) as source:
        source.row_factory = sqlite3.Row
        for doc_id in {c['document_id'] for c in cases}:
            row = source.execute('SELECT * FROM documents WHERE id=?',(doc_id,)).fetchone()
            if not row: raise ValueError('Missing document '+doc_id)
            path = Path(row['path']); path = path if path.is_absolute() else args.data_root.resolve()/path
            api.store.execute('INSERT OR REPLACE INTO documents VALUES(?,?,?,?)',(doc_id,row['name'],str(path),row['pages']))
            target = work/'documents'/(doc_id+'.retypeset.pdf'); target.parent.mkdir(parents=True,exist_ok=True)
            if not target.exists(): target.symlink_to(args.data_root.resolve()/'documents'/target.name)
    reports, parents = [], {}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app),base_url='http://testserver') as client:
        for case in cases:
            payload = {'doc_id':case['document_id'], 'rt_page' if case['variant']=='retypeset' else 'page':case['page'],
                       'question':case['question'], 'rect':case.get('rect'), 'parent_ask_id':parents.get(case.get('parent')), 'inherit_selection':case.get('inherit_selection',False)}
            started=time.monotonic()
            response=await client.post('/api/memory/ask',json=payload)
            report={'id':case['id'],'rubric':case['review'],'seconds':round(time.monotonic()-started,2),'http_status':response.status_code}
            body=response.json();report['result']=body
            if response.status_code==200: parents[case['id']]=body['id']
            from classroom.book_qa import normalized
            grounding=body.get('grounding',{});cites=body.get('cites',[])
            if case.get('expect_unreadable'):
                checks={'blank_selection_rejected':response.status_code==422}
            else:
                selected=grounding.get('selected_text','')
                checks={'completed':response.status_code==200,
                    'answered_instead_of_false_clarification':body.get('routing',{}).get('actual_model')!='clarification',
                    'edition_consistent':all(c.get('variant')==case['variant'] for c in cites),
                    'citations_present':bool(cites) if case.get('require_citation') else True,
                    'citations_matched':all(c.get('verified') for c in cites),
                    'selection_read':bool(selected.strip()) if case.get('rect') or case.get('inherit_selection') else True,
                    'selection_terms_present':all(normalized(t).casefold() in normalized(selected).casefold() for t in case.get('selection_terms',[])),
                    'selection_excludes_neighbor_exercises':all(normalized(t).casefold() not in normalized(selected).casefold() for t in case.get('selection_excludes',[])),
                    'required_answer_content':all(re.search(pattern,body.get('answer',''),re.I) is not None for pattern in case.get('answer_patterns',[])),
                    'followup_keeps_parent':body.get('parent_ask_id')==parents.get(case.get('parent')) if case.get('parent') else True}
                saved=api.store.one('SELECT context FROM ask_runs WHERE ask_id=?',(body.get('id'),))
                context=json.loads(saved['context']) if saved else {}
                report['context']=context
                checks['sources_match_edition']=bool(context.get('sources')) and all(x.get('variant')==case['variant'] for x in context['sources'])
            report['checks']=checks
            path=args.out/(case['id']+'.json');path.write_text(json.dumps(report,ensure_ascii=False,indent=2));path.chmod(0o600)
            reports.append({k:report[k] for k in ('id','seconds','http_status','checks')})
            print(json.dumps(reports[-1],ensure_ascii=False),flush=True)
    (args.out/'summary.json').write_text(json.dumps(reports,ensure_ascii=False,indent=2))
    if not all(all(r['checks'].values()) for r in reports):raise SystemExit('Evaluation failed; inspect reports')


if __name__ == '__main__':
    main()
