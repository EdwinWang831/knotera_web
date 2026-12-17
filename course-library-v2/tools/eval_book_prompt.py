"""Synthetic prompt evaluation against an explicitly selected OpenAI-compatible model.

No library database, routing, OCR, or NotebookLM account is used. Automatic checks
cover JSON and quotation links only; the fixture's review criteria need a person.
"""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

import httpx
from dotenv import load_dotenv

from classroom.book_qa import SYSTEM, check_citations, parse_answer
from classroom import layout
from classroom.providers import ProviderError

APP = Path(__file__).resolve().parents[1]


def baseline_system(ref):
    source = subprocess.check_output(
        ['git', 'show', f'{ref}:course-library-v2/classroom/book_qa.py'],
        cwd=APP, text=True,
    )
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == 'SYSTEM' for target in node.targets
        ):
            return ast.literal_eval(node.value)
    raise ValueError('Baseline has no literal SYSTEM prompt')


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    path.chmod(0o600)


def context(case):
    sources = [dict(id=s['id'], text=s['text'], page=s['page'], variant='original',
                    rect={'x': .1, 'y': .1, 'w': .8, 'h': .2}, extraction='synthetic')
               for s in case['sources']]
    return dict(document='合成提示词评测资料', edition='original', page=1,
                selected_source=case.get('selected_source'), sources=sources,
                selection_warning=case.get('selection_warning', []),
                history=case.get('history', []), history_omitted=case.get('history_omitted', 0),
                discussion_state_unverified={}, student_beliefs_unverified=[],
                question=case['question'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cases', type=Path, default=APP / 'tests/fixtures/book_prompt_eval.json')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--base-url', required=True, help='OpenAI-compatible API root, including /v1')
    parser.add_argument('--model', required=True)
    parser.add_argument('--api-key-env', default='BOOK_PROMPT_API_KEY')
    parser.add_argument('--env-file', type=Path)
    parser.add_argument('--baseline-ref', help='Local Git ref; compare its SYSTEM with the current prompt')
    parser.add_argument('--limit', type=int, default=0, help='0 runs all cases')
    parser.add_argument('--preview', action='store_true', help='Write payloads without any network calls')
    args = parser.parse_args()
    if args.limit < 0:
        parser.error('--limit must be nonnegative')
    if args.env_file:
        load_dotenv(args.env_file, override=False)
    cases = json.loads(args.cases.read_text(encoding='utf-8'))
    if args.limit:
        cases = cases[:args.limit]
    prompts = [('candidate', SYSTEM)]
    if args.baseline_ref:
        prompts.insert(0, ('baseline', baseline_system(args.baseline_ref)))
    # A shared layout setting and identical contexts keep the prompt comparison scoped.
    prompts = [(name, layout.system(system, 'local')) for name, system in prompts]
    args.out.mkdir(parents=True, exist_ok=True, mode=0o700)
    summary = dict(model=args.model, preview=args.preview, layout_mode=layout.mode(),
                   prompt_hashes={name: hashlib.sha256(system.encode()).hexdigest()
                                  for name, system in prompts}, results=[])
    headers = {}
    key = os.getenv(args.api_key_env, '')
    if key:
        headers['Authorization'] = 'Bearer ' + key
    with httpx.Client(timeout=httpx.Timeout(180, connect=15), trust_env=False) as client:
        for case in cases:
            value = context(case)
            for name, system in prompts:
                payload = dict(model=args.model, messages=[
                    dict(role='system', content=system),
                    dict(role='user', content=json.dumps(value, ensure_ascii=False)),
                ], temperature=.1, max_tokens=4096, stream=False,
                    response_format={'type': 'json_object'})
                report = dict(case=case['id'], prompt=name, review=case['review'])
                started = time.monotonic()
                if args.preview:
                    report.update(status='preview', payload=payload)
                else:
                    try:
                        response = client.post(args.base_url.rstrip('/') + '/chat/completions',
                                               headers=headers, json=payload)
                        response.raise_for_status()
                        reply = response.json()
                        choice = reply['choices'][0]
                        report.update(actual_model=reply.get('model'),
                                      finish_reason=choice.get('finish_reason'), usage=reply.get('usage'))
                        if choice.get('finish_reason') == 'length':
                            raise ValueError('Model output reached the token limit')
                        answer = parse_answer(choice['message']['content'])
                        kept, rejected = check_citations(answer.get('cites', []), value['sources'])
                        parsed_layout = layout.summary(answer['answer'], kept)
                        report.update(status='ok', answer=answer, verified_cites=kept,
                                      rejected_cites=rejected, layout=parsed_layout,
                                      requires_manual_review=True)
                    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError,
                            ProviderError) as exc:
                        # Do not serialize request headers or a provider's raw error response.
                        report.update(status='failed', error_type=type(exc).__name__)
                report['seconds'] = round(time.monotonic() - started, 3)
                save(args.out / f"{case['id']}-{name}.json", report)
                summary['results'].append({k: report[k] for k in ('case', 'prompt', 'status', 'seconds')})
                print(case['id'], name, report['status'], flush=True)
    save(args.out / 'summary.json', summary)
    return int(any(r['status'] == 'failed' for r in summary['results']))


if __name__ == '__main__':
    raise SystemExit(main())
