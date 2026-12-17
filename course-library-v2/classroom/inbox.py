"""Upload, inspect and explicitly confirm filing proposals."""
import json
import time
import uuid
from types import SimpleNamespace
from typing import Literal

from fastapi import File, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

from .store import dump, MaterialCategory, material_category


class FilingInput(BaseModel):
    subject_id: str = Field(default='',max_length=64)
    subject_name: str = Field(default='',max_length=120)
    chapter: str = Field(default='',max_length=200)
    title: str = Field(min_length=1,max_length=200)
    keep_analysis: bool = True
    category: MaterialCategory | None = None

    @field_validator('subject_id','subject_name','chapter','title')
    @classmethod
    def trim(cls,value):
        return value.strip()


class ProcessingInput(BaseModel):
    mathpix_mode: Literal['off', 'missing', 'all'] = 'all'
    qwen_proofread: bool = True
    make_latex: bool = True


class ReviewDecision(BaseModel):
    decision: Literal['accept', 'keep']


class BatchReviewDecision(ReviewDecision):
    pages: list[int] | None = Field(default=None, max_length=2000)


def install(app,store,pipeline,register_pdf):
    # Called with the subject id after a material is filed with its knowledge points (api.py sets it).
    hooks={'filed':None}

    def filed(material):
        if material and hooks['filed']:
            hooks['filed'](material['subject_id'])
        return material

    def require(id):
        row=store.one('SELECT * FROM library_inbox WHERE id=?',(id,))
        if not row: raise HTTPException(404,'未找到待整理资料。')
        return row

    def public(row,detail=False):
        job=store.job(row['id']);doc=store.document(row['document_id'])
        result={'id':row['id'],'document_id':row['document_id'],'filename':doc['name'],
                'page_count':len(doc['pages']),'created':row['created'],'material_id':row['material_id'],
                'status':'archived' if row['material_id'] else job['status'],'phase':job['phase'],
                'progress':job['progress'],'error':job['error'],'source_file':'/api/documents/'+doc['id']+'/file'}
        if row['material_id']:
            m=store.one('SELECT subject_id FROM library_materials WHERE id=?',(row['material_id'],))
            result['subject_id']=m['subject_id'] if m else None
        target=json.loads(row['target']) if row['target'] else None
        if target:
            m=store.one('SELECT m.id,m.title,m.subject_id,m.category,s.name AS subject_name FROM library_materials m '
                        'JOIN library_subjects s ON s.id=m.subject_id WHERE m.id=?',(target.get('material_id'),))
            result['target']={'material_id':m['id'],'title':m['title'],'subject_id':m['subject_id'],'subject_name':m['subject_name'],
                              'category':material_category(m['category'],len(doc['pages']))} if m else None
        from .document_processing import guess_category
        source=store.one('SELECT url,data,captured FROM library_sources WHERE document_id=?',(doc['id'],))
        result['source']=source and json.loads(source['data'])|{'url':source['url'],'captured':source['captured']}
        try:
            result['suggested_category']='article' if source else guess_category(store.root/doc['path'])
        except (OSError, RuntimeError, ValueError):
            result['suggested_category']=None
        if detail:
            from .organizer import mathpix_creds
            from .document_processing import review_summary
            result.update(result=job['data'].get('result'),coverage=job['data'].get('coverage'),
                          inspection=job['data'].get('inspection'), processing=job['data'].get('processing'),
                          mathpix_available=bool(mathpix_creds()), proofreading=review_summary(job['data']),
                          typesetting=job['data'].get('typesetting'),
                          confirmation=json.loads(row['confirmation']) if row['confirmation'] else None)
        return result

    def file_item(c,id,body):
        """File an inbox item inside an open IMMEDIATE transaction; idempotent."""
        row=dict(c.execute('SELECT * FROM library_inbox WHERE id=?',(id,)).fetchone())
        if row['material_id']:
            return dict(c.execute('SELECT * FROM library_materials WHERE id=?',(row['material_id'],)).fetchone())
        job=dict(c.execute('SELECT * FROM jobs WHERE id=?',(id,)).fetchone())
        if job['status'] in ('queued','running','cancelling'):
            raise HTTPException(409,'请等整理完成，或先停止整理再手动归档。')
        sid=body.subject_id
        if sid:
            if not c.execute('SELECT id FROM library_subjects WHERE id=?',(sid,)).fetchone():
                raise HTTPException(422,'所选科目不存在。')
        else:
            existing=c.execute('SELECT id FROM library_subjects WHERE name=? ORDER BY created LIMIT 1',(body.subject_name,)).fetchone()
            sid=existing['id'] if existing else uuid.uuid4().hex
            if not existing:
                c.execute('INSERT INTO library_subjects VALUES(?,?,?)',(sid,body.subject_name,time.time()))
        c.execute('INSERT OR IGNORE INTO library_materials(id,subject_id,document_id,title,created) VALUES(?,?,?,?,?)',
                  (uuid.uuid4().hex,sid,row['document_id'],body.title,time.time()))
        material=dict(c.execute('SELECT * FROM library_materials WHERE subject_id=? AND document_id=?',(sid,row['document_id'])).fetchone())
        data=json.loads(job['data'] or '{}')
        metadata={'inbox_id':id,'coverage':data.get('coverage'),'result':data.get('result') if body.keep_analysis else None}
        # Explicit confirmation may update a previously manually uploaded copy.
        c.execute('UPDATE library_materials SET title=?,category=COALESCE(?,category) WHERE id=?',(body.title,body.category,material['id']))
        c.execute('INSERT OR REPLACE INTO library_metadata VALUES(?,?,?)',(material['id'],body.chapter,dump(metadata)))
        confirmation=body.model_dump()|{'subject_id':sid,'confirmed_at':time.time()}
        c.execute('UPDATE library_inbox SET material_id=?,confirmation=? WHERE id=?',(material['id'],dump(confirmation),id))
        material['title']=body.title
        if body.category is not None: material['category']=body.category
        return material

    def auto_file(id):
        """Processing started from a filed material goes back to it, keeping its name and category."""
        with store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT * FROM library_inbox WHERE id=?',(id,)).fetchone()
            job=c.execute('SELECT status,data FROM jobs WHERE id=?',(id,)).fetchone()
            if not row or row['material_id'] or not row['target'] or not job or job['status']!='completed':
                return None
            m=c.execute('SELECT * FROM library_materials WHERE id=?',(json.loads(row['target']).get('material_id'),)).fetchone()
            if not m:
                return None  # The material was deleted; the item stays for manual filing.
            meta=c.execute('SELECT chapter FROM library_metadata WHERE material_id=?',(m['id'],)).fetchone()
            result=json.loads(job['data'] or '{}').get('result') or {}
            chapter=(meta['chapter'] if meta and meta['chapter'] else str(result.get('chapter') or ''))[:200]
            material=file_item(c,id,FilingInput(subject_id=m['subject_id'],title=m['title'],chapter=chapter))
        return filed(material)

    def sweep():
        """File targeted items that finished while the server was stopping."""
        for row in store.rows('SELECT id FROM library_inbox WHERE material_id IS NULL AND target IS NOT NULL'):
            try:
                auto_file(row['id'])
            except Exception:
                pass

    pipeline.after_run.append(auto_file)

    @app.post('/api/library/materials/{material_id}/process',status_code=201)
    async def process_material(material_id:str):
        """Recognise, proofread and typeset a filed material; results return to the same material."""
        m=store.one('SELECT * FROM library_materials WHERE id=?',(material_id,))
        if not m: raise HTTPException(404,'未找到这份资料。')
        if m['trashed_at']: raise HTTPException(422,'这份资料在废纸篓中，请先恢复。')
        doc=store.document(m['document_id'])
        target=dump({'material_id':material_id})
        with store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT * FROM library_inbox WHERE document_id=?',(doc['id'],)).fetchone()
            if row:
                id=row['id']
                job=c.execute('SELECT status FROM jobs WHERE id=?',(id,)).fetchone()
                # Filed straight from 待整理 without processing: the same item can still be processed.
                if row['material_id'] and job and job['status']!='awaiting_options':
                    raise HTTPException(409,'这份资料已经整理过。')
                c.execute('UPDATE library_inbox SET material_id=NULL,confirmation=NULL,target=? WHERE id=?',(target,id))
            else:
                id=uuid.uuid4().hex;now=time.time();pages=doc['pages']
                inspection={'total_pages':len(pages),
                            'text_layer_pages':[p['page'] for p in pages if p.get('native_text',p['text']).strip()],
                            'usable_text_pages':[p['page'] for p in pages if p['usable']],
                            'needs_ocr_pages':[p['page'] for p in pages if not p['usable']]}
                c.execute('INSERT INTO library_inbox(id,document_id,created,target) VALUES(?,?,?,?)',(id,doc['id'],now,target))
                c.execute('INSERT INTO jobs(id,document_id,title,mode,status,phase,progress,data,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?)',
                          (id,doc['id'],m['title'],'organize','awaiting_options','inspect','{}',dump({'inspection':inspection}),now,now))
        # An item that had already finished processing is filed back at once.
        auto_file(id)
        return public(require(id),True)

    @app.get('/api/library/inbox')
    async def inbox_list():
        from .organizer import mathpix_creds
        return {'items':[public(row) for row in store.rows('SELECT * FROM library_inbox WHERE material_id IS NULL ORDER BY created DESC')],
                'mathpix_available':bool(mathpix_creds())}

    @app.post('/api/library/inbox',status_code=201)
    async def upload(file:UploadFile=File(...)):
        return add(await register_pdf(file))

    def add(doc):
        """Put a registered PDF in 待整理; the same file returns its existing item."""
        now=time.time();id=uuid.uuid4().hex
        with store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            existing=c.execute('SELECT * FROM library_inbox WHERE document_id=?',(doc['id'],)).fetchone()
            if existing: id=existing['id']
            else:
                c.execute('INSERT INTO library_inbox(id,document_id,created) VALUES(?,?,?)',(id,doc['id'],now))
                c.execute('INSERT INTO jobs(id,document_id,title,mode,status,phase,progress,data,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?)',
                          (id,doc['id'],doc['name'],'organize','awaiting_options','inspect','{}',dump({'inspection':doc['inspection']}),now,now))
        return public(require(id),True)

    @app.post('/api/library/inbox/{id}/start')
    async def start(id:str, body:ProcessingInput):
        from .organizer import mathpix_creds
        from .typesetting import available
        row=require(id)
        if body.mathpix_mode != 'off' and not mathpix_creds():
            raise HTTPException(422,'Mathpix 尚未配置，请选择不用 Mathpix，或配置后再开始。')
        if body.make_latex and not available():
            raise HTTPException(422,'LaTeX 排版工具尚未就绪，请稍后重试。')
        with store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            job=dict(c.execute('SELECT * FROM jobs WHERE id=?',(id,)).fetchone())
            if row['material_id'] or job['status'] != 'awaiting_options':
                raise HTTPException(409,'该资料已经开始处理，请使用继续整理恢复进度。')
            data=json.loads(job['data']);data['processing']=body.model_dump()
            c.execute('UPDATE jobs SET status=?,phase=?,data=?,updated=? WHERE id=?',('queued','queued',dump(data),time.time(),id))
        pipeline.wake.set()
        return public(require(id),True)

    def needs_decision(review):
        return review.get('status')=='completed' and (review.get('corrections') or review.get('uncertainties')) and not review.get('decision')

    def apply_decision(review,pages,page,decision):
        """Record one page's decision; accepting writes its corrections into the document text."""
        if decision=='accept' and review['corrections']:
            target=pages[page-1]
            if target['text'] != review['source_text']:
                raise HTTPException(409,'原识别文本已变化，请重新校对。')
            text=target['text']
            for change in sorted(review['corrections'],key=lambda x:x['start'],reverse=True):
                if text[change['start']:change['end']] != change['before']:
                    raise HTTPException(409,'修改位置已变化。')
                text=text[:change['start']]+change['after']+text[change['end']:]
            target.setdefault('before_proofreading',target['text']);target['text']=text
            from .organizer import usable_text
            target['usable']=usable_text(text)
        review['decision']=decision
        review['decided_at']=time.time()

    def review_job(c,id):
        job=dict(c.execute('SELECT * FROM jobs WHERE id=?',(id,)).fetchone())
        if job['status'] != 'awaiting_review':
            raise HTTPException(409,'请在逐页校对完成后统一核对修改。')
        doc=dict(c.execute('SELECT * FROM documents WHERE id=?',(job['document_id'],)).fetchone())
        return job,json.loads(job['data']),json.loads(doc['pages'])

    def save_review(c,id,job,data,pages):
        c.execute('UPDATE documents SET pages=? WHERE id=?',(dump(pages),job['document_id']))
        c.execute('UPDATE jobs SET data=?,updated=? WHERE id=?',(dump(data),time.time(),id))

    @app.post('/api/library/inbox/{id}/proofreading/{page}')
    async def decide(id:str,page:int,body:ReviewDecision):
        require(id)
        with store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            job,data,pages=review_job(c,id)
            review=data.get('proofreading',{}).get(str(page))
            if not review or review['status'] != 'completed':
                raise HTTPException(404,'这一页尚无完整校对结果。')
            if review.get('decision'):
                if review['decision'] != body.decision:
                    raise HTTPException(409,'此页已确认，请保留整理记录以核对原始识别内容。')
                return public(require(id),True)
            apply_decision(review,pages,page,body.decision)
            save_review(c,id,job,data,pages)
        return public(require(id),True)

    @app.post('/api/library/inbox/{id}/proofreading')
    async def decide_pages(id:str,body:BatchReviewDecision):
        """One decision for many pages: the listed ones, or every page still waiting.

        Pages whose text changed since review are left for one-by-one review and reported.
        """
        require(id)
        with store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            job,data,pages=review_job(c,id)
            reviews=data.get('proofreading',{})
            chosen=[int(n) for n,r in reviews.items() if needs_decision(r) and (body.pages is None or int(n) in body.pages)]
            applied,skipped=[],[]
            for page in sorted(chosen):
                review=reviews[str(page)]
                try:
                    # A page with only questions has nothing to apply; accepting all means it was checked.
                    apply_decision(review,pages,page,body.decision if review['corrections'] else 'keep')
                    applied.append(page)
                except HTTPException:
                    skipped.append(page)
            save_review(c,id,job,data,pages)
        return public(require(id),True)|{'applied':applied,'skipped':skipped}

    @app.post('/api/library/inbox/{id}/finish-review')
    async def finish_review(id:str):
        row=require(id)
        with store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            job=dict(c.execute('SELECT * FROM jobs WHERE id=?',(id,)).fetchone())
            if row['material_id'] or job['status'] != 'awaiting_review':
                raise HTTPException(409,'当前不在校对确认阶段。')
            data=json.loads(job['data'])
            if any((r.get('corrections') or r.get('uncertainties')) and not r.get('decision') for r in data.get('proofreading',{}).values()):
                raise HTTPException(409,'请先逐页选择采用修改或保留原文。')
            data['review_confirmed']=True
            c.execute('UPDATE jobs SET status=?,phase=?,data=?,error=NULL,updated=? WHERE id=?',
                      ('queued','typeset',dump(data),time.time(),id))
        pipeline.wake.set()
        return public(require(id),True)

    @app.get('/api/library/inbox/{id}')
    async def detail(id:str):
        return public(require(id),True)

    @app.get('/api/library/inbox/{id}/export')
    async def export(id:str):
        row=require(id);job=store.job(id)
        return JSONResponse({'format':'course-organization-v1','item':public(row,True),'analysis_audit':job['data']},
                            headers={'Content-Disposition':f'attachment; filename="organization-{id}.json"'})

    @app.post('/api/library/inbox/{id}/cancel')
    async def cancel(id:str):
        row=require(id)
        if row['material_id']: raise HTTPException(409,'此资料已经归档。')
        pipeline.cancel(id)
        return public(require(id),True)

    @app.post('/api/library/inbox/{id}/retry')
    async def retry(id:str):
        row=require(id);job=store.job(id)
        if row['material_id'] or job['status'] not in ('failed','interrupted','cancelled'):
            raise HTTPException(409,'该任务无需重试，或仍在处理。')
        store.update_job(id,status='queued',error=None)
        pipeline.wake.set()
        return public(require(id),True)

    @app.post('/api/library/inbox/{id}/confirm')
    async def confirm(id:str,body:FilingInput):
        require(id)
        if not body.title or (not body.subject_id and not body.subject_name):
            raise HTTPException(422,'请填写资料标题和科目。')
        with store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            material=file_item(c,id,body)
        return filed(material)

    return SimpleNamespace(sweep=sweep, auto_file=auto_file, add=add, hooks=hooks)
