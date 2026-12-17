"""The judges' demo: the demo worker (classroom/demo.py) keeps each visitor apart and tells the answer about the visitor's
own reading; the gateway gives it a cookie per browser and nothing else. Isolated data, simulated models."""
import asyncio
import importlib.util
import json
import os
import re
import secrets
import tempfile
import time
from pathlib import Path

os.environ.setdefault('CLASSROOM_DATA_DIR', tempfile.mkdtemp(prefix='demo-tests-'))
os.environ.setdefault('DISCOVER_WEB_SEARCH', '0')
os.environ.setdefault('CLASSROOM_ASR_URL', 'http://127.0.0.1:1')
os.environ.setdefault('CLASSROOM_LLM_URL', 'http://127.0.0.1:1')
os.environ.setdefault('CLASSROOM_TAILSCALE_LOGIN', '')
os.environ.setdefault('CLASSROOM_ALLOWED_HOSTS', '')
os.environ.setdefault('KNOTERA_GATEWAY_SECRET', 'test-proxy-secret')
os.environ.setdefault('KNOTERA_ACCOUNTS_DIR', '/tmp/knotera-test-import-' + secrets.token_hex(8))
import fitz
import httpx
import pytest
from fastapi.testclient import TestClient
from classroom import api, demo

APP = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('demo_seed', APP / 'tools' / 'demo_seed.py')
demo_seed = importlib.util.module_from_spec(spec); spec.loader.exec_module(demo_seed)
SAMPLE = demo_seed.sample_pdf(fitz)
ONE, TWO = 'a' * 32, 'b' * 32


@pytest.fixture
def judge(monkeypatch):
    """The sample and 小林 seeded afresh; a client per visitor; the model replaced by one that keeps what it was told."""
    with api.store.connect() as c:   # the other tests' library stays; the sample is filed in a subject of its own
        for table in ('demo_asks', 'demo_tasks', 'demo_visitors', 'demo_choices'):
            c.execute('DELETE FROM ' + table)
    config = demo_seed.seed(api, SAMPLE)
    monkeypatch.setenv('BOOK_EMBEDDING', '0')
    monkeypatch.setenv('BOOK_VIZ_ENABLED', '0')
    monkeypatch.setattr(demo, 'CLEANED', {'at': time.time()})
    told = []
    async def stream(system, context):
        told.append(context)
        source = next(s for s in context['sources'] if len(s['text'].strip()) >= 8)
        reply = {'answer': '换个讲法 [[1]]。', 'cites': [{'source_id': source['id'], 'quote': source['text'].strip().split('\n')[0][:12]}]}
        yield json.dumps(reply, ensure_ascii=False)
    monkeypatch.setattr(api.memory_runtime.spark, 'analyze_stream', stream)
    with TestClient(demo.app) as client:
        visitor = lambda id: {'X-Knotera-Visitor': id, 'Origin': 'http://testserver'}
        yield client, config, visitor, told


def sse(response):
    return [json.loads(line[5:]) for line in response.text.split('\n') if line.startswith('data:')]


def ask(client, headers, config, **body):
    events = sse(client.post('/api/memory/ask/stream', headers=headers, json={'doc_id': config['doc_id'], 'page': 1, 'question': '为什么？', **body}))
    assert events[-1]['type'] == 'done', events[-1]
    return events[-1]['result']


def test_the_reader_is_served_as_the_demo_and_nothing_else_is_reachable(judge):
    client, config, visitor, _ = judge
    page = client.get('/', headers=visitor(ONE))
    assert page.status_code == 200 and 'assets/knotera/judge.js' in page.text and 'assets/knotera/paper.css' in page.text
    csp = page.headers['content-security-policy']
    nonce = re.search(r"'nonce-([^']+)'", csp)[1]
    assert "script-src-attr 'none'" in csp and "frame-ancestors 'none'" in csp
    assert all(f'nonce="{nonce}"' in tag for tag in re.findall(r'<script\b[^>]*>', page.text))
    assert nonce not in client.get('/', headers=visitor(ONE)).headers['content-security-policy']
    assert page.text.index('judge.js') < page.text.index('assets/knotera/live.js')   # the flag is set before the reader runs
    assert client.get('/assets/knotera/live.js', headers=visitor(ONE)).headers['cache-control'] == 'public, max-age=300'
    assert client.get('/vendor/katex/katex.min.js').status_code == 200   # scripts need no visitor
    for path in ('/api/library', '/api/library/search?q=a', '/api/discover', '/api/memory/profile', '/api/knots/x',
                 '/course-library-v2/knotera.html', '/api/documents/other/page/1.png', '/api/library/subjects/other/knots'):
        assert client.get(path, headers=visitor(ONE)).status_code == 404, path
    for path in ('/api/documents', '/api/uploads', '/api/library/subjects', '/api/memory/events'):
        assert client.post(path, headers=visitor(ONE), json={}).status_code == 404, path
    assert client.get('/api/demo/learner').status_code == 403                              # no visitor: not from the gateway
    assert client.get('/api/demo/learner', headers={'X-Knotera-Visitor': 'not-hex'}).status_code == 403
    assert client.get('/api/demo/learner', headers=visitor(ONE) | {'Sec-Fetch-Site': 'cross-site'}).status_code == 403
    assert client.get('/api/demo/learner', headers=visitor(ONE) | {'Host': 'evil.example'}).status_code == 403
    assert client.get(f'/api/documents/{config["doc_id"]}/page/1.png', headers=visitor(ONE)).headers['content-type'] == 'image/png'
    assert client.get(f'/api/documents/{config["doc_id"]}/file', headers=visitor(ONE) | {'Range': 'bytes=0-99'}).status_code == 206


def test_every_visitor_starts_as_xiaolin_and_keeps_their_own_reading(judge):
    client, config, visitor, _ = judge
    boot = client.get('/api/studia/bootstrap', headers=visitor(ONE)).json()
    assert [m['material_id'] for m in boot['materials']] == [config['material_id']] and len(boot['subjects']) == 1
    marks = boot['states'][config['doc_id']]['annotations']
    assert [m['id'] for m in marks] == ['k1', 'k2', 'k3', 'k4', 'k6', 'k7']
    k2 = next(m for m in marks if m['id'] == 'k2')
    preset = config['threads'][0]['asks'][0]
    assert k2['still'] == 1 and k2['asks'] == [preset] and next(m for m in marks if m['id'] == 'k3')['resolved']
    assert [a['id'] for a in boot['asks']] == [preset] and boot['asks'][0]['cites'][0]['verified']
    note = {'id': 'mine', 'page': 2, 'type': 'area', 'color': 'yellow', 'rects': [{'x': .1, 'y': .1, 'w': .5, 'h': .05}], 'comment': '我的'}
    state = f'/api/documents/{config["doc_id"]}/reader-state'
    assert client.patch(state, headers=visitor(ONE), json={'ops': [{'op': 'put', 'annotation': note}, {'op': 'delete', 'id': 'k7'},
                                                                   {'op': 'page', 'page': 2}]}).status_code == 200
    mine = client.get(state, headers=visitor(ONE)).json()
    assert mine['page'] == 2 and 'mine' in [m['id'] for m in mine['annotations']] and 'k7' not in [m['id'] for m in mine['annotations']]
    theirs = client.get(state, headers=visitor(TWO)).json()
    assert 'mine' not in [m['id'] for m in theirs['annotations']] and 'k7' in [m['id'] for m in theirs['annotations']]
    bad = [{'op': 'put', 'annotation': note | {'page': 99}}, {'op': 'put', 'annotation': note | {'color': 'red'}},
           {'op': 'put', 'annotation': note | {'rects': [{'x': 'a'}]}}, {'op': 'teleport'}]
    for op in bad:
        assert client.patch(state, headers=visitor(ONE), json={'ops': [op]}).status_code == 422, op
    assert client.patch(state + '?variant=retypeset', headers=visitor(ONE), json={'ops': [{'op': 'page', 'page': 1}]}).status_code == 404
    assert client.put(state, headers=visitor(ONE), json={}).status_code == 404


def test_the_answer_is_told_the_visitors_own_reading(judge):
    client, config, visitor, told = judge
    k2 = next(m for m in config['marks'] if m['id'] == 'k2')
    x, y, w, h = demo.bbox(k2['rects'])
    preset = config['threads'][0]['asks'][0]
    result = ask(client, visitor(ONE), config, question='还是没懂，能换一种讲法吗？', rect={'x': x, 'y': y, 'w': w, 'h': h},
                 parent_ask_id=preset, inherit_selection=True, track_question=True)
    learner = told[-1]['learner_unverified']
    this = next(q for q in learner['open_questions'] if q.get('this_question'))
    assert this['said_not_yet_understood'] == 1 and this['page'] == 1 and learner['student'] == '小林'
    assert any('卡在上极限的 ε 刻画' in b for b in learner['beliefs']) and told[-1]['student_beliefs_unverified'] == learner['beliefs']
    assert learner['understood'][0]['conclusion'].startswith('反证') and '换一种讲法' in learner['instruction']
    assert result['grounding']['learner'][0] == '第 1 页的这个疑问（说过 1 次还没懂）'
    assert told[-1]['history'][0]['id'] == preset                                  # a follow-up on 小林's earlier answer
    assert api.store.one('SELECT visitor FROM demo_asks WHERE ask_id=?', (result['id'],))['visitor'] == ONE
    assert not api.store.one("SELECT 1 FROM signals WHERE src LIKE 'ask:%' AND doc_id=?", (config['doc_id'],))   # not the classroom's
    ledger = api.DATA / 'memory' / 'events.jsonl'
    assert not ledger.exists() or '还是没懂，能换一种讲法吗？' not in ledger.read_text()
    # once 小林's 疑问 is understood, the belief that he is stuck on it is no longer told
    state = f'/api/documents/{config["doc_id"]}/reader-state'
    solved = client.get(state, headers=visitor(ONE)).json()['annotations'][1] | {'color': 'green', 'resolved': time.time() * 1000, 'understanding': '两条各管一侧'}
    client.patch(state, headers=visitor(ONE), json={'ops': [{'op': 'put', 'annotation': solved}]})
    ask(client, visitor(ONE), config)
    assert not any('卡在' in b for b in told[-1]['learner_unverified']['beliefs'])
    assert told[-1]['learner_unverified']['understood'][0]['conclusion'] == '两条各管一侧'
    panel = client.get('/api/demo/learner', headers=visitor(ONE)).json()
    assert [b['held'] for b in panel['beliefs']] == [False, True, True] and panel['left']['asks'] == demo.ASKS_PER_VISITOR - 2
    assert panel['suggestions'][0]['cites'][0]['verified'] and panel['keep_days'] == demo.KEEP_DAYS
    # another visitor is still 小林 as he was
    assert any('卡在' in b['text'] and b['held'] for b in client.get('/api/demo/learner', headers=visitor(TWO)).json()['beliefs'])


def test_a_visitor_cannot_reach_anothers_asks(judge):
    client, config, visitor, _ = judge
    mine = ask(client, visitor(ONE), config)
    task = api.store.one('SELECT id FROM demo_tasks WHERE visitor=?', (ONE,))['id']
    assert client.get(f'/api/memory/ask/tasks/{task}', headers=visitor(ONE)).json()['status'] == 'completed'
    assert client.get(f'/api/memory/ask/tasks/{task}', headers=visitor(TWO)).status_code == 404
    assert client.post(f'/api/memory/ask/tasks/{task}/cancel', headers=visitor(TWO)).status_code == 404
    for path in (f'/api/memory/asks/{mine["id"]}/visual', f'/api/memory/asks/{mine["id"]}/review'):
        assert client.get(path, headers=visitor(TWO)).status_code == 404
    assert client.post(f'/api/memory/asks/{mine["id"]}/visual/repair', headers=visitor(TWO), json={'errors': ['x']}).status_code == 404
    preset = config['threads'][0]['asks'][0]
    assert client.post(f'/api/memory/asks/{preset}/visual/repair', headers=visitor(ONE), json={'errors': ['x']}).status_code == 404
    follow = client.post('/api/memory/ask/stream', headers=visitor(TWO), json={'doc_id': config['doc_id'], 'page': 1, 'question': '接着',
                                                                                'parent_ask_id': mine['id']})
    assert follow.status_code == 422
    assert [a['id'] for a in client.get('/api/studia/bootstrap', headers=visitor(TWO)).json()['asks']] == [preset]
    other = {'doc_id': 'nope', 'page': 1, 'question': '?'}
    assert client.post('/api/memory/ask/stream', headers=visitor(ONE), json=other).status_code == 404
    assert client.post('/api/memory/ask/stream', headers=visitor(ONE), json={**other, 'doc_id': config['doc_id'], 'translation_ref': 'x'}).status_code == 404


def test_asks_are_capped_one_at_a_time_and_per_day(judge, monkeypatch):
    client, config, visitor, _ = judge
    monkeypatch.setattr(demo, 'ASKS_PER_VISITOR', 2)
    monkeypatch.setattr(demo, 'DEEP_PER_VISITOR', 0)
    deep = client.post('/api/memory/ask/stream', headers=visitor(ONE), json={'doc_id': config['doc_id'], 'page': 1, 'question': '?', 'model_mode': 'deep'})
    assert deep.status_code == 429 and deep.json()['code'] == 'demo_limit'
    ask(client, visitor(ONE), config)
    api.store.execute("INSERT INTO ask_executions(id,doc_id,request,status,stage,created,updated) VALUES('f'||hex(randomblob(15)),?,'{}','running','answering',?,?)",
                      (config['doc_id'], time.time(), time.time()))
    running = api.store.one("SELECT id FROM ask_executions WHERE status='running' ORDER BY created DESC LIMIT 1")['id']
    api.store.execute("INSERT INTO demo_tasks(id,visitor,mode,created) VALUES(?,?,'auto',?)", (running, ONE, time.time()))
    busy = client.post('/api/memory/ask/stream', headers=visitor(ONE), json={'doc_id': config['doc_id'], 'page': 1, 'question': '?'})
    assert busy.status_code == 409 and busy.json()['code'] == 'demo_busy'
    assert client.post('/api/demo/reset', headers=visitor(ONE)).status_code == 409
    api.store.execute("UPDATE ask_executions SET status='completed' WHERE id=?", (running,))
    over = client.post('/api/memory/ask/stream', headers=visitor(ONE), json={'doc_id': config['doc_id'], 'page': 1, 'question': '?'})
    assert over.status_code == 429 and over.json()['code'] == 'demo_limit'
    assert client.get('/api/demo/learner', headers=visitor(ONE)).json()['left']['asks'] == 0
    ask(client, visitor(TWO), config)                                           # another visitor has their own
    monkeypatch.setattr(demo, 'ASKS_PER_DAY', 3)
    assert client.post('/api/memory/ask/stream', headers=visitor('c' * 32), json={'doc_id': config['doc_id'], 'page': 1, 'question': '?'}).status_code == 429


def test_background_asks_keep_global_capacity_until_they_finish(judge, monkeypatch):
    client, config, visitor, _ = judge
    monkeypatch.setattr(demo, 'MAX_RUNNING_ASKS', 1)
    task = secrets.token_hex(16)
    api.store.execute("INSERT INTO ask_executions(id,doc_id,request,status,stage,created,updated) VALUES(?,?,'{}','running','answering',?,?)",
                      (task, config['doc_id'], time.time(), time.time()))
    api.store.execute("INSERT INTO demo_tasks(id,visitor,mode,created) VALUES(?,?,'auto',?)", (task, ONE, time.time()))
    headers = visitor(TWO)
    over = client.post('/api/memory/ask/stream', headers=headers, json={'doc_id': config['doc_id'], 'page': 1, 'question': '?'})
    assert over.status_code == 429 and over.json()['code'] == 'demo_busy'
    assert client.get('/api/demo/learner', headers=headers).status_code == 200
    api.store.execute("UPDATE ask_executions SET status='completed' WHERE id=?", (task,))
    ask(client, headers, config)


def test_self_tests_deletions_and_starting_over_are_the_visitors_own(judge, monkeypatch):
    client, config, visitor, _ = judge
    quiz = '先看定义。\n\n::quiz\n? 上极限一定存在吗？\n- [x] 存在（可以是无穷）\n- [ ] 不一定\n> 尾部上确界单调减少。\n::'
    async def stream(system, context):
        yield json.dumps({'answer': quiz, 'cites': []}, ensure_ascii=False)
    monkeypatch.setattr(api.memory_runtime.spark, 'analyze_stream', stream)
    mine = ask(client, visitor(ONE), config)
    choice = f'/api/memory/asks/{mine["id"]}/choice'
    assert client.post(choice, headers=visitor(ONE), json={'item': '0.0', 'choice': 1}).json() == {'item': '0.0', 'choice': 1, 'correct': False}
    assert client.post(choice, headers=visitor(ONE), json={'item': '0.0', 'choice': 0}).json()['choice'] == 1   # the first answer is kept
    assert client.post(choice, headers=visitor(TWO), json={'item': '0.0', 'choice': 0}).status_code == 404
    assert not api.store.one('SELECT 1 FROM ask_choices WHERE ask_id=?', (mine['id'],))
    boot = client.get('/api/studia/bootstrap', headers=visitor(ONE)).json()
    assert next(a for a in boot['asks'] if a['id'] == mine['id'])['choices'] == {'0.0': 1}
    preset = config['threads'][0]['asks'][0]
    gone = client.post('/api/studia/questions/knotera-ask-1/trash', headers=visitor(ONE), json={'ask_ids': [preset], 'annotation_id': 'k2'})
    assert gone.status_code == 200
    boot = client.get('/api/studia/bootstrap', headers=visitor(ONE)).json()
    assert preset not in [a['id'] for a in boot['asks']] and 'k2' not in [m['id'] for m in boot['states'][config['doc_id']]['annotations']]
    assert preset in [a['id'] for a in client.get('/api/studia/bootstrap', headers=visitor(TWO)).json()['asks']]
    assert client.post('/api/demo/reset', headers=visitor(ONE)).json() == {'ok': True}
    boot = client.get('/api/studia/bootstrap', headers=visitor(ONE)).json()
    assert [a['id'] for a in boot['asks']] == [preset] and 'k2' in [m['id'] for m in boot['states'][config['doc_id']]['annotations']]
    assert not api.store.one('SELECT 1 FROM ask_log WHERE id=?', (mine['id'],))
    assert api.store.one('SELECT count(*) AS n FROM demo_tasks WHERE visitor=?', (ONE,))['n'] == 1   # today's asks stay counted


def test_visitors_not_seen_for_a_while_are_forgotten(judge, monkeypatch):
    client, config, visitor, _ = judge
    mine = ask(client, visitor(ONE), config)
    client.get('/api/demo/learner', headers=visitor(TWO))
    long_ago = time.time() - (demo.KEEP_DAYS + 1) * 86400
    api.store.execute('UPDATE demo_visitors SET seen=? WHERE id=?', (long_ago, ONE))
    api.store.execute('UPDATE demo_tasks SET created=? WHERE visitor=?', (long_ago, ONE))
    monkeypatch.setattr(demo, 'CLEANED', {'at': 0})
    client.get('/api/studia/bootstrap', headers=visitor(TWO))
    assert not api.store.one('SELECT 1 FROM demo_visitors WHERE id=?', (ONE,)) and api.store.one('SELECT 1 FROM demo_visitors WHERE id=?', (TWO,))
    assert not api.store.one('SELECT 1 FROM ask_log WHERE id=?', (mine['id'],)) and not api.store.one('SELECT 1 FROM demo_tasks WHERE visitor=?', (ONE,))
    assert api.store.one('SELECT 1 FROM ask_log WHERE id=?', (config['threads'][0]['asks'][0],))   # 小林's own stay


def test_every_quotation_of_xiaolin_is_on_the_page_it_names(judge):
    _, config, _, _ = judge
    from classroom.book_qa import BookHarness, normalized
    blocks = {b['id']: b for b in BookHarness(api.store)._index(api.store.document(config['doc_id']), 'original')['blocks']}
    quotes = [c for s in config['suggestions'] for c in s['cites']] + json.loads(api.store.one('SELECT cites FROM ask_log WHERE id=?', (config['threads'][0]['asks'][0],))['cites'])
    assert quotes and all(normalized(c['quote']) in normalized(blocks[c['source_id']]['text']) and blocks[c['source_id']]['page'] == c['page'] for c in quotes)
    # the text layer lies where the page shows its lines: 小林's 疑问 on theorem 1 reads that line, not its neighbours
    k2 = next(m for m in config['marks'] if m['id'] == 'k2')
    with fitz.open(api.store.document(config['doc_id'])['path']) as pdf:
        x, y, w, h = demo.bbox(k2['rects']); page = pdf[0]
        text = page.get_text('text', clip=fitz.Rect(x * page.rect.width, y * page.rect.height, (x + w) * page.rect.width, (y + h) * page.rect.height))
    assert text.strip().startswith('在数列') and '邻域' in text and '设 $H' not in text


# ---------- the gateway's part ----------
from accounts import gateway as g
from accounts.state import State


@pytest.fixture
def gate(tmp_path, monkeypatch):
    s = State(tmp_path)
    monkeypatch.setattr(g, 'state', s)
    monkeypatch.setattr(g, 'demo_busy', {})
    monkeypatch.setattr(g, 'demo_ai_busy', 0)
    monkeypatch.setattr(g, 'DEMO_HOST', 'demo.knotera.cn')
    monkeypatch.setattr(g, 'DEMO_BACKEND', 'http://127.0.0.1:8869')
    monkeypatch.setattr(g, 'DEMO_IDENTITY', 'd' * 40)
    monkeypatch.setattr(g, 'PUBLIC_HOSTS', frozenset({'book.knotera.cn', 'demo.knotera.cn'}))
    seen = []
    def upstream(request):
        seen.append(request)
        if request.url.path == '/':
            return httpx.Response(200, content=b'<html><head></head><body>reader</body></html>',
                                  headers={'Content-Type': 'text/html', 'Content-Security-Policy': "default-src 'self'"})
        if request.url.path.startswith('/assets/'):
            return httpx.Response(200, content=b'js', headers={'Content-Type': 'text/javascript', 'Cache-Control': 'public, max-age=300'})
        return httpx.Response(200, json={'ok': True}, headers={'Cache-Control': 'public, max-age=999'})
    with TestClient(g.app, base_url='https://demo.knotera.cn', headers={'X-Knotera-Gateway': g.PROXY_SECRET, 'X-Knotera-Client-IP': '203.0.113.9'}) as c:
        old = g.app.state.client
        g.app.state.client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
        try:
            yield c, s, seen
        finally:
            g.app.state.client = old


def test_gateway_gives_the_demo_a_cookie_and_the_worker_only_a_visitor(gate):
    c, s, seen = gate
    page = c.get('/', headers={'Tailscale-User-Login': 'spoof', 'X-Knotera-Visitor': 'f' * 32, 'Authorization': 'Basic x'})
    assert page.status_code == 200 and 'session.js' not in page.text
    assert page.headers['content-security-policy'] == "default-src 'self'"
    cookie = page.headers['set-cookie']
    assert cookie.startswith('__Host-knotera_demo=') and 'domain=' not in cookie.lower() and 'secure' in cookie.lower() and 'httponly' in cookie.lower()
    first = seen[-1].headers
    assert first['host'] == 'demo.knotera.cn' and first['tailscale-user-login'] == 'd' * 40 and 'authorization' not in first and 'cookie' not in first
    assert len(first['x-knotera-visitor']) == 32 and first['x-knotera-visitor'] != 'f' * 32
    api_call = c.get('/api/demo/learner')
    assert api_call.status_code == 200 and api_call.headers['cache-control'] == 'no-store'
    assert seen[-1].headers['x-knotera-visitor'] == first['x-knotera-visitor']           # the same browser, the same visitor
    assert c.get('/assets/knotera/live.js').headers['cache-control'] == 'public, max-age=300'
    other = TestClient(g.app, base_url='https://demo.knotera.cn', headers={'X-Knotera-Gateway': g.PROXY_SECRET, 'X-Knotera-Client-IP': '203.0.113.10'})
    assert other.get('/api/demo/learner').status_code == 403                               # no cookie: not from the page
    other.get('/')
    assert seen[-1].headers['x-knotera-visitor'] != first['x-knotera-visitor']


def test_gateway_demo_host_has_no_accounts_and_checks_origin(gate):
    c, s, seen = gate
    c.get('/')
    for path in ('/account/', '/account/api/me', '/course-library-v2/knotera.html', '/favicon.ico', '/assets/../x'):
        assert c.get(path).status_code == 404, path
    before = len(seen)
    assert c.post('/api/memory/ask/stream', json={}).status_code == 403                                   # no origin
    assert c.post('/api/memory/ask/stream', json={}, headers={'Origin': 'https://book.knotera.cn'}).status_code == 403
    assert c.post('/account/api/login', json={}, headers={'Origin': 'https://demo.knotera.cn'}).status_code == 404
    assert len(seen) == before
    assert c.post('/api/memory/ask/stream', json={}, headers={'Origin': 'https://demo.knotera.cn'}).status_code == 200
    assert seen[-1].headers['origin'] == 'https://demo.knotera.cn'


def test_gateway_caps_questions_per_network(gate, monkeypatch):
    c, s, seen = gate
    c.get('/')
    monkeypatch.setattr(g, 'DEMO_ASKS_PER_IP_HOUR', 2)
    headers = {'Origin': 'https://demo.knotera.cn'}
    for _ in range(2):
        assert c.post('/api/memory/ask/stream', json={}, headers=headers).status_code == 200
    over = c.post('/api/memory/ask/stream', json={}, headers=headers)
    assert over.status_code == 429 and over.json()['code'] == 'demo_limit'
    assert c.get('/api/demo/learner').status_code == 200                                     # reading goes on


def test_gateway_demo_cookie_is_signed_and_old_visitors_keep_their_state(gate):
    c, s, seen = gate
    legacy = 'a' * 43
    headers = {'Cookie': '__Host-knotera_demo=' + legacy}
    assert c.get('/api/demo/learner', headers=headers).status_code == 403
    assert c.get('/', headers=headers).status_code == 200
    assert seen[-1].headers['x-knotera-visitor'] == s.digest('demo:' + legacy)[:32]
    signed = c.cookies.get(g.DEMO_COOKIE)
    assert signed == legacy + '.' + s.digest('demo-cookie:' + legacy)
    assert c.get('/api/demo/learner').status_code == 200
    forged = signed[:-1] + ('0' if signed[-1] != '0' else '1')
    assert c.get('/api/demo/learner', headers={'Cookie': g.DEMO_COOKIE + '=' + forged}).status_code == 403


def test_gateway_demo_limits_new_visitors_without_blocking_existing_readers(gate, monkeypatch):
    c, _, seen = gate
    monkeypatch.setattr(g, 'DEMO_NEW_VISITORS_PER_IP_HOUR', 2)
    assert c.get('/').status_code == 200
    assert c.get('/', headers={'Cookie': ''}).status_code == 200
    assert c.get('/', headers={'Cookie': ''}).status_code == 429
    assert c.get('/api/demo/learner').status_code == 200
    assert c.get('/').status_code == 200
    assert c.get('/', headers={'Cookie': '', 'X-Knotera-Client-IP': '203.0.113.10'}).status_code == 200


def test_gateway_demo_ai_capacity_does_not_block_reading(gate, monkeypatch):
    c, _, seen = gate
    c.get('/')
    monkeypatch.setattr(g, 'demo_ai_busy', g.DEMO_AI_REQUESTS_TOTAL)
    headers = {'Origin': 'https://demo.knotera.cn'}
    assert c.post('/api/memory/ask/stream', json={}, headers=headers).status_code == 429
    assert c.post('/api/memory/asks/1/visual/repair', json={}, headers=headers).status_code == 429
    assert c.get('/api/demo/learner').status_code == 200
    assert c.get('/').status_code == 200
    monkeypatch.setattr(g, 'demo_ai_busy', g.DEMO_AI_REQUESTS_TOTAL - 1)
    assert c.post('/api/memory/ask/stream', json={}, headers=headers).status_code == 200
    assert g.demo_ai_busy == g.DEMO_AI_REQUESTS_TOTAL - 1


def test_gateway_demo_concurrency_limits_keep_room_for_page_loads(gate, monkeypatch):
    c, _, seen = gate
    c.get('/')
    visitor = seen[-1].headers['x-knotera-visitor']
    monkeypatch.setattr(g, 'demo_busy', {visitor: g.DEMO_REQUESTS_PER_VISITOR - 1})
    assert c.get('/api/demo/learner').status_code == 200
    monkeypatch.setattr(g, 'demo_busy', {visitor: g.DEMO_REQUESTS_PER_VISITOR})
    assert c.get('/api/demo/learner').status_code == 429
    monkeypatch.setattr(g, 'demo_busy', {'other': g.DEMO_REQUESTS_TOTAL - 1})
    assert c.get('/api/demo/learner').status_code == 200
    monkeypatch.setattr(g, 'demo_busy', {'other': g.DEMO_REQUESTS_TOTAL})
    assert c.get('/api/demo/learner').status_code == 429


def test_gateway_demo_closed_without_its_worker(gate, monkeypatch):
    c, s, seen = gate
    monkeypatch.setattr(g, 'DEMO_BACKEND', '')
    assert c.get('/').status_code == 503
    monkeypatch.setattr(g, 'DEMO_BACKEND', 'http://10.0.0.5:8869')
    assert c.get('/').status_code == 503 and not seen
    monkeypatch.setattr(g, 'DEMO_BACKEND', 'http://127.0.0.1:8869')
    assert c.get('/', headers={'X-Knotera-Client-IP': 'not-an-address'}).status_code == 403 and not seen
