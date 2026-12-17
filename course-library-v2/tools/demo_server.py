"""The judges' demo on this computer: the demo worker (classroom/demo.py) on a fresh data directory, behind a stand-in
for the account gateway's demo cookie.

    python tools/demo_server.py --data /tmp/knotera-demo --port 8796            then open http://127.0.0.1:8796/
    python tools/demo_server.py --data /tmp/knotera-demo --port 8796 --real     with the model keys in the environment

Without --real the models are simulated and make no external calls: an answer says what it was told about the reader
(小林's sticking point, a 疑问 not yet understood) and quotes the passage it was asked about; a question with 画 in it
gets a picture of the ε band; one with 证明 is judged hard and reviewed. With --real, the keys and budgets come from
the environment, as on the server (docs/DEMO.md).

The gateway gives each browser a cookie and the worker an opaque visitor id derived from it (X-Knotera-Visitor); here a
plain cookie on 127.0.0.1 plays that part. Each run deletes --data and seeds it again (tools/demo_seed.py).
"""
import argparse
import asyncio
import json
import os
import secrets
import subprocess
import sys
from http.cookies import SimpleCookie
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('--data', required=True)
parser.add_argument('--port', type=int, default=8796)
parser.add_argument('--real', action='store_true', help='use the models configured in the environment')
args = parser.parse_args()
data = Path(args.data).resolve()
subprocess.run([sys.executable, str(APP / 'tools' / 'demo_seed.py'), '--data', str(data), '--replace'], check=True,
               stdout=subprocess.DEVNULL)
os.environ.update(CLASSROOM_DATA_DIR=str(data), CLASSROOM_TAILSCALE_LOGIN='', CLASSROOM_ALLOWED_HOSTS='',
                  CLASSROOM_TICNOTE_ENABLED='0', CLASSROOM_REQUIRE_KNOWN_DOCUMENTS='1', DISCOVER_AUTO='0', DISCOVER_WEB_SEARCH='0')
if not args.real:
    os.environ.update(CLASSROOM_LLM_URL='http://127.0.0.1:1', CLASSROOM_ASR_URL='http://127.0.0.1:1', BOOK_EMBEDDING='0')
sys.path.insert(0, str(APP))

import uvicorn
from classroom import api, demo, routing, visualize

PICTURE = r"""标题：上极限的 ε 带
说明：拖动 $\varepsilon$：带子里始终有无穷多项，带子上方过了 $N$ 就一项也没有。
```js
const eps = K.slider('$\\varepsilon$', {min: 0.05, max: 0.8, value: 0.4, step: 0.01, digits: 2});
const a = n => (-1) ** n * (1 + 1 / n), H = 1;
const N = () => Math.ceil(1 / eps.value);
K.plane({x: [0, 41], y: [-2.2, 2.2], xlabel: '$n$'}, p => {
  p.hband(H - eps.value, H + eps.value, {color: 'accent', opacity: .16});
  p.hline(H, {color: 'accent', label: '$H = 1$'});
  p.vline(N() + 0.5, {color: 'green', dash: true, label: `$N = ${N()}$`});
  for (let n = 1; n <= 40; n++) p.point(n, a(n), {r: 3, color: a(n) > H + eps.value ? 'red' : Math.abs(a(n) - H) < eps.value ? 'green' : 'muted'});
});
K.note(() => `$\\varepsilon = ${K.fmt(eps.value, 2)}$：带子上方只有前 ${N() - 1} 项里的几项，带子里的项永远有。`);
```"""


def simulated(context):
    """An answer that shows what reached the model: the reader's own record, and the passage asked about."""
    learner = context.get('learner_unverified') or {}
    this = next((q for q in learner.get('open_questions', []) if q.get('this_question')), None)
    still = (this or {}).get('said_not_yet_understood', 0)
    if still:
        opening = f'（模拟回答）你在这个疑问上说过 {still} 次还没懂，这次不推符号，换成具体数列 $(-1)^n$ 来数项。'
    elif learner.get('beliefs'):
        opening = '（模拟回答）你之前卡在上极限的 ε 刻画，这次从你已经会的定义接上。'
    else:
        opening = '（模拟回答）'
    source = next((s for s in context['sources'] if len(s.get('text', '').strip()) >= 8), None)
    quote = source['text'].strip().split('\n')[0][:18] if source else ''
    answer = opening + '\n\n取 $\\varepsilon=\\tfrac12$：带子 $(\\tfrac12,\\tfrac32)$ 里有无穷多项，带子上方一项也没有' + (' [[1]]' if quote else '') + '。'
    if learner.get('understood'):
        answer += f'\n\n你已经弄懂了 {len(learner["understood"])} 处，比如反证的那一步，可以对照着看。'
    return json.dumps({'answer': answer, 'cites': [{'source_id': source['id'], 'quote': quote}] if quote else []}, ensure_ascii=False)


async def stream(system, context):
    reply = simulated(context)
    await asyncio.sleep(0.6)
    for i in range(0, len(reply), 12):
        await asyncio.sleep(0.05)
        yield reply[i:i + 12]


async def analyze(system, context):
    return json.dumps({'queries': []}) if '检索词' in system else simulated(context)


_decide = routing.AskRouter.decide


async def decide(self, context, mode='auto'):
    route = await _decide(self, context, mode)
    route['visualize'] = 0.9 if '画' in context['question'] else 0.1
    route['picture_writer'] = 'local'
    if '证明' in context['question']:
        route['difficulty'] = 'hard'
    return route


async def review(self, context, answer, image=None):
    await asyncio.sleep(3)
    return {'status': 'accept', 'issues': []}


async def picture_wanted(self, context):
    return 0.9 if '画' in context['question'] else 0.1


async def write_picture(router, system, state, trace):
    await asyncio.sleep(1.2)
    return PICTURE


if not args.real:
    api.memory_runtime.spark.analyze_stream = stream
    api.memory_runtime.spark.analyze = analyze
    routing.AskRouter.decide = decide
    routing.AskRouter.picture_wanted = picture_wanted
    routing.AskRouter.review = review
    visualize.configured = lambda: True
    visualize.model = visualize.local_model = write_picture

COOKIE = 'knotera_demo'


def gateway(inner):
    """The account gateway's part: a cookie per browser, and the worker told only the visitor it stands for."""
    async def app(scope, receive, send):
        if scope['type'] != 'http':
            return await inner(scope, receive, send)
        cookies = SimpleCookie()
        for key, value in scope['headers']:
            if key == b'cookie':
                cookies.load(value.decode('latin-1'))
        token = cookies[COOKIE].value if COOKIE in cookies else None
        fresh = token is None
        if fresh:
            token = secrets.token_hex(16)
        headers = [(k, v) for k, v in scope['headers'] if k not in (b'cookie', b'x-knotera-visitor')]
        scope = dict(scope, headers=headers + [(b'x-knotera-visitor', token.encode())])

        async def remember(message):
            if fresh and message['type'] == 'http.response.start':
                message['headers'] = list(message['headers']) + [
                    (b'set-cookie', f'{COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000'.encode())]
            await send(message)
        await inner(scope, receive, remember)
    return app


print(f'Demo: http://127.0.0.1:{args.port}/', flush=True)
uvicorn.run(gateway(demo.app), host='127.0.0.1', port=args.port, log_level='warning', access_log=False)
