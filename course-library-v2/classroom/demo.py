"""The judges' demo: the real reader on one sample chapter, open to anyone, each visitor kept apart.

    uvicorn classroom.demo:app        (CLASSROOM_DATA_DIR prepared by tools/demo_seed.py)

It wraps the classroom app (classroom/api.py) instead of changing it. Requests reach that app only on an allowlist and
only for the sample material; what is one reader's there — the reading state, the asks, the answers to self-tests — is
kept here per visitor. A visitor is the opaque id the account gateway derives from its demo cookie (X-Knotera-Visitor):
the worker never sees the cookie, and trusts the header because only the gateway can reach it (CLASSROOM_TAILSCALE_LOGIN).

Every visitor starts as 小林 (demo/xiaolin.json, prepared into the data directory as demo.json): a student partway
through the chapter, stuck on the ε characterisation of the upper limit, with the marks and the earlier answer that show
it. What a visitor's reading says about them — 小林's beliefs, the 疑问 still open and how often they were not yet
understood, what was understood — is what the next answer is told (classroom/memory.py, `demo`), so the memory is seen
at work at once instead of after a distillation. The answers are the classroom app's own: the same grounding, routing,
models, quotations, pictures and reviews, within the worker's daily model budgets and the caps below.
"""
import contextvars
import json
import os
import re
import secrets
import time
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

from . import api, layout
from .providers import ROOT

store, DATA = api.store, api.DATA
VISITOR = contextvars.ContextVar('demo_visitor', default=None)
VISITOR_ID = re.compile(r'[0-9a-f]{32}')
PRESET = '*'   # the owner of 小林's own earlier asks, which every visitor sees


def number(name, default):
    try:
        return max(0, int(os.getenv(name, str(default))))
    except ValueError:
        return default


# In any 24 hours: the asks one visitor may start, of them 深入分析 (the stronger model), and the asks of all visitors.
ASKS_PER_VISITOR = number('DEMO_ASKS_PER_VISITOR', 30)
DEEP_PER_VISITOR = number('DEMO_DEEP_PER_VISITOR', 3)
ASKS_PER_DAY = number('DEMO_ASKS_PER_DAY', 600)
MAX_RUNNING_ASKS = number('DEMO_MAX_RUNNING_ASKS', 16)
# A visitor not seen for this long is forgotten, with their asks.
KEEP_DAYS = number('DEMO_KEEP_DAYS', 14)
MAX_MARKS = 300
COLORS = ('yellow', 'pink', 'green', 'blue')

with store.connect() as c:
    c.executescript('''
CREATE TABLE IF NOT EXISTS demo_visitors(id TEXT PRIMARY KEY, created REAL NOT NULL, seen REAL NOT NULL,
  state TEXT NOT NULL, hidden TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS demo_tasks(id TEXT PRIMARY KEY, visitor TEXT NOT NULL, mode TEXT NOT NULL, created REAL NOT NULL);
CREATE INDEX IF NOT EXISTS demo_tasks_visitor ON demo_tasks(visitor, created);
CREATE TABLE IF NOT EXISTS demo_asks(ask_id INTEGER PRIMARY KEY REFERENCES ask_log(id) ON DELETE CASCADE,
  visitor TEXT NOT NULL, created REAL NOT NULL);
CREATE INDEX IF NOT EXISTS demo_asks_visitor ON demo_asks(visitor);
CREATE TABLE IF NOT EXISTS demo_choices(visitor TEXT NOT NULL, ask_id INTEGER NOT NULL REFERENCES ask_log(id) ON DELETE CASCADE,
  item TEXT NOT NULL, choice INTEGER NOT NULL, correct INTEGER NOT NULL, created REAL NOT NULL, PRIMARY KEY(visitor, ask_id, item));
''')

CONFIG = {}


def config():
    """What tools/demo_seed.py prepared: the sample material's ids, and 小林 with the ids of his earlier asks."""
    path = DATA / 'demo.json'
    stamp = path.stat().st_mtime_ns if path.is_file() else None
    if stamp is None:
        raise HTTPException(503, '演示资料还没有准备好。')
    if CONFIG.get('stamp') != stamp:
        CONFIG.update(stamp=stamp, value=json.loads(path.read_text(encoding='utf-8')))
    return CONFIG['value']


def loads(text, default):
    try:
        return json.loads(text) if text else default
    except ValueError:
        return default


def clip(value, n):
    return value.strip()[:n] if isinstance(value, str) else ''


# ---------- a visitor's reading ----------

def preset_state(created):
    """小林's reading as a new visitor finds it: his marks, dated back from the visitor's first visit."""
    ms = lambda ago: round((created - ago) * 1000)
    marks = []
    for m in config()['marks']:
        mark = {'id': m['id'], 'page': m['page'], 'type': 'area', 'color': m['color'], 'rects': m['rects'],
                'quote': m.get('quote', ''), 'comment': m.get('comment', ''), 'created': ms(m.get('ago', 0))}
        if 'resolved_ago' in m:
            mark.update(resolved=ms(m['resolved_ago']), understanding=m.get('understanding', ''))
        for key in ('still', 'asks'):
            if m.get(key):
                mark[key] = m[key]
        marks.append(mark)
    return {'page': 1, 'annotations': marks, 'bookmarks': [], 'updated': created * 1000}


def visitor_row(id):
    row = store.one('SELECT * FROM demo_visitors WHERE id=?', (id,))
    if row is None:
        now = time.time()
        store.execute('INSERT OR IGNORE INTO demo_visitors(id,created,seen,state) VALUES(?,?,?,?)',
                      (id, now, now, json.dumps(preset_state(now), ensure_ascii=False)))
        row = store.one('SELECT * FROM demo_visitors WHERE id=?', (id,))
    elif time.time() - row['seen'] > 60:
        store.execute('UPDATE demo_visitors SET seen=? WHERE id=?', (time.time(), id))
    return row


def marks_of(row):
    return [a for a in loads(row['state'], {}).get('annotations', []) if isinstance(a, dict)]


def solved(mark):
    return mark.get('color') == 'green' and bool(mark.get('resolved'))


def bbox(rects):
    x, y = min(r['x'] for r in rects), min(r['y'] for r in rects)
    return x, y, max(r['x'] + r['w'] for r in rects) - x, max(r['y'] + r['h'] for r in rects) - y


def mark_at(marks, page, rect):
    """The mark an ask is about: the reader sends the box around a mark's rectangles with every ask from its card."""
    if not rect:
        return None
    for m in marks:
        try:
            if m.get('page') == page and m.get('rects') and all(
                    abs(a - b) < .003 for a, b in zip(bbox(m['rects']), (rect['x'], rect['y'], rect['w'], rect['h']))):
                return m
        except (KeyError, TypeError, ValueError):
            continue
    return None


LEARNER_NOTE = ('这些是系统根据这位学生自己的批注和标记记下的学习情况，未经核实。只用来调整讲法，不改变数学内容，'
                '也不编造记录之外的经历：从已经弄懂的地方接上，直接回应卡点；同一个疑问说过「还没懂」的，'
                '换一种讲法（具体数列、图像或反例），不要重复上一次的讲法。回答开头用一句话点明这次怎样照顾到他的情况，'
                '不要逐条复述这些记录。')


def beliefs_of(marks):
    """小林's beliefs that still hold: one tied to a 疑问 lapses once that 疑问 is understood or removed."""
    by_id = {m.get('id'): m for m in marks}
    return [b for b in config()['beliefs'] if not b.get('until') or (b['until'] in by_id and not solved(by_id[b['until']]))]


class Guest:
    """The visitor a request is for, as classroom/memory.py sees them."""

    def __init__(self, id):
        self.id = id

    def learner(self, doc_id, page, rect):
        """What the answer is told about the reader, and the few words the reader is shown of it under the answer."""
        cfg, marks = config(), marks_of(visitor_row(self.id))
        beliefs, asked = beliefs_of(marks), mark_at(marks, page, rect)
        open_ = sorted((m for m in marks if m.get('color') == 'pink'),
                       key=lambda m: (m is not asked, -(m.get('created') or 0)))[:6]
        done = sorted((m for m in marks if solved(m)), key=lambda m: -(m.get('resolved') or 0))[:6]
        def brief(m):
            item = {'page': m.get('page'), 'question': clip(m.get('comment'), 200)}
            if clip(m.get('quote'), 200):
                item['passage'] = clip(m.get('quote'), 200)
            if int(m.get('still') or 0):
                item['said_not_yet_understood'] = int(m['still'])
            if m is asked:
                item['this_question'] = True
            return item
        context = {'student': cfg['student'], 'beliefs': [b['text'] for b in beliefs],
                   'open_questions': [brief(m) for m in open_],
                   'understood': [brief(m) | {'conclusion': clip(m.get('understanding'), 300)} for m in done],
                   'instruction': LEARNER_NOTE}
        used = []
        if asked:
            still = int(asked.get('still') or 0)
            used.append(f'第 {asked["page"]} 页的这个疑问' + (f'（说过 {still} 次还没懂）' if still else ''))
        used += [b['label'] for b in beliefs][:3 - len(used)]
        if done:
            used.append(f'已弄懂 {len(done)} 处')
        return [b['text'] for b in beliefs], {'context': context, 'used': used}

    def started(self, ident, mode):
        STARTING.discard(self.id)
        store.execute('INSERT OR IGNORE INTO demo_tasks(id,visitor,mode,created) VALUES(?,?,?,?)',
                      (ident, self.id, 'deep' if mode == 'deep' else 'auto', time.time()))

    def recorded(self, log_id):
        store.execute('INSERT OR IGNORE INTO demo_asks(ask_id,visitor,created) VALUES(?,?,?)', (log_id, self.id, time.time()))


api.memory_runtime.demo['visitor'] = lambda: Guest(VISITOR.get()) if VISITOR.get() else None
STARTING = set()   # visitors whose ask is on its way to the classroom app, before it is a task


def owner(ask_id):
    row = store.one('SELECT visitor FROM demo_asks WHERE ask_id=?', (ask_id,))
    return row['visitor'] if row else None


def visible(visitor, ask_id):
    """An ask the visitor may read and follow up on: their own, or 小林's, unless they deleted it."""
    if isinstance(ask_id, bool) or not isinstance(ask_id, int) or owner(ask_id) not in (visitor, PRESET):
        return False
    row = store.one('SELECT hidden FROM demo_visitors WHERE id=?', (visitor,))
    return not row or ask_id not in loads(row['hidden'], [])


def running(visitor):
    return bool(store.one("SELECT 1 FROM demo_tasks t JOIN ask_executions e ON e.id=t.id WHERE t.visitor=? AND e.status='running'",
                          (visitor,)))


def usage(visitor):
    day = time.time() - 86400
    mine = store.one("SELECT count(*) AS n, coalesce(sum(mode='deep'), 0) AS deep FROM demo_tasks WHERE visitor=? AND created>?",
                     (visitor, day))
    everyone = store.one('SELECT count(*) AS n FROM demo_tasks WHERE created>?', (day,))['n']
    return {'asks': max(0, min(ASKS_PER_VISITOR - mine['n'], ASKS_PER_DAY - everyone)), 'deep': max(0, DEEP_PER_VISITOR - mine['deep'])}


def admit(visitor, mode):
    """(status, message, code) when this visitor may not start an ask now; None when they may."""
    if visitor in STARTING or running(visitor):
        return 409, '上一个回答还在写，写完再问。', 'demo_busy'
    active = store.one("SELECT count(*) AS n FROM demo_tasks t JOIN ask_executions e ON e.id=t.id WHERE e.status='running'")['n']
    if active + len(STARTING) >= MAX_RUNNING_ASKS:
        return 429, '回答服务正忙，请稍后再试。', 'demo_busy'
    left = usage(visitor)
    if left['asks'] <= 0:
        return 429, '今天的实时体验次数用完了。推荐问题还有预先准备的回答，可以先看看。', 'demo_limit'
    if mode == 'deep' and left['deep'] <= 0:
        return 429, f'「深入分析」每天最多 {DEEP_PER_VISITOR} 次，今天的已经用完了。', 'demo_limit'
    return None


CLEANED = {'at': 0.0}


def cleanup():
    """Forget visitors not seen for KEEP_DAYS, with their asks; at most once an hour."""
    if time.time() - CLEANED['at'] < 3600:
        return
    CLEANED['at'] = cutoff = time.time()
    cutoff -= KEEP_DAYS * 86400
    gone = [r['id'] for r in store.rows('SELECT id FROM demo_visitors WHERE seen<?', (cutoff,))]
    with store.connect() as c:
        for i in range(0, len(gone), 200):
            chunk = gone[i:i + 200]
            marks = ','.join('?' * len(chunk))
            c.execute(f'DELETE FROM ask_log WHERE id IN (SELECT ask_id FROM demo_asks WHERE visitor IN ({marks}))', chunk)
            c.execute(f'DELETE FROM demo_choices WHERE visitor IN ({marks})', chunk)
            c.execute(f'DELETE FROM demo_visitors WHERE id IN ({marks})', chunk)
        c.execute('DELETE FROM ask_executions WHERE id IN (SELECT id FROM demo_tasks WHERE created<?)', (cutoff,))
        c.execute('DELETE FROM demo_tasks WHERE created<?', (cutoff,))
        c.execute('DELETE FROM memory_events WHERE ts<?', (cutoff,))


# ---------- the endpoints kept per visitor ----------

own = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


def me():
    return VISITOR.get()


async def small_json(request, limit):
    raw = await request.body()
    if len(raw) > limit:
        raise HTTPException(413, '提交内容过大。')
    try:
        return json.loads(raw)
    except ValueError:
        raise HTTPException(422, '提交格式不正确。') from None


def sample(doc_id, variant=''):
    if doc_id != config()['doc_id'] or variant not in ('', 'original'):
        raise HTTPException(404, '未找到 PDF。')


def asks_for(visitor, row):
    """The visitor's own asks and 小林's, as the classroom app's bootstrap lists asks."""
    hidden = set(loads(row['hidden'], []))
    ago = {id: thread['ago'] for thread in config()['threads'] for id in thread['asks']}
    choices = {}
    for c in store.rows('SELECT ask_id,item,choice FROM demo_choices WHERE visitor=?', (visitor,)):
        choices.setdefault(c['ask_id'], {})[c['item']] = c['choice']
    out = []
    for r in store.rows('SELECT a.id,a.ts,a.doc_id,a.page,a.question,a.answer,a.cites,a.is_question,a.reader_context,d.visitor,'
                        '(SELECT v.status FROM ask_visuals v WHERE v.ask_id=a.id) AS visual'
                        ' FROM ask_log a JOIN demo_asks d ON d.ask_id=a.id WHERE d.visitor IN (?,?)'
                        ' ORDER BY a.ts DESC, a.id DESC LIMIT 400', (visitor, PRESET)):
        if r['id'] in hidden:
            continue
        if r.pop('visitor') == PRESET and r['id'] in ago:
            r['ts'] = row['created'] - ago[r['id']]   # 小林 asked it that long before this visitor came
        r.update(cites=loads(r['cites'], []), reader_context=loads(r['reader_context'], {}), trashed_at=None, question_id=None,
                 visual={'status': r['visual']} if r['visual'] else None, choices=choices.get(r['id'], {}))
        out.append(r)
    return out


@own.get('/api/studia/bootstrap')
async def bootstrap():
    cleanup()
    cfg, row = config(), visitor_row(me())
    boot = await api.studia_bootstrap()
    boot.update(subjects=[s for s in boot['subjects'] if s['id'] == cfg['subject_id']],
                materials=[m for m in boot['materials'] if m['material_id'] == cfg['material_id']],
                states={cfg['doc_id']: loads(row['state'], {})}, asks=asks_for(me(), row), question_records=[],
                annotation_reset_at=0)
    return boot


@own.get('/api/library/inbox')
async def inbox():
    return {'items': [], 'mathpix_available': False}


@own.get('/api/documents/{doc_id}/reader-state')
async def reader_state(doc_id: str, variant: str = ''):
    sample(doc_id, variant)
    return loads(visitor_row(me())['state'], {})


def check_mark(a, total):
    rects = a.get('rects') if isinstance(a, dict) else None
    if not isinstance(a, dict) or not isinstance(a.get('id'), str) or not 1 <= len(a['id']) <= 160 \
            or isinstance(a.get('page'), bool) or not isinstance(a.get('page'), int) or not 1 <= a['page'] <= total \
            or a.get('color') not in COLORS or not isinstance(rects, list) or not 1 <= len(rects) <= 40 \
            or len(json.dumps(a, ensure_ascii=False)) > 8000:
        raise HTTPException(422, '批注格式不正确。')
    for r in rects:
        if not isinstance(r, dict) or any(isinstance(r.get(k), bool) or not isinstance(r.get(k), (int, float))
                                          or not -0.01 <= r[k] <= 1.01 for k in ('x', 'y', 'w', 'h')):
            raise HTTPException(422, '批注位置不正确。')


@own.patch('/api/documents/{doc_id}/reader-state')
async def patch_reader_state(doc_id: str, request: Request, variant: str = ''):
    """The classroom app's operations (put, delete, page, bookmark) on the visitor's own copy."""
    sample(doc_id, variant)
    visitor, body = me(), await small_json(request, 262144)
    visitor_row(visitor)
    total = (store.document(doc_id) and len(store.document(doc_id)['pages'])) or 1
    ops = body.get('ops') if isinstance(body, dict) else None
    if not isinstance(ops, list) or not 1 <= len(ops) <= 50 or any(not isinstance(op, dict) for op in ops):
        raise HTTPException(422, '请提供 1–50 项阅读状态修改。')
    with store.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        state = loads(c.execute('SELECT state FROM demo_visitors WHERE id=?', (visitor,)).fetchone()['state'], {})
        marks = [a for a in state.get('annotations', []) if isinstance(a, dict)]
        bookmarks = [p for p in state.get('bookmarks', []) if isinstance(p, int)]
        for op in ops:
            kind = op.get('op')
            if kind == 'put':
                mark = op.get('annotation')
                check_mark(mark, total)
                at = next((i for i, a in enumerate(marks) if a.get('id') == mark['id']), None)
                if at is None:
                    marks.append(mark)
                else:
                    marks[at] = mark
            elif kind == 'delete':
                marks = [a for a in marks if a.get('id') != op.get('id')]
            elif kind == 'page':
                if isinstance(op.get('page'), bool) or not isinstance(op.get('page'), int) or not 1 <= op['page'] <= total:
                    raise HTTPException(422, '页码不正确。')
                state['page'] = op['page']
            elif kind == 'bookmark':
                page = op.get('page')
                if not isinstance(page, int) or isinstance(page, bool) or not isinstance(op.get('on'), bool):
                    raise HTTPException(422, '书签修改需要页码和开关。')
                bookmarks = [p for p in bookmarks if p != page] + ([page] if op['on'] else [])
            else:
                raise HTTPException(422, '未知的阅读状态修改。')
        if len(marks) > MAX_MARKS:
            raise HTTPException(422, f'演示里最多保留 {MAX_MARKS} 处标记。')
        state.update(annotations=marks, bookmarks=bookmarks[-200:], updated=time.time() * 1000)
        c.execute('UPDATE demo_visitors SET state=?,seen=? WHERE id=?', (json.dumps(state, ensure_ascii=False), time.time(), visitor))
    return state


@own.post('/api/memory/asks/{ask_id}/choice')
async def choice(ask_id: int, request: Request):
    """A self-test answered: kept per visitor, the first answer the one kept, as the classroom app keeps it."""
    visitor, body = me(), await small_json(request, 4096)
    if not visible(visitor, ask_id):
        raise HTTPException(404, '没有找到这次回答。')
    item, pick = (body.get('item'), body.get('choice')) if isinstance(body, dict) else (None, None)
    row = store.one('SELECT answer FROM ask_log WHERE id=?', (ask_id,))
    question = layout.quiz_question(row['answer'], item) if row and isinstance(item, str) else None
    if question is None:
        raise HTTPException(404, '没有找到这道题。')
    if not isinstance(pick, int) or isinstance(pick, bool) or not 0 <= pick < len(question['options']):
        raise HTTPException(422, '请选择一个选项。')
    store.execute('INSERT OR IGNORE INTO demo_choices(visitor,ask_id,item,choice,correct,created) VALUES(?,?,?,?,?,?)',
                  (visitor, ask_id, item, pick, int(pick == question['answer']), time.time()))
    kept = store.one('SELECT choice,correct FROM demo_choices WHERE visitor=? AND ask_id=? AND item=?', (visitor, ask_id, item))
    return {'item': item, 'choice': kept['choice'], 'correct': bool(kept['correct'])}


@own.post('/api/studia/questions/{question_id}/trash')
async def trash(question_id: str, request: Request):
    """Deleting a 疑问 or a conversation: its asks are hidden from this visitor and its mark removed."""
    visitor, body = me(), await small_json(request, 65536)
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,160}', question_id) or not isinstance(body, dict):
        raise HTTPException(422, '疑问标识不正确。')
    ids = {i for i in body.get('ask_ids', []) if visible(visitor, i)} if isinstance(body.get('ask_ids'), list) else set()
    asks = store.rows('SELECT a.id,a.parent_id FROM ask_log a JOIN demo_asks d ON d.ask_id=a.id WHERE d.visitor IN (?,?)',
                      (visitor, PRESET))
    while more := {a['id'] for a in asks if a['parent_id'] in ids} - ids:   # and the follow-ups on them
        ids |= more
    annotation = body.get('annotation_id')
    with store.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        row = c.execute('SELECT state,hidden FROM demo_visitors WHERE id=?', (visitor,)).fetchone()
        if not row:
            raise HTTPException(404, '没有找到这个疑问。')
        state = loads(row['state'], {})
        if isinstance(annotation, str):
            state['annotations'] = [a for a in state.get('annotations', []) if isinstance(a, dict) and a.get('id') != annotation]
        hidden = sorted(set(loads(row['hidden'], [])) | ids)
        c.execute('UPDATE demo_visitors SET state=?,hidden=? WHERE id=?',
                  (json.dumps(state, ensure_ascii=False), json.dumps(hidden), visitor))
    return {'id': question_id, 'trashed_at': time.time()}


def view(row):
    """The learner panel: what the next answer will be told about this visitor, in the words the reader sees."""
    cfg, marks = config(), marks_of(row)
    held = beliefs_of(marks)
    def item(m):
        return {'id': m.get('id'), 'page': m.get('page'), 'question': clip(m.get('comment'), 200),
                'still': int(m.get('still') or 0), 'conclusion': clip(m.get('understanding'), 300)}
    return {'student': cfg['student'], 'summary': cfg['summary'], 'title': cfg['title'], 'subject': cfg['subject'],
            'beliefs': [{'label': b['label'], 'text': b['text'], 'held': b in held} for b in cfg['beliefs']],
            'open': [item(m) for m in marks if m.get('color') == 'pink'],
            'understood': [item(m) for m in sorted((m for m in marks if solved(m)), key=lambda m: -(m.get('resolved') or 0))]}


@own.get('/api/demo/learner')
async def learner():
    cleanup()
    visitor = me()
    row = visitor_row(visitor)
    return view(row) | {'suggestions': config()['suggestions'], 'left': usage(visitor),
                        'limits': {'asks': ASKS_PER_VISITOR, 'deep': DEEP_PER_VISITOR}, 'keep_days': KEEP_DAYS}


@own.post('/api/demo/reset')
async def reset():
    """Back to 小林 as he was: the visitor's own asks and answers to self-tests go; what they used of today's asks stays."""
    visitor = me()
    if visitor in STARTING or running(visitor):
        raise HTTPException(409, '请等这个回答写完，再重新开始。')
    now = time.time()
    with store.connect() as c:
        c.execute('DELETE FROM ask_log WHERE id IN (SELECT ask_id FROM demo_asks WHERE visitor=?)', (visitor,))
        c.execute('DELETE FROM demo_choices WHERE visitor=?', (visitor,))
        c.execute('INSERT OR REPLACE INTO demo_visitors(id,created,seen,state,hidden) VALUES(?,?,?,?,?)',
                  (visitor, now, now, json.dumps(preset_state(now), ensure_ascii=False), '[]'))
    return {'ok': True}


# ---------- the allowlist in front of the classroom app ----------

STATIC = re.compile(r'/(?:assets|vendor)/[A-Za-z0-9_./-]+')
ROUTES = [(set(methods.split()), re.compile(pattern), how) for methods, pattern, how in [
    ('GET HEAD', r'/', 'page'),
    ('GET', r'/api/health', 'pass'),
    ('GET', r'/api/studia/bootstrap', 'own'),
    ('GET', r'/api/library/inbox', 'own'),
    ('GET PATCH', r'/api/documents/[^/]+/reader-state', 'own'),
    ('GET HEAD', r'/api/documents/(?P<doc>[^/]+)(?:/page/\d+\.png|/file|/ocr|/retypeset)?', 'document'),
    ('GET', r'/api/library/subjects/(?P<subject>[^/]+)/knots', 'subject'),
    ('POST', r'/api/memory/ask(?:/stream)?', 'ask'),
    ('GET', r'/api/memory/ask/tasks/(?P<task>[0-9a-f]{32})', 'task'),
    ('POST', r'/api/memory/ask/tasks/(?P<task>[0-9a-f]{32})/cancel', 'task'),
    ('GET', r'/api/memory/asks/(?P<ask>\d{1,18})/(?:review|visual)', 'read'),
    ('POST', r'/api/memory/asks/(?P<ask>\d{1,18})/visual/repair', 'mine'),
    ('POST', r'/api/memory/asks/\d{1,18}/choice', 'own'),
    ('POST', r'/api/studia/questions/[^/]+/trash', 'own'),
    ('GET', r'/api/demo/learner', 'own'),
    ('POST', r'/api/demo/reset', 'own'),
]]
PAGE = {}


def page():
    """The reader's own page, told it is the judges' demo before any of its scripts run (assets/knotera/judge.js)."""
    path = ROOT / 'knotera.html'
    stamp = path.stat().st_mtime_ns
    if PAGE.get('stamp') != stamp:
        html = path.read_text(encoding='utf-8')
        version = max(int((ROOT / 'assets' / 'knotera' / f).stat().st_mtime) for f in ('judge.js', 'judge.css', 'paper.css'))
        html = html.replace('<head>', '<head><script>window.KNOTERA_JUDGE={suggestions:[],prepared:null};'
                                      'document.documentElement.classList.add("paper-book","judge");</script>'
                                      f'<script src="assets/knotera/judge.js?v={version}"></script>'
                                      f'<link rel="stylesheet" href="assets/knotera/paper.css?v={version}">'
                                      f'<link rel="stylesheet" href="assets/knotera/judge.css?v={version}">', 1)
        html = re.sub(r'<title>.*?</title>', '<title>knotera · 体验</title>', html, count=1, flags=re.S)
        host_version = int((ROOT / 'assets/knotera/viz/host.js').stat().st_mtime)
        html = html.replace('assets/knotera/viz/host.js"', f'assets/knotera/viz/host.js?v={host_version}"')
        PAGE.update(stamp=stamp, html=html)
    return PAGE['html']


def refused(status, detail, code=None):
    return JSONResponse({'detail': detail} | ({'code': code} if code else {}), status_code=status,
                        headers={'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})


class TooLarge(Exception):
    pass


async def read_body(receive, limit):
    chunks, size = [], 0
    while True:
        message = await receive()
        if message['type'] == 'http.disconnect':
            raise ConnectionError()
        chunks.append(message.get('body', b''))
        size += len(chunks[-1])
        if size > limit:
            raise TooLarge()
        if not message.get('more_body'):
            return b''.join(chunks)


class Demo:
    """ASGI: the classroom app behind an allowlist, with what would be one reader's kept per visitor."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.inner(scope, receive, send)   # the classroom app's lifespan
        headers = {k.decode('latin-1').lower(): v.decode('latin-1') for k, v in scope['headers']}
        method, path = scope['method'], scope['path']
        problem = self.guard(headers, path)
        if problem:
            return await refused(403, problem)(scope, receive, send)
        if method in ('GET', 'HEAD') and STATIC.fullmatch(path) and '..' not in path:
            return await self.inner(scope, receive, self.cached(send))
        found = next(((how, m.groupdict()) for methods, pattern, how in ROUTES
                      if method in methods and (m := pattern.fullmatch(path))), None)
        if not found:
            return await refused(404, '演示里没有这个功能。')(scope, receive, send)
        how, params = found
        visitor = headers.get('x-knotera-visitor', '')
        if not VISITOR_ID.fullmatch(visitor):
            return await refused(403, '请刷新页面后再试。')(scope, receive, send)
        token = VISITOR.set(visitor)
        try:
            await self.route(how, params, visitor, scope, receive, send)
        except HTTPException as exc:
            await refused(exc.status_code, exc.detail)(scope, receive, send)
        finally:
            VISITOR.reset(token)

    @staticmethod
    def guard(headers, path):
        """The classroom app's own checks (classroom/api.py, local_only), for the requests answered here too."""
        if headers.get('host', '').split(':')[0].lower() not in api.ALLOWED_HOSTS:
            return '访问地址未授权。'
        if api.TAILSCALE_LOGIN and not secrets.compare_digest(headers.get('tailscale-user-login', ''), api.TAILSCALE_LOGIN):
            return '访问来源未授权。'
        if path.startswith('/api/'):
            if headers.get('sec-fetch-site') == 'cross-site':
                return '不接受跨站请求。'
            if headers.get('origin') and urlsplit(headers['origin']).netloc != headers.get('host'):
                return '请求来源不匹配。'
        return None

    @staticmethod
    def cached(send):
        """The reader's scripts, styles and fonts may be kept for a few minutes: every judge loads the same ones."""
        async def wrapped(message):
            if message['type'] == 'http.response.start' and message['status'] == 200:
                message['headers'] = [(k, v) for k, v in message['headers'] if k.lower() != b'cache-control'] \
                                     + [(b'cache-control', b'public, max-age=300')]
            await send(message)
        return wrapped

    async def route(self, how, params, visitor, scope, receive, send):
        if how == 'page':
            visitor_row(visitor)
            nonce = secrets.token_urlsafe(24)
            html = re.sub(r'<script(?=[\s>])', f'<script nonce="{nonce}"', page())
            # The reader uses inline layout styles; executable code requires this response's nonce.
            csp = (f"default-src 'self'; script-src 'self' 'nonce-{nonce}'; script-src-attr 'none'; "
                   "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
                   "font-src 'self' data: https://fonts.gstatic.com; img-src 'self' data: blob:; "
                   "connect-src 'self'; worker-src 'self' blob:; frame-src 'self' blob:; "
                   "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
            return await HTMLResponse(html, headers={'Cache-Control': 'no-store', 'Content-Security-Policy': csp})(scope, receive, send)
        if how == 'own':
            return await own(scope, receive, send)
        cfg = config()
        if how == 'document' and params['doc'] != cfg['doc_id'] or how == 'subject' and params['subject'] != cfg['subject_id']:
            raise HTTPException(404, '演示里只有这本样书。')
        if how == 'task' and not store.one('SELECT 1 FROM demo_tasks WHERE id=? AND visitor=?', (params['task'], visitor)):
            raise HTTPException(404, '没有找到这次提问。')
        if how == 'read' and not visible(visitor, int(params['ask'])) or how == 'mine' and owner(int(params['ask'])) != visitor:
            raise HTTPException(404, '没有找到这次回答。')
        if how == 'ask':
            return await self.ask(visitor, scope, receive, send)
        await self.inner(scope, receive, send)

    async def ask(self, visitor, scope, receive, send):
        """An ask about the sample, checked and capped here, then answered by the classroom app as the visitor's."""
        try:
            raw = await read_body(receive, 65536)
        except TooLarge:
            raise HTTPException(413, '问题过长。') from None
        except ConnectionError:
            return   # the reader left before the question arrived
        try:
            body = json.loads(raw)
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise HTTPException(422, '问题格式不正确。')
        if body.get('doc_id') != config()['doc_id']:
            raise HTTPException(404, '演示里只能问这本样书。')
        if body.get('translation_ref') or body.get('translated_selection'):
            raise HTTPException(404, '演示里没有翻译。')
        if body.get('parent_ask_id') is not None and not visible(visitor, body['parent_ask_id']):
            raise HTTPException(422, '这段对话不可用，请重新开始问题。')
        body['track_question'] = False   # a visitor's 疑问 live in their own reading, not in the classroom's signals
        problem = admit(visitor, body.get('model_mode', 'auto'))
        if problem:
            status, detail, code = problem
            return await refused(status, detail, code)(scope, receive, send)
        data = json.dumps(body, ensure_ascii=False).encode()
        scope = dict(scope, headers=[(k, v) for k, v in scope['headers'] if k.lower() != b'content-length']
                     + [(b'content-length', str(len(data)).encode())])
        sent = False
        async def replay():
            nonlocal sent
            if sent:
                return await receive()   # a disconnect, when the reader leaves
            sent = True
            return {'type': 'http.request', 'body': data, 'more_body': False}
        STARTING.add(visitor)
        try:
            await self.inner(scope, replay, send)
        finally:
            STARTING.discard(visitor)


app = Demo(api.app)
