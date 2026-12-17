import asyncio
import hashlib
import json
import os
import re
import shutil
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal, Optional

import fitz
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from pydantic import BaseModel, Field, field_validator
from starlette.middleware.gzip import GZipMiddleware

from .providers import ROOT, ProviderError, Spark, TicNote
from .store import Store, dump, MaterialCategory, MATERIAL_CATEGORIES, material_category
from .pipeline import Pipeline

DATA = Path(os.environ.get('CLASSROOM_DATA_DIR', ROOT / '.classroom-data')).resolve()
store = Store(DATA)
ticnote = TicNote()
spark = Spark()
pipeline = Pipeline(store, ticnote, spark)


@asynccontextmanager
async def lifespan(app):
    # Fail before accepting work if another worker owns this database.
    import fcntl
    lock = (DATA / '.worker.lock').open('a')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        raise RuntimeError('Another classroom server already owns this data directory')
    await pipeline.start()
    inbox_runtime.sweep()
    memory_runtime.start()
    discover_runtime.start()
    translation_runtime.start()
    try:
        yield
    finally:
        try:
            await translation_runtime.stop()
            await discover_runtime.stop()
            await memory_runtime.stop()
            await pipeline.close()
        finally:
            lock.close()


app = FastAPI(title='Local Classroom Harness', lifespan=lifespan, docs_url=None, redoc_url=None)


class StaticGZipMiddleware(GZipMiddleware):
    async def __call__(self, scope, receive, send):
        path = scope.get('path', '')
        # Compress large script/font-loader text over relay links; leave audio
        # byte ranges and API streaming untouched.
        if scope['type'] == 'http' and not path.startswith('/api/') and (path.endswith(('.js', '.mjs', '.css', '.html', '.svg')) or path in ('/', '/course-library-v2', '/course-library-v2/')):
            await super().__call__(scope, receive, send)
        else:
            await self.app(scope, receive, send)


app.add_middleware(StaticGZipMiddleware, minimum_size=1000, compresslevel=5)

# Remote access is only through a loopback reverse proxy (Tailscale Serve).
# Keep exact host matching and same-origin checks for mutation endpoints.
LOCAL_HOSTS = {'127.0.0.1', 'localhost', 'testserver'}
ALLOWED_HOSTS = LOCAL_HOSTS | {
    h.strip().lower() for h in os.environ.get('CLASSROOM_ALLOWED_HOSTS', '').split(',') if h.strip()
}
TAILSCALE_LOGIN = os.environ.get('CLASSROOM_TAILSCALE_LOGIN', '').strip()


@app.middleware('http')
async def local_only(request, call_next):
    from urllib.parse import urlsplit
    host = request.headers.get('host', '').split(':')[0].lower()
    if host not in ALLOWED_HOSTS:
        return JSONResponse({'detail':'访问地址未授权。'}, status_code=403)
    if TAILSCALE_LOGIN and request.headers.get('tailscale-user-login') != TAILSCALE_LOGIN:
        return JSONResponse({'detail':'请使用已授权的 Tailscale 账户访问。'}, status_code=403)
    origin = request.headers.get('origin')
    if request.url.path.startswith('/api/'):
        if request.headers.get('sec-fetch-site') == 'cross-site':
            return JSONResponse({'detail':'不接受跨站请求。'}, status_code=403)
        if origin and urlsplit(origin).netloc != request.headers.get('host'):
            return JSONResponse({'detail':'请求来源不匹配。'}, status_code=403)
    response = await call_next(request)
    response.headers['Cache-Control'] = 'private, max-age=3600' if request.url.path.startswith(('/course-library-v2/vendor/', '/course-library-v2/assets/')) and response.status_code == 200 else 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


@app.exception_handler(ProviderError)
async def provider_error(request, exc):
    return JSONResponse({'detail':str(exc)}, status_code=502)


def require_job(id):
    job = store.job(id)
    if not job or job['mode'] == 'organize': raise HTTPException(404,'未找到这节课的处理记录。')
    return job


def require_document(id):
    doc = store.document(id)
    if not doc: raise HTTPException(404,'未找到 PDF。')
    return doc


def public_job(job):
    return {k:v for k,v in job.items() if k != 'data'} | {'duration':job['data'].get('duration'),
        'audio_ready': bool(job['data'].get('prepared')),
        'segment_count':job['data'].get('segment_count',0), 'review_version':job['data'].get('review_version',0)}


@app.get('/api/health')
async def health():
    return {'status':'ok','ticnote_configured':ticnote_enabled() and bool(ticnote.base),'active_job':pipeline.current_id}


def ticnote_enabled():
    return os.environ.get('CLASSROOM_TICNOTE_ENABLED', '1').strip().lower() not in ('0', 'false', 'no', 'off')


def require_ticnote():
    if not ticnote_enabled():
        raise HTTPException(403, '此账号未启用个人录音服务。')


@app.get('/api/spark/health')
async def spark_health():
    return await spark.health()


@app.get('/api/ticnote/projects')
async def projects():
    require_ticnote()
    return {'projects':await ticnote.projects()}


@app.get('/api/ticnote/projects/{id}/recordings')
async def recordings(id: str):
    require_ticnote()
    if not id.isdigit(): raise HTTPException(422,'项目标识无效。')
    return {'recordings':await ticnote.recordings(id)}


def extract_document(path, name, digest):
    try:
        with fitz.open(path) as pdf:
            if pdf.needs_pass: raise HTTPException(422,'请先解锁有密码的 PDF。')
            if not 1 <= len(pdf) <= 1000: raise HTTPException(422,'支持 1–1000 页的 PDF。')
            pages = []
            for i,page in enumerate(pdf):
                text = page.get_text(sort=True)
                meaningful = re.sub(r'\s','',text)
                usable = len(meaningful) >= 30 and text.count('\ufffd')/max(1,len(text)) < .03
                pages.append({'page':i+1,'text':text,'native_text':text,'usable':usable})
        store.execute('INSERT OR IGNORE INTO documents VALUES(?,?,?,?)',(digest,name,str(path),dump(pages)))
        return {'id':digest,'name':name,'page_count':len(pages),'usable_pages':sum(p['usable'] for p in pages),
                'inspection':{'total_pages':len(pages),
                              'text_layer_pages':[p['page'] for p in pages if p['text'].strip()],
                              'usable_text_pages':[p['page'] for p in pages if p['usable']],
                              'needs_ocr_pages':[p['page'] for p in pages if not p['usable']]}}
    except (fitz.FileDataError, fitz.EmptyFileError):
        raise HTTPException(422,'文件不是可读取的 PDF。') from None


@app.post('/api/documents')
async def register_pdf(file: UploadFile = File(...)):
    path = DATA / 'documents'; path.mkdir(exist_ok=True)
    temp = path / (uuid.uuid4().hex+'.part')
    h = hashlib.sha256(); size = 0
    try:
        with temp.open('wb') as f:
            while True:
                chunk = await file.read(1024*1024)
                if not chunk: break
                size += len(chunk)
                if size > 500*1024**2: raise HTTPException(413,'PDF 不能超过 500 MB。')
                h.update(chunk);f.write(chunk)
        if not size: raise HTTPException(422,'PDF 为空。')
        name = Path(file.filename or '课件.pdf').name[:200]
        return await asyncio.to_thread(finish_register, temp, name, h.hexdigest())
    finally:
        temp.unlink(missing_ok=True)
        await file.close()


def finish_register(temp, name, digest):
    """Validate a fully received file, as PDF (an Office document or an image is converted, classroom/convert.py),
    then make it the registered copy."""
    from .convert import as_pdf, is_pdf
    target = DATA / 'documents' / (digest + '.pdf')
    known = store.document(digest)
    if known and target.is_file() and not is_pdf(temp):
        return extract_document(target, known['name'], digest)   # the same document again: converted already
    converted = as_pdf(temp, name)
    if converted:
        data, name = converted
        temp.write_bytes(data)
    # Validate before making the registered path visible.
    result = extract_document(temp, name, digest)
    temp.replace(target)
    store.execute('UPDATE documents SET path=? WHERE id=?', (str(target), digest))
    return result


def register_bytes(content, name):
    """Register a PDF held in memory (a captured article or PDF link) as an upload would be."""
    folder = DATA / 'documents'; folder.mkdir(exist_ok=True)
    temp = folder / (uuid.uuid4().hex + '.part')
    temp.write_bytes(content)
    try:
        return finish_register(temp, name, hashlib.sha256(content).hexdigest())
    finally:
        temp.unlink(missing_ok=True)


@app.get('/api/documents/{id}')
async def document(id: str):
    doc = require_document(id)
    return {'id':id,'name':doc['name'],'page_count':len(doc['pages']),
            'usable_pages':sum(p['usable'] for p in doc['pages'])}


# 原页 PNG 渲染（Studia 等前端用 <img> 展示原页；fitz 句柄按文档缓存，PNG 落盘缓存）
_PDF_HANDLES = {}
_PDF_LAYOUTS = {}


def _pdf_handle(path):
    stamp = (Path(path).stat().st_mtime_ns, Path(path).stat().st_size)
    cached = _PDF_HANDLES.get(path)
    if cached and cached[0] != stamp:
        cached[1].close()
        del _PDF_HANDLES[path]
        cached = None
    if cached is None:
        if len(_PDF_HANDLES) > 4:
            old = next(iter(_PDF_HANDLES))
            _PDF_HANDLES.pop(old)[1].close()
        h = fitz.open(path)
        cached = _PDF_HANDLES[path] = (stamp, h)
    return cached[1]


def pdf_layout(path):
    """Read dimensions and outline from the PDF actually shown by the reader."""
    path = Path(path)
    stamp = (str(path), path.stat().st_mtime_ns, path.stat().st_size)
    if stamp not in _PDF_LAYOUTS:
        with fitz.open(path) as pdf:
            layout = {'page_count': len(pdf),
                      'page_aspects': [round(p.rect.width / p.rect.height, 6) for p in pdf],
                      'toc': pdf.get_toc()}
        if len(_PDF_LAYOUTS) >= 24:
            _PDF_LAYOUTS.pop(next(iter(_PDF_LAYOUTS)))
        _PDF_LAYOUTS[stamp] = layout
    return _PDF_LAYOUTS[stamp]


BOOTSTRAP_ASKS_PER_DOCUMENT = 200


@app.get('/api/studia/bootstrap')
async def studia_bootstrap():
    """Both PDF editions, their own page geometry/state, and source-based asks."""
    from .memory import RETYPESET_MAPS, reader_state_for_display, annotation_reset_at
    subjects = store.rows('SELECT id, name FROM library_subjects ORDER BY created, id')
    mats = store.rows('SELECT m.id AS material_id, m.subject_id, m.title, m.document_id, m.trashed_at, m.category,'
                      ' d.name AS filename, d.pages, d.path, meta.organization'
                      ' FROM library_materials m JOIN documents d ON d.id = m.document_id'
                      ' LEFT JOIN library_metadata meta ON meta.material_id = m.id ORDER BY m.created, m.id')
    for m in mats:
        try:
            m['page_count'] = len(json.loads(m.pop('pages') or '[]'))
        except Exception:
            m['page_count'] = 0
        try:
            m['organization'] = json.loads(m['organization']) if m['organization'] else None
        except Exception:
            m['organization'] = None
        m['category'] = material_category(m['category'], m['page_count'])
        m['original'] = pdf_layout(store.root / m.pop('path'))
        retypeset = store.root / 'documents' / f'{m["document_id"]}.retypeset.pdf'
        from .typesetting import page_map
        m['retypeset'] = (pdf_layout(retypeset) | {'pagemap': page_map(store, m['document_id'], RETYPESET_MAPS.get(m['document_id'], []))}
                          if retypeset.is_file() else None)
    processing = {}
    for r in store.rows('SELECT i.id, i.target, j.status, j.phase, j.progress FROM library_inbox i JOIN jobs j ON j.id=i.id'
                        ' WHERE i.material_id IS NULL AND i.target IS NOT NULL'):
        target = json.loads(r['target'])
        processing[target.get('material_id')] = {'inbox_id': r['id'], 'status': r['status'], 'phase': r['phase'],
                                                 'progress': json.loads(r['progress'] or '{}')}
    sources = {r['document_id']: json.loads(r['data']) | {'url': r['url'], 'captured': r['captured']}
               for r in store.rows('SELECT document_id, url, data, captured FROM library_sources')}
    for m in mats:
        m['processing'] = processing.get(m['material_id'])
        m['source'] = sources.get(m['document_id'])
    states = {}
    for r in store.rows('SELECT doc_id, data, updated FROM reader_state'):
        try:
            state = reader_state_for_display(r['doc_id'], json.loads(r['data']))
            state['updated'] = r['updated'] * 1000
            if annotation_reset_at(store):
                state['annotation_reset_at'] = annotation_reset_at(store)
            states[r['doc_id']] = state
        except Exception:
            pass
    asks = []
    # Recent history is capped per document; questions and saved discussions are always kept.
    for r in store.rows('SELECT id,ts,doc_id,page,question,answer,cites,is_question,reader_context,trashed_at,question_id,visual FROM ('
                        'SELECT a.*,b.trashed_at,ba.question_id,(SELECT v.status FROM ask_visuals v WHERE v.ask_id=a.id) AS visual,'
                        ' ROW_NUMBER() OVER (PARTITION BY a.doc_id ORDER BY a.ts DESC, a.id DESC) AS recent'
                        ' FROM ask_log a LEFT JOIN question_bin_asks ba ON ba.ask_id=a.id'
                        ' LEFT JOIN question_bin b ON b.id=ba.question_id)'
                        ' WHERE recent<=? OR is_question=1 OR question_id IS NOT NULL ORDER BY ts DESC, id DESC',
                        (BOOTSTRAP_ASKS_PER_DOCUMENT,)):
        try:
            r['cites'] = json.loads(r['cites']) if r['cites'] else []
        except Exception:
            r['cites'] = []
        try:
            r['reader_context'] = json.loads(r['reader_context'] or '{}')
        except (ValueError, TypeError):
            r['reader_context'] = {}
        r['visual'] = {'status': r['visual']} if r['visual'] else None   # the picture itself: /api/memory/asks/{id}/visual
        asks.append(r)
    # the reader's answers to the self-test questions in answers: {item: choice}
    choices = {}
    for c in store.rows('SELECT ask_id,item,choice FROM ask_choices'):
        choices.setdefault(c['ask_id'], {})[c['item']] = c['choice']
    for r in asks:
        r['choices'] = choices.get(r['id'], {})
    question_records = [json.loads(r['payload']) | {'id': r['id'], 'trashed_at': r['trashed_at']}
                        for r in store.rows('SELECT id,payload,trashed_at FROM question_bin')]
    return {'subjects': subjects, 'materials': mats, 'states': states, 'asks': asks, 'question_records': question_records,
            'annotation_reset_at': annotation_reset_at(store)}


class QuestionTrashInput(BaseModel):
    document_id: str = Field(min_length=1, max_length=100)
    question: dict
    asks: list[dict] = Field(default_factory=list, max_length=200)
    ask_ids: list[int] = Field(default_factory=list, max_length=200)
    annotation_id: str | None = Field(default=None, max_length=160)
    variant: Literal['', 'original', 'retypeset'] = ''


@app.post('/api/studia/questions/{question_id}/trash')
async def trash_question(question_id: str, body: QuestionTrashInput):
    return save_question_record(question_id, body, trash=True)


@app.post('/api/studia/questions/{question_id}/save')
async def save_question(question_id: str, body: QuestionTrashInput):
    return save_question_record(question_id, body, trash=False)


def save_question_record(question_id: str, body: QuestionTrashInput, *, trash: bool):
    require_document(body.document_id)
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,160}', question_id):
        raise HTTPException(422, '疑问标识不正确。')
    q = body.question
    if q.get('id') != question_id or not isinstance(q.get('text'), str) or not isinstance(q.get('doc'), str):
        raise HTTPException(422, '疑问内容不正确。')
    payload = body.model_dump()
    if len(dump(payload)) > 1_000_000:
        raise HTTPException(422, '疑问记录过长。')
    with store.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        old = c.execute('SELECT * FROM question_bin WHERE id=?', (question_id,)).fetchone()
        if old and old['document_id'] != body.document_id:
            raise HTTPException(409, '疑问所属资料不匹配。')
        if old and old['trashed_at'] is not None:
            if not trash:
                raise HTTPException(409, '这个疑问已移入废纸篓，请先恢复。')
            return {'id': question_id, 'trashed_at': old['trashed_at']}
        ids = set(body.ask_ids)
        # Older browser caches predate log IDs; identify their exact source-page turns.
        for turn in body.asks:
            page = turn.get('sourcePage', turn.get('page'))
            if not turn.get('logId') and isinstance(page, int) and isinstance(turn.get('q'), str):
                ids.update(r['id'] for r in c.execute('SELECT id FROM ask_log WHERE doc_id=? AND page=? AND question=?',
                                                      (body.document_id, page, turn['q'])))
        # Include follow-ups missing from an older browser's snapshot.
        descendants = c.execute('SELECT id,parent_id FROM ask_log WHERE doc_id=?', (body.document_id,)).fetchall()
        while True:
            more = {r['id'] for r in descendants if r['parent_id'] in ids} - ids
            if not more: break
            ids.update(more)
        for ask_id in ids:
            if not c.execute('SELECT id FROM ask_log WHERE id=? AND doc_id=?', (ask_id, body.document_id)).fetchone():
                raise HTTPException(422, '讨论记录不属于这份资料。')
            linked = c.execute('SELECT question_id FROM question_bin_asks WHERE ask_id=?', (ask_id,)).fetchone()
            if linked and linked['question_id'] != question_id:
                raise HTTPException(409, '这个疑问已在另一条记录中，请刷新后重试。')
        payload['ask_ids'] = sorted(ids)
        stamp = time.time() if trash else None
        if trash and body.annotation_id:
            key = body.document_id + (':retypeset' if body.variant == 'retypeset' else '')
            row = c.execute('SELECT data,updated FROM reader_state WHERE doc_id=?', (key,)).fetchone()
            if row:
                state = json.loads(row['data'])
                removed = [a for a in state.get('annotations', []) if a.get('id') == body.annotation_id]
                if removed:
                    payload['reader_annotation'] = {'state_key': key, 'annotation': removed[0]}
                    state['annotations'] = [a for a in state['annotations'] if a.get('id') != body.annotation_id]
                    updated = max(time.time(), row['updated'] + .001)
                    state['updated'] = updated * 1000
                    c.execute('UPDATE reader_state SET data=?,updated=? WHERE doc_id=?', (dump(state), updated, key))
        if trash:
            ask_sources = {f'ask:{body.document_id}:{ident}' for ident in ids}
            annotation_prefix = f'ann:{body.annotation_id}:' if body.annotation_id else None
            retired = [r['id'] for r in c.execute('SELECT id,src FROM signals WHERE doc_id=? AND valid_until IS NULL', (body.document_id,))
                       if r['src'] in ask_sources or (annotation_prefix and r['src'].startswith(annotation_prefix))]
            payload['retired_signals'] = retired
            c.executemany('UPDATE signals SET valid_until=? WHERE id=?', [(stamp, ident) for ident in retired])
        c.execute('INSERT INTO question_bin VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,trashed_at=excluded.trashed_at',
                  (question_id, body.document_id, dump(payload), stamp))
        for ask_id in ids:
            c.execute('INSERT OR IGNORE INTO question_bin_asks VALUES(?,?)', (ask_id, question_id))
            if not trash:
                c.execute('UPDATE ask_log SET is_question=1 WHERE id=?', (ask_id,))
                turn = c.execute('SELECT page,question FROM ask_log WHERE id=?', (ask_id,)).fetchone()
                subject = c.execute('SELECT subject_id FROM library_materials WHERE document_id=? LIMIT 1', (body.document_id,)).fetchone()
                now = time.time()
                c.execute('INSERT OR IGNORE INTO signals(src,subject_id,doc_id,page,concept,kind,weight,evidence,created,valid_from) VALUES(?,?,?,?,?,?,?,?,?,?)',
                          (f'ask:{body.document_id}:{ask_id}', subject['subject_id'] if subject else None, body.document_id,
                           turn['page'], q['text'][:60], 'question', 3, dump({'quote': turn['question'], 'via': '仍有疑问'}), now, now))
                c.execute('UPDATE signals SET valid_until=? WHERE src=?',
                          (now if q.get('status') == 'resolved' else None, f'ask:{body.document_id}:{ask_id}'))
    if not trash and ids:
        # The signals above were written inside the transaction; the knots anchor them once it is committed.
        subject = store.one('SELECT subject_id FROM library_materials WHERE document_id=? LIMIT 1', (body.document_id,))
        if subject:
            knots_runtime['reanchor'](subject['subject_id'])
    return {'id': question_id, 'trashed_at': stamp, 'ask_ids': sorted(ids)}


@app.post('/api/studia/questions/{question_id}/restore')
async def restore_question(question_id: str):
    with store.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        row = c.execute('SELECT payload,trashed_at FROM question_bin WHERE id=?', (question_id,)).fetchone()
        if not row: raise HTTPException(404, '未找到这个疑问。')
        payload = json.loads(row['payload'])
        saved = payload.get('reader_annotation')
        if row['trashed_at'] is not None:
            c.executemany('UPDATE signals SET valid_until=NULL WHERE id=? AND valid_until=?',
                          [(ident, row['trashed_at']) for ident in payload.get('retired_signals', [])])
        if row['trashed_at'] is not None and saved:
            previous = c.execute('SELECT data,updated FROM reader_state WHERE doc_id=?', (saved['state_key'],)).fetchone()
            state = json.loads(previous['data']) if previous else {'page': 1, 'annotations': [], 'bookmarks': []}
            if not any(a.get('id') == saved['annotation']['id'] for a in state.get('annotations', [])):
                state.setdefault('annotations', []).append(saved['annotation'])
                updated = max(time.time(), previous['updated'] + .001 if previous else 0)
                state['updated'] = updated * 1000
                c.execute('INSERT INTO reader_state(doc_id,data,updated) VALUES(?,?,?) '
                          'ON CONFLICT(doc_id) DO UPDATE SET data=excluded.data,updated=excluded.updated',
                          (saved['state_key'], dump(state), updated))
        c.execute('UPDATE question_bin SET trashed_at=NULL WHERE id=?', (question_id,))
    return {'id': question_id, 'trashed_at': None}


@app.get('/api/documents/{id}/page/{n}.png')
async def document_page_png(id: str, n: int, variant: str = ''):
    doc = require_document(id)
    if variant not in ('', 'original', 'retypeset'):
        raise HTTPException(422, '未知的阅读版本。')
    retypeset = variant == 'retypeset'
    src = (store.root / 'documents' / f'{id}.retypeset.pdf') if retypeset else store.root / doc['path']
    if not src.is_file():
        raise HTTPException(404, '未找到该版本的 PDF 文件。')
    pdf = _pdf_handle(str(src))
    if not (1 <= n <= len(pdf)):
        raise HTTPException(404, '页码超出范围。')
    stamp = f'{src.stat().st_mtime_ns}-{src.stat().st_size}'
    edition = '.retypeset' if retypeset else ''
    cache = store.root / 'documents' / f'{id}{edition}.pages' / stamp / f'{n:04d}.png'
    if not cache.exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        pdf[n - 1].get_pixmap(dpi=150).save(cache)
    return FileResponse(cache, media_type='image/png')


@app.get('/api/documents/{id}/ocr')
async def document_ocr(id: str):
    """Line boxes for scanned pages, letting the reader overlay selectable text."""
    doc = require_document(id)
    return {'pages': {str(p['page']): p['ocr_lines'] for p in doc['pages'] if p.get('ocr_lines')},
            'texts': {str(p['page']): p['text'] for p in doc['pages'] if p.get('ocr') and p.get('text')}}


class SubjectInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)

    @field_validator('name')
    @classmethod
    def nonempty(cls, value):
        value = value.strip()
        if not value: raise ValueError('请输入科目名称。')
        return value


class FolderInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)

    @field_validator('name')
    @classmethod
    def nonblank(cls, value):
        value = value.strip()
        if not value: raise ValueError('请输入文件夹名称。')
        return value


class MaterialPatch(BaseModel):
    category: Optional[MaterialCategory] = None
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    folder_id: Optional[str] = None


@app.get('/api/library')
async def library():
    # Registered processing documents and historical trials are not user courses.
    subjects = store.rows('SELECT * FROM library_subjects ORDER BY created,id')
    materials = store.rows('SELECT m.*,d.name AS filename,d.pages,meta.chapter,meta.organization FROM library_materials m JOIN documents d ON d.id=m.document_id LEFT JOIN library_metadata meta ON meta.material_id=m.id WHERE m.trashed_at IS NULL ORDER BY m.created,m.id')
    for material in materials:
        material['page_count'] = len(json.loads(material.pop('pages')))
        material['category'] = material_category(material['category'], material['page_count'])
        material['organization'] = json.loads(material['organization']) if material['organization'] else None
        material['source_file'] = '/api/documents/' + material['document_id'] + '/file'
    folders = store.rows('SELECT * FROM library_folders ORDER BY created,id')
    for subject in subjects:
        subject['materials'] = [m for m in materials if m['subject_id'] == subject['id']]
        subject['folders'] = [f for f in folders if f['subject_id'] == subject['id']]
    return {'subjects': subjects, 'inbox_count': store.one('SELECT count(*) AS n FROM library_inbox WHERE material_id IS NULL')['n']}


@app.post('/api/library/subjects', status_code=201)
async def create_subject(body: SubjectInput):
    subject = {'id': uuid.uuid4().hex, 'name': body.name, 'created': time.time()}
    store.execute('INSERT INTO library_subjects VALUES(?,?,?)', tuple(subject.values()))
    return subject | {'materials': []}


@app.post('/api/library/subjects/{subject_id}/documents')
async def upload_material(subject_id: str, file: UploadFile = File(...), title: str = Form('', max_length=200),
                          category: str = Form('')):
    """Put a PDF straight into a subject without recognition; it can be processed later."""
    if not store.one('SELECT id FROM library_subjects WHERE id=?', (subject_id,)):
        await file.close()
        raise HTTPException(404, '未找到科目，请先创建科目。')
    if category and category not in MATERIAL_CATEGORIES:
        await file.close()
        raise HTTPException(422, '未知的资料分类。')
    return file_into_subject(subject_id, await register_pdf(file), title, category)


def file_into_subject(subject_id, document, title='', category=''):
    """Add a registered PDF to a subject; the response describes what happened to it."""
    before = store.one('SELECT trashed_at FROM library_materials WHERE subject_id=? AND document_id=?', (subject_id, document['id']))
    name = title.strip() or re.sub(r'\.pdf$', '', document['name'], flags=re.I).strip() or document['name']
    if not category and not before:
        from .document_processing import guess_category
        # A captured web page or PDF link is an article; anything else is judged from its pages.
        category = 'article' if store.one('SELECT 1 FROM library_sources WHERE document_id=?', (document['id'],)) \
            else guess_category(store.root / store.document(document['id'])['path'])
    # A file already in this subject keeps its name and category; one in the trash comes back.
    store.execute('INSERT OR IGNORE INTO library_materials(id,subject_id,document_id,title,created,category) VALUES(?,?,?,?,?,?)',
                  (uuid.uuid4().hex, subject_id, document['id'], name, time.time(), category or None))
    store.execute('UPDATE library_materials SET trashed_at=NULL WHERE subject_id=? AND document_id=?',
                  (subject_id, document['id']))
    row = store.one('SELECT * FROM library_materials WHERE subject_id=? AND document_id=?', (subject_id, document['id']))
    also_in = [r['name'] for r in store.rows('SELECT s.name FROM library_materials m JOIN library_subjects s ON s.id=m.subject_id '
                                            'WHERE m.document_id=? AND m.subject_id!=? AND m.trashed_at IS NULL ORDER BY s.created',
                                            (document['id'], subject_id))]
    return row | {'page_count': document['page_count'], 'existing': bool(before and before['trashed_at'] is None),
                  'restored': bool(before and before['trashed_at'] is not None), 'also_in': also_in}


# Resumable uploads: large files arrive in pieces and survive dropped connections and reloads.
UPLOAD_CHUNK = 8 * 1024 * 1024
UPLOAD_ID = re.compile(r'[0-9a-f]{32}')


class UploadInput(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    size: int = Field(ge=1, le=500 * 1024 ** 2)


class UploadFinish(BaseModel):
    to: Literal['inbox', 'subject']
    subject_id: str = Field(default='', max_length=64)
    title: str = Field(default='', max_length=200)
    category: Literal[''] | MaterialCategory = ''


def upload_files(id):
    if not UPLOAD_ID.fullmatch(id):
        raise HTTPException(404, '上传已过期或不存在，请重新上传。')
    meta, part = DATA / 'uploads' / f'{id}.json', DATA / 'uploads' / f'{id}.part'
    if not meta.is_file() or not part.is_file():
        raise HTTPException(404, '上传已过期或不存在，请重新上传。')
    return json.loads(meta.read_text()), meta, part


def upload_state(id, info, part):
    return {'id': id, 'filename': info['filename'], 'size': info['size'], 'received': part.stat().st_size, 'chunk_size': UPLOAD_CHUNK}


@app.post('/api/uploads', status_code=201)
async def create_upload(body: UploadInput):
    folder = DATA / 'uploads'
    folder.mkdir(exist_ok=True)
    # Unfinished uploads stay two days, so a reader can come back and continue.
    for meta in folder.glob('*.json'):
        if time.time() - meta.stat().st_mtime > 2 * 86400:
            meta.with_suffix('.part').unlink(missing_ok=True)
            meta.unlink(missing_ok=True)
    id = uuid.uuid4().hex
    info = {'filename': Path(body.filename).name[:200], 'size': body.size, 'created': time.time()}
    (folder / f'{id}.part').touch()
    (folder / f'{id}.json').write_text(json.dumps(info, ensure_ascii=False))
    return upload_state(id, info, folder / f'{id}.part')


@app.get('/api/uploads/{id}')
async def get_upload(id: str):
    info, _, part = upload_files(id)
    return upload_state(id, info, part)


@app.put('/api/uploads/{id}')
async def put_upload_piece(id: str, offset: int, request: Request):
    """Append the bytes starting at `offset`; a mismatch reports where to continue."""
    info, meta, part = upload_files(id)
    received = part.stat().st_size
    if offset != received:
        return JSONResponse({'detail': '上传位置不一致，请从服务器已收到的位置继续。', 'received': received}, status_code=409)
    written = 0
    with part.open('r+b') as f:
        f.seek(received)
        async for chunk in request.stream():
            written += len(chunk)
            if written > 2 * UPLOAD_CHUNK or received + written > info['size']:
                f.truncate(received)
                raise HTTPException(413, '上传内容超出文件大小。')
            f.write(chunk)
    meta.touch()
    return upload_state(id, info, part)


@app.post('/api/uploads/{id}/finish')
async def finish_upload(id: str, body: UploadFinish):
    """Hand a complete upload to 待整理 or straight to a subject, like the single-request uploads."""
    info, meta, part = upload_files(id)
    if body.to == 'subject' and not store.one('SELECT id FROM library_subjects WHERE id=?', (body.subject_id,)):
        raise HTTPException(404, '未找到科目，请先创建科目。')
    received = part.stat().st_size
    if received != info['size']:
        return JSONResponse({'detail': '文件还没有传完。', 'received': received}, status_code=409)
    (DATA / 'documents').mkdir(exist_ok=True)
    temp = DATA / 'documents' / (uuid.uuid4().hex + '.part')
    part.replace(temp)
    meta.unlink(missing_ok=True)
    try:
        from .pipeline import file_sha256
        digest = await asyncio.to_thread(file_sha256, temp)
        document = await asyncio.to_thread(finish_register, temp, info['filename'], digest)
    finally:
        temp.unlink(missing_ok=True)
    if body.to == 'inbox':
        return inbox_runtime.add(document)
    return file_into_subject(body.subject_id, document, body.title, body.category)


@app.post('/api/library/subjects/{subject_id}/folders', status_code=201)
async def create_folder(subject_id: str, body: FolderInput):
    if not store.one('SELECT id FROM library_subjects WHERE id=?', (subject_id,)):
        raise HTTPException(404, '未找到科目。')
    folder = {'id': uuid.uuid4().hex, 'subject_id': subject_id, 'name': body.name, 'created': time.time()}
    store.execute('INSERT INTO library_folders VALUES(?,?,?,?)', tuple(folder.values()))
    return folder


@app.delete('/api/library/subjects/{subject_id}/folders/{folder_id}')
async def delete_folder(subject_id: str, folder_id: str):
    if not store.one('SELECT id FROM library_folders WHERE id=? AND subject_id=?', (folder_id, subject_id)):
        raise HTTPException(404, '未找到文件夹。')
    store.execute('UPDATE library_materials SET folder_id=NULL WHERE folder_id=?', (folder_id,))
    store.execute('DELETE FROM library_folders WHERE id=?', (folder_id,))
    return {'removed': folder_id}


@app.patch('/api/library/materials/{material_id}')
async def patch_material(material_id: str, body: MaterialPatch):
    row = store.one('SELECT * FROM library_materials WHERE id=?', (material_id,))
    if not row:
        raise HTTPException(404, '未找到这份资料。')
    sets, vals = [], []
    if body.category is not None:
        sets.append('category=?'); vals.append(body.category)
    if body.title is not None:
        title = body.title.strip()
        if not title:
            raise HTTPException(422, '资料名称不能为空。')
        sets.append('title=?'); vals.append(title)
    if body.folder_id is not None:
        if body.folder_id == '':
            sets.append('folder_id=NULL')
        else:
            if not store.one('SELECT id FROM library_folders WHERE id=? AND subject_id=?', (body.folder_id, row['subject_id'])):
                raise HTTPException(404, '未找到文件夹。')
            sets.append('folder_id=?'); vals.append(body.folder_id)
    if sets:
        store.execute('UPDATE library_materials SET ' + ','.join(sets) + ' WHERE id=?', (*vals, material_id))
    return store.one('SELECT * FROM library_materials WHERE id=?', (material_id,))


@app.get('/api/library/trash')
async def library_trash():
    return {'items': store.rows(
        'SELECT m.*,s.name AS subject_name,d.name AS filename'
        ' FROM library_materials m JOIN library_subjects s ON s.id=m.subject_id'
        ' JOIN documents d ON d.id=m.document_id'
        ' WHERE m.trashed_at IS NOT NULL ORDER BY m.trashed_at DESC,m.id')}


# \x00 and \x01 mark where a search match starts and ends inside a snippet.
CJK_GAP = re.compile(r'(?<=[\x00\x01\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]) (?=[\x00\x01\u3000-\u303f\u4e00-\u9fff\uff00-\uffef])')


def flowing(text):
    """One line of page text: whitespace collapsed, and no space left where a line break split Chinese."""
    return CJK_GAP.sub('', ' '.join(text.split()))


@app.get('/api/library/search')
async def search_library(q: str = '', limit: int = 40):
    """Pages of untrashed materials whose text holds every word of `q`, ignoring case and line breaks."""
    words = [w.lower() for w in q.split()][:8]
    if not words or len(q) > 200:
        raise HTTPException(422, '请输入 1–200 字的搜索内容。')
    limit = max(1, min(limit, 200))
    rows = store.rows('SELECT m.id AS material_id, m.title, m.subject_id, s.name AS subject_name, m.document_id, d.pages'
                      ' FROM library_materials m JOIN library_subjects s ON s.id=m.subject_id JOIN documents d ON d.id=m.document_id'
                      ' WHERE m.trashed_at IS NULL ORDER BY s.created, m.created, m.id')
    hits, total = [], 0
    for row in rows:
        try:
            pages = json.loads(row.pop('pages') or '[]')
        except ValueError:
            continue
        for page in pages:
            text = (page.get('text') or '').replace('\x00', '').replace('\x01', '')
            # Matching ignores whitespace, so a phrase broken across lines is still found.
            kept = [i for i, ch in enumerate(text) if not ch.isspace()]
            flat = ''.join(text[i] for i in kept).lower()
            if not kept or not all(w in flat for w in words):
                continue
            total += 1
            if len(hits) >= limit:
                continue
            at = flat.find(words[0])
            start, end = kept[at], kept[at + len(words[0]) - 1] + 1
            lo, hi = max(0, start - 50), min(len(text), end + 70)
            before, rest = flowing(text[lo:start] + '\x00' + text[start:end] + '\x01' + text[end:hi]).split('\x00')
            match, after = rest.split('\x01')
            hits.append(row | {'page': page['page'], 'before': ('…' if lo else '') + before, 'match': match,
                               'after': after + ('…' if hi < len(text) else '')})
    return {'query': q, 'hits': hits, 'total': total}


@app.post('/api/library/materials/{material_id}/trash')
async def trash_material(material_id: str):
    if not store.execute('UPDATE library_materials SET trashed_at=COALESCE(trashed_at,?) WHERE id=?',
                         (time.time(), material_id)):
        raise HTTPException(404, '未找到这份资料。')
    return store.one('SELECT * FROM library_materials WHERE id=?', (material_id,))


@app.post('/api/library/materials/{material_id}/restore')
async def restore_material(material_id: str):
    if not store.execute('UPDATE library_materials SET trashed_at=NULL WHERE id=?', (material_id,)):
        raise HTTPException(404, '未找到这份资料。')
    return store.one('SELECT * FROM library_materials WHERE id=?', (material_id,))


def document_files(doc_id, path):
    """Files and folders derived from one document under the data directory."""
    documents = store.root / 'documents'
    yield store.root / path if path else None
    for suffix in ('.retypeset.pdf', '.retypeset-map.json', '.latex.zip', '.pages', '.retypeset.pages'):
        yield documents / f'{doc_id}{suffix}'


@app.delete('/api/library/materials/{material_id}')
async def delete_material(material_id: str):
    row = store.one('SELECT * FROM library_materials WHERE id=?', (material_id,))
    if not row:
        raise HTTPException(404, '未找到这份资料。')
    doc_id = row['document_id']
    if store.one('SELECT id FROM library_materials WHERE document_id=? AND id!=? LIMIT 1', (doc_id, material_id)) is None \
            and store.one("SELECT id FROM jobs WHERE document_id=? AND status IN ('queued','running','cancelling') LIMIT 1", (doc_id,)):
        raise HTTPException(409, '这份资料还有处理中的任务，请等待结束或先取消。')
    with store.connect() as c:
        c.execute('DELETE FROM library_metadata WHERE material_id=?', (material_id,))
        c.execute('UPDATE library_inbox SET material_id=NULL WHERE material_id=?', (material_id,))
        c.execute('DELETE FROM library_materials WHERE id=?', (material_id,))
        if c.execute('SELECT id FROM library_materials WHERE document_id=? LIMIT 1', (doc_id,)).fetchone():
            return {'removed': material_id, 'document_deleted': False, 'files': []}
        # 孤儿文档：连文件与衍生数据一起清掉
        doc = c.execute('SELECT path FROM documents WHERE id=?', (doc_id,)).fetchone()
        jobs = [r['id'] for r in c.execute('SELECT id FROM jobs WHERE document_id=?', (doc_id,))]
        for jid in jobs:
            c.execute('DELETE FROM segments WHERE job_id=?', (jid,))
            c.execute('DELETE FROM revisions WHERE job_id=?', (jid,))
        for table in ('jobs', 'library_inbox'):
            c.execute(f'DELETE FROM {table} WHERE document_id=?', (doc_id,))
        for table in ('memory_events', 'ask_log', 'signals'):
            c.execute(f'DELETE FROM {table} WHERE doc_id=?', (doc_id,))
        # Each edition keeps its own reading state (`<doc>` and `<doc>:retypeset`).
        c.execute("DELETE FROM reader_state WHERE doc_id=? OR substr(doc_id,1,?)=?", (doc_id, len(doc_id) + 1, doc_id + ':'))
        c.execute('DELETE FROM documents WHERE id=?', (doc_id,))
    files = []
    roots = {(store.root / 'documents').resolve(), (store.root / 'jobs').resolve()}
    targets = [*document_files(doc_id, doc['path'] if doc else None), *(store.root / 'jobs' / jid for jid in jobs)]
    for target in filter(None, targets):
        p = target.resolve()
        if p.parent not in roots:
            continue
        handle = _PDF_HANDLES.pop(str(target), None)
        if handle:
            handle[1].close()
        try:
            if p.is_dir():
                shutil.rmtree(p)
            elif p.is_file():
                p.unlink()
            else:
                continue
            files.append(p.name)
        except OSError:
            pass
    return {'removed': material_id, 'document_deleted': True, 'files': files}


from .inbox import install as install_inbox
inbox_runtime = install_inbox(app, store, pipeline, register_pdf)

from .ink import install as install_ink
install_ink(app, store)

from .memory import install as install_memory
memory_runtime = install_memory(app, store, pipeline)

from .capture import install as install_capture
source_of = install_capture(app, store, register_bytes, lambda document: inbox_runtime.add(document), file_into_subject)

from .discovery_materials import install as install_discovery_materials
materials_runtime = install_discovery_materials(app, store, register_bytes, lambda document: inbox_runtime.add(document))

from .discover import install as install_discover
discover_runtime = install_discover(app, store, pipeline, materials_runtime)

from .translation import install as install_translation
translation_runtime = install_translation(app, store, pipeline)

from .knots import install as install_knots
knots_runtime = install_knots(app, store, pipeline, flowing)
# A new signal is anchored to the knot tied on its page; filing a material with its knowledge points anchors the
# subject's signals again, as tying or untying a knot does.
memory_runtime.knots['anchor'] = knots_runtime['anchor']
inbox_runtime.hooks['filed'] = knots_runtime['reanchor']


@app.get('/api/documents/{id}/file')
async def document_file(id: str):
    return FileResponse(require_document(id)['path'], media_type='application/pdf')


@app.get('/api/documents/{id}/retypeset')
async def document_retypeset(id: str):
    require_document(id)
    path = store.root / 'documents' / f'{id}.retypeset.pdf'
    from .memory import RETYPESET_MAPS
    from .typesetting import page_map
    return {'available': path.exists(), 'pagemap': page_map(store, id, RETYPESET_MAPS.get(id))}


@app.get('/api/documents/{id}/latex/source')
async def document_latex_source(id: str):
    require_document(id)
    path = store.root / 'documents' / f'{id}.latex.zip'
    if not path.is_file():
        raise HTTPException(404, '该书尚无可下载的 LaTeX 源文件。')
    return FileResponse(path, media_type='application/zip', filename='book-latex.zip')


@app.get('/api/documents/{id}/retypeset/file')
async def document_retypeset_file(id: str):
    require_document(id)
    path = store.root / 'documents' / f'{id}.retypeset.pdf'
    if not path.exists():
        raise HTTPException(404, '该书尚未制作重排版。')
    return FileResponse(path, media_type='application/pdf')


class JobInput(BaseModel):
    document_id: str = Field(pattern=r'^[a-f0-9]{64}$')
    record_id: str = Field(pattern=r'^\d{1,30}$')
    mode: str = Field(default='pilot',pattern=r'^(pilot|full)$')
    start: float = Field(default=0,ge=0,le=14400,allow_inf_nan=False)
    duration: int = Field(default=240,ge=180,le=300)


@app.post('/api/jobs', status_code=201)
async def create_job(body: JobInput):
    require_ticnote()
    require_document(body.document_id)
    if body.mode == 'full':
        approved = store.one("SELECT id FROM jobs WHERE document_id=? AND record_id=? AND mode='pilot' AND status='completed' AND approved=1 LIMIT 1",(body.document_id,body.record_id))
        if not approved: raise HTTPException(409,'请先检查试做结果并确认通过，再处理整节课。')
    # Only details are read here; no cloud transcription/summary endpoint is used.
    detail = await ticnote.detail(body.record_id)
    ticnote.audio_url(detail)
    title = str(detail.get('title') or detail.get('fileName') or '课堂录音')[:300]
    start,end = (body.start,body.start+body.duration) if body.mode=='pilot' else (0,None)
    existing = store.one("SELECT id FROM jobs WHERE document_id=? AND record_id=? AND mode=? AND start=? AND status IN ('queued','running','cancelling') LIMIT 1",(body.document_id,body.record_id,body.mode,start))
    if existing: return public_job(require_job(existing['id']))
    id = uuid.uuid4().hex; now=time.time()
    store.execute('INSERT INTO jobs(id,document_id,record_id,title,mode,start,end,status,phase,progress,data,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                  (id,body.document_id,body.record_id,title,body.mode,start,end,'queued','queued','{}','{}',now,now))
    pipeline.wake.set()
    return public_job(require_job(id))


@app.get('/api/jobs')
async def jobs(document_id: Optional[str] = None):
    query,params = ("SELECT id FROM jobs WHERE mode!='organize' ORDER BY created DESC LIMIT 100",()) if not document_id else ("SELECT id FROM jobs WHERE document_id=? AND mode!='organize' ORDER BY created DESC LIMIT 100",(document_id,))
    return {'jobs':[public_job(require_job(x['id'])) for x in store.rows(query,params)]}


@app.get('/api/jobs/{id}')
async def job_status(id: str):
    return public_job(require_job(id))


@app.post('/api/jobs/{id}/cancel')
async def cancel(id: str):
    require_job(id);pipeline.cancel(id)
    return public_job(require_job(id))


@app.post('/api/jobs/{id}/retry')
async def retry(id: str):
    job = require_job(id)
    if job['status'] not in ('failed','cancelled','interrupted'):
        raise HTTPException(409,'此任务无需继续，或仍在运行。')
    store.update_job(id,status='queued',error=None,approved=0)
    pipeline.wake.set()
    return public_job(require_job(id))


@app.post('/api/jobs/{id}/approve')
async def approve(id: str):
    job = require_job(id)
    if job['status']!='completed' or job['mode']!='pilot':
        raise HTTPException(409,'只有已完成的试做可以确认通过。')
    store.update_job(id,approved=1)
    store.execute('INSERT INTO revisions(job_id,kind,created,after) VALUES(?,?,?,?)',(id,'pilot_approved',time.time(),'{}'))
    return public_job(require_job(id))


@app.post('/api/jobs/{id}/review')
async def automatic_review(id: str):
    job=require_job(id)
    if job['status']!='completed': raise HTTPException(409,'请先完成当前任务，失败或中断时可继续未完成步骤。')
    if job['data'].get('review_version'): return public_job(job)
    store.update_job(id,status='queued',phase='review',approved=0,error=None)
    pipeline.wake.set()
    return public_job(require_job(id))


@app.get('/api/jobs/{id}/result')
async def result(id: str):
    job = require_job(id)
    segments = store.segments(id)
    # Raw text is returned; original provider payload stays in local DB/export.
    for s in segments:
        s.pop('raw',None)
        review=s['review'] or {}
        if review.get('status')=='completed' and not s['manual']:
            s['initial_analysis']=s['analysis']
            s['analysis']=review['analysis'];s['pages']=review['analysis']['pages']
            s['auto_text']=review['decision']['text']
        else: s['auto_text']=None
    return {'job':public_job(job),'segments':segments}


class Revision(BaseModel):
    revision: int = Field(ge=0)
    text: str = Field(max_length=30000)
    pages: list[int] = Field(max_length=20)
    items: list[dict] = Field(default_factory=list,max_length=20)


@app.patch('/api/jobs/{id}/segments/{segment_id}')
async def revise(id: str, segment_id: str, body: Revision):
    job = require_job(id)
    if job['status'] in ('queued','running','cancelling'): raise HTTPException(409,'请等当前处理结束或先取消，再修订结果。')
    page_count = len(require_document(job['document_id'])['pages'])
    if any(type(p) is not int or not 1<=p<=page_count for p in body.pages): raise HTTPException(422,'页码超出 PDF 范围。')
    for item in body.items:
        if not isinstance(item.get('text'),str) or len(item['text'])>2000 or item.get('kind') not in ('key_point','teacher_extra','uncertainty','teacher_emphasis','ai_review'):
            raise HTTPException(422,'重点内容格式不正确。')
    with store.connect() as c:
        row = c.execute('SELECT * FROM segments WHERE id=? AND job_id=?',(segment_id,id)).fetchone()
        if not row: raise HTTPException(404,'未找到录音片段。')
        if row['revision']!=body.revision: raise HTTPException(409,'此片段已被其他页面修改，请刷新后重试。')
        before = dict(row); analysis=json.loads(row['analysis'] or '{}')
        # User edits are explicitly identified; original model response remains in audit files/revisions.
        analysis.update(items=[{'kind':x['kind'],'text':x['text'],'evidence_quote':str(x.get('evidence_quote',''))[:4000],'user_edited':True} for x in body.items], pages=sorted(set(body.pages)))
        after={'text':body.text,'pages':sorted(set(body.pages)),'analysis':analysis}
        c.execute('UPDATE segments SET text=?,pages=?,analysis=?,manual=1,revision=revision+1 WHERE id=?',(body.text,dump(after['pages']),dump(analysis),segment_id))
        c.execute('INSERT INTO revisions(job_id,segment_id,before,after,created,kind) VALUES(?,?,?,?,?,?)',(id,segment_id,dump(before),dump(after),time.time(),'manual_edit'))
        c.execute('UPDATE jobs SET approved=0,updated=? WHERE id=?',(time.time(),id))
    return {'saved':True,'revision':body.revision+1}


@app.get('/api/jobs/{id}/segments/{segment_id}/revisions')
async def revisions(id: str, segment_id: str):
    require_job(id)
    return {'revisions':store.rows("SELECT id,before,after,created,kind FROM revisions WHERE job_id=? AND segment_id=? AND kind='manual_edit' ORDER BY id DESC",(id,segment_id))}


@app.get('/api/jobs/{id}/export')
async def export(id: str):
    job = require_job(id)
    data={'format':'classroom-source-linked-v1','job':public_job(job),'segments':store.segments(id),
          'revisions':store.rows('SELECT * FROM revisions WHERE job_id=? ORDER BY id',(id,))}
    return JSONResponse(data,headers={'Content-Disposition':'attachment; filename="classroom-export.json"'})


def byte_range(value, size):
    if not value: return 0,size-1,200
    m=re.fullmatch(r'bytes=(\d*)-(\d*)',value)
    if not m or not any(m.groups()): raise ValueError('Invalid range')
    a,b=m.groups()
    if not a:
        if int(b)<=0: raise ValueError('Invalid suffix')
        start,end=max(0,size-int(b)),size-1
    else:
        start,end=int(a),min(int(b),size-1) if b else size-1
    if start>=size or start>end: raise ValueError('Unsatisfiable')
    return start,end,206


@app.api_route('/api/jobs/{id}/audio',methods=['GET','HEAD'])
async def audio(id: str, request: Request):
    job=require_job(id)
    path=DATA/'jobs'/id/'playback.m4a'
    if not job['data'].get('prepared') or not path.exists(): raise HTTPException(409,'播放音频尚未准备好。')
    size=path.stat().st_size
    try: start,end,status=byte_range(request.headers.get('range'),size)
    except ValueError:
        return JSONResponse({'detail':'音频范围无效。'},status_code=416,headers={'Content-Range':f'bytes */{size}'})
    headers={'Accept-Ranges':'bytes','Content-Length':str(end-start+1)}
    if status==206:headers['Content-Range']=f'bytes {start}-{end}/{size}'
    def stream():
        with path.open('rb') as f:
            f.seek(start);remaining=end-start+1
            while remaining:
                chunk=f.read(min(256*1024,remaining))
                if not chunk:break
                remaining-=len(chunk);yield chunk
    from fastapi.responses import Response
    if request.method=='HEAD':return Response(status_code=status,headers=headers,media_type='audio/mp4')
    return StreamingResponse(stream(),status_code=status,headers=headers,media_type='audio/mp4')


def entry():
    """The reading interface: knotera, or Studia on a checkout that does not have knotera yet."""
    return '/course-library-v2/' + ('knotera.html' if (ROOT / 'knotera.html').is_file() else 'studia.html')


@app.get('/{route:path}')
async def static(route: str):
    if route in ('','course-library-v2','course-library-v2/'):
        return RedirectResponse(entry(), status_code=307)
    if route.startswith('course-library-v2/'):route=route[len('course-library-v2/'):]
    # Earlier interfaces, Studia included once knotera has replaced it, open the current one.
    if route in {'index.html','compare.html','classroom-preview.html','lecture-preview.html','native-preview.html'} \
            or route == 'studia.html' and entry().endswith('knotera.html'):
        return RedirectResponse(entry(), status_code=307)
    if route in {'app.js','styles.css','library.js','library.css','inbox.js','reader.js','reader.css',
                 'native-reader.js','native-reader.css','classroom-panel.js','classroom-panel.css',
                 'lecture-data.js','studia-data.js','studia-web.js','course-probes-v1/data.js'}:
        raise HTTPException(410, '此界面已停用，请从 /course-library-v2/ 打开。')
    p=Path(route);target=(ROOT/p).resolve()
    suffix={'.html':None,'.css':None,'.js':'text/javascript','.mjs':'text/javascript','.wasm':'application/wasm',
            '.bcmap':'application/octet-stream','.pfb':None,'.png':None,'.svg':None,'.pdf':None,'.woff':None,'.woff2':None,'.ttf':None}
    if not p.parts or any(x.startswith('.') for x in p.parts) or (len(p.parts)>1 and p.parts[0] not in ('assets','vendor','previews')) or ROOT not in target.parents or target.suffix not in suffix or not target.is_file():
        raise HTTPException(404,'未找到文件。')
    return FileResponse(target,media_type=suffix[target.suffix])
