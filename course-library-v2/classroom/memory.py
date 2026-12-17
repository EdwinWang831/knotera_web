"""Learning memory: reader state, behaviour events, signals, distilled profile.

Three evidence-first layers over one SQLite store:
  events   - append-only behaviour facts (never rewritten)
  signals  - facts anchored to knots (classroom/knots.py), else to the nearest knowledge point, with bi-temporal validity
  profile  - LLM-distilled beliefs, each citing the signals it rests on
The git ledger under .classroom-data/memory mirrors everything as a diffable
history; SQLite remains the operational source of truth.
"""
import asyncio
import json
import os
import re
import subprocess
import time
import uuid
from types import SimpleNamespace

from fastapi import HTTPException, Request
from fastapi.responses import StreamingResponse
from .routing import AskRouter, max_key
from .ink import ink_image_value
from . import layout, visualize
from .reviews import Reviews
from .providers import ProviderError
from .book_qa import AnswerStream, BookHarness, SYSTEM as BOOK_SYSTEM, parse_answer, check_citations, rect_value, tokens
from .typesetting import page_map


# Legacy overrides map a document ID to (reading edition page, original page) pairs.
# New editions store their own map alongside the document.
RETYPESET_MAPS = {}


def retypeset_to_original(rt_page, a):
    if rt_page <= a[0][0]:
        return a[0][1]
    for i in range(len(a) - 1):
        (r0, o0), (r1, o1) = a[i], a[i + 1]
        if r0 <= rt_page <= r1:
            return o0 if r1 == r0 else max(1, round(o0 + (rt_page - r0) * (o1 - o0) / (r1 - r0)))
    return a[-1][1]


def original_to_retypeset(page, anchors):
    exact = next((r for r, o in anchors if o == page), None)
    if exact is not None:
        return exact
    if page < anchors[0][1]:
        return anchors[0][0]
    for (r0, o0), (r1, o1) in zip(anchors, anchors[1:]):
        if o0 <= page < o1:
            return max(1, round(r0 + (page - o0) * (r1 - r0) / (o1 - o0)))
    return anchors[-1][0]


def map_state_pages(state, convert):
    state = json.loads(json.dumps(state))
    if isinstance(state.get('page'), int):
        state['page'] = convert(state['page'])
    for annotation in state.get('annotations', []):
        if isinstance(annotation.get('page'), int):
            annotation['page'] = convert(annotation['page'])
    state['bookmarks'] = [convert(p) if isinstance(p, int) else p for p in state.get('bookmarks', [])]
    return state


def reader_state_for_display(key, state):
    # Older saves projected LaTeX page numbers to source pages in storage.
    # Recover approximate display pages on read, without rewriting old records.
    if key.endswith(':retypeset') and state.get('page_space') != 'retypeset':
        anchors = RETYPESET_MAPS.get(key.rsplit(':', 1)[0])
        if anchors:
            state = map_state_pages(state, lambda p: original_to_retypeset(p, anchors))
            state['page_space'] = 'retypeset'
    return state


def annotation_reset_at(store):
    path = store.root / 'annotation-reset.json'
    return json.loads(path.read_text())['reset_at'] if path.is_file() else 0

EVENT_KINDS = {'session', 'page_view', 'zoom', 'search', 'annotate_add', 'annotate_delete', 'bookmark', 'dispute', 'ask'}
SIGNAL_KINDS = {'question', 'understood', 'link', 'attention'}
MAX_ANNOTATIONS = 20000
MAX_BOOKMARKS = 5000
COMMIT_EVERY = 900
DISTILL_INTERVAL = 600
ASK_STREAM_KEEPALIVE = 15
ASK_SYSTEM = BOOK_SYSTEM

DISTILL_MIN_SIGNALS = 5
QUESTION_PATTERN = re.compile(r'[?？]|为什么|怎么|如何|是否|什么意思|区别')

DISTILL_SYSTEM = '''你是个人学习系统的记忆蒸馏器。根据"当前画像"和"新增信号"更新对学生认知的判断。
只依据信号证据推断，不脑补；证据不足就保持现状。判断要具体可行动（提到概念名和具体表现），每条不超过80字。
中文输出，只返回 JSON 对象：
{"beliefs":[{"id":123,"text":"...","action":"update"} 表示更新已有判断；
{"text":"...","sources":[信号id...],"action":"add"} 表示新增（sources 必须来自新增信号的 id）；
{"id":123,"action":"drop"} 表示证据已不支持该判断。}
最多保留 20 条判断，合并明显重复的。学生否认过的判断不得复活。'''


def install(app, store, pipeline):
    book_harness = BookHarness(store)
    ledger_dir = store.root / 'memory'
    ledger_dir.mkdir(parents=True, exist_ok=True)
    ledger = ledger_dir / 'events.jsonl'
    ledger_state = {'last_commit': 0.0, 'task': None}
    spark = getattr(pipeline, 'spark', None)
    ask_router = AskRouter(store, spark)
    pictures = visualize.Pictures(store, ask_router)
    reviews = Reviews(store, ask_router)

    def commit_ledger():
        try:
            if not (ledger_dir / '.git').exists():
                subprocess.run(['git', 'init', '-q'], cwd=ledger_dir, check=True)
            subprocess.run(['git', 'add', '-A'], cwd=ledger_dir, check=True)
            subprocess.run(['git', '-c', 'user.email=memory@book.knotera.cn', '-c', 'user.name=book-memory',
                            'commit', '-q', '-m', time.strftime('memory %Y-%m-%d %H:%M')],
                           cwd=ledger_dir, check=True, capture_output=True)
        except Exception:
            pass  # The ledger is a best-effort mirror; SQLite stays the source of truth.
        ledger_state['last_commit'] = time.time()

    def schedule_commit():
        if ledger_state['task'] and not ledger_state['task'].done():
            return
        delay = max(0.0, COMMIT_EVERY - (time.time() - ledger_state['last_commit']))

        async def run():
            await asyncio.sleep(delay)
            await asyncio.to_thread(commit_ledger)
        ledger_state['task'] = asyncio.create_task(run())

    def subject_of(doc_id):
        row = store.one('SELECT m.subject_id FROM library_materials m WHERE m.document_id=?', (doc_id,))
        return row['subject_id'] if row else None

    def knowledge_points(doc_id):
        """Nearest-anchor concept list for a document from its organization job."""
        points = []
        for job in store.rows("SELECT data FROM jobs WHERE document_id=? AND mode='organize' ORDER BY updated DESC", (doc_id,)):
            try:
                result = json.loads(job['data']).get('result') or {}
                points = [{'page': p['page'], 'text': p['text']} for p in result.get('knowledge_points', [])]
            except ValueError:
                continue
            if points:
                break
        return points

    def anchor_concept(doc_id, page, fallback):
        best, distance = None, None
        for point in knowledge_points(doc_id):
            gap = abs(point['page'] - page)
            if distance is None or gap < distance:
                best, distance = point['text'], gap
        return best if distance is not None and distance <= 2 else (fallback or '')[:60]

    # Set by api.py once the knots are installed: (subject_id, doc_id, page, text) → {'id', 'name'} or None.
    knots = {'anchor': None}
    # Set by classroom/demo.py: () → the demo visitor a request is for, or None. A visitor's own reading stands in for
    # the profile (learner()), and their asks are theirs to keep for a while (started(), recorded()), not the ledger's.
    demo = {'visitor': None}
    visitor = lambda: demo['visitor']() if demo['visitor'] else None

    def anchor(subject_id, doc_id, page, text):
        """Where a signal on this page belongs: the knot tied here, named as the concept; without one, the
        nearest knowledge point within two pages, or the text itself."""
        found = knots['anchor'](subject_id, doc_id, page, text) if knots['anchor'] and subject_id else None
        if found:
            return found['id'], found['name']
        return None, anchor_concept(doc_id, page, text)

    def add_signal(src, subject_id, doc_id, page, concept, kind, weight, evidence, knot_id=None):
        now = time.time()
        with store.connect() as c:
            c.execute('INSERT OR IGNORE INTO signals(src,subject_id,doc_id,page,concept,kind,weight,evidence,created,valid_from,knot_id) '
                      'VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                      (src, subject_id, doc_id, page, concept, kind, weight,
                       json.dumps(evidence, ensure_ascii=False), now, now, knot_id))

    def src_like(prefix):
        # Annotation ids come from clients; keep LIKE wildcards literal.
        return prefix.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'

    def retire_signal(src_prefix):
        store.execute("UPDATE signals SET valid_until=? WHERE src LIKE ? ESCAPE '\\' AND valid_until IS NULL",
                      (time.time(), src_like(src_prefix)))

    def annotation_content(annotation):
        # Studia stores highlighted text as `quote`; the native reader as `text`.
        selected = next((v for v in (annotation.get('quote'), annotation.get('text')) if isinstance(v, str) and v.strip()), '')
        comment = annotation.get('comment') if isinstance(annotation.get('comment'), str) else ''
        return selected.strip(), comment.strip()

    def annotation_kinds(annotation):
        _, comment = annotation_content(annotation)
        color = annotation.get('color')
        kinds = {}
        # Only the reader's own note can ask a question; highlighted book text
        # such as "判断是否收敛" must not turn every highlight into one.
        if color == 'pink' or QUESTION_PATTERN.search(comment):
            kinds['question'] = 2
        if color == 'green':
            kinds['understood'] = 1
        if color == 'blue':
            kinds['link'] = 1
        return kinds

    def annotation_signals(doc_id, previous, current):
        """Keep annotation signals in step with additions, edits and removals."""
        subject = subject_of(doc_id)
        old = {a.get('id'): a for a in (previous or {}).get('annotations', []) if isinstance(a, dict)}
        seen = set()
        for annotation in current.get('annotations', []):
            if not isinstance(annotation, dict) or not isinstance(annotation.get('id'), str):
                continue
            ann_id = annotation['id']
            seen.add(ann_id)
            before = old.get(ann_id)
            if before is not None and (annotation_content(before), annotation_kinds(before)) == \
                    (annotation_content(annotation), annotation_kinds(annotation)):
                continue
            wanted = annotation_kinds(annotation)
            stale = annotation_kinds(before) if before is not None else {}
            for kind in stale.keys() - wanted.keys():
                retire_signal(f'ann:{ann_id}:{kind}')
            page = annotation.get('page')
            selected, comment = annotation_content(annotation)
            text = ' '.join(filter(None, [selected, comment]))[:160]
            for kind, weight in wanted.items():
                src = f'ann:{ann_id}:{kind}'
                if store.one("SELECT id FROM signals WHERE (src=? OR src LIKE ? ESCAPE '\\') AND valid_until IS NULL",
                             (src, src_like(src + ':'))):
                    continue
                if store.one('SELECT id FROM signals WHERE src=?', (src,)):
                    # Re-marked after an earlier retirement: a fresh row keeps history
                    # and is picked up by the next distillation.
                    src = f'{src}:{time.time_ns()}'
                knot_id, concept = anchor(subject, doc_id, page, selected or comment)
                add_signal(src, subject, doc_id, page, concept, kind, weight,
                           {'annotation_id': ann_id, 'page': page, 'quote': text}, knot_id)
        for gone in old.keys() - seen:
            if isinstance(gone, str):
                retire_signal(f'ann:{gone}:')

    def revisit_signals(batch_rows):
        counts = {}
        for _, _, doc_id, page, _ in batch_rows:
            if page and doc_id:
                counts[(doc_id, page)] = counts.get((doc_id, page), 0) + 1
        for (doc_id, page) in counts:
            total = store.one('SELECT count(*) n FROM memory_events WHERE kind=? AND doc_id=? AND page=?',
                              ('page_view', doc_id, page))
            if total['n'] >= 3:
                subject = subject_of(doc_id)
                knot_id, concept = anchor(subject, doc_id, page, None)
                add_signal(f'revisit:{doc_id}:{page}', subject, doc_id, page,
                           concept or f'第 {page} 页', 'attention', min(total['n'], 9),
                           {'page_views': total['n'], 'note': '同一页被多次回读'}, knot_id)

    async def distill(subject_id, force=False):
        """Fold new signals into profile beliefs via the LLM, keeping evidence links."""
        row = store.one('SELECT * FROM profile WHERE subject_id=?', (subject_id,))
        pending = store.rows('SELECT * FROM signals WHERE subject_id=? AND id>? ORDER BY id',
                             (subject_id, row['consumed_id'] if row else 0))
        if not pending:
            return False
        if not force and len(pending) < DISTILL_MIN_SIGNALS:
            return False
        if row and row['distilling']:
            return False
        store.execute('INSERT INTO profile(subject_id,updated) VALUES(?,?) ON CONFLICT(subject_id) DO UPDATE SET distilling=1',
                      (subject_id, time.time()))
        try:
            beliefs = json.loads(row['beliefs']) if row and row['beliefs'] else []
            context = {
                'subject': (store.one('SELECT name FROM library_subjects WHERE id=?', (subject_id,)) or {'name': ''})['name'],
                'current_beliefs': [{'id': b['id'], 'text': b['text']} for b in beliefs],
                'new_signals': [{'id': s['id'], 'kind': s['kind'], 'concept': s['concept'], 'knot': s['knot_id'],
                                 'page': s['page'], 'evidence': json.loads(s['evidence']),
                                 'time': time.strftime('%m-%d %H:%M', time.localtime(s['created']))}
                                for s in pending],
            }
            raw = await spark.analyze(DISTILL_SYSTEM, context)
            proposed = json.loads(re.sub(r'^```(?:json)?\s*|\s*```$', '', raw.strip()))
            by_id = {b['id']: b for b in beliefs}
            next_id = max((b['id'] for b in beliefs), default=0) + 1
            for item in proposed.get('beliefs', [])[:20]:
                action = item.get('action')
                if action == 'drop' and item.get('id') in by_id:
                    by_id[item['id']]['status'] = 'retired'
                elif action == 'update' and item.get('id') in by_id:
                    by_id[item['id']].update(text=str(item.get('text', by_id[item['id']]['text']))[:120], updated=time.time())
                elif action == 'add':
                    sources = [s for s in item.get('sources', []) if isinstance(s, int)]
                    by_id[next_id] = {'id': next_id, 'text': str(item.get('text', ''))[:120],
                                      'sources': sources, 'status': 'active', 'updated': time.time()}
                    next_id += 1
            beliefs = [b for b in by_id.values() if b.get('status') != 'retired']
            store.execute('UPDATE profile SET beliefs=?, consumed_id=?, updated=?, distilling=0 WHERE subject_id=?',
                          (json.dumps(beliefs, ensure_ascii=False), pending[-1]['id'], time.time(), subject_id))
            with ledger.open('a', encoding='utf-8') as f:
                f.write(json.dumps({'ts': time.time(), 'kind': 'distill', 'subject': subject_id,
                                    'beliefs': beliefs}, ensure_ascii=False) + '\n')
            schedule_commit()
            return True
        except Exception:
            store.execute('UPDATE profile SET distilling=0 WHERE subject_id=?', (subject_id,))
            raise

    async def distill_due():
        """One background round; a failing subject must not starve the others."""
        for subject in store.rows('SELECT DISTINCT subject_id FROM signals WHERE subject_id IS NOT NULL AND valid_until IS NULL'):
            try:
                await distill(subject['subject_id'])
            except Exception:
                pass

    async def distill_loop():
        while True:
            # Wait first so restarts do not burst model calls.
            await asyncio.sleep(DISTILL_INTERVAL)
            await distill_due()

    background = {'task': None}

    def start_background():
        # Runs from the app lifespan after the worker lock is held, so a flag
        # left by an interrupted distillation belongs to no live worker.
        store.execute("UPDATE ask_executions SET status='interrupted',error='服务重启中断了此任务，请重新提问。',updated=? WHERE status='running'", (time.time(),))
        store.execute('UPDATE profile SET distilling=0 WHERE distilling!=0')
        background['task'] = asyncio.create_task(distill_loop())

    async def stop_background():
        for pending in list(ask_tasks): pending.cancel()
        if ask_tasks: await asyncio.gather(*list(ask_tasks), return_exceptions=True)
        task, background['task'] = background['task'], None
        if task:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    def state_key(doc_id, variant):
        # Legacy demo states remain supported on the owner's instance. Isolated
        # beta workers only accept states for PDFs present in their own Store.
        if os.environ.get('CLASSROOM_REQUIRE_KNOWN_DOCUMENTS') == '1' and not store.document(doc_id):
            raise HTTPException(404, '未找到 PDF。')
        if variant not in ('', 'original', 'retypeset'):
            raise HTTPException(422, '未知的阅读版本。')
        return f'{doc_id}:retypeset' if variant == 'retypeset' else doc_id

    async def json_body(request, limit, message):
        raw = await request.body()
        if len(raw) > limit:
            raise HTTPException(413, '阅读状态过大。')
        try:
            return json.loads(raw)
        except ValueError:
            raise HTTPException(422, message)

    def check_state(body):
        if not isinstance(body, dict) or not isinstance(body.get('annotations'), list) \
                or len(body['annotations']) > MAX_ANNOTATIONS \
                or not isinstance(body.get('bookmarks'), list) or len(body['bookmarks']) > MAX_BOOKMARKS \
                or not isinstance(body.get('page'), int) or not 1 <= body['page'] <= 100000:
            raise HTTPException(422, '阅读状态格式不正确。')

    def check_reset(body):
        reset_at = annotation_reset_at(store)
        received_reset = body.get('annotation_reset_at', 0)
        if reset_at and (not isinstance(received_reset, (int, float)) or received_reset < reset_at):
            raise HTTPException(409, '批注已清空，请刷新页面后继续阅读。')

    def edition_anchors(doc_id, variant):
        if variant != 'retypeset':
            return None
        anchors = page_map(store, doc_id, RETYPESET_MAPS.get(doc_id))
        if not anchors:
            raise HTTPException(422, '这本书尚未配置重排版页码映射。')
        return anchors

    def after_state_write(doc_id, anchors, previous, state):
        try:
            # Only memory signals use source-page coordinates; storage keeps the edition's own pages.
            signal_body = map_state_pages(state, lambda p: retypeset_to_original(p, anchors)) if anchors else state
            annotation_signals(doc_id, previous or {}, signal_body)
        except Exception:
            pass
        schedule_commit()

    @app.get('/api/documents/{doc_id}/reader-state')
    async def reader_state(doc_id: str, variant: str = ''):
        key = state_key(doc_id, variant)
        row = store.one('SELECT data, updated FROM reader_state WHERE doc_id=?', (key,))
        if not row:
            reset_at = annotation_reset_at(store)
            if reset_at:
                return {'page': 1, 'annotations': [], 'bookmarks': [], 'updated': reset_at,
                        'annotation_reset_at': reset_at}
            raise HTTPException(404, '尚无保存的阅读进度。')
        state = reader_state_for_display(key, json.loads(row['data']))
        state['updated'] = row['updated'] * 1000
        if annotation_reset_at(store):
            state['annotation_reset_at'] = annotation_reset_at(store)
        return state

    @app.put('/api/documents/{doc_id}/reader-state')
    async def save_reader_state(doc_id: str, request: Request, variant: str = ''):
        """Replace the whole state; last write wins by the client's `updated` (ms)."""
        key = state_key(doc_id, variant)
        body = await json_body(request, 4 * 1024 * 1024, '阅读状态不是有效的 JSON。')
        check_state(body)
        check_reset(body)
        anchors = edition_anchors(doc_id, variant)
        if anchors:
            # Keep display pages and rectangles in the same edition.
            body['page_space'] = 'retypeset'
        previous = store.one('SELECT data FROM reader_state WHERE doc_id=?', (key,))
        try:
            updated = float(body.get('updated') or 0) / 1000 or time.time()
        except (TypeError, ValueError):
            raise HTTPException(422, '阅读状态格式不正确。')
        with store.connect() as c:
            saved = c.execute('INSERT INTO reader_state(doc_id,data,updated) VALUES(?,?,?) '
                              'ON CONFLICT(doc_id) DO UPDATE SET data=excluded.data, updated=excluded.updated '
                              'WHERE excluded.updated>=reader_state.updated',
                              (key, json.dumps(body, ensure_ascii=False), updated)).rowcount > 0
            current = c.execute('SELECT updated FROM reader_state WHERE doc_id=?', (key,)).fetchone()['updated']
        if saved:
            after_state_write(doc_id, anchors, json.loads(previous['data']) if previous else {}, body)
        # A stale write keeps the newer server copy; `stale` tells the client to reload it.
        return {'ok': True, 'saved': saved, 'stale': not saved, 'updated': current * 1000}

    @app.patch('/api/documents/{doc_id}/reader-state')
    async def patch_reader_state(doc_id: str, request: Request, variant: str = ''):
        """Apply annotation, page and bookmark operations to the server copy.

        Unlike PUT, edits from different devices merge per annotation instead of
        the newest whole state replacing the other.
        """
        key = state_key(doc_id, variant)
        body = await json_body(request, 4 * 1024 * 1024, '阅读状态修改不是有效的 JSON。')
        ops = body.get('ops') if isinstance(body, dict) else None
        if not isinstance(ops, list) or not 1 <= len(ops) <= 500 or any(not isinstance(op, dict) for op in ops):
            raise HTTPException(422, '请提供 1–500 项阅读状态修改。')
        check_reset(body)
        anchors = edition_anchors(doc_id, variant)
        with store.connect() as c:
            row = c.execute('SELECT data, updated FROM reader_state WHERE doc_id=?', (key,)).fetchone()
            previous = json.loads(row['data']) if row else None
            state = reader_state_for_display(key, json.loads(row['data'])) if row else \
                {'page': 1, 'annotations': [], 'bookmarks': []}
            annotations = [a for a in state.get('annotations', []) if isinstance(a, dict)]
            bookmarks = list(state.get('bookmarks', []))
            for op in ops:
                kind = op.get('op')
                if kind == 'put':
                    annotation = op.get('annotation')
                    if not isinstance(annotation, dict) or not isinstance(annotation.get('id'), str) \
                            or not 1 <= len(annotation['id']) <= 160:
                        raise HTTPException(422, '批注需要 1–160 字符的 id。')
                    index = next((i for i, a in enumerate(annotations) if a.get('id') == annotation['id']), None)
                    if index is None:
                        annotations.append(annotation)
                    else:
                        annotations[index] = annotation
                elif kind == 'delete':
                    annotations = [a for a in annotations if a.get('id') != op.get('id')]
                elif kind == 'page':
                    state['page'] = op.get('page')
                elif kind == 'bookmark':
                    page = op.get('page')
                    if not isinstance(page, int) or not isinstance(op.get('on'), bool):
                        raise HTTPException(422, '书签修改需要页码和开关。')
                    bookmarks = [p for p in bookmarks if p != page] + ([page] if op['on'] else [])
                else:
                    raise HTTPException(422, '未知的阅读状态修改。')
            state |= {'annotations': annotations, 'bookmarks': bookmarks}
            check_state(state)
            if anchors:
                state['page_space'] = 'retypeset'
            if isinstance(body.get('annotation_reset_at'), (int, float)):
                state['annotation_reset_at'] = body['annotation_reset_at']
            # Server time orders merged writes, never before the copy it was built on.
            updated = max(time.time(), row['updated'] + 0.001 if row else 0)
            state['updated'] = updated * 1000
            c.execute('INSERT INTO reader_state(doc_id,data,updated) VALUES(?,?,?) '
                      'ON CONFLICT(doc_id) DO UPDATE SET data=excluded.data, updated=excluded.updated',
                      (key, json.dumps(state, ensure_ascii=False), updated))
        after_state_write(doc_id, anchors, previous, state)
        if annotation_reset_at(store):
            state['annotation_reset_at'] = annotation_reset_at(store)
        return state

    @app.post('/api/memory/events')
    async def memory_events(request: Request):
        raw = await request.body()
        if len(raw) > 256 * 1024:
            raise HTTPException(413, '事件批量过大。')
        try:
            batch = json.loads(raw)
        except ValueError:
            raise HTTPException(422, '事件不是有效的 JSON。')
        if not isinstance(batch, list) or not batch or len(batch) > 200 \
                or any(not isinstance(e, dict) for e in batch):
            raise HTTPException(422, '事件批量不合法。')
        now = time.time()
        rows = []
        for event in batch:
            kind = event.get('kind')
            if kind not in EVENT_KINDS:
                continue
            page = event.get('page')
            rows.append((float(event.get('ts') or now), kind, str(event.get('doc_id') or '')[:128],
                         page if isinstance(page, int) and 0 < page <= 100000 else None,
                         json.dumps(event.get('payload') or {}, ensure_ascii=False)[:4000]))
        if not rows:
            return {'ok': True, 'stored': 0}
        with store.connect() as c:
            c.executemany('INSERT INTO memory_events(ts,kind,doc_id,page,payload) VALUES(?,?,?,?,?)', rows)
        with ledger.open('a', encoding='utf-8') as f:
            for ts, kind, doc_id, page, payload in rows:
                f.write(json.dumps({'ts': ts, 'kind': kind, 'doc': doc_id, 'page': page,
                                    'data': json.loads(payload)}, ensure_ascii=False) + '\n')
        try:
            revisit_signals(rows)
        except Exception:
            pass
        schedule_commit()
        return {'ok': True, 'stored': len(rows)}

    @app.get('/api/memory/timeline')
    async def timeline(days: int = 30):
        since = time.time() - max(1, min(90, days)) * 86400
        rows = store.rows('SELECT ts,kind,doc_id,page,payload FROM memory_events WHERE ts>=? ORDER BY ts,id', (since,))
        names = {d['id']: d['name'] for d in store.rows('SELECT id,name FROM documents')}
        sessions = []
        current = None
        for row in rows:
            payload = json.loads(row['payload'] or '{}')
            gap = row['ts'] - (current['end'] if current else 0)
            if current is None or gap > 1800 or (row['doc_id'] and current['doc_id'] and row['doc_id'] != current['doc_id']):
                current = {'start': row['ts'], 'end': row['ts'], 'doc_id': row['doc_id'], 'pages': [],
                           'dwell': 0.0, 'annotations': 0, 'questions': 0, 'searches': []}
                sessions.append(current)
            current['end'] = row['ts']
            if row['kind'] == 'page_view':
                if isinstance(row['page'], int):
                    current['pages'].append(row['page'])
                current['dwell'] += float(payload.get('dwell') or 0)
            elif row['kind'] == 'annotate_add':
                current['annotations'] += 1
                if payload.get('color') == 'pink':
                    current['questions'] += 1
            elif row['kind'] == 'search' and payload.get('query'):
                current['searches'].append(str(payload['query'])[:80])
        for session in sessions:
            session['pages'] = sorted(set(session['pages']))
            session['dwell'] = round(session['dwell'])
            session['searches'] = session['searches'][:8]
            session['title'] = names.get(session['doc_id']) or ('本地导入文件' if session['doc_id'] else '未命名资料')
        sessions.reverse()
        return {'sessions': sessions}

    async def prepare_ask(request):
        """Fast request checks; failures return a plain HTTP error before any streaming starts."""
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(422, '问题格式不正确。')
        if not isinstance(body, dict):
            raise HTTPException(422, '问题格式不正确。')
        doc_id = str(body.get('doc_id') or '')[:128]
        variant = 'retypeset' if body.get('rt_page') is not None else 'original'
        display_page = body.get('rt_page') if variant == 'retypeset' else body.get('page')
        question = str(body.get('question') or '').strip()
        if body.get('model_mode', 'auto') not in ('auto', 'deep'):
            raise HTTPException(422, '未知的回答模式。')
        if not doc_id or isinstance(display_page, bool) or not isinstance(display_page, int) or display_page < 1 or not 1 <= len(question) <= 4000:
            raise HTTPException(422, '请提供有效页码和问题（最多 4000 字）。')
        document = store.document(doc_id)
        if not document:
            raise HTTPException(404, '未找到这份资料。')
        if store.one('SELECT id FROM library_materials WHERE document_id=? AND trashed_at IS NOT NULL', (doc_id,)) and not store.one('SELECT id FROM library_materials WHERE document_id=? AND trashed_at IS NULL', (doc_id,)):
            raise HTTPException(422, '这份资料已移入废纸篓，请先恢复。')
        # the reader's handwriting, drawn into a picture, that the question is about; only a model that sees images reads it
        ink_image = ink_image_value(body.get('ink_image'))
        if ink_image and not max_key():
            raise HTTPException(422, '读手写需要能看图的模型，这台服务器没有配置。可以把问题打成字再问。')
        history, omitted, parent = book_harness.history(doc_id, body.get('parent_ask_id'))
        # 「按复核意见修改」: a follow-up to the reviewed answer, which Max rewrites from the review's issues
        revision = None
        if body.get('revise') is True:
            issues = reviews.revisable(parent['id']) if parent else None
            if not issues:
                raise HTTPException(422, '这次回答没有可以采纳的复核意见。')
            question = '按复核意见修改'
            revision = {'of': parent['id'], 'issues': issues,
                        'answer': {'answer': parent['answer'], 'cites': json.loads(parent.get('cites') or '[]')}}
        rect = rect_value(body.get('rect'))
        if rect is None and parent and body.get('inherit_selection') is True:
            old = json.loads(parent.get('reader_context') or '{}')
            if old.get('page', parent['page']) == display_page and (old.get('variant') or 'original') == variant:
                rect = rect_value(old.get('rect'))
        translation = None
        reference = body.get('translation_ref')
        if not reference and parent:
            old=json.loads(parent.get('reader_context') or '{}')
            if old.get('page')==display_page and (old.get('variant') or 'original')==variant:
                reference=old.get('translation_ref')
        if reference:
            if not isinstance(reference,str): raise HTTPException(422,'译文引用无效。')
            row = store.one('SELECT doc_id,data FROM translation_chunks WHERE id=?',(reference,))
            if not row or row['doc_id'] != doc_id: raise HTTPException(422,'译文不属于这份资料。')
            value=json.loads(row['data'])
            if value['variant']!=variant or value['page']!=display_page: raise HTTPException(422,'译文版本或页码不一致。')
            path=book_harness._path(document,variant);stat=path.stat()
            if value['fingerprint'] != [str(path),stat.st_size,stat.st_mtime_ns]: raise HTTPException(409,'原文件已更新，请重新翻译再提问。')
            block=value['block'];rect=block['rect']
            selected=body.get('translated_selection') or ''
            if not isinstance(selected,str) or len(selected)>4000 or selected and re.sub(r'\s+|[*_`#]', '', selected) not in re.sub(r'\s+|[*_`#]', '', block['translation']):
                raise HTTPException(422,'所选译文与保存的结果不一致。')
            translation={'reference':reference,'source':block['source'],'text':block['translation'],'selected_text':selected}
        return SimpleNamespace(body=body, doc_id=doc_id, variant=variant, display_page=display_page, question=question,
                               document=document, history=history, omitted=omitted, rect=rect, parent=parent, translation=translation,
                               revision=revision, ink_image=ink_image)

    async def model_answer(context, emit, route, image=None):
        """The model's raw reply; with `emit`, answer text is forwarded as it is written."""
        pieces, reader = [], AnswerStream()
        # the model that answers lays its answer out (layout.py), unless BOOK_LAYOUT keeps components from it
        async for piece in ask_router.stream(layout.system(ASK_SYSTEM, route.get('selected')), context, route, image, streaming=emit is not None):
            if piece is None:
                # The provider switched models mid-answer; the partial text is void.
                pieces, reader = [], AnswerStream()
                if emit:
                    emit({'type': 'reset'})
                continue
            pieces.append(piece)
            text = reader.feed(piece)
            if text and emit:
                emit({'type': 'delta', 'text': text})
        return ''.join(pieces)

    async def answer_ask(p, started, emit=None):
        """Ground, ask the model, verify citations and record the turn."""
        def stage(name):
            event = {'type': 'stage', 'stage': name}
            if emit: emit(event)
            elif hasattr(p, 'progress'): p.progress(event)
        stage('grounding')
        doc_id, variant, display_page, question, rect = p.doc_id, p.variant, p.display_page, p.question, p.rect
        sources, grounding = await book_harness.evidence(p.document, variant, display_page, None if p.translation else rect, question, p.history,
                                                         **({'allow_visual': True} if max_key() else {}))
        if p.translation:
            sources.insert(0,{'id':'selection','page':display_page,'variant':variant,'rect':rect,'text':p.translation['source'],'extraction':'verified_translation_source'})
            grounding.update(selected_text=p.translation['source'],requires_image=False,rect=rect)
        subject = subject_of(doc_id)
        guest = visitor()
        if guest:
            beliefs, learner = guest.learner(doc_id, display_page, rect)
        else:
            profile_row = store.one('SELECT beliefs FROM profile WHERE subject_id=?', (subject,)) if subject else None
            query_tokens = tokens(question + ' ' + grounding['selected_text'][:1000])
            beliefs = [b['text'] for b in (json.loads(profile_row['beliefs']) if profile_row and profile_row['beliefs'] else [])
                       if b.get('status') == 'active' and tokens(b.get('text', '')) & query_tokens][:3]
        previous_state = json.loads(p.parent.get('reader_context') or '{}').get('discussion_state', {}) if p.parent else {}
        if previous_state.get('variant') != variant or previous_state.get('page') != display_page:
            previous_state = {}
        context = {'discussion_state_unverified': previous_state, 'document': p.document['name'], 'edition': variant, 'page': display_page,
                   'selected_source': 'selection' if rect else None,
                   'selection_warning': grounding['warnings'], 'sources': sources,
                   'student_beliefs_unverified': beliefs, 'history': p.history, 'history_omitted': p.omitted,
                   'question': question}
        if guest:
            context['learner_unverified'] = learner['context']
            grounding['learner'] = learner['used']
        if p.translation:
            context['translation_view']={'text':p.translation['text'],'selected_text':p.translation['selected_text'],'instruction':'译文是机器翻译，解释或判断译法时以 sources 中的原文为准；引用原文，不把译文当作证据。'}
        stage('routing')
        mode = p.body.get('model_mode', 'auto')
        decisions, rounds = [], []
        if p.revision:
            # a revision the reader asked for is not routed again: Max, when there is a key, rewrites the reviewed answer
            route = {'mode': 'revise', 'selected': 'max' if max_key() else 'local', 'recommended': 'max', 'reason': 'revision',
                     'action': 'answer', 'attempts': [], 'max_available': bool(max_key())}
            context.update(candidate_answer=p.revision['answer'], review_issues=p.revision['issues'],
                           revision_instruction='只对复核指出的问题进行核实和修正，必要时明确承认无法证明。复核意见也可能有错，不得盲从；给出修正后的完整回答，只返回规定的回答 JSON。')
        else:
            # Search phrases are written while Jev decides, and used only if it asks for more of the book.
            ahead = ask_router.may_retrieve(mode) and not grounding.get('requires_image')
            planning = asyncio.create_task(ask_router.search_queries(dict(context))) if ahead else None
            route = await ask_router.decide(context, mode)
            try:
                for round_number in (1, 2):
                    decisions.append({k: route.get(k) for k in ('action','task','selected','reason','jev_ms','jev_usage','decision')})
                    if grounding.get('requires_image') or route.get('action') not in ('retrieve',): break
                    stage('retrieving')
                    queries, planned = await (planning or ask_router.search_queries(context))
                    planning = None
                    sources, expansion = await book_harness.expand(p.document, variant, display_page, question, sources, round_number,
                                                                   queries=queries)
                    expansion['query_model'] = planned
                    rounds.append(expansion)
                    context.update(sources=sources, retrieval_rounds=rounds)
                    if not expansion['added_ids']: break
                    stage('routing')
                    if ahead and round_number == 1:
                        planning = asyncio.create_task(ask_router.search_queries(dict(context)))
                    route = await ask_router.decide(context, mode)
            finally:
                if planning: planning.cancel()
        route['decisions'] = decisions
        p.route = route
        grounding.update(retrieval_rounds=rounds, source_count=len(sources),
                         retrieved_pages=sorted({b['page'] for b in sources if abs(b['page']-display_page)>1}))
        if grounding.get('requires_image'):
            route.update(selected='max', recommended='max', needs_image=True, action='inspect', reason='unreadable_text')
        if p.ink_image:
            # handwriting is read by a model that sees images, and is answered, not searched for
            route.update(selected='max', recommended='max', needs_image=True, reason='handwriting')
            if route.get('action') in ('retrieve', 'clarify'): route.update(action='answer')
        if route.get('context_insufficient') and not grounding.get('requires_image'):
            context['context_instruction'] = '相关上下文可能不足。先指出缺少哪个条件或步骤并请用户补充，不要假设缺失条件。'
        image = None
        if route['selected'] == 'max' and (route.get('needs_image') or route.get('action') == 'inspect' or grounding.get('requires_image') or (route.get('mode') == 'deep' and rect)):
            stage('inspecting')
            image = await asyncio.to_thread(book_harness.page_image, p.document, variant, display_page)
            context['image_reference'] = {'page': display_page, 'variant': variant, 'selection': rect,
                'instruction': '附图是当前阅读页。引用只能使用 sources 中核验过的文字；仅从图中读到的内容请说明来自图像且不要虚构引用。'}
        if p.ink_image:
            context['handwriting_reference'] = {'page': display_page, 'variant': variant, 'instruction':
                '附图里最后一张是读者在笔记页上圈出的手写内容（白底）。把它当作读者写下的问题或笔记来读：先转写成文字再回答；'
                '读不清的地方请直说，不要猜。引用仍只能使用 sources 中核验过的文字。'}
            image = [picture for picture in (image, p.ink_image) if picture]
        # Retrieval is bounded: a router still asking for more once it is spent is unsure, which is no reason to
        # withhold an answer. The model answers from what was found and says what is missing.
        if route.get('action') == 'retrieve':
            route.update(action='answer', action_policy='answer_after_retrieval')
            context['context_instruction'] = ('已在本书中补充检索，仍可能缺少前提或定位。先回答能确定的部分，'
                                              '明确指出缺少哪个条件、步骤或定义，再请用户补充；不要假设缺失条件。')
        # No model here can look at the page: answer from the recognised text, and say its symbols may be wrong.
        if route.get('action') == 'inspect' and not max_key():
            route.update(action='answer', action_policy='inspect_unavailable')
            grounding['warnings'].append('公式符号可能识别不全，本次按识别文字回答；请对照原文核对符号。')
        # Only a router sure the question names nothing identifiable gets the request to point at it.
        clarify = route.get('action') == 'clarify'
        # A picture when the decision model judges one would help: written while the answer is, shown under it.
        picture_decision = None
        if not clarify and not grounding.get('requires_image') and not p.translation and not p.revision and visualize.configured():
            earlier = [h['id'] for h in p.history]
            drawn = bool(earlier) and bool(store.one(f"SELECT 1 FROM ask_visuals WHERE status IN ('pending','ready') AND ask_id IN ({','.join('?' * len(earlier))})", earlier))
            brief = visualize.brief(context)
            def draw(writer):
                if getattr(p, 'abandoned', False): return
                p.picture = asyncio.create_task(pictures.write(brief, writer))
                p.picture.add_done_callback(lambda t: t.cancelled() or t.exception())   # read even if never attached
            if 'visualize' not in route and route.get('mode') == 'deep':
                # 深入分析 was not routed by Jev: it is asked about the picture while Max answers, and drawing starts
                # as soon as it says yes
                picture_decision = p.picture_decision = asyncio.create_task(ask_router.picture_wanted(context))
                def decided(t):
                    if t.cancelled() or t.exception() is not None: return
                    route['visualize'] = t.result()
                    if visualize.wanted(route, question, drawn): draw('max')
                picture_decision.add_done_callback(decided)
            elif visualize.wanted(route, question, drawn):
                draw('max' if route.get('mode') == 'deep' else route.get('picture_writer') or 'local')
        repaired = False
        if clarify:
            stage('clarifying')
            result = {'answer': '我还没能准确定位你所指的公式、步骤或定理条件。请框选具体那一段，或补充公式／定理编号和完整条件，我再继续解释。', 'cites': []}
            route['actual_model'] = 'clarification'
        else:
            stage('answering')
            raw = await model_answer(context, emit, route, image)
            try:
                result = parse_answer(raw)
            except ProviderError:
                repaired = True
                if emit: emit({'type': 'reset'})
                raw = await model_answer({**context, 'format_retry': '上次返回格式无法解析。请完整回答并只返回规定的 JSON 对象。'}, emit, route, image)
                result = parse_answer(raw)
        verification = {'status': 'not_requested', 'issues': [], 'revised': False}
        _, preliminary_rejected = check_citations(result.get('cites', []), sources)
        # Max reviews what was hard (or deep, or read from the page image), and any answer whose quotations did not match:
        # after the answer is recorded, so the reader does not wait for it (reviews.py)
        hard = route['difficulty'] == 'hard' if 'difficulty' in route else route.get('task') == 'reasoning'
        needs_review = not clarify and not p.revision and (hard or route.get('mode') == 'deep' or image is not None or preliminary_rejected)
        quote_issues = [{'kind': 'citation', 'detail': '部分引文未通过逐字匹配，请改为来源中的原句或删除该引用。', 'source_ids': []}] if preliminary_rejected else []
        if needs_review:
            verification = {'status': 'pending', 'issues': quote_issues, 'revised': False}
        elif p.revision:
            verification = {'status': 'revised_unverified', 'issues': [], 'revised': True}
        grounding['verification'] = verification
        cites, rejected = check_citations(result.get('cites', []), sources)
        answer = result['answer'].strip()
        grounding['layout'] = layout.summary(answer, cites)
        if rejected:
            grounding['warnings'].append('部分引用未通过原文匹配，已隐藏；推导仍需结合教材核对。')
        if verification['status'] in ('uncertain', 'revision_failed', 'unavailable', 'revised_unverified'):
            grounding['warnings'].append({'uncertain':'复核仍有疑点，请核对证明条件。', 'revision_failed':'修正未完成，当前回答仍需核对。',
                'unavailable':'本次未完成数学复核。', 'revised_unverified':'已按复核意见修正；这不是形式化证明验证。'}[verification['status']])
        grounding['history_turns'] = len(p.history)
        grounding['history_omitted'] = p.omitted
        tracked = p.body.get('track_question') is True
        # Only legacy memory anchors use approximate source-page mapping. Answer evidence never does.
        anchors = page_map(store, doc_id, RETYPESET_MAPS.get(doc_id)) if variant == 'retypeset' else None
        page = retypeset_to_original(display_page, anchors) if anchors else display_page
        selection = grounding['selected_text']
        parent_ask_id = p.body.get('parent_ask_id')
        reader_context = {'variant': 'retypeset' if variant == 'retypeset' else '', 'page': display_page,
                          'rect': rect, 'grounding': grounding, 'routing': route, 'parent_ask_id': parent_ask_id,
                          'discussion_state': {'variant': variant, 'page': display_page, 'focus': selection[:1800],
                            'question': question, 'verified_source_ids': [c['source_id'] for c in cites],
                            'unresolved_review_issues': verification['issues'], 'revision_status': verification['status'],
                            'note': '原文定位与未核实复核意见；不能作为已证明的数学结论。'}}
        if p.translation: reader_context['translation_ref']=p.translation['reference']
        now = time.time()
        with store.connect() as c:
            cur = c.execute('INSERT INTO ask_log(ts,doc_id,page,selection,question,answer,cites,is_question,reader_context,parent_id) VALUES(?,?,?,?,?,?,?,?,?,?)',
                            (now, doc_id, page, selection[:1000], question, answer, json.dumps(cites, ensure_ascii=False), int(tracked), json.dumps(reader_context, ensure_ascii=False), parent_ask_id))
            log_id = cur.lastrowid
            c.execute('INSERT INTO ask_runs VALUES(?,?,?,?)', (log_id, json.dumps(context, ensure_ascii=False),
                      json.dumps({'format_repaired': repaired, 'rejected_cites': rejected, 'accepted_cites': cites,
                                  'streamed': emit is not None, 'routing': route}, ensure_ascii=False),
                      round((time.monotonic()-started)*1000)))
            c.execute('INSERT INTO memory_events(ts,kind,doc_id,page,payload) VALUES(?,?,?,?,?)',
                      (now, 'ask', doc_id, page, json.dumps({'question': question[:120]}, ensure_ascii=False)))
        if tracked:
            knot_id, concept = anchor(subject, doc_id, page, question)
            add_signal(f'ask:{doc_id}:{log_id}', subject, doc_id, page, concept, 'question', 3,
                       {'quote': question, 'via': '仍有疑问'}, knot_id)
        if guest:
            guest.recorded(log_id)
        else:
            with ledger.open('a', encoding='utf-8') as f:
                f.write(json.dumps({'ts': now, 'kind': 'ask', 'doc': doc_id, 'page': page,
                                    'question': question, 'answer': answer}, ensure_ascii=False) + '\n')
            schedule_commit()
        if picture_decision and not picture_decision.done():
            await asyncio.wait([picture_decision])   # Jev answers in a fraction of the time the answer took
        visual, picture = None, getattr(p, 'picture', None)
        if picture:
            visual = pictures.attach(log_id, picture, route.get('visualize')); p.picture_attached = True
        if needs_review:
            reviews.start(log_id, context, result, image, quote_issues)
        if p.revision:
            reviews.revised(p.revision['of'], log_id)
        return {'id': log_id, 'answer': answer, 'cites': cites, 'recorded': True, 'grounding': grounding, 'routing': route,
                'parent_ask_id': parent_ask_id, 'visual': visual}

    ask_tasks, running_asks = set(), {}

    def begin_execution(p):
        ident = uuid.uuid4().hex
        request = {k: p.body[k] for k in ('doc_id','page','rt_page','rect','question','parent_ask_id','model_mode','track_question','translation_ref','translated_selection','inherit_selection','revise') if k in p.body}
        store.execute('INSERT INTO ask_executions(id,doc_id,request,status,stage,created,updated) VALUES(?,?,?,?,?,?,?)',
                      (ident, p.doc_id, json.dumps(request, ensure_ascii=False), 'running', 'grounding', time.time(), time.time()))
        if guest := visitor():
            guest.started(ident, request.get('model_mode', 'auto'))
        return ident

    async def execute_ask(p, ident, emit=None):
        stages = []
        def progress(event):
            if event['type'] == 'stage':
                stages.append({'stage': event['stage'], 'at': time.time()})
                store.execute('UPDATE ask_executions SET stage=?,updated=? WHERE id=?', (event['stage'], time.time(), ident))
            if emit: emit(event)
        p.progress = progress
        try:
            result = await answer_ask(p, time.monotonic(), progress if emit else None)
            store.execute("UPDATE ask_executions SET status='completed',stage='completed',result=?,trace=?,updated=? WHERE id=?",
                          (json.dumps(result, ensure_ascii=False), json.dumps({'stages': stages, 'routing': result.get('routing')}, ensure_ascii=False), time.time(), ident))
            return result
        except BaseException as exc:
            p.abandoned = True   # an answer that was never recorded keeps no picture, nor starts one
            for pending in (getattr(p, 'picture_decision', None), None if getattr(p, 'picture_attached', False) else getattr(p, 'picture', None)):
                if pending: pending.cancel()
            if isinstance(exc, asyncio.CancelledError): status, message = 'cancelled', '已停止回答。'
            elif isinstance(exc, HTTPException): status, message = 'failed', str(exc.detail)
            elif isinstance(exc, ProviderError): status, message = 'failed', str(exc)
            else: status, message = 'failed', '回答未完成，请稍后重试。'
            store.execute('UPDATE ask_executions SET status=?,error=?,trace=?,updated=? WHERE id=?',
                          (status, message, json.dumps({'stages': stages, 'routing': getattr(p, 'route', {})}, ensure_ascii=False), time.time(), ident))
            raise

    @app.post('/api/memory/ask')
    async def ask(request: Request):
        prepared = await prepare_ask(request)
        return await execute_ask(prepared, begin_execution(prepared))

    def execution(ident):
        row = store.one('SELECT * FROM ask_executions WHERE id=?', (ident,))
        if not row: raise HTTPException(404, '没有找到这次提问。')
        if store.one('SELECT id FROM library_materials WHERE document_id=? AND trashed_at IS NOT NULL', (row['doc_id'],)) and not store.one('SELECT id FROM library_materials WHERE document_id=? AND trashed_at IS NULL', (row['doc_id'],)):
            raise HTTPException(404, '这份资料已移入废纸篓。')
        if row['result']:
            result = json.loads(row['result'])
            if store.one('SELECT b.id FROM question_bin b JOIN question_bin_asks ba ON ba.question_id=b.id WHERE ba.ask_id=? AND b.trashed_at IS NOT NULL', (result['id'],)):
                raise HTTPException(404, '这次提问已移入废纸篓。')
        return row

    @app.get('/api/memory/ask/tasks/{ident}')
    async def ask_status(ident: str):
        row = execution(ident)
        return {'id': ident, 'status': row['status'], 'stage': row['stage'], 'request': json.loads(row['request']),
                'result': json.loads(row['result']) if row['result'] else None, 'error': row['error']}

    @app.post('/api/memory/ask/tasks/{ident}/cancel')
    async def cancel_ask(ident: str):
        row = execution(ident)
        task = running_asks.get(ident)
        if row['status'] == 'running' and task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        return {'status': execution(ident)['status']}

    @app.post('/api/memory/ask/stream')
    async def ask_stream(request: Request):
        """Disconnect keeps work alive; task id permits polling/resume or explicit cancellation."""
        prepared = await prepare_ask(request)
        ident = begin_execution(prepared)
        queue = asyncio.Queue()
        queue.put_nowait({'type': 'task', 'id': ident})
        async def run():
            try:
                queue.put_nowait({'type': 'done', 'result': await execute_ask(prepared, ident, queue.put_nowait)})
            except asyncio.CancelledError:
                queue.put_nowait({'type': 'error', 'status': 499, 'detail': '已停止回答。'})
            except HTTPException as exc:
                queue.put_nowait({'type': 'error', 'status': exc.status_code, 'detail': exc.detail})
            except ProviderError as exc:
                queue.put_nowait({'type': 'error', 'status': 502, 'detail': str(exc)})
            except Exception:
                queue.put_nowait({'type': 'error', 'status': 500, 'detail': '回答没有完成，请稍后重试。'})
            finally:
                running_asks.pop(ident, None)
        task = asyncio.create_task(run())
        ask_tasks.add(task); running_asks[ident] = task
        def finished(done):
            ask_tasks.discard(done)
            if done.cancelled():
                store.execute("UPDATE ask_executions SET status='cancelled',error='已停止回答。',updated=? WHERE id=? AND status='running'", (time.time(), ident))
                running_asks.pop(ident, None)
                queue.put_nowait({'type': 'error', 'status': 499, 'detail': '已停止回答。'})
        task.add_done_callback(finished)
        async def events():
            while True:
                try: event = await asyncio.wait_for(queue.get(), ASK_STREAM_KEEPALIVE)
                except asyncio.TimeoutError:
                    yield ': keepalive\n\n'
                    continue
                yield 'data: ' + json.dumps(event, ensure_ascii=False) + '\n\n'
                if event['type'] in ('done', 'error'): return
        return StreamingResponse(events(), media_type='text/event-stream', headers={'X-Accel-Buffering': 'no'})

    def visible_ask(ask_id):
        row = store.one('SELECT id, doc_id, question FROM ask_log WHERE id=?', (ask_id,))
        if not row: raise HTTPException(404, '没有找到这次回答。')
        if store.one('SELECT id FROM library_materials WHERE document_id=? AND trashed_at IS NOT NULL', (row['doc_id'],)) and not store.one('SELECT id FROM library_materials WHERE document_id=? AND trashed_at IS NULL', (row['doc_id'],)):
            raise HTTPException(404, '这份资料已移入废纸篓。')
        if store.one('SELECT b.id FROM question_bin b JOIN question_bin_asks ba ON ba.question_id=b.id WHERE ba.ask_id=? AND b.trashed_at IS NOT NULL', (ask_id,)):
            raise HTTPException(404, '这次提问已移入废纸篓。')
        return row

    @app.get('/api/memory/asks/{ask_id}/review')
    async def ask_review(ask_id: int):
        """The review of an answer: {status, issues, revised_by}; pending while Max reviews it."""
        visible_ask(ask_id)
        review = reviews.get(ask_id)
        if review is None: raise HTTPException(404, '这次回答没有复核。')
        return review

    @app.get('/api/memory/asks/{ask_id}/visual')
    async def ask_visual(ask_id: int):
        visible_ask(ask_id)
        visual = pictures.get(ask_id)
        if visual is None: raise HTTPException(404, '这次回答没有配图。')
        return visual

    @app.post('/api/memory/asks/{ask_id}/visual/repair')
    async def repair_visual(ask_id: int, request: Request):
        """The reader's browser could not run the picture: {"errors": [messages]} gets it rewritten once."""
        row = visible_ask(ask_id)
        try: body = await request.json()
        except ValueError: body = None
        errors = body.get('errors') if isinstance(body, dict) else None
        if not isinstance(errors, list) or not errors or not all(isinstance(e, str) and e.strip() for e in errors):
            raise HTTPException(422, '请附上出错信息。')
        visual = pictures.repair(ask_id, row['question'], [e.strip()[:500] for e in errors[:5]])
        if visual is None: raise HTTPException(404, '这次回答没有配图。')
        return visual

    @app.post('/api/memory/asks/{ask_id}/choice')
    async def ask_choice(ask_id: int, request: Request):
        """The reader's answer to a self-test question in an answer: {"item": "k.j", "choice": i} for the k-th quiz's
        j-th question and its i-th option (all from 0). The first answer is the one kept; {item, choice, correct}."""
        visible_ask(ask_id)
        try: body = await request.json()
        except ValueError: body = None
        item, choice = (body.get('item'), body.get('choice')) if isinstance(body, dict) else (None, None)
        row = store.one('SELECT answer FROM ask_log WHERE id=?', (ask_id,))
        question = layout.quiz_question(row['answer'], item) if isinstance(item, str) else None
        if question is None: raise HTTPException(404, '没有找到这道题。')
        if not isinstance(choice, int) or isinstance(choice, bool) or not 0 <= choice < len(question['options']):
            raise HTTPException(422, '请选择一个选项。')
        store.execute('INSERT OR IGNORE INTO ask_choices(ask_id,item,choice,correct,created) VALUES(?,?,?,?,?)',
                      (ask_id, item, choice, int(choice == question['answer']), time.time()))
        kept = store.one('SELECT choice,correct FROM ask_choices WHERE ask_id=? AND item=?', (ask_id, item))
        return {'item': item, 'choice': kept['choice'], 'correct': bool(kept['correct'])}

    @app.get('/api/memory/ask/history')
    async def ask_history(doc_id: str, limit: int = 20):
        rows = store.rows('SELECT ts, page, selection, question, answer FROM ask_log WHERE doc_id=? AND NOT EXISTS (SELECT 1 FROM question_bin_asks ba JOIN question_bin b ON b.id=ba.question_id WHERE ba.ask_id=ask_log.id AND b.trashed_at IS NOT NULL) '
                          'ORDER BY id DESC LIMIT ?', (doc_id, min(max(1, limit), 50)))
        return {'items': [{'ts': r['ts'], 'page': r['page'],
                           'selection': (r['selection'] or '')[:200],
                           'question': r['question'], 'answer': r['answer']} for r in rows[::-1]]}

    @app.get('/api/memory/recall')
    async def recall(doc_id: str):
        """Where the user stopped and which questions stay open for one document."""
        last = store.one("SELECT page, ts FROM memory_events WHERE doc_id=? AND kind='page_view' AND page IS NOT NULL ORDER BY ts DESC, id DESC LIMIT 1", (doc_id,))
        questions = store.rows("SELECT page, concept, knot_id, evidence FROM signals WHERE doc_id=? AND kind='question' "
                               "AND valid_until IS NULL ORDER BY created DESC LIMIT 3", (doc_id,))
        return {'last_page': last['page'] if last else None, 'last_ts': last['ts'] if last else None,
                'questions': [{'page': q['page'], 'concept': q['concept'], 'knot_id': q['knot_id'],
                               'quote': (json.loads(q['evidence']) or {}).get('quote', '')} for q in questions]}

    @app.get('/api/memory/profile')
    async def profile():
        out = []
        for subject in store.rows('SELECT id, name FROM library_subjects ORDER BY created'):
            row = store.one('SELECT * FROM profile WHERE subject_id=?', (subject['id'],))
            questions = store.rows("SELECT page, concept, knot_id, evidence, doc_id FROM signals WHERE subject_id=? AND kind='question' "
                                   "AND valid_until IS NULL ORDER BY created DESC LIMIT 20", (subject['id'],))
            out.append({
                'id': subject['id'], 'name': subject['name'],
                'beliefs': json.loads(row['beliefs']) if row and row['beliefs'] else [],
                'summary': row['summary'] or '' if row else '',
                'updated': row['updated'] if row else 0,
                'pending': (store.one('SELECT count(*) n FROM signals WHERE subject_id=? AND id>?',
                                      (subject['id'], row['consumed_id'] if row else 0)) or {'n': 0})['n'],
                'questions': [{'page': q['page'], 'concept': q['concept'], 'knot_id': q['knot_id'], 'doc_id': q['doc_id'],
                               'quote': (json.loads(q['evidence']) or {}).get('quote', '')} for q in questions],
            })
        return {'subjects': out}

    @app.post('/api/memory/profile/refresh')
    async def profile_refresh(subject_id: str):
        store.execute('INSERT INTO profile(subject_id,updated) VALUES(?,?) ON CONFLICT(subject_id) DO NOTHING',
                      (subject_id, time.time()))
        ok = await distill(subject_id, force=True)
        return {'ok': ok}

    @app.post('/api/memory/belief/{belief_id}/dispute')
    async def dispute(belief_id: int):
        for subject in store.rows('SELECT subject_id, beliefs FROM profile'):
            beliefs = json.loads(subject['beliefs'])
            changed = False
            for belief in beliefs:
                if belief.get('id') == belief_id and belief.get('status') != 'disputed':
                    belief['status'] = 'disputed'
                    belief['updated'] = time.time()
                    changed = True
            if changed:
                store.execute('UPDATE profile SET beliefs=? WHERE subject_id=?',
                              (json.dumps(beliefs, ensure_ascii=False), subject['subject_id']))
                with store.connect() as c:
                    c.execute('INSERT INTO memory_events(ts,kind,doc_id,page,payload) VALUES(?,?,?,?,?)',
                              (time.time(), 'dispute', None, None, json.dumps({'belief': belief_id}, ensure_ascii=False)))
                return {'ok': True}
        raise HTTPException(404, '没有找到这条判断。')

    return SimpleNamespace(start=start_background, stop=stop_background, distill_due=distill_due, background=background,
                           spark=spark, ask_tasks=ask_tasks, knots=knots, demo=demo)
