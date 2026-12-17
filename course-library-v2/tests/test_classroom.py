"""Isolated backend/worker tests; no TicNote or Spark calls."""
import asyncio
import json
import math
import os
import shutil
import tempfile
import time
import wave
from pathlib import Path

os.environ['CLASSROOM_DATA_DIR']=tempfile.mkdtemp(prefix='classroom-tests-')
os.environ['DISCOVER_WEB_SEARCH']='0'
os.environ['CLASSROOM_ASR_URL']='http://127.0.0.1:1'
os.environ['CLASSROOM_LLM_URL']='http://127.0.0.1:1'
os.environ['CLASSROOM_TAILSCALE_LOGIN']=''
os.environ['CLASSROOM_ALLOWED_HOSTS']=''
import fitz
import pytest
from fastapi.testclient import TestClient
from classroom import api
from classroom.pipeline import parse_analysis, boundaries
from classroom.providers import ProviderError, TicNote


class FakeTic:
    base='https://voice-api.ticnote.cn'
    def __init__(self,path):self.path=path;self.downloads=0
    async def detail(self,id):return {'title':'测试：中法数学课堂','fileUrl':'https://cdn.ticnote.cn/test.wav','duration':65}
    def audio_url(self,d):return d['fileUrl']
    async def download(self,d,destination,progress):self.downloads+=1;shutil.copyfile(self.path,destination);progress(destination.stat().st_size)
    async def projects(self):return [{'id':'1','name':'测试课程','count':1}]
    async def recordings(self,id):return [{'id':'2','name':'测试录音','folder':''}]


class FakeSpark:
    def __init__(self):self.asr_calls=0;self.analysis_calls=0;self.fail_at=None;self.delay=0
    async def ensure(self):pass
    async def close(self):pass
    async def transcribe(self,path):
        self.asr_calls+=1
        await asyncio.sleep(self.delay)
        if self.asr_calls==self.fail_at:raise ProviderError('模拟连接中断')
        text='注意极限与路径无关。 La limite doit être la même pour tout chemin.'
        return {'text':text,'language':'mixed'},text
    async def analyze_discovery(self,system,context):
        return await self.analyze(system,context)
    async def analyze(self,system,context):
        self.analysis_calls+=1
        return json.dumps({'pages':[1],'mapping_reason':'极限定义','mapping_quote':'注意极限与路径无关',
            'items':[{'kind':'teacher_emphasis','text':'极限与路径无关。','evidence_quote':'注意极限与路径无关'}],'corrections':[]},ensure_ascii=False)


@pytest.fixture
def environment(tmp_path,monkeypatch):
    path=tmp_path/'sample.wav'
    with wave.open(str(path),'wb') as w:
        w.setparams((1,2,16000,0,'NONE','not compressed'));w.writeframes(b'\0\0'*16000*65)
    fake_tic=FakeTic(path);fake_spark=FakeSpark()
    monkeypatch.setattr(api,'ticnote',fake_tic);monkeypatch.setattr(api.pipeline,'ticnote',fake_tic)
    monkeypatch.setattr(api,'spark',fake_spark);monkeypatch.setattr(api.pipeline,'spark',fake_spark)
    from classroom import organizer
    monkeypatch.setattr(organizer, 'mathpix_creds', lambda: None)
    monkeypatch.setenv('BOOK_EMBEDDING', '0')     # never send a test book to a real embedding service
    monkeypatch.setenv('BOOK_VIZ_ENABLED', '0')   # nor a question to a real model for a picture
    api.pipeline.closing=False
    with api.store.connect() as c:
        for table in ('library_metadata','library_inbox','library_materials','library_subjects','segments','jobs','documents','revisions'):c.execute('DELETE FROM '+table)
    with TestClient(api.app) as client:
        pdf=fitz.open();p=pdf.new_page();p.insert_text((50,60),'Limits and continuity. La limite est independante du chemin. Definition and epsilon delta.');body=pdf.tobytes();pdf.close()
        d=client.post('/api/documents',files={'file':('test.pdf',body,'application/pdf')});assert d.status_code==200
        yield client,d.json()['id'],fake_tic,fake_spark


def create(env):
    c,doc,*_=env;r=c.post('/api/jobs',json={'document_id':doc,'record_id':'2','mode':'pilot','duration':180});assert r.status_code==201,r.text;return r.json()['id']


def wait(c,id,status=('completed','failed','cancelled')):
    for _ in range(300):
        j=c.get('/api/jobs/'+id).json()
        if j['status'] in status:return j
        time.sleep(.05)
    raise AssertionError(j)


def test_source_validation():
    raw={'pages':[4],'mapping_quote':'la limite existe','mapping_reason':'definition','items':[{'kind':'teacher_emphasis','text':'重点','evidence_quote':'la limite existe'}],'corrections':[]}
    valid=parse_analysis(json.dumps(raw),'Ici, la limite existe.',{4})
    assert valid['items'][0]['kind']=='ai_review'
    raw['pages']=[99]
    with pytest.raises(ValueError):parse_analysis(json.dumps(raw),'Ici, la limite existe.',{4})
    raw['pages']=[4];raw['items'][0]['evidence_quote']='老师说考试必考'
    with pytest.raises(ValueError):parse_analysis(json.dumps(raw),'Ici, la limite existe.',{4})


def test_studia_pdf_editions_and_page_geometry(environment, monkeypatch):
    c, missing_id, *_ = environment
    from classroom.memory import RETYPESET_MAPS
    pdf = fitz.open()
    for width, height in [(600, 800), (800, 600)]:
        pdf.new_page(width=width, height=height)
    sid = c.post('/api/library/subjects', json={'name': 'Edition test'}).json()['id']
    result = c.post(f'/api/library/subjects/{sid}/documents', files={'file': ('editions.pdf', pdf.tobytes(), 'application/pdf')})
    pdf.close()
    doc_id = result.json()['document_id']
    monkeypatch.setitem(RETYPESET_MAPS, doc_id, [(1, 1), (3, 2)])
    path = api.store.root / 'documents' / f'{doc_id}.retypeset.pdf'
    pdf = fitz.open()
    for width, height in [(400, 600), (600, 400), (400, 600)]:
        pdf.new_page(width=width, height=height)
    pdf.save(path); pdf.close()
    try:
        m = next(m for m in c.get('/api/studia/bootstrap').json()['materials'] if m['document_id'] == doc_id)
        assert m['original']['page_count'] == 2
        assert m['original']['page_aspects'] == [.75, 1.333333]
        assert m['retypeset']['page_count'] == 3
        assert m['retypeset']['page_aspects'] == [.666667, 1.5, .666667]
        assert c.get(f'/api/documents/{doc_id}/page/3.png').status_code == 404
        response = c.get(f'/api/documents/{doc_id}/page/3.png?variant=retypeset')
        assert response.status_code == 200
        pix = fitz.Pixmap(response.content)
        assert abs(pix.width / pix.height - 2 / 3) < .002
        assert c.get(f'/api/documents/{missing_id}/page/1.png?variant=retypeset').status_code == 404
        assert c.get(f'/api/documents/{doc_id}/page/1.png?variant=invalid').status_code == 422
        # Replacing an edition must invalidate both its geometry and rendered cache.
        replacement = fitz.open()
        for _ in range(3): replacement.new_page(width=600, height=400)
        target = path.with_suffix('.new.pdf')
        replacement.save(target); replacement.close(); target.replace(path)
        response = c.get(f'/api/documents/{doc_id}/page/3.png?variant=retypeset')
        pix = fitz.Pixmap(response.content)
        assert abs(pix.width / pix.height - 1.5) < .002
        m = next(m for m in c.get('/api/studia/bootstrap').json()['materials'] if m['document_id'] == doc_id)
        assert m['retypeset']['page_aspects'] == [1.5, 1.5, 1.5]
    finally:
        path.unlink(missing_ok=True)


def test_retypeset_state_keeps_display_pages_and_projects_only_signals(environment, monkeypatch):
    c, doc_id, *_ = environment
    from classroom.memory import RETYPESET_MAPS, retypeset_to_original
    monkeypatch.setitem(RETYPESET_MAPS, doc_id, [(1, 1), (11, 21)])
    endpoint = f'/api/documents/{doc_id}/reader-state'
    base = {'page': 9, 'annotations': [], 'bookmarks': [9], 'updated': 1000000}
    assert c.put(endpoint, json=base).status_code == 200
    annotation = {'id': 'edition-question', 'page': 4, 'type': 'area', 'color': 'pink',
                  'rects': [{'x': .1, 'y': .2, 'w': .3, 'h': .1}], 'comment': 'Why?'}
    state = {'page': 4, 'annotations': [annotation], 'bookmarks': [4], 'updated': 2000000}
    assert c.put(endpoint + '?variant=retypeset', json=state).status_code == 200
    saved = c.get(endpoint + '?variant=retypeset').json()
    assert saved['page'] == 4 and saved['bookmarks'] == [4]
    assert saved['annotations'] == [annotation] and saved['page_space'] == 'retypeset'
    assert c.get(endpoint).json() == base
    signal = api.store.one("SELECT page FROM signals WHERE src='ann:edition-question:question'")
    assert signal['page'] == 7
    assert c.put(endpoint + '?variant=retypeset', json=state | {'page': 2, 'updated': 1000000}).status_code == 200
    assert c.get(endpoint + '?variant=retypeset').json()['page'] == 4
    # Older records contain source pages; display conversion must leave storage intact.
    key = doc_id + ':retypeset'
    api.store.execute('UPDATE reader_state SET data=? WHERE doc_id=?', (json.dumps(base), key))
    restored = c.get(endpoint + '?variant=retypeset').json()
    assert restored['page'] == 5 and restored['bookmarks'] == [5]
    assert json.loads(api.store.one('SELECT data FROM reader_state WHERE doc_id=?', (key,))['data']) == base
    assert c.get('/api/studia/bootstrap').json()['states'][key]['page'] == 5
    assert retypeset_to_original(330, [(308, 359), (334, 392)]) > 309


def test_segments_and_range():
    b=boundaries(125,[29,61,88],10,110)
    assert b[0][0]==10 and b[-1][1]==110
    assert all(a[1]==b[0] for a,b in zip(b,b[1:]))
    assert api.byte_range('bytes=10-19',100)==(10,19,206)
    assert api.byte_range('bytes=-10',100)==(90,99,206)
    with pytest.raises(ValueError):api.byte_range('bytes=100-',100)
    with pytest.raises(ProviderError):TicNote.check_audio_url('http://127.0.0.1/secrets')


def test_uncertain_math_stays_unconfirmed():
    source='集合有界，所以这个点六满足可积性。'
    draft={'pages':[], 'items':[{'kind':'key_point','text':'有界集合中的序列必收敛。','evidence_quote':'集合有界'}],
           'corrections':[{'original':'可积性','suggested':'柯西性质','reason':'术语疑似误识别'}]}
    result=parse_analysis(json.dumps(draft),source,set())
    item=result['items'][0]
    assert item['kind']=='uncertainty' and item['needs_review']
    assert '必收敛' not in item['text'] and item['model_draft']==draft['items'][0]['text']
    assert result['corrections'][0]['status']=='suggestion_only'


def test_complete_revision_range_and_gate(environment):
    c,doc,tic,spark=environment
    assert c.post('/api/jobs',json={'document_id':doc,'record_id':'2','mode':'full'}).status_code==409
    id=create(environment);job=wait(c,id);assert job['status']=='completed',job
    result=c.get(f'/api/jobs/{id}/result').json();segments=result['segments'];assert len(segments)>=2
    assert all('La limite' in s['raw_text'] and s['analysis']['items'] for s in segments)
    s=segments[0];raw=s['raw_text']
    edit={'revision':s['revision'],'text':'人工修订，保留法语 la limite。','pages':[],'items':s['analysis']['items']}
    assert c.patch(f'/api/jobs/{id}/segments/{s["id"]}',json=edit).status_code==200
    assert c.patch(f'/api/jobs/{id}/segments/{s["id"]}',json=edit).status_code==409
    changed=c.get(f'/api/jobs/{id}/result').json()['segments'][0]
    assert changed['raw_text']==raw and changed['text']==edit['text'] and changed['pages']==[]
    assert len(c.get(f'/api/jobs/{id}/segments/{s["id"]}/revisions').json()['revisions'])==1
    r=c.get(f'/api/jobs/{id}/audio',headers={'Range':'bytes=20-119'});assert r.status_code==206 and len(r.content)==100 and r.headers['content-range'].startswith('bytes 20-119/')
    assert c.get(f'/api/jobs/{id}/audio',headers={'Range':'bytes=999999999999-'}).status_code==416
    assert c.head(f'/api/jobs/{id}/audio').headers['accept-ranges']=='bytes'
    assert c.get(f'/api/jobs/{id}/export').json()['segments'][0]['raw']['text']==raw
    assert c.post(f'/api/jobs/{id}/approve').status_code==200
    full=c.post('/api/jobs',json={'document_id':doc,'record_id':'2','mode':'full'});assert full.status_code==201
    c.post('/api/jobs/'+full.json()['id']+'/cancel')


def test_retry_preserves_completed_chunks(environment):
    c,doc,tic,spark=environment;spark.fail_at=2
    id=create(environment);failed=wait(c,id);assert failed['status']=='failed'
    before=c.get(f'/api/jobs/{id}/result').json()['segments'];assert before[0]['raw_text'] and before[1]['raw_text'] is None
    first=before[0]['raw_text'];spark.fail_at=None
    assert c.post(f'/api/jobs/{id}/retry').status_code==200
    done=wait(c,id);assert done['status']=='completed',done
    assert tic.downloads==1 and spark.asr_calls==len(before)+1
    assert c.get(f'/api/jobs/{id}/result').json()['segments'][0]['raw_text']==first


def test_cancel_and_security(environment):
    c,doc,tic,spark=environment;spark.delay=5
    id=create(environment)
    for _ in range(150):
        j=c.get('/api/jobs/'+id).json()
        if j['phase']=='transcribe':break
        time.sleep(.05)
    c.post(f'/api/jobs/{id}/cancel');assert wait(c,id)['status']=='cancelled'
    assert c.get('/.env').status_code==404
    assert c.get('/course-library-v2/.classroom-data/classroom.sqlite3').status_code==404
    assert c.get('/api/jobs',headers={'Origin':'https://example.com'}).status_code==403
    assert c.post('/api/jobs',json={},headers={'Sec-Fetch-Site':'cross-site'}).status_code==403
    assert c.get('/api/jobs',headers={'Host':'attacker.example'}).status_code==403


def test_retry_preserves_manual_revision_before_analysis(environment):
    c,doc,tic,spark=environment;spark.fail_at=2
    id=create(environment);assert wait(c,id)['status']=='failed'
    s=c.get(f'/api/jobs/{id}/result').json()['segments'][0]
    edit={'revision':0,'text':'人工核对后的 la limite。','pages':[1],'items':[]}
    assert c.patch(f'/api/jobs/{id}/segments/{s["id"]}',json=edit).status_code==200
    spark.fail_at=None;c.post(f'/api/jobs/{id}/retry')
    assert wait(c,id)['status']=='completed'
    revised=c.get(f'/api/jobs/{id}/result').json()['segments'][0]
    assert revised['text']==edit['text'] and revised['pages']==[1] and revised['raw_text']==s['raw_text']


def test_restart_marks_interruption(environment):
    c,doc,*_=environment
    now=time.time();id='restart-test'
    api.store.execute('INSERT INTO jobs(id,document_id,record_id,title,mode,start,status,phase,progress,data,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(id,doc,'2','test','pilot',0,'running','transcribe','{}','{}',now,now))
    async def restart():
        from classroom.pipeline import Pipeline
        p=Pipeline(api.store,api.ticnote,api.spark);await p.start();assert api.store.job(id)['status']=='interrupted';await p.close()
    asyncio.run(restart())


def test_review_only_applies_sourced_nonoverlapping_edits():
    from classroom.review import parse_review
    obj={'edits':[
        {'original':'点六','replacement':'点列','evidence_quote':'这个点列收敛','reason':'重识别支持'},
        {'original':'有界','replacement':'有界闭','evidence_quote':'这个点列收敛','reason':'数学常识'},
        {'original':'这个点六','replacement':'这个点列','evidence_quote':'这个点列收敛','reason':'重叠修订'}],
        'unresolved':['是否缺少条件仍不确定'],'summary':'只修正识别有依据的词'}
    r=parse_review(json.dumps(obj),'这个点六有界','这个点列收敛')
    assert r['text']=='这个点列有界' and len(r['edits'])==1 and len(r['rejected'])==2
    long='很长的整段重写。'*10
    obj['edits']=[{'original':long,'replacement':'补造的邻段内容','evidence_quote':'补造的邻段内容','reason':'整段替换'}]
    r=parse_review(json.dumps(obj),long,'补造的邻段内容')
    assert not r['edits'] and r['text']==long


def test_auto_review_retry_projection_and_manual_priority(environment,monkeypatch):
    from classroom.review import REVIEW_SYSTEM, VERIFY_SYSTEM
    c,doc,tic,spark=environment
    original='这个点六收敛，所以继续讨论。'
    corrected='这个点列收敛，所以继续讨论。'
    failed=[False]
    async def transcribe(path):
        spark.asr_calls+=1
        text=corrected if path.name=='review-context.wav' else original
        return {'text':text},text
    async def analyze(system,context):
        spark.analysis_calls+=1
        if system==VERIFY_SYSTEM:
            return json.dumps({'decisions':[{'index':n,'verdict':'adopt','reason':'局部术语，重识别与上下文一致'} for n in range(len(context['edits']))]})
        if system==REVIEW_SYSTEM:
            if not failed[0]:failed[0]=True;raise ProviderError('复核连接中断')
            return json.dumps({'edits':[{'original':'点六','replacement':'点列','evidence_quote':'这个点列收敛','reason':'重识别支持该术语'}],'unresolved':[],'summary':'修正点列'})
        text=context['current']['text']
        return json.dumps({'pages':[1],'mapping_quote':text[:7],'mapping_reason':'测试关联',
            'items':[{'kind':'key_point','text':'讨论点列收敛','evidence_quote':text[:7]}],
            'corrections':[{'original':'点六','suggested':'点列','reason':'疑似误识别'}] if '点六' in text else []})
    monkeypatch.setattr(spark,'transcribe',transcribe);monkeypatch.setattr(spark,'analyze',analyze)
    id=create(environment);assert wait(c,id)['status']=='failed'
    before=c.get(f'/api/jobs/{id}/result').json()['segments']
    assert before[0]['review']['status']=='retranscribed'
    calls=spark.asr_calls
    c.post(f'/api/jobs/{id}/retry');assert wait(c,id)['status']=='completed'
    result=c.get(f'/api/jobs/{id}/result').json()
    assert result['job']['review_version']==1
    assert spark.asr_calls==calls+len(before)-1 and tic.downloads==1
    s=result['segments'][0];assert s['raw_text']==original and s['auto_text']==corrected
    assert s['text'] is None and s['analysis']['items'][0]['evidence_source']=='auto_review'
    assert s['review']['relisten']['start']>=0 and s['review']['relisten']['end']<=65
    exported=c.get(f'/api/jobs/{id}/export').json()['segments'][0]
    assert exported['analysis']['corrections'] and exported['review']['decision']['edits']
    assert c.patch(f'/api/jobs/{id}/segments/{s["id"]}',json={'revision':0,'text':'人工修订','pages':[],'items':[]}).status_code==200
    changed=c.get(f'/api/jobs/{id}/result').json()['segments'][0]
    assert changed['text']=='人工修订' and changed['auto_text'] is None and changed['pages']==[]
    n=spark.asr_calls;c.post(f'/api/jobs/{id}/review');assert spark.asr_calls==n


def test_verifier_can_reject_second_asr_error():
    from classroom.review import parse_review, apply_verification
    source='它收敛的';second='它收敛不了钱'
    d=parse_review(json.dumps({'edits':[{'original':'它收敛的','replacement':second,'evidence_quote':second,'reason':'第二版支持'}], 'unresolved':[],'summary':'候选'}),source,second)
    fixed,rows=apply_verification(json.dumps({'decisions':[{'index':0,'verdict':'unresolved','reason':'第二版语义不通，不能作为修订'}]}),d,source,second)
    assert fixed['text']==source and not fixed['edits'] and len(fixed['rejected'])==1
    with pytest.raises(ValueError):apply_verification('{"decisions":[]}',d,source,second)


def test_private_proxy_identity_and_origin(environment, monkeypatch):
    client, *_ = environment
    host = 'reader.example.test'
    monkeypatch.setattr(api, 'ALLOWED_HOSTS', api.LOCAL_HOSTS | {host})
    monkeypatch.setattr(api, 'TAILSCALE_LOGIN', 'owner@example.com')
    headers = {'Host': host, 'Tailscale-User-Login': 'owner@example.com'}
    assert client.get('/api/health', headers=headers).status_code == 200
    assert client.get('/api/health', headers={'Host': host}).status_code == 403
    assert client.get('/api/health', headers=headers | {'Tailscale-User-Login': 'other@example.com'}).status_code == 403
    assert client.get('/api/jobs', headers=headers | {'Origin': 'https://' + host}).status_code == 200
    assert client.get('/api/jobs', headers=headers | {'Origin': 'https://attacker.example'}).status_code == 403
    # Host rewriting must not bypass identity enforcement at the proxy boundary.
    assert client.get('/api/health').status_code == 403
    assert client.get('/api/health', headers={'Tailscale-User-Login': 'owner@example.com'}).status_code == 200


def test_static_compression_leaves_api_and_audio_untouched(environment):
    client, *_ = environment
    response = client.get('/course-library-v2/vendor/katex/katex.min.js', headers={'Accept-Encoding': 'gzip'})
    assert response.status_code == 200 and response.headers['content-encoding'] == 'gzip'
    assert response.content == (api.ROOT / 'vendor/katex/katex.min.js').read_bytes()
    assert 'content-encoding' not in client.get('/api/health').headers
    id = create(environment)
    assert wait(client, id)['status'] == 'completed'
    audio = client.get('/api/jobs/' + id + '/audio', headers={'Range': 'bytes=0-1023', 'Accept-Encoding': 'gzip'})
    assert audio.status_code == 206 and len(audio.content) == 1024
    assert 'content-encoding' not in audio.headers


def test_spark_readiness_tolerates_relay_latency(monkeypatch):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread
    from classroom.providers import Spark
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            time.sleep(.8)
            self.send_response(200); self.end_headers()
            try: self.wfile.write(b'{"status":"ok"}')
            except BrokenPipeError: pass
        def log_message(self, *args): pass
    class Process:
        returncode = None
        def terminate(self): self.returncode = 0
        async def wait(self): return 0
    async def spawn(*args, **kwargs): return Process()
    monkeypatch.setattr(asyncio, 'create_subprocess_exec', spawn)
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True); thread.start()
    async def check():
        spark = Spark(); spark.managed = True
        spark.asr = f'http://127.0.0.1:{server.server_port}'
        try: await asyncio.wait_for(spark.ensure(), 5)
        finally: await spark.close()
    try: asyncio.run(check())
    finally: server.shutdown(); server.server_close(); thread.join()


def test_real_library_starts_empty_and_persists_uploads(environment):
    client, registered_document, *_ = environment
    # A document registered for an old processing trial must not create a course.
    assert api.store.document(registered_document)
    assert client.get('/api/library').json() == {'subjects': [], 'inbox_count': 0}
    assert client.post('/api/library/subjects', json={'name': '   '}).status_code == 422
    subject = client.post('/api/library/subjects', json={'name': '  我的真实课程  '}).json()
    assert subject['name'] == '我的真实课程' and subject['materials'] == []
    pdf = fitz.open(); pdf.new_page(); body = pdf.tobytes(); pdf.close()
    url = '/api/library/subjects/' + subject['id'] + '/documents'
    response = client.post(url, files={'file': ('我的课件.pdf', body, 'application/pdf')})
    assert response.status_code == 200
    material = response.json()
    assert material['page_count'] == 1
    assert client.post(url, files={'file': ('我的课件.pdf', body, 'application/pdf')}).json()['id'] == material['id']
    result = client.get('/api/library').json()['subjects']
    assert len(result) == 1 and len(result[0]['materials']) == 1
    assert client.get(result[0]['materials'][0]['source_file']).content == body
    from classroom.store import Store
    assert Store(api.DATA).one('SELECT name FROM library_subjects WHERE id=?', (subject['id'],))['name'] == '我的真实课程'
    assert client.post(url, files={'file': ('bad.pdf', b'bad', 'application/pdf')}).status_code == 422
    assert len(client.get('/api/library').json()['subjects'][0]['materials']) == 1
    assert client.post('/api/library/subjects/missing/documents', files={'file': ('a.pdf', body, 'application/pdf')}).status_code == 404


def organization_reply(**changes):
    return {'subject_id':'','subject_name':'分析课程','chapter':'极限','title':'极限讲义','reason':'原文涉及极限与连续',
            'knowledge_points':[{'text':'极限与连续','page':1,'quote':'Limits and continuity.'}],'related':[],**changes}


def upload_inbox(client,document):
    data=client.get('/api/documents/'+document+'/file').content
    response=client.post('/api/library/inbox',files={'file':('lecture.pdf',data,'application/pdf')})
    assert response.status_code==201,response.text
    row = response.json()
    if row['status'] == 'awaiting_options':
        assert client.post('/api/library/inbox/'+row['id']+'/start',json={'mathpix_mode':'off','qwen_proofread':False,'make_latex':False}).status_code == 200
    return row['id']


def wait_inbox(client,id,status=('completed','failed','cancelled','interrupted')):
    for _ in range(300):
        result=client.get('/api/library/inbox/'+id).json()
        if result['status'] in status:return result
        time.sleep(.02)
    raise AssertionError(result)


def test_organization_validation():
    from classroom.organizer import parse_result
    source={1:'Limits and continuity. Real source evidence.'}
    reply=organization_reply()
    assert parse_result(json.dumps(reply),source,{}, {})['knowledge_points'][0]['page']==1
    with pytest.raises(ValueError):parse_result(json.dumps(reply|{'subject_id':'invented'}),source,{}, {})
    # A misplaced page is corrected from the source; unverifiable points and
    # relations are dropped one by one so the verifiable rest survives OCR noise.
    moved=parse_result(json.dumps(reply|{'knowledge_points':[{'text':'X','page':2,'quote':'Limits and continuity.'}]}),source,{}, {})
    assert moved['knowledge_points']==[{'text':'X','page':1,'quote':'Limits and continuity.'}]
    mixed={'knowledge_points':[{'text':'X','page':1,'quote':'fabricated words'},{'text':'Y','page':1,'quote':'Real source evidence.'}]}
    assert [p['text'] for p in parse_result(json.dumps(reply|mixed),source,{}, {})['knowledge_points']]==['Y']
    invented={'related':[{'id':'invented','page':1,'quote':'Limits and continuity.','target_quote':'invented','reason':'X'}]}
    assert parse_result(json.dumps(reply|invented),source,{}, {})['related']==[]
    target={'id':'real','text':'Limits and continuity.','kind':'pdf','material_id':'m','target_page':4}
    relation={'id':'real','page':1,'quote':'Limits and continuity.','target_quote':'Limits and continuity.','reason':'相同主题'}
    result=parse_result(json.dumps(reply|{'related':[relation]}),source,{}, {'real':target})
    assert result['related'][0]['target_page']==4
    relation['target_quote']='invented statement'
    assert parse_result(json.dumps(reply|{'related':[relation]}),source,{}, {'real':target})['related']==[]


def test_inbox_confirm_persistence_and_idempotence(environment,monkeypatch):
    c,doc,_,spark=environment
    async def analyze(system,context):return json.dumps(organization_reply())
    monkeypatch.setattr(spark,'analyze',analyze)
    id=upload_inbox(c,doc)
    row=wait_inbox(c,id);assert row['status']=='completed' and row['result']['subject_name']=='分析课程'
    assert c.get('/api/library').json()=={'subjects':[],'inbox_count':1}
    assert c.get('/api/jobs').json()['jobs']==[]
    assert c.get('/api/jobs/'+id).status_code==404
    assert upload_inbox(c,doc)==id
    url='/api/library/inbox/'+id+'/confirm'
    assert c.post(url,json={'subject_id':'missing','title':'标题'}).status_code==422
    assert c.get('/api/library').json()['subjects']==[]
    m=c.post(url,json={'subject_name':'我的实际课程','chapter':'修订后的章节','title':'我的标题'}).json()
    assert c.post(url,json={'subject_name':'不应新增','title':'重复'}).json()['id']==m['id']
    lib=c.get('/api/library').json();assert lib['inbox_count']==0 and len(lib['subjects'])==1
    material=lib['subjects'][0]['materials'][0]
    assert material['title']=='我的标题' and material['chapter']=='修订后的章节'
    assert material['organization']['result']['knowledge_points'][0]['quote']=='Limits and continuity.'
    assert upload_inbox(c,doc)==id and c.get('/api/library/inbox').json()['items']==[]
    audit=c.get('/api/library/inbox/'+id+'/export').json()
    assert audit['analysis_audit']['attempts'][0]['valid'] is True
    assert audit['item']['confirmation']['subject_name']=='我的实际课程'
    from classroom.store import Store
    assert Store(api.DATA).one('SELECT material_id FROM library_inbox WHERE id=?',(id,))['material_id']==m['id']


def test_inbox_scan_manual_fallback(environment):
    c,_,_,spark=environment
    pdf=fitz.open();pdf.new_page();body=pdf.tobytes();pdf.close()
    response=c.post('/api/library/inbox',files={'file':('scan.pdf',body,'application/pdf')})
    id=response.json()['id']
    assert c.post('/api/library/inbox/'+id+'/start',json={'mathpix_mode':'off','qwen_proofread':False,'make_latex':False}).status_code == 200
    row=wait_inbox(c,id)
    assert row['phase']=='manual' and row['result'] is None and spark.analysis_calls==0
    assert row['coverage']=={'total_pages':1,'text_pages':[],'analyzed_pages':[],'skipped_pages':[1],'truncated_pages':[],'ocr_pages':[1]}
    assert c.post('/api/library/inbox/'+id+'/confirm',json={'subject_name':'扫描讲义','title':'原件'}).status_code==200


def test_inbox_failure_retry_and_audit(environment,monkeypatch):
    c,doc,_,spark=environment
    async def invalid(system,context):return json.dumps(organization_reply(subject_id='unknown'))
    monkeypatch.setattr(spark,'analyze',invalid)
    id=upload_inbox(c,doc);assert wait_inbox(c,id)['status']=='failed'
    assert len(c.get('/api/library/inbox/'+id+'/export').json()['analysis_audit']['attempts'])==2
    async def offline(system,context):raise ProviderError('模型服务暂时无法连接')
    monkeypatch.setattr(spark,'analyze',offline)
    c.post('/api/library/inbox/'+id+'/retry');assert wait_inbox(c,id)['status']=='failed'
    async def valid(system,context):return json.dumps(organization_reply())
    monkeypatch.setattr(spark,'analyze',valid)
    c.post('/api/library/inbox/'+id+'/retry');assert wait_inbox(c,id)['status']=='completed'
    assert len(c.get('/api/library/inbox/'+id+'/export').json()['analysis_audit']['attempts'])==3


def test_inbox_single_worker_and_cancel(environment,monkeypatch):
    c,doc,_,spark=environment
    original=spark.analyze; calls=[]
    async def delayed(system,context):
        if '归档助手' in system:
            calls.append('organizing')
            await asyncio.sleep(3)
            return json.dumps(organization_reply())
        calls.append('classroom')
        return await original(system,context)
    monkeypatch.setattr(spark,'analyze',delayed)
    id=upload_inbox(c,doc);wait_inbox(c,id,('running',))
    assert c.post('/api/library/inbox/'+id+'/confirm',json={'subject_name':'不应创建','title':'T'}).status_code==409
    job_id=create(environment)
    time.sleep(.1)
    assert spark.asr_calls==0 and c.get('/api/jobs/'+job_id).json()['status']=='queued'
    c.post('/api/library/inbox/'+id+'/cancel');assert wait_inbox(c,id)['status']=='cancelled'
    assert wait(c,job_id)['status']=='completed'
    assert c.get('/api/library').json()['subjects']==[]


def test_organization_resume_checkpoints(tmp_path):
    from classroom.store import Store,dump
    from classroom.pipeline import Pipeline
    store=Store(tmp_path/'resume');pages=[{'page':i,'text':'Limits and continuity. '+('content '*570),'usable':True} for i in range(1,7)]
    store.execute('INSERT INTO documents VALUES(?,?,?,?)',('doc','long.pdf','unused',dump(pages)))
    now=time.time()
    store.execute('INSERT INTO jobs(id,document_id,mode,status,data,progress,created,updated) VALUES(?,?,?,?,?,?,?,?)',('task','doc','organize','running','{}','{}',now,now))
    class Model:
        def __init__(self):self.calls=0
        async def analyze(self,system,context):
            self.calls+=1
            if self.calls==2:raise ProviderError('interrupted network')
            page=context['pages'][0]['page']
            return dump(organization_reply(knowledge_points=[{'text':'极限','page':page,'quote':'Limits and continuity.'}]))
        async def close(self):pass
    async def run():
        model=Model();p=Pipeline(store,None,model)
        await p.start()
        assert store.job('task')['status']=='interrupted'
        store.update_job('task',status='queued');p.wake.set()
        for _ in range(100):
            if store.job('task')['status']=='failed':break
            await asyncio.sleep(.02)
        assert store.job('task')['status']=='failed'
        assert len(store.job('task')['data']['batches'])==1
        store.update_job('task',status='queued');p.wake.set()
        for _ in range(100):
            if store.job('task')['status']=='completed':break
            await asyncio.sleep(.02)
        assert store.job('task')['status']=='completed' and model.calls==3
        assert store.job('task')['data']['coverage']['truncated_pages']==list(range(1,7))
        await p.close()
    asyncio.run(run())


def test_related_candidates_use_only_archived_sources(environment):
    from classroom.organizer import related_candidates
    from classroom.store import dump
    c,doc,*_=environment
    assert related_candidates(api.store,'new','Limits and continuity')==[]
    subject=c.post('/api/library/subjects',json={'name':'实际课程'}).json()
    data=c.get('/api/documents/'+doc+'/file').content
    material=c.post('/api/library/subjects/'+subject['id']+'/documents',files={'file':('source.pdf',data,'application/pdf')}).json()
    api.store.execute('INSERT INTO jobs(id,document_id,mode,status,data) VALUES(?,?,?,?,?)',('record',doc,'pilot','completed','{}'))
    api.store.execute('INSERT INTO segments(id,job_id,start,end,text,raw_text,pages) VALUES(?,?,?,?,?,?,?)',('spoken','record',10,20,'Limits and continuity. Corrected manual text.','Original ASR',dump([])))
    candidates=related_candidates(api.store,'new','Limits and continuity')
    assert {x['kind'] for x in candidates}=={'pdf','audio'}
    assert all(x['material_id']==material['id'] for x in candidates)
    audio=next(x for x in candidates if x['kind']=='audio')
    assert audio['start']==10 and audio['end']==20 and 'Corrected manual text' in audio['text']
    assert related_candidates(api.store,doc,'Limits and continuity')==[]


def test_annotation_reset_rejects_stale_browser_state(environment):
    c, doc_id, *_ = environment
    endpoint = f'/api/documents/{doc_id}/reader-state'
    old = {'page': 1, 'annotations': [], 'bookmarks': [1], 'updated': 1000000}
    assert c.put(endpoint, json=old).status_code == 200
    reset = api.store.root / 'annotation-reset.json'
    reset.write_text(json.dumps({'reset_at': 2000000}))
    try:
        assert c.put(endpoint, json=old | {'updated': 3000000}).status_code == 409
        current = c.get(endpoint).json()
        assert current['annotation_reset_at'] == 2000000
        assert current['bookmarks'] == [1]
        assert c.put(endpoint, json=current | {'updated': 3000000}).status_code == 200
        empty = c.get(endpoint + '?variant=retypeset').json()
        assert empty['annotations'] == [] and empty['annotation_reset_at'] == 2000000
        assert c.get('/api/studia/bootstrap').json()['states'][doc_id]['annotation_reset_at'] == 2000000
    finally:
        reset.unlink()


def test_material_trash_preserves_editions_and_reading_state(environment, monkeypatch):
    c, doc_id, *_ = environment
    from classroom.memory import RETYPESET_MAPS
    monkeypatch.setitem(RETYPESET_MAPS, doc_id, [(1, 1)])
    subject = c.post('/api/library/subjects', json={'name': 'Recoverable files'}).json()
    source = (api.store.root / api.store.document(doc_id)['path']).read_bytes()
    material = c.post(f'/api/library/subjects/{subject["id"]}/documents',
                      files={'file': ('source.pdf', source, 'application/pdf')}).json()
    mid = material['id']
    folder = c.post(f'/api/library/subjects/{subject["id"]}/folders', json={'name': 'Chapter'}).json()
    assert c.patch(f'/api/library/materials/{mid}', json={'folder_id': folder['id']}).status_code == 200
    api.store.execute('INSERT INTO library_metadata VALUES(?,?,?)', (mid, 'Chapter', '{"result": {}}'))
    retypeset = api.store.root / 'documents' / f'{doc_id}.retypeset.pdf'
    retypeset.write_bytes(source)
    try:
        state = {'page': 1, 'annotations': [{'id': 'keep', 'page': 1, 'comment': 'Keep this note'}], 'bookmarks': [1]}
        for variant in ('', '?variant=retypeset'):
            assert c.put(f'/api/documents/{doc_id}/reader-state{variant}', json=state).status_code == 200
        before = [c.get(f'/api/documents/{doc_id}/reader-state{v}').json() for v in ('', '?variant=retypeset')]
        trashed = c.post(f'/api/library/materials/{mid}/trash')
        assert trashed.status_code == 200
        timestamp = trashed.json()['trashed_at']
        assert timestamp > 0
        assert c.post(f'/api/library/materials/{mid}/trash').json()['trashed_at'] == timestamp
        assert c.get('/api/library').json()['subjects'][0]['materials'] == []
        assert c.get('/api/library/trash').json()['items'][0]['id'] == mid
        assert c.get('/api/studia/bootstrap').json()['materials'][0]['trashed_at'] == timestamp
        from classroom.store import Store
        assert Store(api.DATA).one('SELECT trashed_at FROM library_materials WHERE id=?', (mid,))['trashed_at'] == timestamp
        assert c.get(f'/api/documents/{doc_id}/file').content == source
        assert retypeset.read_bytes() == source
        assert c.post(f'/api/library/materials/{mid}/restore').json()['trashed_at'] is None
        restored = c.get('/api/library').json()['subjects'][0]['materials'][0]
        assert restored['id'] == mid and restored['folder_id'] == folder['id']
        assert restored['chapter'] == 'Chapter'
        assert c.get('/api/library/trash').json() == {'items': []}
        after = [c.get(f'/api/documents/{doc_id}/reader-state{v}').json() for v in ('', '?variant=retypeset')]
        assert before == after
        assert c.post(f'/api/library/materials/{mid}/restore').status_code == 200
    finally:
        retypeset.unlink(missing_ok=True)
        api.store.execute('DELETE FROM library_folders WHERE id=?', (folder['id'],))


def test_trash_missing_material_and_reupload(environment):
    c, doc_id, *_ = environment
    assert c.post('/api/library/materials/missing/trash').status_code == 404
    assert c.post('/api/library/materials/missing/restore').status_code == 404
    subject = c.post('/api/library/subjects', json={'name': 'Reupload'}).json()
    data = (api.store.root / api.store.document(doc_id)['path']).read_bytes()
    url = f'/api/library/subjects/{subject["id"]}/documents'
    mid = c.post(url, files={'file': ('source.pdf', data, 'application/pdf')}).json()['id']
    c.post(f'/api/library/materials/{mid}/trash')
    uploaded = c.post(url, files={'file': ('source.pdf', data, 'application/pdf')}).json()
    assert uploaded['id'] == mid and uploaded['trashed_at'] is None
    assert c.get('/api/library/trash').json() == {'items': []}


def test_trash_migration_preserves_existing_library(tmp_path):
    import sqlite3
    from classroom.store import Store
    with sqlite3.connect(tmp_path / 'classroom.sqlite3') as conn:
        conn.execute('CREATE TABLE library_materials(id TEXT PRIMARY KEY, subject_id TEXT, document_id TEXT, title TEXT, created REAL)')
        conn.execute('INSERT INTO library_materials VALUES(?,?,?,?,?)', ('existing', 'subject', 'document', 'Keep title', 123))
    migrated = Store(tmp_path)
    row = migrated.one('SELECT * FROM library_materials WHERE id=?', ('existing',))
    assert row['title'] == 'Keep title' and row['created'] == 123
    assert row['trashed_at'] is None and row['category'] is None
    assert Store(tmp_path).one('SELECT * FROM library_materials WHERE id=?', ('existing',)) == row


def test_memory_migration_keeps_legacy_asks_as_questions(tmp_path):
    import sqlite3
    from classroom.store import Store
    with sqlite3.connect(tmp_path / 'classroom.sqlite3') as conn:
        conn.execute("CREATE TABLE ask_log(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, doc_id TEXT, page INTEGER, "
                     "selection TEXT, question TEXT, answer TEXT, cites TEXT NOT NULL DEFAULT '[]')")
        conn.execute('INSERT INTO ask_log(ts,doc_id,page,question,answer) VALUES(?,?,?,?,?)', (1, 'doc', 2, 'Old question', 'Old answer'))
    migrated = Store(tmp_path)
    row = migrated.one('SELECT * FROM ask_log')
    assert row['question'] == 'Old question' and row['is_question'] == 1
    assert row['reader_context'] == '{}' and row['parent_id'] is None
    assert Store(tmp_path).one('SELECT * FROM ask_log') == row
    assert migrated.one("SELECT name FROM sqlite_master WHERE name='ask_runs'")


def test_question_trash_roundtrip_keeps_discussion_and_original_notes(environment):
    c, doc_id, *_ = environment
    with api.store.connect() as conn:
        ids = [conn.execute('INSERT INTO ask_log(ts,doc_id,page,selection,question,answer,cites) VALUES(?,?,?,?,?,?,?)',
                           (time.time(), doc_id, 1, 'source', question, 'Saved answer', '[]')).lastrowid
               for question in ('First question', 'Follow-up')]
    q = {'id': 'local-question', 'doc': 'local-material', 'page': 1, 'text': 'First question',
         'status': 'resolved', 'understanding': 'Saved conclusion', 'origin': 'ask'}
    payload = {'document_id': doc_id, 'question': q, 'ask_ids': ids[:1],
               'asks': [{'id': 'turn-one', 'question': q['id'], 'page': 1, 'q': 'First question', 'a': 'Saved answer'},
                        {'id': 'turn-two', 'question': q['id'], 'page': 1, 'q': 'Follow-up', 'a': 'Saved answer'}]}
    before = api.store.rows('SELECT * FROM ask_log WHERE doc_id=? ORDER BY id', (doc_id,))
    response = c.post('/api/studia/questions/local-question/trash', json=payload)
    assert response.status_code == 200
    assert response.json()['ask_ids'] == ids
    stamp = response.json()['trashed_at']
    assert c.post('/api/studia/questions/local-question/trash', json=payload).json()['trashed_at'] == stamp
    boot = c.get('/api/studia/bootstrap').json()
    record = next(r for r in boot['question_records'] if r['id'] == q['id'])
    assert record['question'] == q and record['asks'] == payload['asks']
    assert record['trashed_at'] == stamp
    assert all(a['trashed_at'] == stamp for a in boot['asks'] if a['id'] in ids)
    assert not c.get('/api/memory/ask/history', params={'doc_id': doc_id}).json()['items']
    from classroom.store import Store
    assert Store(api.DATA).one('SELECT trashed_at FROM question_bin WHERE id=?', (q['id'],))['trashed_at'] == stamp
    assert c.post('/api/studia/questions/local-question/restore').status_code == 200
    assert len(c.get('/api/memory/ask/history', params={'doc_id': doc_id}).json()['items']) == 2
    assert api.store.rows('SELECT * FROM ask_log WHERE doc_id=? ORDER BY id', (doc_id,)) == before
    assert c.get('/api/studia/bootstrap').json()['question_records'][0]['trashed_at'] is None
    assert c.post('/api/studia/questions/local-question/restore').status_code == 200


def test_question_trash_local_only_and_rejects_foreign_asks(environment):
    c, doc_id, *_ = environment
    payload = {'document_id': doc_id, 'question': {'id': 'mark-question', 'doc': 'local-doc', 'text': 'From a note', 'page': 1}, 'asks': [], 'ask_ids': []}
    assert c.post('/api/studia/questions/mark-question/trash', json=payload).status_code == 200
    assert c.post('/api/studia/questions/mark-question/restore').status_code == 200
    with api.store.connect() as conn:
        foreign = conn.execute('INSERT INTO ask_log(ts,doc_id,page,question,answer) VALUES(?,?,?,?,?)',
                               (time.time(), 'another-doc', 1, 'Private', 'Answer')).lastrowid
    payload['question']['id'] = 'invalid-link'; payload['ask_ids'] = [foreign]
    assert c.post('/api/studia/questions/invalid-link/trash', json=payload).status_code == 422
    assert api.store.one('SELECT id FROM question_bin WHERE id=?', ('invalid-link',)) is None
    assert c.post('/api/studia/questions/missing/restore').status_code == 404


def test_reader_question_trash_removes_mark_and_followups_atomically(environment):
    c,doc_id,*_=environment
    with api.store.connect() as conn:
        root=conn.execute('INSERT INTO ask_log(ts,doc_id,page,question,answer,cites) VALUES(?,?,?,?,?,?)',
            (time.time(),doc_id,1,'Question','Answer','[]')).lastrowid
        child=conn.execute('INSERT INTO ask_log(ts,doc_id,page,question,answer,cites,parent_id) VALUES(?,?,?,?,?,?,?)',
            (time.time(),doc_id,1,'Followup','Answer','[]',root)).lastrowid
        other=conn.execute('INSERT INTO ask_log(ts,doc_id,page,question,answer,cites) VALUES(?,?,?,?,?,?)',
            (time.time(),doc_id,1,'Unrelated','Answer','[]')).lastrowid
    mark={'id':'question-mark','page':1,'color':'pink','asks':[root],'rects':[{'x':.1,'y':.1,'w':.2,'h':.2}]}
    note={**mark,'id':'note','color':'yellow','asks':[]}
    state={'page':1,'annotations':[mark,note],'bookmarks':[],'updated':time.time()*1000}
    assert c.put(f'/api/documents/{doc_id}/reader-state',json=state).status_code==200
    active_signals=api.store.rows("SELECT id FROM signals WHERE src LIKE 'ann:question-mark:%' AND valid_until IS NULL")
    assert active_signals
    payload={'document_id':doc_id,'question':{'id':'reader-question','doc':'material','text':'Question'},
        'ask_ids':[root],'annotation_id':mark['id']}
    r=c.post('/api/studia/questions/reader-question/trash',json=payload)
    assert r.status_code==200,r.text
    assert r.json()['ask_ids']==[root,child]
    assert c.get(f'/api/documents/{doc_id}/reader-state').json()['annotations']==[note]
    assert all(api.store.one('SELECT valid_until FROM signals WHERE id=?',(s['id'],))['valid_until'] for s in active_signals)
    boot=c.get('/api/studia/bootstrap').json()
    assert {a['id'] for a in boot['asks'] if a['doc_id']==doc_id and not a['trashed_at']}=={other}
    assert next(a for a in boot['asks'] if a['id']==root)['question_id']=='reader-question'
    assert c.post('/api/studia/questions/reader-question/restore').status_code==200
    assert c.post('/api/studia/questions/reader-question/restore').status_code==200
    restored=c.get(f'/api/documents/{doc_id}/reader-state').json()['annotations']
    assert restored==[note,mark]
    assert all(api.store.one('SELECT valid_until FROM signals WHERE id=?',(s['id'],))['valid_until'] is None for s in active_signals)
    assert len(c.get('/api/memory/ask/history',params={'doc_id':doc_id}).json()['items'])==3
    # Repeated delete after restoration uses the same record and hides the same thread.
    assert c.post('/api/studia/questions/reader-question/trash',json=payload).status_code==200
    assert c.get(f'/api/documents/{doc_id}/reader-state').json()['annotations']==[note]



def test_retired_ui_routes_open_the_current_interface(environment):
    c, *_ = environment
    for path in ('/', '/index.html', '/course-library-v2', '/course-library-v2/',
                 '/course-library-v2/index.html', '/course-library-v2/compare.html',
                 '/course-library-v2/native-preview.html', '/course-library-v2/classroom-preview.html',
                 '/course-library-v2/lecture-preview.html'):
        response = c.get(path, follow_redirects=False)
        assert response.status_code == 307
        assert response.headers['location'] == api.entry()
    for name in ('app.js', 'library.js', 'inbox.js', 'styles.css', 'native-reader.js', 'studia-data.js'):
        assert c.get('/course-library-v2/' + name).status_code == 410
    # The interface the entry points at, knotera or (before it is merged) Studia, is served.
    page = c.get(api.entry())
    assert page.status_code == 200 and 'src="inbox.js"' not in page.text and 'src="app.js"' not in page.text


def test_ask_history_requires_explicit_question_and_keeps_reader_context(environment, monkeypatch):
    c, doc_id, *_ = environment
    captured = {'spark': api.memory_runtime.spark}
    async def answer(*args):
        return json.dumps({'answer': 'Use the definition.', 'cites': [{'page': 1, 'quote': 'Definition'}]})
    monkeypatch.setattr(captured['spark'], 'analyze', answer)
    from classroom.memory import RETYPESET_MAPS
    monkeypatch.setitem(RETYPESET_MAPS, doc_id, [(1, 1), (11, 21)])
    rt = fitz.open()
    for _ in range(4):
        rt.new_page().insert_text((80, 220), 'Selected formula u = x + y. Definition.')
    rt.save(api.DATA / 'documents' / f'{doc_id}.retypeset.pdf'); rt.close()
    rect = {'x': .1, 'y': .2, 'w': .3, 'h': .1}
    response = c.post('/api/memory/ask', json={'doc_id': doc_id, 'rt_page': 4, 'question': 'Why?', 'rect': rect})
    assert response.status_code == 200, response.text
    ask_id = response.json()['id']
    row = api.store.one('SELECT * FROM ask_log WHERE id=?', (ask_id,))
    assert row['is_question'] == 0 and row['page'] == 7
    context = json.loads(row['reader_context'])
    assert {k: context[k] for k in ('variant', 'page', 'rect')} == {'variant': 'retypeset', 'page': 4, 'rect': rect}
    assert api.store.one('SELECT id FROM signals WHERE src=?', (f'ask:{doc_id}:{ask_id}',)) is None
    boot = c.get('/api/studia/bootstrap').json()
    assert next(a for a in boot['asks'] if a['id'] == ask_id)['is_question'] == 0
    assert c.get('/api/memory/ask/history', params={'doc_id': doc_id}).json()['items'][-1]['question'] == 'Why?'
    # Another identical question must stay an independent history item.
    duplicate = c.post('/api/memory/ask', json={'doc_id': doc_id, 'rt_page': 4, 'question': 'Why?'}).json()['id']
    q = {'id': 'explicit-question', 'doc': 'reader-rt', 'page': 4, 'text': 'Why?', 'status': 'open', 'origin': 'ask'}
    payload = {'document_id': doc_id, 'question': q, 'ask_ids': [ask_id],
               'asks': [{'id': 'turn', 'doc': 'reader-rt', 'page': 4, 'sourcePage': 7, 'logId': ask_id, 'q': 'Why?', 'a': 'Use the definition.'}]}
    path = '/api/studia/questions/explicit-question'
    for _ in range(2):
        result = c.post(path + '/save', json=payload)
        assert result.status_code == 200, result.text
        assert result.json()['ask_ids'] == [ask_id]
    assert api.store.one('SELECT is_question FROM ask_log WHERE id=?', (duplicate,))['is_question'] == 0
    assert api.store.one('SELECT is_question FROM ask_log WHERE id=?', (ask_id,))['is_question'] == 1
    assert len(api.store.rows('SELECT id FROM signals WHERE src=?', (f'ask:{doc_id}:{ask_id}',))) == 1
    record = next(r for r in c.get('/api/studia/bootstrap').json()['question_records'] if r['id'] == q['id'])
    assert record['question'] == q and record['asks'] == payload['asks'] and record['trashed_at'] is None
    payload['question'] = q | {'status': 'resolved', 'understanding': 'I can apply the definition.'}
    assert c.post(path + '/save', json=payload).status_code == 200
    assert api.store.one('SELECT valid_until FROM signals WHERE src=?', (f'ask:{doc_id}:{ask_id}',))['valid_until'] is not None
    assert c.post(path + '/trash', json=payload).status_code == 200
    assert c.post(path + '/save', json=payload).status_code == 409
    assert c.post(path + '/restore').status_code == 200
    record = next(r for r in c.get('/api/studia/bootstrap').json()['question_records'] if r['id'] == q['id'])
    assert record['question']['understanding'] == 'I can apply the definition.'
    # Existing rows and old clients using plain INSERT keep their original question status.
    with api.store.connect() as conn:
        legacy = conn.execute('INSERT INTO ask_log(ts,doc_id,page,question,answer) VALUES(?,?,?,?,?)',
                              (time.time(), doc_id, 1, 'Existing question', 'Answer')).lastrowid
    assert api.store.one('SELECT is_question FROM ask_log WHERE id=?', (legacy,))['is_question'] == 1


def test_book_harness_exact_edition_region_history_and_verified_cites(environment, monkeypatch):
    c, doc_id, *_ = environment
    from classroom.book_qa import BookHarness
    captured = {'spark': api.memory_runtime.spark}
    # This edition deliberately has no original-page map.
    rt = fitz.open()
    for n in range(5):
        page = rt.new_page(width=600, height=800)
        page.insert_text((60, 100), f'Edition page {n+1}: TOP unrelated text.')
        page.insert_text((60, 420), 'SELECTED CHAIN RULE: du = fx dx + fy dy.' if n == 2 else 'Prerequisite chain rule differentiability theorem.' if n == 0 else 'Unrelated surrounding page.')
    rt.save(api.DATA / 'documents' / f'{doc_id}.retypeset.pdf'); rt.close()
    contexts = []
    long_answer = 'A complete derivation.\n\n' + ('Explain each step with its hypotheses. ' * 100) + '$$du=f_xdx+f_ydy$$'
    async def model(system, context):
        contexts.append(context)
        source = next(s for s in context['sources'] if 'SELECTED CHAIN RULE' in s['text'])
        return json.dumps({'answer': long_answer, 'cites': [
            {'source_id': source['id'], 'quote': 'SELECTED CHAIN RULE'},
            {'source_id': source['id'], 'quote': 'Invented quote never written in this textbook'},
            {'source_id': 'p999-b1', 'quote': 'SELECTED CHAIN RULE'},
            {'source_id': ['invalid-type'], 'quote': 'SELECTED CHAIN RULE'}]})
    monkeypatch.setattr(captured['spark'], 'analyze', model)
    rect = {'x': .08, 'y': .49, 'w': .82, 'h': .08}
    body = {'doc_id': doc_id, 'rt_page': 3, 'rect': rect, 'question': 'Explain the chain rule and differentiability theorem.'}
    result = c.post('/api/memory/ask', json=body)
    assert result.status_code == 200, result.text
    data = result.json(); first = data['id']; context = contexts[-1]
    assert context['edition'] == 'retypeset' and context['page'] == 3 and not context['history']
    selected = next(s for s in context['sources'] if s['id'] == 'selection')
    assert 'SELECTED CHAIN RULE' in selected['text'] and 'TOP unrelated' not in selected['text']
    assert all(s['variant'] == 'retypeset' for s in context['sources'])
    assert any(s['page'] == 1 for s in context['sources']), 'Prerequisite must be retrieved beyond adjacent pages'
    assert data['answer'] == long_answer and data['answer'].endswith('$$')
    assert len(data['cites']) == 1 and data['cites'][0]['verified']
    assert data['cites'][0]['page'] == 3 and data['cites'][0]['variant'] == 'retypeset' and data['cites'][0]['rect'] == rect
    assert data['grounding']['warnings'] and data['grounding']['selected_text'] == selected['text']
    trace = api.store.one('SELECT * FROM ask_runs WHERE ask_id=?', (first,))
    assert len(json.loads(trace['validation'])['rejected_cites']) == 3
    # A separate question in the same book must never be included in a follow-up.
    unrelated = c.post('/api/memory/ask', json=body | {'question': 'UNRELATED QUESTION'}).json()['id']
    followup = c.post('/api/memory/ask', json={'doc_id': doc_id, 'rt_page': 3, 'question': 'Why does the last equality hold?', 'parent_ask_id': first, 'inherit_selection': True, 'history': [{'q': 'CLIENT INJECTION', 'a': 'not authoritative'}]})
    assert followup.status_code == 200, followup.text
    assert len(contexts[-1]['history']) == 1 and contexts[-1]['history'][0]['id'] == first
    assert contexts[-1]['history'][0]['a'] == long_answer
    assert followup.json()['grounding']['rect'] == rect
    assert api.store.one('SELECT parent_id FROM ask_log WHERE id=?', (followup.json()['id'],))['parent_id'] == first
    fresh = c.post('/api/memory/ask', json=body | {'question': 'A new topic'})
    assert fresh.status_code == 200 and contexts[-1]['history'] == []
    for bad in [0, -1, True, 99]:
        assert c.post('/api/memory/ask', json=body | {'rt_page': bad}).status_code == 422
    for bad in [{'x': .8, 'y': .1, 'w': .3, 'h': .2}, {'x': 0, 'y': 0, 'w': 0, 'h': .2}, 'bad']:
        assert c.post('/api/memory/ask', json=body | {'rect': bad}).status_code == 422
    with api.store.connect() as conn:
        foreign = conn.execute('INSERT INTO ask_log(ts,doc_id,page,question,answer) VALUES(?,?,?,?,?)', (time.time(), 'other-book', 1, 'Foreign', 'Answer')).lastrowid
    assert c.post('/api/memory/ask', json=body | {'parent_ask_id': foreign}).status_code == 422
    payload = {'document_id': doc_id, 'question': {'id': 'removed-harness', 'doc': 'local', 'page': 3, 'text': 'Removed'}, 'ask_ids': [unrelated]}
    assert c.post('/api/studia/questions/removed-harness/trash', json=payload).status_code == 200
    assert c.post('/api/memory/ask', json=body | {'parent_ask_id': unrelated}).status_code == 422
    # An empty selection must fail before any model request.
    count = len(contexts)
    blank = c.post('/api/memory/ask', json=body | {'rect': {'x': .8, 'y': .8, 'w': .1, 'h': .1}})
    assert blank.status_code == 422 and len(contexts) == count


def test_book_harness_ocr_crop_cache_rotation_and_fallback(environment, monkeypatch):
    c, doc_id, *_ = environment
    from classroom import organizer
    from classroom.book_qa import BookHarness
    book = api.store.document(doc_id)
    harness = BookHarness(api.store)
    calls = []
    monkeypatch.setattr(organizer, 'mathpix_creds', lambda: ('test-app', 'test-key'))
    def ocr(png):
        pix = fitz.Pixmap(png); calls.append((pix.width, pix.height))
        return r'Selected equation: $du=f_xdx+f_ydy$'
    monkeypatch.setattr(organizer, 'mathpix_text', ocr)
    rect = {'x': .05, 'y': .04, 'w': .7, 'h': .09}
    first = asyncio.run(harness.evidence(book, 'original', 1, rect, 'Why?', []))
    second = asyncio.run(harness.evidence(book, 'original', 1, rect, 'Why?', []))
    assert first[1]['extraction'] == 'mathpix' and first[1]['selected_text'] == second[1]['selected_text']
    assert len(calls) == 1 and abs(calls[0][0]/calls[0][1] - (.7*595)/(.09*842)) < .05
    # Native extraction and raster crop must address the same visual region on a rotated page.
    path = api.DATA / 'rotated.pdf'
    pdf = fitz.open(); page = pdf.new_page(width=600, height=800); page.insert_text((50, 100), 'ROTATED TARGET'); page.insert_text((50, 600), 'NOT THE TARGET'); page.set_rotation(90)
    target = page.search_for('ROTATED TARGET')[0] * page.rotation_matrix
    r = {'x': (target.x0-5)/page.rect.width, 'y': (target.y0-5)/page.rect.height, 'w': (target.width+10)/page.rect.width, 'h': (target.height+10)/page.rect.height}
    pdf.save(path); pdf.close()
    text, png = harness._region(path, 1, r)
    assert 'ROTATED TARGET' in text and 'NOT THE TARGET' not in text
    pix = fitz.Pixmap(png)
    assert abs(pix.width/pix.height - r['w']*800/(r['h']*600)) < .03
    # A failed formula service never silently claims that OCR succeeded.
    monkeypatch.setattr(organizer, 'mathpix_text', lambda png: (_ for _ in ()).throw(RuntimeError('temporary')))
    fallback = asyncio.run(harness.evidence(book, 'original', 1, {'x': .01, 'y': .01, 'w': .98, 'h': .2}, 'Why?', []))
    assert fallback[1]['extraction'] == 'pdf_text' and fallback[1]['warnings']


def test_book_harness_repairs_structure_and_refuses_invalid_response(environment, monkeypatch):
    c, doc_id, *_ = environment
    captured = {'spark': api.memory_runtime.spark}
    answers = iter(['not json', json.dumps({'answer': 'Repaired complete answer.', 'cites': []})])
    async def model(*args): return next(answers)
    monkeypatch.setattr(captured['spark'], 'analyze', model)
    result = c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': 'Explain.'})
    assert result.status_code == 200 and result.json()['answer'] == 'Repaired complete answer.'
    trace = api.store.one('SELECT validation FROM ask_runs WHERE ask_id=?', (result.json()['id'],))
    assert json.loads(trace['validation'])['format_repaired']
    before = api.store.one('SELECT COUNT(*) n FROM ask_log')['n']
    async def bad(*args): return '[]'
    monkeypatch.setattr(captured['spark'], 'analyze', bad)
    result = c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': 'Explain.'})
    assert result.status_code >= 400
    assert api.store.one('SELECT COUNT(*) n FROM ask_log')['n'] == before


def test_upload_waits_for_processing_choices(environment, monkeypatch):
    c, doc, _, spark = environment
    body = c.get('/api/documents/'+doc+'/file').content
    row = c.post('/api/library/inbox', files={'file':('math.pdf',body,'application/pdf')}).json()
    assert row['status'] == 'awaiting_options'
    assert row['inspection']['text_layer_pages'] == [1]
    assert row['inspection']['usable_text_pages'] == [1]
    time.sleep(.1)
    assert spark.analysis_calls == 0
    assert api.store.job(row['id'])['status'] == 'awaiting_options'
    assert c.post('/api/library/inbox/'+row['id']+'/start', json={'mathpix_mode':'all','make_latex':False}).status_code == 422
    assert api.store.job(row['id'])['status'] == 'awaiting_options'
    async def analyze(system, context): return json.dumps(organization_reply())
    monkeypatch.setattr(spark,'analyze',analyze)
    r = c.post('/api/library/inbox/'+row['id']+'/start', json={'mathpix_mode':'off','qwen_proofread':False,'make_latex':False})
    assert r.status_code == 200
    assert wait_inbox(c,row['id'])['status'] == 'completed'
    assert c.post('/api/library/inbox/'+row['id']+'/start',json={'mathpix_mode':'off','make_latex':False}).status_code == 409


def test_mathpix_modes_and_resume_without_duplicate_calls(environment, monkeypatch):
    from classroom import organizer, document_processing as processing
    c, doc, _, spark = environment
    body = c.get('/api/documents/'+doc+'/file').content
    monkeypatch.setattr(organizer,'mathpix_creds',lambda:('app','key'))
    calls=[]
    def recognize(image):
        calls.append(image)
        return {'text':'Limits and continuity. $f(x)=x^2$. Real source evidence.', 'line_data':[], 'confidence_rate':.96}
    monkeypatch.setattr(processing,'mathpix_page',recognize)
    async def fail(system, context): raise ProviderError('模型暂时不可用')
    monkeypatch.setattr(spark,'analyze',fail)
    row=c.post('/api/library/inbox',files={'file':('math.pdf',body,'application/pdf')}).json(); id=row['id']
    assert c.post('/api/library/inbox/'+id+'/start',json={'mathpix_mode':'all','qwen_proofread':False,'make_latex':False}).status_code == 200
    assert wait_inbox(c,id)['status'] == 'failed'
    assert len(calls) == 1  # all includes pages that already have a text layer
    assert api.store.document(doc)['pages'][0]['native_text'].startswith('Limits')
    async def valid(system,context): return json.dumps(organization_reply())
    monkeypatch.setattr(spark,'analyze',valid)
    assert c.post('/api/library/inbox/'+id+'/retry').status_code == 200
    assert wait_inbox(c,id)['status'] == 'completed'
    assert len(calls) == 1
    # A fresh processing checkpoint using missing/off skips native-text pages.
    for mode in ('missing','off'):
        data=api.store.job(id)['data'];data.pop('recognition',None);api.store.update_job(id,data=data)
        asyncio.run(processing.recognize(api.pipeline,id,api.store.document(doc),{'mathpix_mode':mode}))
    assert len(calls) == 1


def test_qwen_proofreading_preserves_source_and_requires_review(environment, monkeypatch):
    c, doc, _, spark = environment
    source=api.store.document(doc)['pages'][0]['text']
    calls=[]
    async def proofread(system, context):
        calls.append(context)
        return json.dumps({'corrections':[{'before':'La limite','after':'La limite corrigée','reason':'测试修改'}],
                           'uncertainties':[{'quote':'epsilon delta','reason':'请核对原页符号'}]})
    async def analyze(system,context): return json.dumps(organization_reply())
    monkeypatch.setattr(spark,'proofread',proofread,raising=False)
    monkeypatch.setattr(spark,'analyze',analyze)
    row=c.post('/api/library/inbox',files={'file':('math.pdf',c.get('/api/documents/'+doc+'/file').content,'application/pdf')}).json();id=row['id']
    c.post('/api/library/inbox/'+id+'/start',json={'mathpix_mode':'off','qwen_proofread':True,'make_latex':False})
    row=wait_inbox(c,id,('awaiting_review','failed'))
    assert row['status'] == 'awaiting_review', row
    assert row['proofreading']['reviewed_pages'] == 1
    assert api.store.document(doc)['pages'][0]['text'] == source
    assert c.post('/api/library/inbox/'+id+'/finish-review').status_code == 409
    assert c.post('/api/library/inbox/'+id+'/proofreading/1',json={'decision':'accept'}).status_code == 200
    assert 'La limite corrigée' in api.store.document(doc)['pages'][0]['text']
    assert api.store.document(doc)['pages'][0]['before_proofreading'] == source
    assert c.post('/api/library/inbox/'+id+'/proofreading/1',json={'decision':'accept'}).status_code == 200
    assert c.post('/api/library/inbox/'+id+'/finish-review').status_code == 200
    assert wait_inbox(c,id)['status'] == 'completed'
    assert len(calls) == 1  # resume uses accepted edits, never repeats successful review


def test_proofreading_coverage_and_validation():
    from classroom.document_processing import text_chunks, parse_proofread
    text = 'First formula $x^2$.\n' * 900
    chunks=list(text_chunks(text))
    assert ''.join(t for _,t in chunks) == text
    assert len(chunks)>1 and all(len(t)<=6000 for _,t in chunks)
    good={'corrections':[{'before':'bad','after':'good','reason':'typo'}],'uncertainties':[]}
    assert parse_proofread(json.dumps(good),'a bad token',100)['corrections'][0]['start'] == 102
    for source, obj in [('no matching token',good),('bad bad',good),('a bad token',{'corrections':good['corrections']*2,'uncertainties':[]})]:
        with pytest.raises(ValueError): parse_proofread(json.dumps(obj),source)


def test_qwen_proofreading_failure_does_not_fallback(environment, monkeypatch):
    from classroom.providers import Spark
    spark=Spark();calls=[]
    async def fail(system,context,**kwargs):raise ProviderError('unavailable')
    async def fallback(system,context):calls.append('glm');return '{}'
    monkeypatch.setattr(spark,'_analyze_qwen',fail)
    monkeypatch.setattr(spark,'_analyze_glm',fallback)
    with pytest.raises(ProviderError,match='Qwen 校对'):
        asyncio.run(spark.proofread('test',{}))
    assert calls == []


def test_latex_math_safety_and_exact_page_mapping():
    from classroom.typesetting import safe_math, clean_ast
    from classroom.memory import original_to_retypeset,retypeset_to_original
    assert safe_math(r'\frac{\partial f}{\partial x}+\begin{aligned}x&=1\end{aligned}')
    for value in (r'\input{/etc/passwd}',r'\write18{touch x}',r'\csname input\endcsname',r'^^5cinput{secret}',r'\begin{document}x\end{document}'):
        with pytest.raises(ValueError): safe_math(value)
    assert clean_ast({'t':'RawBlock','c':['tex',r'\input{secret}']})['t'] == 'Para'
    mapping=[[1,1],[2,1],[3,2],[4,2],[5,3]]
    assert original_to_retypeset(1,mapping)==1
    assert original_to_retypeset(2,mapping)==3
    assert retypeset_to_original(4,mapping)==2


def test_proofreader_keeps_math_changes_as_uncertainties():
    from classroom.document_processing import parse_proofread
    source=r'公式 $f_x=y\frac{x^4+4x^2y^2-y^4}{(x^2+y^2)^2}$ 保持不变。共有12项。'
    raw={'corrections':[{'before':'y'+r'\frac','after':r'\frac','reason':'模型误判系数'},
                        {'before':'12','after':'13','reason':'模型猜测数量'},
                        {'before':'保持不变','after':'保持不变','reason':'无修改'}], 'uncertainties':[]}
    result=parse_proofread(json.dumps(raw),source)
    assert result['corrections']==[] and len(result['uncertainties'])==2


def test_qwen_transport_readiness_does_not_require_asr(monkeypatch):
    import httpx
    from classroom.providers import Spark
    requested=[]
    async def handler(request):
        requested.append(str(request.url))
        return httpx.Response(200,json={'data':[{'id':'qwen'}]})
    client_type=httpx.AsyncClient
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kwargs:client_type(transport=httpx.MockTransport(handler)))
    class Process:
        returncode=None
    async def launch(*args,**kwargs):return Process()
    monkeypatch.setattr(asyncio,'create_subprocess_exec',launch)
    spark=Spark();spark.managed=True
    asyncio.run(spark.ensure(service='llm'))
    assert requested==[spark.llm+'/v1/models']


def test_material_categories_persist_across_editions_and_trash(environment):
    c, doc_id, *_ = environment
    subject = c.post('/api/library/subjects', json={'name': '分类测试'}).json()
    pdf = c.get(f'/api/documents/{doc_id}/file').content
    material = c.post(f'/api/library/subjects/{subject["id"]}/documents',
                      files={'file': ('分类.pdf', pdf, 'application/pdf')}).json()
    mid = material['id']
    url = f'/api/library/materials/{mid}'
    state = {'page': 1, 'bookmarks': [1], 'annotations': [{'id': 'keep-category', 'page': 1, 'comment': '保留批注'}]}
    assert c.put(f'/api/documents/{doc_id}/reader-state', json=state).status_code == 200
    before = c.get(f'/api/documents/{doc_id}/reader-state').json()
    retypeset = api.store.root / 'documents' / f'{doc_id}.retypeset.pdf'
    retypeset.write_bytes(pdf)
    try:
        assert c.get('/api/library').json()['subjects'][0]['materials'][0]['category'] == 'slides'
        for category in ('textbook', 'board', 'slides', 'handout', 'exercise', 'notes', 'article', 'other', 'board'):
            r = c.patch(url, json={'category': category})
            assert r.status_code == 200 and r.json()['category'] == category
            boot = next(m for m in c.get('/api/studia/bootstrap').json()['materials'] if m['material_id'] == mid)
            assert boot['category'] == category and boot['retypeset']['page_count'] == 1
        for invalid in ('unknown', '', '板书', 42):
            assert c.patch(url, json={'category': invalid}).status_code == 422
        assert c.patch(url, json={'title': '新标题'}).json()['category'] == 'board'
        assert c.post(url+'/trash').status_code == 200
        assert c.post(url+'/restore').json()['category'] == 'board'
        assert c.get('/api/library').json()['subjects'][0]['materials'][0]['category'] == 'board'
        from classroom.store import Store
        assert Store(api.DATA).one('SELECT category FROM library_materials WHERE id=?', (mid,))['category'] == 'board'
        assert c.get(f'/api/documents/{doc_id}/reader-state').json() == before
        assert c.get(f'/api/documents/{doc_id}/file').content == pdf
    finally:
        retypeset.unlink(missing_ok=True)


def test_inbox_filing_category_is_saved_and_idempotent(environment):
    c, doc_id, *_ = environment
    pdf = c.get(f'/api/documents/{doc_id}/file').content
    row = c.post('/api/library/inbox', files={'file': ('板书.pdf', pdf, 'application/pdf')}).json()
    url = f'/api/library/inbox/{row["id"]}/confirm'
    assert c.post(url, json={'title': '板书', 'subject_name': '分析', 'category': 'invalid'}).status_code == 422
    material = c.post(url, json={'title': '课堂板书', 'subject_name': '分析', 'category': 'board'}).json()
    assert material['category'] == 'board'
    repeat = c.post(url, json={'title': '重复', 'subject_name': '重复', 'category': 'slides'}).json()
    assert repeat['id'] == material['id'] and repeat['category'] == 'board'
    assert c.get('/api/library').json()['subjects'][0]['materials'][0]['category'] == 'board'
    assert c.get(f'/api/library/inbox/{row["id"]}').json()['confirmation']['category'] == 'board'


def test_filing_file_name_overrides_suggestion_and_persists(environment):
    c, doc_id, *_ = environment
    pdf = c.get(f'/api/documents/{doc_id}/file').content
    row = c.post('/api/library/inbox', files={'file': ('downloadFile.pdf', pdf, 'application/pdf')}).json()
    # A processing suggestion must not replace the name explicitly entered during filing.
    api.store.update_job(row['id'], status='completed', data={'result': {'title': 'AI 建议名称'}})
    name = '数学分析·课堂板书 <第二讲> & 补充'
    url = f'/api/library/inbox/{row["id"]}/confirm'
    assert c.post(url, json={'title': '   ', 'subject_name': '数学分析'}).status_code == 422
    response = c.post(url, json={'title': name, 'subject_name': '数学分析', 'category': 'board'})
    assert response.status_code == 200
    material = response.json()
    assert material['title'] == name
    from classroom.store import Store
    assert Store(api.DATA).one('SELECT title FROM library_materials WHERE id=?', (material['id'],))['title'] == name
    boot = c.get('/api/studia/bootstrap').json()
    assert next(m for m in boot['materials'] if m['material_id'] == material['id'])['title'] == name
    assert c.get('/api/library').json()['subjects'][0]['materials'][0]['title'] == name
    assert c.get(f'/api/library/inbox/{row["id"]}').json()['confirmation']['title'] == name
    assert c.get(f'/api/documents/{doc_id}/file').content == pdf


def library_copy(c, doc_id, name):
    subject = c.post('/api/library/subjects', json={'name': name}).json()
    source = (api.store.root / api.store.document(doc_id)['path']).read_bytes()
    material = c.post(f'/api/library/subjects/{subject["id"]}/documents',
                      files={'file': ('source.pdf', source, 'application/pdf')}).json()
    return subject, material, source


def test_profile_distillation_runs_from_lifespan(environment, monkeypatch):
    c, doc_id, *_ = environment
    task = api.memory_runtime.background['task']
    assert task is not None and not task.done()
    subject, *_ = library_copy(c, doc_id, 'Distilled subject')
    spark = api.memory_runtime.spark
    calls = []
    async def analyze(system, context):
        calls.append(context)
        return json.dumps({'beliefs': [{'text': '极限定义还需要巩固', 'sources': [], 'action': 'add'}]})
    monkeypatch.setattr(spark, 'analyze', analyze)
    now = time.time()
    with api.store.connect() as conn:
        for i in range(5):
            conn.execute('INSERT INTO signals(src,subject_id,doc_id,page,concept,kind,evidence,created,valid_from) VALUES(?,?,?,?,?,?,?,?,?)',
                         (f'lifespan-test:{now}:{i}', subject['id'], doc_id, 1, '极限', 'question', '{}', now, now))
        # A flag left by a crashed worker must not block distillation forever.
        conn.execute('INSERT INTO profile(subject_id,updated,distilling) VALUES(?,?,1)', (subject['id'], now))
    async def restart():
        await api.memory_runtime.stop()
        api.memory_runtime.start()
    c.portal.call(restart)
    c.portal.call(api.memory_runtime.distill_due)
    assert len(calls) == 1
    profile = next(s for s in c.get('/api/memory/profile').json()['subjects'] if s['id'] == subject['id'])
    assert [b['text'] for b in profile['beliefs']] == ['极限定义还需要巩固'] and profile['pending'] == 0


def test_annotation_signals_use_quote_and_follow_edits(environment):
    c, doc_id, *_ = environment
    library_copy(c, doc_id, 'Signal subject')
    endpoint = f'/api/documents/{doc_id}/reader-state'
    def active(ann_id):
        return {r['kind']: json.loads(r['evidence']) for r in api.store.rows(
            "SELECT kind, evidence FROM signals WHERE src LIKE ? AND valid_until IS NULL", (f'ann:{ann_id}:%',))}
    ann = {'id': 'sig-quote', 'page': 1, 'type': 'text', 'color': 'yellow',
           'rects': [], 'quote': '判断级数是否收敛', 'comment': ''}
    assert c.put(endpoint, json={'page': 1, 'annotations': [ann], 'bookmarks': [], 'updated': 1000}).json()['saved']
    # Highlighted book text alone is not a question.
    assert active('sig-quote') == {}
    patch = lambda a: c.patch(endpoint, json={'ops': [{'op': 'put', 'annotation': a}]})
    assert patch(ann | {'color': 'pink'}).status_code == 200
    assert active('sig-quote')['question']['quote'] == '判断级数是否收敛'
    patch(ann | {'color': 'green'})
    assert set(active('sig-quote')) == {'understood'}
    patch(ann | {'color': 'yellow', 'comment': '为什么要先看通项？'})
    assert set(active('sig-quote')) == {'question'}
    assert len(api.store.rows("SELECT id FROM signals WHERE src LIKE 'ann:sig-quote:question%'")) == 2
    c.patch(endpoint, json={'ops': [{'op': 'delete', 'id': 'sig-quote'}]})
    assert active('sig-quote') == {}


def test_reader_state_reports_stale_writes_and_merges_patches(environment, monkeypatch):
    c, doc_id, *_ = environment
    endpoint = f'/api/documents/{doc_id}/reader-state'
    first = c.put(endpoint, json={'page': 3, 'annotations': [], 'bookmarks': [], 'updated': 5000000}).json()
    assert first == {'ok': True, 'saved': True, 'stale': False, 'updated': 5000000}
    stale = c.put(endpoint, json={'page': 9, 'annotations': [], 'bookmarks': [], 'updated': 4000000}).json()
    assert stale == {'ok': True, 'saved': False, 'stale': True, 'updated': 5000000}
    assert c.get(endpoint).json()['page'] == 3
    # Two devices adding different annotations both survive.
    one = {'id': 'device-one', 'page': 1, 'color': 'yellow', 'quote': 'A'}
    two = {'id': 'device-two', 'page': 2, 'color': 'blue', 'quote': 'B'}
    assert c.patch(endpoint, json={'ops': [{'op': 'put', 'annotation': one}]}).status_code == 200
    merged = c.patch(endpoint, json={'ops': [{'op': 'put', 'annotation': two}, {'op': 'page', 'page': 2},
                                             {'op': 'bookmark', 'page': 2, 'on': True}]}).json()
    assert [a['id'] for a in merged['annotations']] == ['device-one', 'device-two']
    assert merged['page'] == 2 and merged['bookmarks'] == [2] and merged['updated'] > 5000000
    edited = c.patch(endpoint, json={'ops': [{'op': 'put', 'annotation': one | {'comment': 'note'}},
                                             {'op': 'delete', 'id': 'device-two'},
                                             {'op': 'bookmark', 'page': 2, 'on': False}]}).json()
    assert edited['annotations'] == [one | {'comment': 'note'}] and edited['bookmarks'] == []
    assert c.get(endpoint).json() == edited
    # An older full-state PUT can no longer overwrite the merged copy.
    assert c.put(endpoint, json={'page': 1, 'annotations': [], 'bookmarks': [], 'updated': 6000000}).json()['stale']
    for bad in ({}, {'ops': []}, {'ops': [{'op': 'rename'}]}, {'ops': [{'op': 'put', 'annotation': {'page': 1}}]},
                {'ops': [{'op': 'page', 'page': 0}]}, {'ops': [{'op': 'bookmark', 'page': 1}]}):
        assert c.patch(endpoint, json=bad).status_code == 422, bad
    assert c.get(endpoint).json() == edited
    assert c.get(endpoint + '?variant=bogus').status_code == 422
    assert c.patch(endpoint + '?variant=retypeset', json={'ops': [{'op': 'page', 'page': 1}]}).status_code == 422
    from classroom.memory import RETYPESET_MAPS
    monkeypatch.setitem(RETYPESET_MAPS, doc_id, [(1, 1), (11, 21)])
    rt = c.patch(endpoint + '?variant=retypeset', json={'ops': [{'op': 'page', 'page': 4}]}).json()
    assert rt['page'] == 4 and rt['page_space'] == 'retypeset'
    assert c.get(endpoint).json()['page'] == 2
    reset = api.store.root / 'annotation-reset.json'
    reset.write_text(json.dumps({'reset_at': 2000000}))
    try:
        assert c.patch(endpoint, json={'ops': [{'op': 'page', 'page': 1}]}).status_code == 409
        assert c.patch(endpoint, json={'ops': [{'op': 'page', 'page': 1}], 'annotation_reset_at': 2000000}).status_code == 200
    finally:
        reset.unlink()


def test_bootstrap_caps_history_per_document_but_keeps_questions(environment, monkeypatch):
    c, *_ = environment
    monkeypatch.setattr(api, 'BOOTSTRAP_ASKS_PER_DOCUMENT', 2)
    stamp = time.time()
    with api.store.connect() as conn:
        def ask(doc, offset, question, tracked):
            return conn.execute('INSERT INTO ask_log(ts,doc_id,page,question,answer,is_question) VALUES(?,?,?,?,?,?)',
                                (stamp + offset, doc, 1, question, 'A', tracked)).lastrowid
        kept_question = ask('cap-doc-a', -100, 'old tracked', 1)
        history = [ask('cap-doc-a', i, f'history {i}', 0) for i in range(4)]
        other = ask('cap-doc-b', -50, 'other book', 0)
    ids = {a['id'] for a in c.get('/api/studia/bootstrap').json()['asks'] if a['doc_id'] in ('cap-doc-a', 'cap-doc-b')}
    assert ids == {kept_question, other, *history[-2:]}


def test_permanent_delete_removes_every_edition_file(environment):
    c, doc_id, *_ = environment
    subject, material, source = library_copy(c, doc_id, 'Delete forever')
    documents = api.store.root / 'documents'
    (documents / f'{doc_id}.retypeset.pdf').write_bytes(source)
    (documents / f'{doc_id}.retypeset-map.json').write_text('[[1, 1]]')
    (documents / f'{doc_id}.latex.zip').write_bytes(b'zip')
    for variant in ('', '?variant=retypeset'):
        assert c.get(f'/api/documents/{doc_id}/page/1.png{variant}').status_code == 200
    for variant in ('', '?variant=retypeset'):
        assert c.put(f'/api/documents/{doc_id}/reader-state{variant}',
                     json={'page': 1, 'annotations': [], 'bookmarks': [], 'updated': 1000}).status_code == 200
    job_folder = api.store.root / 'jobs' / 'delete-forever-job'
    job_folder.mkdir(parents=True, exist_ok=True)
    (job_folder / 'ocr.json').write_text('{}')
    api.store.execute("INSERT INTO jobs(id,document_id,mode,status,created,updated) VALUES(?,?,?,?,?,?)",
                      ('delete-forever-job', doc_id, 'organize', 'running', time.time(), time.time()))
    assert c.delete(f'/api/library/materials/{material["id"]}').status_code == 409
    api.store.execute("UPDATE jobs SET status='completed' WHERE id='delete-forever-job'")
    result = c.delete(f'/api/library/materials/{material["id"]}').json()
    assert result['document_deleted']
    assert set(result['files']) == {f'{doc_id}.pdf', f'{doc_id}.retypeset.pdf', f'{doc_id}.retypeset-map.json',
                                    f'{doc_id}.latex.zip', f'{doc_id}.pages', f'{doc_id}.retypeset.pages', 'delete-forever-job'}
    assert not [p.name for p in documents.iterdir() if p.name.startswith(doc_id)]
    assert not job_folder.exists()
    assert api.store.document(doc_id) is None
    assert api.store.rows("SELECT doc_id FROM reader_state WHERE doc_id LIKE ?", (doc_id + '%',)) == []


def sse_events(response):
    assert response.headers['content-type'].startswith('text/event-stream')
    return [json.loads(line[5:]) for line in response.text.split('\n') if line.startswith('data:')]


def test_answer_stream_decodes_partial_json():
    from classroom.book_qa import AnswerStream
    answer = '第一步：$\\frac{a}{b}$ 用到 "定义"\n\t第二步 ✓ 😀 \\ 结束'
    raw = '```json\n' + json.dumps({'cites': [{'source_id': 'p1-b1', 'quote': 'x "answer": "no"'}], 'answer': answer}) + '\n```'
    reader = AnswerStream()
    assert ''.join(reader.feed(ch) for ch in raw) == answer
    whole = AnswerStream()
    assert whole.feed(json.dumps({'answer': answer}, ensure_ascii=False)) == answer
    assert AnswerStream().feed('{"cites": []}') == ''


def test_ask_stream_sends_progress_and_records_like_ask(environment, monkeypatch):
    c, doc_id, *_ = environment
    spark = api.memory_runtime.spark
    reply = json.dumps({'answer': 'Use the definition: $\\epsilon$ first.', 'cites': [{'source_id': 'p1-b1', 'quote': 'Limits and continuity.'}]})
    async def stream(system, context):
        for i in range(0, len(reply), 7):
            yield reply[i:i + 7]
    monkeypatch.setattr(spark, 'analyze_stream', stream)
    response = c.post('/api/memory/ask/stream', json={'doc_id': doc_id, 'page': 1, 'question': 'Why?', 'track_question': True})
    assert response.status_code == 200
    events = sse_events(response)
    assert [e['stage'] for e in events if e['type'] == 'stage'] == ['grounding', 'routing', 'answering']
    assert ''.join(e['text'] for e in events if e['type'] == 'delta') == 'Use the definition: $\\epsilon$ first.'
    result = events[-1]['result']
    assert events[-1]['type'] == 'done' and result['answer'] == 'Use the definition: $\\epsilon$ first.'
    assert result['cites'][0]['verified'] and result['recorded']
    row = api.store.one('SELECT is_question, answer FROM ask_log WHERE id=?', (result['id'],))
    assert row == {'is_question': 1, 'answer': result['answer']}
    trace = json.loads(api.store.one('SELECT validation FROM ask_runs WHERE ask_id=?', (result['id'],))['validation'])
    assert trace['streamed'] and not trace['format_repaired']
    # Request errors stay plain HTTP errors; grounding errors arrive as an event.
    assert c.post('/api/memory/ask/stream', json={'doc_id': doc_id, 'page': 1, 'question': ''}).status_code == 422
    assert c.post('/api/memory/ask/stream', json={'doc_id': 'missing', 'page': 1, 'question': 'Why?'}).status_code == 404
    late = sse_events(c.post('/api/memory/ask/stream', json={'doc_id': doc_id, 'page': 99, 'question': 'Why?'}))
    assert late[-1]['type'] == 'error' and late[-1]['status'] == 422


def test_ask_stream_resets_on_model_switch_and_format_repair(environment, monkeypatch):
    c, doc_id, *_ = environment
    spark = api.memory_runtime.spark
    replies = iter([['{"answer": "Half', None, json.dumps({'answer': 'Not closed'})[:-1]],
                    [json.dumps({'answer': 'Final answer.', 'cites': []})]])
    async def stream(system, context):
        for piece in next(replies):
            yield piece
    monkeypatch.setattr(spark, 'analyze_stream', stream)
    events = sse_events(c.post('/api/memory/ask/stream', json={'doc_id': doc_id, 'page': 1, 'question': 'Explain.'}))
    kinds = [e['type'] for e in events]
    assert kinds.count('reset') == 2 and kinds[-1] == 'done'
    after = kinds[len(kinds) - 1 - kinds[::-1].index('reset'):]
    assert ''.join(e['text'] for e in events[len(events) - len(after):] if e['type'] == 'delta') == 'Final answer.'
    ask_id = events[-1]['result']['id']
    assert json.loads(api.store.one('SELECT validation FROM ask_runs WHERE ask_id=?', (ask_id,))['validation'])['format_repaired']
    async def broken(system, context):
        raise ProviderError('Spark 分析失败或返回格式异常。')
        yield
    monkeypatch.setattr(spark, 'analyze_stream', broken)
    before = api.store.one('SELECT COUNT(*) n FROM ask_log')['n']
    failed = sse_events(c.post('/api/memory/ask/stream', json={'doc_id': doc_id, 'page': 1, 'question': 'Explain.'}))
    assert failed[-1] == {'type': 'error', 'status': 502, 'detail': 'Spark 分析失败或返回格式异常。'}
    assert api.store.one('SELECT COUNT(*) n FROM ask_log')['n'] == before


def test_spark_stream_parses_qwen_and_falls_back_to_glm(monkeypatch):
    import httpx
    from classroom import providers
    qwen = ['data: {"choices":[{"delta":{"role":"assistant"}}]}', 'data: {"choices":[{"delta":{"content":"{\\"answer\\": \\"A"}}]}',
            'data: {"choices":[]}', 'data: {"choices":[{"delta":{"content":"B\\"}"},"finish_reason":"stop"}]}', 'data: [DONE]']
    glm = ['event: content_block_delta', 'data: {"type":"content_block_delta","delta":{"type":"thinking_delta","thinking":"hidden"}}',
           'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"GLM "}}',
           'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"reply"}}',
           'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"}}']
    state = {'qwen': qwen}
    def handler(request):
        lines = state['qwen'] if '/v1/chat/completions' in str(request.url) else glm
        assert json.loads(request.content)['stream'] is True
        return httpx.Response(200, text='\n\n'.join(lines) + '\n\n', headers={'content-type': 'text/event-stream'})
    real = httpx.AsyncClient
    monkeypatch.setattr(providers.httpx, 'AsyncClient', lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setenv('BIGMODEL_API_KEY', 'test-key')
    spark = providers.Spark()
    async def collect():
        return [piece async for piece in spark.analyze_stream('system', {'q': 1})]
    assert asyncio.run(collect()) == ['{"answer": "A', 'B"}']
    # Qwen cut off mid-answer: the caller is told to discard, then GLM answers.
    state['qwen'] = qwen[:2] + ['data: {"choices":[{"delta":{"content":"x"},"finish_reason":"length"}]}']
    assert asyncio.run(collect()) == ['{"answer": "A', 'x', None, 'GLM ', 'reply']
    # Within the cool-down Qwen is skipped entirely.
    assert asyncio.run(collect()) == ['GLM ', 'reply']


def pdf_bytes(text):
    pdf = fitz.open(); pdf.new_page().insert_text((50, 60), text); body = pdf.tobytes(); pdf.close()
    return body


def test_quick_upload_files_into_subject_with_name_and_category(environment):
    c, *_ = environment
    first = c.post('/api/library/subjects', json={'name': '数学分析'}).json()
    second = c.post('/api/library/subjects', json={'name': '复习'}).json()
    url = lambda s: f'/api/library/subjects/{s["id"]}/documents'
    body = pdf_bytes('Quick upload board photo. Limits and continuity.')
    made = c.post(url(first), files={'file': ('第三周板书.PDF', body, 'application/pdf')}, data={'category': 'board'}).json()
    assert made['title'] == '第三周板书' and made['category'] == 'board'
    assert made['existing'] is False and made['restored'] is False and made['also_in'] == []
    again = c.post(url(first), files={'file': ('renamed.pdf', body, 'application/pdf')}, data={'category': 'slides', 'title': 'Other'}).json()
    assert again['id'] == made['id'] and again['existing'] and again['title'] == '第三周板书' and again['category'] == 'board'
    assert c.post(f'/api/library/materials/{made["id"]}/trash').status_code == 200
    assert c.post(url(first), files={'file': ('x.pdf', body, 'application/pdf')}).json()['restored']
    named = c.post(url(second), files={'file': ('x.pdf', body, 'application/pdf')}, data={'title': '  期中复习  '}).json()
    # Without a category the pages decide: a short portrait handout is 课件.
    assert named['title'] == '期中复习' and named['category'] == 'slides' and named['also_in'] == ['数学分析']
    before = api.store.one('SELECT count(*) n FROM library_materials')['n']
    bad = c.post(url(first), files={'file': ('y.pdf', pdf_bytes('Another file.'), 'application/pdf')}, data={'category': 'poster'})
    assert bad.status_code == 422 and api.store.one('SELECT count(*) n FROM library_materials')['n'] == before


def test_processing_a_filed_material_returns_to_it(environment, monkeypatch):
    c, doc_id, _, spark = environment
    async def analyze(system, context): return json.dumps(organization_reply())
    monkeypatch.setattr(spark, 'analyze', analyze)
    subject = c.post('/api/library/subjects', json={'name': '我的科目'}).json()
    source = (api.store.root / api.store.document(doc_id)['path']).read_bytes()
    material = c.post(f'/api/library/subjects/{subject["id"]}/documents',
                      files={'file': ('第一讲.pdf', source, 'application/pdf')}, data={'category': 'slides'}).json()
    item = c.post(f'/api/library/materials/{material["id"]}/process')
    assert item.status_code == 201, item.text
    item = item.json()
    assert item['status'] == 'awaiting_options' and item['inspection']['total_pages'] == 1
    assert item['target'] == {'material_id': material['id'], 'title': '第一讲', 'subject_id': subject['id'], 'subject_name': '我的科目', 'category': 'slides'}
    assert item['suggested_category'] == 'slides'
    boot = next(m for m in c.get('/api/studia/bootstrap').json()['materials'] if m['material_id'] == material['id'])
    assert boot['processing']['status'] == 'awaiting_options' and boot['processing']['inbox_id'] == item['id']
    assert c.post(f'/api/library/inbox/{item["id"]}/start', json={'mathpix_mode': 'off', 'qwen_proofread': False, 'make_latex': False}).status_code == 200
    done = wait_inbox(c, item['id'], status=('archived', 'failed', 'cancelled', 'interrupted'))
    assert done['status'] == 'archived' and done['material_id'] == material['id']
    lib = c.get('/api/library').json()
    filed = lib['subjects'][0]['materials'][0]
    # The material keeps the reader's name and category; the analysis and chapter are added.
    assert filed['id'] == material['id'] and filed['title'] == '第一讲' and filed['category'] == 'slides'
    assert filed['chapter'] == '极限' and filed['organization']['result']['knowledge_points'][0]['page'] == 1
    assert lib['inbox_count'] == 0 and len(lib['subjects'][0]['materials']) == 1
    boot = next(m for m in c.get('/api/studia/bootstrap').json()['materials'] if m['material_id'] == material['id'])
    assert boot['processing'] is None
    assert c.post(f'/api/library/materials/{material["id"]}/process').status_code == 409
    assert c.post('/api/library/materials/missing/process').status_code == 404
    c.post(f'/api/library/materials/{material["id"]}/trash')
    assert c.post(f'/api/library/materials/{material["id"]}/process').status_code == 422


def test_filing_without_processing_can_be_processed_later(environment, monkeypatch):
    c, *_ = environment
    body = pdf_bytes('Filed straight from the inbox. Limits and continuity.')
    row = c.post('/api/library/inbox', files={'file': ('直接归档.pdf', body, 'application/pdf')}).json()
    assert row['status'] == 'awaiting_options'
    # 不识别，直接归档: filing is allowed before processing starts.
    material = c.post(f'/api/library/inbox/{row["id"]}/confirm', json={'subject_name': '直接科目', 'title': '直接归档'}).json()
    assert c.get(f'/api/library/inbox/{row["id"]}').json()['status'] == 'archived'
    again = c.post(f'/api/library/materials/{material["id"]}/process').json()
    assert again['id'] == row['id'] and again['status'] == 'awaiting_options' and again['target']['material_id'] == material['id']
    listing = c.get('/api/library/inbox').json()
    assert [i['id'] for i in listing['items']] == [row['id']] and listing['mathpix_available'] is False
    assert listing['items'][0]['target']['subject_name'] == '直接科目'
    assert listing['items'][0]['suggested_category'] == 'slides'
    # A targeted item that finished while the server stopped is filed on the next start.
    api.store.update_job(row['id'], status='completed', data={'result': {'chapter': '第一章', 'knowledge_points': []}})
    api.inbox_runtime.sweep()
    filed = c.get(f'/api/library/inbox/{row["id"]}').json()
    assert filed['status'] == 'archived' and filed['material_id'] == material['id']
    assert api.store.one('SELECT chapter FROM library_metadata WHERE material_id=?', (material['id'],))['chapter'] == '第一章'


def test_category_guess_from_page_shape_and_content(tmp_path):
    from classroom.document_processing import guess_category
    def make(name, size, pages, text=True, image=False):
        pdf = fitz.open()
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 40, 30), False)
        for _ in range(pages):
            page = pdf.new_page(width=size[0], height=size[1])
            if text: page.insert_text((40, 60), 'Limits and continuity, a page of real text for the reader.')
            if image: page.insert_image(page.rect, pixmap=pix)
        path = tmp_path / name; pdf.save(path); pdf.close()
        return guess_category(path)
    assert make('deck.pdf', (960, 540), 30) == 'slides'
    assert make('book.pdf', (595, 842), 61) == 'textbook'
    assert make('notes.pdf', (595, 842), 12) == 'slides'
    # Phone photos (3:4, 4:3) without text are a board; scanned A4 or Letter sheets are not.
    assert make('board.pdf', (750, 1000), 3, text=False, image=True) == 'board'
    assert make('board-wide.pdf', (1000, 750), 3, text=False, image=True) == 'board'
    assert make('scan.pdf', (595, 842), 8, text=False, image=True) == 'slides'
    assert make('letter.pdf', (612, 792), 70, text=False, image=True) == 'textbook'


def test_batch_proofreading_decisions(environment, monkeypatch):
    c, _, _, spark = environment
    pdf = fitz.open()
    for text in ('La limite du chemin, page one of the lecture notes.', 'Only epsilon delta here, page two of the lecture notes.', 'La limite et epsilon delta, page three of the notes.'):
        pdf.new_page().insert_text((50, 60), text)
    body = pdf.tobytes(); pdf.close()
    async def proofread(system, context):
        text = context['text']
        return json.dumps({'corrections': [{'before': 'La limite', 'after': 'La limite corrigée', 'reason': '测试修改'}] if 'La limite' in text else [],
                           'uncertainties': [{'quote': 'epsilon delta', 'reason': '请核对原页符号'}] if 'epsilon delta' in text else []})
    async def analyze(system, context): return json.dumps(organization_reply())
    monkeypatch.setattr(spark, 'proofread', proofread, raising=False)
    monkeypatch.setattr(spark, 'analyze', analyze)
    row = c.post('/api/library/inbox', files={'file': ('three.pdf', body, 'application/pdf')}).json(); id = row['id']
    c.post(f'/api/library/inbox/{id}/start', json={'mathpix_mode': 'off', 'qwen_proofread': True, 'make_latex': False})
    waited = wait_inbox(c, id, ('awaiting_review', 'failed'))
    assert waited['status'] == 'awaiting_review', waited['error']
    url = f'/api/library/inbox/{id}/proofreading'
    first = c.post(url, json={'decision': 'accept', 'pages': [1]}).json()
    assert first['applied'] == [1] and first['skipped'] == []
    # Page 3 changed after review: it is skipped and left for one-by-one review.
    document = api.store.document(row['document_id'])
    document['pages'][2]['text'] += ' edited'
    api.store.execute('UPDATE documents SET pages=? WHERE id=?', (json.dumps(document['pages']), row['document_id']))
    rest = c.post(url, json={'decision': 'accept'}).json()
    assert rest['applied'] == [2] and rest['skipped'] == [3]
    decisions = {p['page']: p['decision'] for p in rest['proofreading']['pages']}
    assert decisions == {1: 'accept', 2: 'keep', 3: None}
    pages = api.store.document(row['document_id'])['pages']
    assert 'La limite corrigée' in pages[0]['text'] and 'corrigée' not in pages[2]['text']
    assert c.post(f'/api/library/inbox/{id}/finish-review').status_code == 409
    assert c.post(url, json={'decision': 'keep'}).json()['applied'] == [3]
    assert c.post(url, json={'decision': 'keep'}).json()['applied'] == []
    assert c.post(url, json={'decision': 'maybe'}).status_code == 422
    assert c.post(f'/api/library/inbox/{id}/finish-review').status_code == 200
    assert wait_inbox(c, id)['status'] == 'completed'
    assert c.post(url, json={'decision': 'keep'}).status_code == 409


def test_resumable_upload_in_pieces(environment):
    c, *_ = environment
    body = pdf_bytes('Resumable upload of a large lecture. Limits and continuity.')
    assert c.post('/api/uploads', json={'filename': 'big.pdf', 'size': 501 * 1024 * 1024}).status_code == 422
    state = c.post('/api/uploads', json={'filename': '大文件.pdf', 'size': len(body)}).json()
    id, cut = state['id'], len(body) // 3
    assert state['received'] == 0 and state['chunk_size'] == 8 * 1024 * 1024
    put = lambda offset, data: c.put(f'/api/uploads/{id}', params={'offset': offset}, content=data)
    assert put(0, body[:cut]).json()['received'] == cut
    # A repeated piece (its response was lost) reports where to continue instead of duplicating bytes.
    repeat = put(0, body[:cut])
    assert repeat.status_code == 409 and repeat.json()['received'] == cut
    assert put(cut, body[cut:] + b'extra').status_code == 413
    assert c.get(f'/api/uploads/{id}').json()['received'] == cut
    early = c.post(f'/api/uploads/{id}/finish', json={'to': 'inbox'})
    assert early.status_code == 409 and early.json()['received'] == cut
    assert put(cut, body[cut:]).json()['received'] == len(body)
    item = c.post(f'/api/uploads/{id}/finish', json={'to': 'inbox'}).json()
    assert item['status'] == 'awaiting_options' and item['filename'] == '大文件.pdf' and item['suggested_category'] == 'slides'
    assert c.get(f'/api/uploads/{id}').status_code == 404
    assert c.get('/api/documents/' + item['document_id'] + '/file').content == body
    # Straight into a subject, with its name and category.
    subject = c.post('/api/library/subjects', json={'name': '大文件科目'}).json()
    other = pdf_bytes('Another large file, filed into a subject directly.')
    state = c.post('/api/uploads', json={'filename': '课本.pdf', 'size': len(other)}).json()
    c.put(f'/api/uploads/{state["id"]}', params={'offset': 0}, content=other)
    assert c.post(f'/api/uploads/{state["id"]}/finish', json={'to': 'subject', 'subject_id': 'missing'}).status_code == 404
    material = c.post(f'/api/uploads/{state["id"]}/finish', json={'to': 'subject', 'subject_id': subject['id'], 'category': 'textbook'}).json()
    assert material['title'] == '课本' and material['category'] == 'textbook' and material['existing'] is False
    # Not a PDF: refused, and the upload is gone.
    state = c.post('/api/uploads', json={'filename': 'notes.pdf', 'size': 5}).json()
    c.put(f'/api/uploads/{state["id"]}', params={'offset': 0}, content=b'hello')
    assert c.post(f'/api/uploads/{state["id"]}/finish', json={'to': 'inbox'}).status_code == 422
    assert c.get(f'/api/uploads/{state["id"]}').status_code == 404
    assert c.get('/api/uploads/not-an-id').status_code == 404
    # Uploads left for more than two days are cleared when a new one starts.
    old = c.post('/api/uploads', json={'filename': 'old.pdf', 'size': 10}).json()['id']
    stale = time.time() - 3 * 86400
    os.utime(api.DATA / 'uploads' / f'{old}.json', (stale, stale))
    c.post('/api/uploads', json={'filename': 'new.pdf', 'size': 10})
    assert c.get(f'/api/uploads/{old}').status_code == 404


def test_library_search_finds_page_text_across_lines(environment):
    c, doc_id, *_ = environment
    subject = c.post('/api/library/subjects', json={'name': '搜索测试'}).json()
    pdf = fitz.open()
    pdf.new_page().insert_text((50, 60), '第一页只讲定义。', fontname='china-s')
    pdf.new_page().insert_text((50, 60), '函数列的一致\n收敛与逐点收敛不同。', fontname='china-s')
    material = c.post(f'/api/library/subjects/{subject["id"]}/documents',
                      files={'file': ('收敛.pdf', pdf.tobytes(), 'application/pdf')}).json()
    pdf.close()
    english = c.post(f'/api/library/subjects/{subject["id"]}/documents',
                     files={'file': ('limits.pdf', c.get(f'/api/documents/{doc_id}/file').content, 'application/pdf')}).json()
    # A phrase broken by a line break is found, and the snippet reads as one line.
    r = c.get('/api/library/search', params={'q': '一致收敛'}).json()
    assert r['total'] == 1
    hit = r['hits'][0]
    assert (hit['material_id'], hit['page'], hit['subject_name'], hit['title']) == (material['id'], 2, '搜索测试', '收敛')
    assert (hit['before'], hit['match'], hit['after']) == ('函数列的', '一致收敛', '与逐点收敛不同。')
    # Every word must appear on the page; case does not matter; Latin text keeps its spaces.
    hit = c.get('/api/library/search', params={'q': 'CHEMIN limite'}).json()['hits'][0]
    assert (hit['material_id'], hit['page']) == (english['id'], 1)
    assert hit['match'] == 'chemin' and hit['before'].endswith('independante du ') and hit['after'].startswith('. Definition')
    assert c.get('/api/library/search', params={'q': '收敛 chemin'}).json()['total'] == 0
    assert c.get('/api/library/search', params={'q': '收敛'}).json()['total'] == 1
    # The limit caps the hits, not the count; trashed materials are not searched.
    r = c.get('/api/library/search', params={'q': '。', 'limit': 1}).json()
    assert r['total'] == 2 and [h['page'] for h in r['hits']] == [1]
    assert c.post(f'/api/library/materials/{material["id"]}/trash').status_code == 200
    assert c.get('/api/library/search', params={'q': '一致收敛'}).json() == {'query': '一致收敛', 'hits': [], 'total': 0}
    for q in ('', '   ', 'x' * 201):
        assert c.get('/api/library/search', params={'q': q}).status_code == 422


def test_entry_opens_knotera_and_retired_pages_follow(environment, tmp_path, monkeypatch):
    client, *_ = environment
    (tmp_path / 'studia.html').write_text('<!doctype html><title>Studia</title>')
    monkeypatch.setattr(api, 'ROOT', tmp_path)
    # Before knotera is there, the entry is Studia, and Studia itself is served.
    for path in ('/', '/course-library-v2/', '/course-library-v2/index.html'):
        r = client.get(path, follow_redirects=False)
        assert (r.status_code, r.headers['location']) == (307, '/course-library-v2/studia.html')
    assert client.get('/course-library-v2/studia.html', follow_redirects=False).text.endswith('<title>Studia</title>')
    # With knotera, every way in, an old bookmark to Studia included, opens knotera.
    (tmp_path / 'knotera.html').write_text('<!doctype html><title>knotera</title>')
    for path in ('/', '/course-library-v2', '/course-library-v2/index.html', '/course-library-v2/compare.html', '/course-library-v2/studia.html'):
        r = client.get(path, follow_redirects=False)
        assert (r.status_code, r.headers['location']) == (307, '/course-library-v2/knotera.html'), path
    assert client.get('/course-library-v2/knotera.html').text.endswith('<title>knotera</title>')
    assert client.get('/course-library-v2/library.js').status_code == 410


def capture_site(monkeypatch, pages, addresses=None):
    """Pretend web sites for capture: `pages` maps a URL to (status, content-type, body[, headers])."""
    import httpx
    from classroom import capture
    seen = []

    def handler(request):
        url = str(request.url)
        seen.append(url)
        status, kind, body, *extra = pages.get(url, (404, 'text/plain', b'missing'))
        return httpx.Response(status, headers={'content-type': kind, **(extra[0] if extra else {})}, content=body)
    monkeypatch.setattr(capture, 'make_client', lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False))
    monkeypatch.setattr(capture, 'browser_client', lambda profile: httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False))

    async def resolve(host):
        return {(addresses or {}).get(host, '93.184.216.34')}
    monkeypatch.setattr(capture, 'resolve', resolve)
    return seen


def webp(width, height):
    import io
    from PIL import Image
    out = io.BytesIO()
    Image.new('RGB', (width, height), (40, 160, 90)).save(out, 'WEBP')
    return out.getvalue()


def png(width, height, color=(200, 80, 40)):
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, width, height), 0)
    pix.set_rect(pix.irect, color)
    return pix.tobytes('png')


ARTICLE = '''<!doctype html><html><head><meta charset="utf-8"><title>Site | 机器能做什么</title>
<meta property="og:title" content="机器能做什么"><meta property="og:site_name" content="Example Review">
<meta property="article:published_time" content="2026-09-30T08:00:00Z">
<script type="application/ld+json">{"@type": "Article", "author": [{"name": "Ada Lovelace"}, {"name": "Alan Turing"}]}</script>
</head><body><nav>首页 · 订阅 · 登录</nav><article><h1>机器能做什么</h1>
<p>机器人今天已经能完成大量的体力劳动任务，但大多只能在受控的环境中工作，比如工厂的流水线和仓库。这篇文章用一个暴露指数来衡量这一点，并讨论成本与能力两方面的障碍。</p>
<h2>衡量暴露程度</h2><p>我们把每个任务按机器人能完成它所需要的环境分为四级：不能完成、专门环境、结构化环境、非结构化环境。环境越不受控，暴露程度越高；这个划分与近期自动化风险的关系最直接。</p>
<figure><img src="/img/chart.png" alt="暴露程度随时间变化"><figcaption>图 1：各年份的暴露程度</figcaption></figure>
<img src="https://cdn.example.org/diagram.png" alt="示意图"><img src="/img/icon.png" alt=""><img src="/img/gone.png" alt="已删除的图">
<h3>成本</h3><p>即使机器人能做一项工作，它通常也比人工贵得多。按照<a href="https://research.example.org/robot-costs">过去的降价速度</a>，要几十年才能让有成本优势的任务占到一成；能力、偏好和监管还会带来更多障碍。</p>
<h2>结论</h2><p>如果过去可以作为参考，最先发生变化的将是机器人今天已经立足的工作，而不是那些需要灵巧双手和人际交往的工作。我们会继续跟踪这个指数的变化。</p>
</article><footer>版权所有 · 联系我们 · 隐私政策</footer></body></html>'''.encode()
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="300" height="120"><rect width="300" height="120" fill="#3a7"/></svg>'


def test_capture_web_article_into_subject(environment, monkeypatch):
    c, *_ = environment
    seen = capture_site(monkeypatch, {
        'https://example.org/posts/robots': (200, 'text/html; charset=utf-8', ARTICLE),
        'https://example.org/img/chart.png': (200, 'image/png', png(800, 400)),
        'https://cdn.example.org/diagram.png': (200, 'image/webp', webp(600, 300)),
        'https://example.org/img/icon.png': (200, 'image/png', png(16, 16)),
    })
    subject = c.post('/api/library/subjects', json={'name': '好文章'}).json()
    r = c.post('/api/library/capture', json={'url': ' example.org/posts/robots#top ', 'to': 'subject', 'subject_id': subject['id']})
    assert r.status_code == 200, r.text
    material = r.json()
    assert (material['title'], material['category'], material['existing']) == ('机器能做什么', 'article', False)
    source = material['source']
    assert source['url'] == 'https://example.org/posts/robots' and source['kind'] == 'web'
    assert (source['site'], source['author'], source['date']) == ('Example Review', 'Ada Lovelace、Alan Turing', '2026-09-30')
    assert source['links'] == [{'url': 'https://research.example.org/robot-costs', 'text': '过去的降价速度'}], 'the links in its text, for 发现'
    doc = api.store.document(material['document_id'])
    with fitz.open(api.store.root / doc['path']) as pdf:
        text = ''.join(page.get_text() for page in pdf)
        # the article without the site around it, with its figures and an outline from its sections
        assert '衡量暴露程度' in text and 'https://example.org/posts/robots' in text and '版权所有' not in text and '订阅' not in text
        assert text.count('机器能做什么') == 1, 'the article\'s own heading does not repeat the title'
        assert sum(len(page.get_images()) for page in pdf) == 2, 'the chart and the diagram (WebP); not the icon or the missing image'
        assert [t[1] for t in pdf.get_toc()] == ['衡量暴露程度', '成本', '结论'] and pdf.get_toc()[1][0] == 2
        assert pdf.metadata['title'] == '机器能做什么' and pdf[0].rect.width == 420
    from classroom.capture import picture
    assert picture(SVG, 'image/svg+xml', 3)[0] == 'f3.png', 'an SVG figure is redrawn as PNG'
    # its text is exact: every page with text counts, and recognition leaves it alone
    assert all(p['usable'] for p in doc['pages'] if p['text'].strip())
    import asyncio
    from classroom.document_processing import recognize
    assert asyncio.run(recognize(api.pipeline, 'no-job', doc, {'mathpix_mode': 'all'})) is doc
    boot = next(m for m in c.get('/api/studia/bootstrap').json()['materials'] if m['material_id'] == material['id'])
    assert boot['source']['url'] == source['url'] and boot['original']['toc'][0][1] == '衡量暴露程度'
    assert c.get('/api/library/search', params={'q': '暴露指数'}).json()['total'] >= 1
    # the same address again is the same document, fetched once
    before = len(seen)
    again = c.post('/api/library/capture', json={'url': 'https://example.org/posts/robots', 'to': 'subject', 'subject_id': subject['id']}).json()
    assert again['captured_before'] and again['existing'] and again['id'] == material['id'] and len(seen) == before
    # deleting the material for good takes its source with the document
    assert c.delete(f'/api/library/materials/{material["id"]}').json()['document_deleted']
    assert api.store.one('SELECT * FROM library_sources WHERE document_id=?', (material['document_id'],)) is None


def test_capture_pdf_links_and_arxiv_into_inbox(environment, monkeypatch):
    c, *_ = environment
    def pdf_with(text):
        pdf = fitz.open(); pdf.new_page().insert_text((50, 60), text); body = pdf.tobytes(); pdf.close()
        return body
    paper, arxiv_pdf = pdf_with('Limits and continuity, as notes for the lecture.'), pdf_with('Robots at work: an exposure index.')
    capture_site(monkeypatch, {
        'https://example.org/files/limits%20notes.pdf': (200, 'application/octet-stream', paper, {'content-disposition': 'attachment; filename="limits-notes.pdf"'}),
        'https://arxiv.org/pdf/2409.01234v2': (200, 'application/pdf', arxiv_pdf),
        'https://arxiv.org/abs/2409.01234v2': (200, 'text/html', b'<html><head><meta name="citation_title" content="Robots at Work">'
                                               b'<meta name="citation_author" content="Legate-Yang, Russell"><meta name="citation_author" content="Massenkoff, Maxim">'
                                               b'<meta name="citation_date" content="2026/09/30"></head><body>abstract</body></html>'),
    })
    item = c.post('/api/library/capture', json={'url': 'https://example.org/files/limits%20notes.pdf'}).json()
    assert (item['filename'], item['status'], item['suggested_category']) == ('limits-notes.pdf', 'awaiting_options', 'article')
    assert item['source']['kind'] == 'pdf' and item['source']['site'] == 'example.org'
    assert api.store.document(item['document_id'])['pages'][0]['text'].startswith('Limits and continuity')
    paper = c.post('/api/library/capture', json={'url': 'https://arxiv.org/abs/2409.01234v2'}).json()
    assert paper['filename'] == 'Robots at Work.pdf' and paper['source']['url'] == 'https://arxiv.org/pdf/2409.01234v2'
    assert (paper['source']['author'], paper['source']['date']) == ('Legate-Yang, Russell、Massenkoff, Maxim', '2026-09-30')
    assert c.get('/api/library/inbox/' + paper['id']).json()['source']['title'] == 'Robots at Work'
    # filed from 待整理, it is an article unless the reader says otherwise
    subject = c.post('/api/library/subjects', json={'name': '论文'}).json()
    filed = c.post(f'/api/library/inbox/{paper["id"]}/confirm', json={'subject_id': subject['id'], 'title': 'Robots at Work', 'category': 'article'})
    assert filed.status_code == 200, filed.text
    assert c.get('/api/library').json()['subjects'][-1]['materials'][0]['category'] == 'article'


def test_capture_only_reaches_public_sites_and_says_why_it_failed(environment, monkeypatch):
    c, *_ = environment
    seen = capture_site(monkeypatch, {
        'https://example.org/moved': (302, 'text/plain', b'', {'location': 'http://intranet.example/admin'}),
        'https://example.org/login': (403, 'text/html', b'<html>sign in</html>'),
        'https://example.org/empty': (200, 'text/html', b'<html><body><div id="app"></div><script>render()</script></body></html>'),
        'https://example.org/data.zip': (200, 'application/zip', b'PK\x03\x04'),
    }, addresses={'intranet.example': '10.1.2.3', 'tailnet.example': '100.101.102.103', 'local.example': '::1'})
    cases = {'http://tailnet.example/': '只能收藏公开网站上的内容。', 'http://local.example/x': '只能收藏公开网站上的内容。',
             'https://example.org:8443/x': '只能收藏公开网站上的内容（标准端口）。', 'file:///etc/passwd': '请给一个 http 或 https 开头的网址。',
             'https://example.org/moved': '只能收藏公开网站上的内容。', 'https://example.org/login': '网站拒绝了自动抓取（403）。可打开原文阅读，或存成 PDF 后上传。',
             'https://example.org/data.zip': '这个网址既不是网页也不是 PDF。'}
    for url, message in cases.items():
        r = c.post('/api/library/capture', json={'url': url})
        assert (r.status_code, r.json()['detail']) == (422, message), url
    assert 'http://intranet.example/admin' not in seen, 'a redirect to a private address is not followed'
    r = c.post('/api/library/capture', json={'url': 'https://example.org/empty'})
    assert r.status_code == 422 and r.json()['detail'].startswith('没能从这个网页里取出正文')
    assert c.post('/api/library/capture', json={'url': 'https://example.org/x', 'to': 'subject', 'subject_id': 'nope'}).status_code == 404
    assert api.store.one('SELECT count(*) AS n FROM library_sources')['n'] == 0


@pytest.mark.parametrize('existing_article', [False, True])
def test_article_category_migration_rebuilds_old_materials_table(tmp_path, existing_article):
    import sqlite3
    from classroom.store import Store
    extra_category=",'article'" if existing_article else ''
    with sqlite3.connect(tmp_path / 'classroom.sqlite3') as conn:
        conn.execute('CREATE TABLE documents(id TEXT PRIMARY KEY,name TEXT,path TEXT,pages TEXT)')
        conn.execute('CREATE TABLE library_subjects(id TEXT PRIMARY KEY,name TEXT NOT NULL,created REAL)')
        conn.execute("CREATE TABLE library_materials(id TEXT PRIMARY KEY,subject_id TEXT NOT NULL REFERENCES library_subjects(id),"
                     "document_id TEXT NOT NULL REFERENCES documents(id),title TEXT NOT NULL,created REAL, folder_id TEXT, trashed_at REAL,"
                     f" category TEXT CHECK(category IN ('textbook','slides','board'{extra_category})),UNIQUE(subject_id,document_id))")
        conn.execute("CREATE TABLE library_metadata(material_id TEXT PRIMARY KEY REFERENCES library_materials(id),chapter TEXT NOT NULL DEFAULT '',"
                     "organization TEXT NOT NULL DEFAULT '{}')")
        conn.execute("INSERT INTO documents VALUES('d','a.pdf','documents/d.pdf','[]')")
        conn.execute("INSERT INTO library_subjects VALUES('s','分析',1)")
        conn.execute("INSERT INTO library_materials VALUES('m','s','d','保留',2,'f',3.5,'board')")
        conn.execute("INSERT INTO library_metadata VALUES('m','第一章','{\"coverage\": 1}')")
        conn.execute('CREATE INDEX material_title_idx ON library_materials(title)')
        conn.execute('CREATE TABLE material_audit(category TEXT)')
        conn.execute('CREATE TRIGGER material_audit_update AFTER UPDATE ON library_materials BEGIN INSERT INTO material_audit VALUES(new.category); END')
    migrated = Store(tmp_path)
    assert migrated.one("SELECT name FROM sqlite_master WHERE name='material_title_idx'")
    assert migrated.one('SELECT * FROM library_materials') == {'id': 'm', 'subject_id': 's', 'document_id': 'd', 'title': '保留', 'created': 2.0,
                                                               'folder_id': 'f', 'trashed_at': 3.5, 'category': 'board'}
    assert migrated.one('SELECT chapter FROM library_metadata WHERE material_id=?', ('m',))['chapter'] == '第一章'
    from classroom.store import MATERIAL_CATEGORIES
    for category in MATERIAL_CATEGORIES:
        migrated.execute("UPDATE library_materials SET category=? WHERE id='m'", (category,))
    migrated.execute("UPDATE library_materials SET category='article' WHERE id='m'")
    with pytest.raises(sqlite3.IntegrityError):
        migrated.execute("UPDATE library_materials SET category='poster' WHERE id='m'")
    with pytest.raises(sqlite3.IntegrityError):
        migrated.execute("INSERT INTO library_materials(id,subject_id,document_id,title) VALUES('m2','s','d','重复')")
    assert Store(tmp_path).one('SELECT category FROM library_materials')['category'] == 'article'
    assert migrated.one('SELECT count(*) n FROM material_audit')['n']==len(MATERIAL_CATEGORIES)+1


def test_ask_routing_mode_and_model_survive_storage(environment, monkeypatch):
    from classroom.routing import AskRouter
    from classroom.providers import note_model
    c, doc_id, *_ = environment
    async def decide(self, context, mode='auto'):
        assert context['sources'] and context['question']
        return {'mode': mode, 'selected': 'local', 'attempts': [], 'reason': 'test'}
    async def stream(system, context):
        note_model('test-local-qwen')
        yield json.dumps({'answer': '解释', 'cites': []})
    monkeypatch.setattr(AskRouter, 'decide', decide)
    monkeypatch.setattr(api.memory_runtime.spark, 'analyze_stream', stream)
    result = sse_events(c.post('/api/memory/ask/stream', json={'doc_id':doc_id, 'page':1, 'question':'解释定义', 'model_mode':'deep'}))[-1]['result']
    assert result['routing']['mode'] == 'deep'
    assert result['routing']['actual_model'] == 'test-local-qwen'
    saved = json.loads(api.store.one('SELECT reader_context FROM ask_log WHERE id=?', (result['id'],))['reader_context'])
    assert saved['routing'] == result['routing']
    assert c.post('/api/memory/ask', json={'doc_id':doc_id,'page':1,'question':'test','model_mode':'arbitrary'}).status_code == 422


def test_unreadable_selection_can_use_exact_page_image(environment, monkeypatch):
    import base64
    from classroom.book_qa import BookHarness
    from fastapi import HTTPException
    c, doc_id, *_ = environment
    harness = BookHarness(api.store)
    async def unreadable(*args):
        raise HTTPException(422, '这块区域没有读出可靠文字或公式，请重新框选或把公式写在问题中。')
    monkeypatch.setattr(harness, '_read_region', unreadable)
    doc = api.store.document(doc_id)
    rect = {'x':.1,'y':.1,'w':.2,'h':.2}
    with pytest.raises(HTTPException):
        asyncio.run(harness.evidence(doc,'original',1,rect,'解释',[]))
    sources, grounding = asyncio.run(harness.evidence(doc,'original',1,rect,'解释',[],allow_visual=True))
    assert grounding['requires_image'] and sources[0]['extraction'] == 'image'
    image = harness.page_image(doc,'original',1)
    assert base64.b64decode(image.split(',',1)[1]).startswith(b'\xff\xd8')


def test_exact_reference_expansion_and_blank_region(environment, monkeypatch):
    from classroom.book_qa import BookHarness
    from fastapi import HTTPException
    c, doc_id, *_ = environment
    pdf=fitz.open()
    for n in range(10):
        page=pdf.new_page()
        page.insert_text((50,60), 'By Theorem 2.7 the claim follows.' if n==0 else 'Theorem 2.7: Every differentiable function is continuous.' if n==8 else 'Unrelated material.')
    d=c.post('/api/documents',files={'file':('reference.pdf',pdf.tobytes(),'application/pdf')}).json()['id'];pdf.close()
    h=BookHarness(api.store);doc=api.store.document(d)
    sources,g=asyncio.run(h.evidence(doc,'original',1,None,'Explain the referenced theorem',[]))
    # Force a missing remote reference so expansion must find the actual heading.
    sources=[s for s in sources if s['page']==1]
    expanded,report=asyncio.run(h.expand(doc,'original',1,'Theorem 2.7?',sources,1))
    assert 9 in report['pages'] and any(s['text'].startswith('Theorem 2.7:') for s in expanded)
    assert len(expanded)<=48 and sum(len(s['text']) for s in expanded)<=32000
    with pytest.raises(HTTPException, match='空白'):
        asyncio.run(h.evidence(doc,'original',1,{'x':.8,'y':.8,'w':.1,'h':.1},'这里是什么',[],allow_visual=True))


def test_harness_answers_after_retrieval_is_spent(environment,monkeypatch):
    """A router still asking for more evidence after two bounded rounds is unsure, not a reason to refuse: the model
    answers from what was found and is told to say what is missing."""
    from classroom.routing import AskRouter
    from classroom.book_qa import BookHarness
    c,doc_id,*_=environment;calls=[];contexts=[]
    async def decide(self,context,mode='auto'):
        calls.append('decide');return {'selected':'local','action':'retrieve','task':'reasoning','reason':'test','attempts':[]}
    async def expand(self,doc,variant,page,q,sources,n,queries=None):
        calls.append(('expand',queries));return sources,{'round':n,'added_ids':['new'+str(n)],'pages':[1],'queries':queries or []}
    async def search_queries(self,context):
        calls.append('plan');return ['定理 2.7 的条件'] if not context.get('retrieval_rounds') else None,{'status':'ok'}
    async def answer(system,context):
        contexts.append(context);return json.dumps({'answer':'能确定的部分是……；缺少定理的前提，请补充。','cites':[]})
    async def review(self,context,answer,image=None):return {'status':'accept','issues':[]}
    monkeypatch.setattr(AskRouter,'decide',decide);monkeypatch.setattr(BookHarness,'expand',expand);monkeypatch.setattr(AskRouter,'review',review)
    monkeypatch.setattr(AskRouter,'search_queries',search_queries)
    monkeypatch.setattr(api.memory_runtime.spark,'analyze',answer)
    r=c.post('/api/memory/ask',json={'doc_id':doc_id,'page':1,'question':'这一页定理2.7的条件是什么？'})
    assert r.status_code==200,r.text
    # each round asks for search phrases first; the second round, with the first round's phrases to see, gets none
    assert calls.count('plan')==2 and calls.count('decide')==3
    assert [c for c in calls if c[0]=='expand']==[('expand',['定理 2.7 的条件']),('expand',None)]
    assert r.json()['routing'].get('actual_model')!='clarification' and r.json()['routing']['action_policy']=='answer_after_retrieval'
    assert len(contexts)==1 and '缺少' in contexts[0]['context_instruction'] and r.json()['answer'].startswith('能确定的部分')


def test_harness_confident_clarification_and_unseen_page(environment,monkeypatch):
    """A router sure the question names nothing identifiable asks for it without a model call; one that wants to see
    the page where no model can answers from the recognised text and says so."""
    from classroom import routing
    from classroom.routing import AskRouter
    c,doc_id,*_=environment;contexts=[];want={'action':'clarify'}
    async def decide(self,context,mode='auto'):return {'selected':'local','action':want['action'],'reason':'test','attempts':[]}
    async def answer(system,context):
        if want['action']=='clarify':raise AssertionError('clarification must not ask a generative model')
        contexts.append(context);return json.dumps({'answer':'按识别的文字，这一步用了极限的定义。','cites':[]})
    monkeypatch.setattr(AskRouter,'decide',decide);monkeypatch.setattr(api.memory_runtime.spark,'analyze',answer)
    monkeypatch.delenv('QWEN_MAX_API_KEY',raising=False);monkeypatch.delenv('DASHSCOPE_API_KEY',raising=False)
    asked=c.post('/api/memory/ask',json={'doc_id':doc_id,'page':1,'question':'这一步为什么？'}).json()
    assert asked['routing']['actual_model']=='clarification' and '补充' in asked['answer']
    want['action']='inspect'
    seen=c.post('/api/memory/ask',json={'doc_id':doc_id,'page':1,'rect':{'x':0,'y':0,'w':1,'h':.2},'question':'这个等号为什么成立？'}).json()
    assert seen['routing']['action_policy']=='inspect_unavailable' and seen['answer'].startswith('按识别的文字')
    assert any('识别不全' in w for w in seen['grounding']['warnings']) and contexts


def review_settled(c, ask_id):
    for _ in range(200):
        r = c.get(f'/api/memory/asks/{ask_id}/review')
        if r.status_code != 200 or r.json()['status'] != 'pending':
            return r
        time.sleep(.02)
    return r


def test_harness_review_comes_after_the_answer_and_a_revision_is_asked_for(environment, monkeypatch):
    """A hard answer is recorded and returned at once; Max's review joins it afterwards. Issues are shown, not acted on:
    the reader may ask for the revision, which comes as a follow-up written from the reviewed answer and the issues."""
    from classroom.routing import AskRouter
    c, doc_id, *_ = environment
    prompts, reviewing = [], []
    async def decide(self, context, mode='auto'):
        return {'selected': 'local', 'action': 'answer', 'task': 'reasoning', 'reason': 'test', 'attempts': []}
    async def answer(system, context):
        prompts.append(context)
        return json.dumps({'answer': 'Corrected with assumptions.' if 'review_issues' in context else 'Incorrect claim.', 'cites': []})
    async def review(self, context, answer, image=None):
        reviewing.append(answer['answer']); await asyncio.sleep(.3)
        return {'status': 'revise', 'issues': [{'kind': 'assumption', 'detail': 'Missing assumptions', 'source_ids': []}]}
    monkeypatch.setattr(AskRouter, 'decide', decide); monkeypatch.setattr(AskRouter, 'review', review)
    monkeypatch.setattr(api.memory_runtime.spark, 'analyze', answer)
    started = time.monotonic()
    r = c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': 'Please prove this claim'}).json()
    assert time.monotonic() - started < .3, 'the answer did not wait for the review'
    assert r['answer'] == 'Incorrect claim.' and len(prompts) == 1 and r['grounding']['verification']['status'] == 'pending'
    assert c.get(f"/api/memory/asks/{r['id']}/review").json()['status'] == 'pending'
    verdict = review_settled(c, r['id']).json()
    assert verdict == {'status': 'revise', 'issues': [{'kind': 'assumption', 'detail': 'Missing assumptions', 'source_ids': []}], 'revised_by': None}
    assert reviewing == ['Incorrect claim.']
    # the answer's own record follows: the shelf sees it, and so does a follow-up
    saved = json.loads(api.store.one('SELECT reader_context FROM ask_log WHERE id=?', (r['id'],))['reader_context'])
    assert saved['grounding']['verification']['status'] == 'revise' and saved['grounding']['verification']['issues'][0]['detail'] == 'Missing assumptions'
    assert any('按复核意见修改' in w for w in saved['grounding']['warnings'])
    assert saved['discussion_state']['revision_status'] == 'revise' and saved['discussion_state']['unresolved_review_issues']
    # nothing was rewritten until the reader asks; then a follow-up, from the reviewed answer and its issues
    revised = c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': '按复核意见修改', 'parent_ask_id': r['id'],
                                               'inherit_selection': True, 'revise': True}).json()
    assert revised['answer'] == 'Corrected with assumptions.' and revised['parent_ask_id'] == r['id']
    sent = prompts[-1]
    assert sent['candidate_answer'] == {'answer': 'Incorrect claim.', 'cites': []} and sent['review_issues'][0]['detail'] == 'Missing assumptions'
    assert revised['routing']['reason'] == 'revision' and revised['grounding']['verification']['status'] == 'revised_unverified'
    assert reviewing == ['Incorrect claim.'], 'a revision is not reviewed again'
    assert c.get(f"/api/memory/asks/{r['id']}/review").json() | {'issues': None} == {'status': 'revised', 'issues': None, 'revised_by': revised['id']}
    # once only, and only where a review raised issues
    again = c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': 'x', 'parent_ask_id': r['id'], 'revise': True})
    assert again.status_code == 422
    assert c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': 'x', 'parent_ask_id': revised['id'], 'revise': True}).status_code == 422
    follow = c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': 'Why this step?', 'parent_ask_id': revised['id']})
    assert follow.status_code == 200 and prompts[-1]['history'][-1]['q'] == '按复核意见修改'


def test_harness_review_that_fails_or_is_cut_off(environment, monkeypatch):
    from classroom.routing import AskRouter
    c, doc_id, *_ = environment
    async def decide(self, context, mode='auto'):
        return {'selected': 'local', 'action': 'answer', 'task': 'reasoning', 'reason': 'test', 'attempts': []}
    async def answer(system, context): return json.dumps({'answer': 'A proof.', 'cites': []})
    async def broken(self, context, answer, image=None): raise RuntimeError('review crashed')
    monkeypatch.setattr(AskRouter, 'decide', decide); monkeypatch.setattr(AskRouter, 'review', broken)
    monkeypatch.setattr(api.memory_runtime.spark, 'analyze', answer)
    r = c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': 'Prove it'}).json()
    assert review_settled(c, r['id']).json()['status'] == 'unavailable'
    saved = json.loads(api.store.one('SELECT reader_context FROM ask_log WHERE id=?', (r['id'],))['reader_context'])
    assert saved['grounding']['verification']['status'] == 'unavailable' and '本次未完成数学复核。' in saved['grounding']['warnings']
    # pending when the server restarted: unavailable when next asked for
    api.store.execute("UPDATE ask_reviews SET status='pending' WHERE ask_id=?", (r['id'],))
    assert c.get(f"/api/memory/asks/{r['id']}/review").json()['status'] == 'unavailable'
    # a routine answer is not reviewed at all
    async def routine(self, context, mode='auto'):
        return {'selected': 'local', 'action': 'answer', 'task': 'routine', 'reason': 'test', 'attempts': []}
    monkeypatch.setattr(AskRouter, 'decide', routine)
    plain = c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': 'What is it?'}).json()
    assert plain['grounding']['verification']['status'] == 'not_requested'
    assert c.get(f"/api/memory/asks/{plain['id']}/review").status_code == 404


def test_quote_mismatch_does_not_rewrite_accepted_mathematics(environment,monkeypatch):
    from classroom.routing import AskRouter
    c,doc_id,*_=environment;calls=[]
    async def answer(system,context):
        calls.append(context)
        return json.dumps({'answer':'Partial derivatives alone do not imply differentiability.',
            'cites':[{'source_id':context['sources'][0]['id'],'quote':'not an actual quotation xyz987'}]})
    async def review(*a,**kw):return {'status':'accept','issues':[]}
    monkeypatch.setattr(api.memory_runtime.spark,'analyze',answer)
    monkeypatch.setattr(AskRouter,'review',review)
    r=c.post('/api/memory/ask',json={'doc_id':doc_id,'page':1,'question':'Explain differentiability'}).json()
    assert len(calls)==1 and not r['cites']
    assert r['answer']=='Partial derivatives alone do not imply differentiability.'
    assert any('引用未通过' in w for w in r['grounding']['warnings'])


def test_failed_and_completed_tasks_can_be_queried(environment,monkeypatch):
    c,doc_id,*_=environment
    async def bad(*args):
        raise ProviderError('模拟模型不可用')
        yield
    monkeypatch.setattr(api.memory_runtime.spark,'analyze_stream',bad)
    events=sse_events(c.post('/api/memory/ask/stream',json={'doc_id':doc_id,'page':1,'question':'Explain'}))
    ident=next(e['id'] for e in events if e['type']=='task')
    task=c.get('/api/memory/ask/tasks/'+ident).json()
    assert task['status']=='failed' and task['error']=='模拟模型不可用'
    assert c.post('/api/memory/ask/tasks/'+ident+'/cancel').json()['status']=='failed'
    async def good(*args):yield json.dumps({'answer':'Answer','cites':[]})
    monkeypatch.setattr(api.memory_runtime.spark,'analyze_stream',good)
    events=sse_events(c.post('/api/memory/ask/stream',json={'doc_id':doc_id,'page':1,'question':'Explain'}))
    ident=events[0]['id'];task=c.get('/api/memory/ask/tasks/'+ident).json()
    assert task['status']=='completed' and task['result']['id']==events[-1]['result']['id']


def test_cancel_running_task_does_not_record_answer(environment,monkeypatch):
    import concurrent.futures
    c,doc_id,*_=environment
    async def slow(*args):
        await asyncio.sleep(10)
        yield json.dumps({'answer':'too late','cites':[]})
    monkeypatch.setattr(api.memory_runtime.spark,'analyze_stream',slow)
    before=api.store.one('SELECT count(*) n FROM ask_log')['n']
    with concurrent.futures.ThreadPoolExecutor() as pool:
        future=pool.submit(c.post,'/api/memory/ask/stream',json={'doc_id':doc_id,'page':1,'question':'cancel-me'})
        for _ in range(100):
            row=api.store.one("SELECT id FROM ask_executions WHERE doc_id=? AND status='running' ORDER BY created DESC",(doc_id,))
            if row:break
            time.sleep(.02)
        assert row
        assert c.post('/api/memory/ask/tasks/'+row['id']+'/cancel').json()['status']=='cancelled'
        events=sse_events(future.result(timeout=5))
        assert events[-1]['status']==499
    assert api.store.one('SELECT count(*) n FROM ask_log')['n']==before


@pytest.mark.parametrize('mode,visual,want_image', [('auto',False,False),('auto',True,True),('deep',False,True)])
def test_readable_selection_only_sends_image_when_needed(environment,monkeypatch,mode,visual,want_image):
    from classroom.routing import AskRouter
    from classroom.book_qa import BookHarness
    c,doc_id,*_=environment;images=[]
    async def evidence(self,doc,variant,page,rect,q,history,**kw):
        return [{'id':'selection','page':1,'text':'Readable formula','variant':'original','rect':rect}], {
            'selected_text':'Readable formula','warnings':[],'requires_image':False}
    async def decide(self,context,mode='auto'):
        return {'selected':'max','action':'answer','mode':mode,'needs_image':visual,'attempts':[]}
    async def stream(self,system,context,route,image=None,streaming=True):
        images.append(image);yield json.dumps({'answer':'Explanation','cites':[]})
    async def review(*a,**kw):return {'status':'accept','issues':[]}
    monkeypatch.setattr(BookHarness,'evidence',evidence)
    monkeypatch.setattr(BookHarness,'page_image',lambda *a:'exact-edition-image')
    monkeypatch.setattr(AskRouter,'decide',decide);monkeypatch.setattr(AskRouter,'stream',stream)
    monkeypatch.setattr(AskRouter,'review',review)
    r=c.post('/api/memory/ask',json={'doc_id':doc_id,'page':1,'question':'Explain','model_mode':mode,
        'rect':{'x':.1,'y':.1,'w':.2,'h':.2}})
    assert r.status_code==200,r.text
    assert images==['exact-edition-image' if want_image else None]


def meta_page(title, description, site='Example'):
    return (f'<!doctype html><html><head><meta property="og:title" content="{title}"><meta property="og:site_name" content="{site}">'
            f'<meta name="description" content="{description}"></head><body><p>{description}</p></body></html>').encode()


def rss(title, entries):
    items = ''.join(f'<item><title>{t}</title><link>{u}</link><description>{d}</description>'
                    f'<pubDate>{time.strftime("%a, %d %b %Y %H:%M:%S +0000", time.gmtime(time.time() - days * 86400))}</pubDate></item>'
                    for t, u, d, days in entries)
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>{title}</title>{items}</channel></rss>'.encode()


def test_discover_follows_sources_and_captured_articles_and_picks_the_best(environment, monkeypatch):
    from classroom import discover
    c, _, _, fake_spark = environment
    for table in ('discover_items', 'discover_followed'):
        api.store.execute('DELETE FROM ' + table)
    api.store.execute("DELETE FROM discover_settings WHERE key!='seeded'")
    # a fresh library starts with a list of sources about AI and work, which the reader can change
    first = c.get('/api/discover').json()
    assert {'Anthropic Institute', 'Epoch AI', 'arXiv 经济学 (econ.GN)'} <= {s['name'] for s in first['sources']}
    assert first['interests'] == discover.DEFAULT_INTERESTS and first['picks'] == [] and first['every'] == 3
    for source in first['sources']:
        assert c.delete(f'/api/discover/sources/{source["id"]}').status_code == 200

    notes = [('first-note', 'Note one: robots at work'), ('second-note', 'Note two: a party'), ('third-note', 'Note three: labor and AI'),
             ('fourth-note', 'Note four'), ('fifth-note', 'Note five'), ('sixth-note', 'Note six'), ('seventh-note', 'Note seven')]
    listing = lambda extra='': ('<html><head><meta property="og:site_name" content="Example Institute"></head><body>'
                                '<nav><a href="/">Home</a><a href="/about">About</a><a href="/notes">Notes</a><a href="/notes/team/ada">Ada</a></nav>'
                                + extra + ''.join(f'<a href="/notes/{slug}"><span>Sep 30</span><h3>{title}</h3></a>' for slug, title in notes)
                                + '</body></html>').encode()
    s2 = lambda pool, limit: str(httpx.URL(f'{discover.S2}arXiv:2601.01234?fields={discover.S2_FIELDS}&limit={limit}&from={pool}'))
    paper = fitz.open(); paper.new_page().insert_text((50, 60), 'Exposure of jobs to language models. ' * 20)
    paper.set_metadata({'title': 'Jobs Exposed to Language Models'}); paper_bytes = paper.tobytes(); paper.close()
    import httpx
    pages = {
        'https://econ.example.org/feed.xml': (200, 'application/rss+xml', rss('Example Economics', [
            ('Robots and the labor market', 'https://econ.example.org/papers/robots-labor', 'We measure how robots change labor demand across occupations.', 2),
            ('Product launch: RoboVac 3000', 'https://econ.example.org/news/robovac', 'Our new vacuum is here.', 1),
            ('An old essay on looms', 'https://econ.example.org/papers/looms', 'Weaving and wages in 1820.', 100),
            ('A revised paper', 'https://arxiv.org/abs/2509.00001', 'arXiv:2509.00001v2 Announce Type: replace Abstract: Revised.', 1),
            ('Wages and automation: evidence', 'https://econ.example.org/papers/wages', 'Evidence that automation lowers wages for routine work.', 3)])),
        'https://lab.example.org/': (200, 'text/html', b'<html><head><meta property="og:site_name" content="Example Lab">'
                                     b'<link rel="alternate" type="application/atom+xml" href="/atom.xml"></head><body>Lab</body></html>'),
        'https://lab.example.org/atom.xml': (200, 'application/atom+xml', (
            '<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>Example Lab</title>'
            f'<entry><title>Measuring AI exposure</title><link href="https://lab.example.org/blog/measuring-exposure"/>'
            f'<updated>{time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 86400))}</updated><summary>An exposure index for every task.</summary>'
            '<author><name>Grace Hopper</name></author></entry>'
            f'<entry><title>Team retreat photos</title><link rel="alternate" href="https://lab.example.org/blog/retreat"/>'
            f'<updated>{time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}</updated><summary>Photos.</summary></entry></feed>').encode()),
        'https://institute.example.org/notes': (200, 'text/html', listing()),
        'https://empty.example.org/': (200, 'text/html', b'<html><body><p>Nothing here.</p></body></html>'),
        'https://example.org/posts/robots': (200, 'text/html; charset=utf-8', ARTICLE),
        'https://research.example.org/robot-costs': (200, 'text/html', meta_page('What robots cost', 'Robot prices and labor costs, 1990-2026.', 'Robot Research')),
        'https://arxiv.org/pdf/2601.01234': (200, 'application/pdf', paper_bytes),
        'https://arxiv.org/abs/2601.01234': (200, 'text/html', meta_page('Jobs Exposed to Language Models', 'Which jobs are exposed.')),
        s2('all-cs', 10): (200, 'application/json', json.dumps({'recommendedPapers': [
            {'title': 'Exposure to automation: a survey', 'abstract': 'A survey of labor exposure measures.', 'externalIds': {'ArXiv': '2602.05555'},
             'authors': [{'name': 'Ada'}], 'publicationDate': '2026-02-01'},
            {'title': 'Jobs Exposed to Language Models: the journal version', 'abstract': 'Same work.', 'externalIds': {'DOI': '10.1/xyz'}},
            {'title': 'Only on Semantic Scholar', 'abstract': 'No link to the paper.', 'url': 'https://www.semanticscholar.org/paper/abc'}]}).encode()),
        s2('recent', 6): (200, 'application/json', b'{"recommendedPapers": []}'),
        **{f'https://institute.example.org/notes/{slug}': (200, 'text/html', meta_page(title, f'{title}, in full.', 'Example Institute')) for slug, title in notes},
    }
    seen = capture_site(monkeypatch, pages)
    monkeypatch.setattr(discover, 'S2_PAUSE', 0)
    calls = []

    async def score(system, context):
        calls.append(context)
        good = ('labor', 'wages', 'exposure', 'robots cost', 'robots at work')
        return '```json\n' + json.dumps({'items': [{'id': x['id'], 'score': 9 if any(g in x['title'].lower() for g in good) else 2,
                                                    'reason': f'讲的是「{x["title"]}」'} for x in context['candidates']]}) + '\n```'
    monkeypatch.setattr(fake_spark, 'analyze', score)

    # following: a feed, a page that names its feed, a listing page watched for new links
    added = [c.post('/api/discover/sources', json={'url': u}) for u in ('econ.example.org/feed.xml', 'https://lab.example.org/', 'https://institute.example.org/notes')]
    assert [r.status_code for r in added] == [200, 200, 200], [r.text for r in added]
    assert [(r.json()['name'], r.json()['kind']) for r in added] == [('Example Economics', 'feed'), ('Example Lab', 'feed'), ('Example Institute', 'page')]
    assert c.post('/api/discover/sources', json={'url': 'https://econ.example.org/feed.xml'}).status_code == 409
    nothing = c.post('/api/discover/sources', json={'url': 'https://empty.example.org/'})
    assert nothing.status_code == 422 and '没有找到文章链接' in nothing.json()['detail']
    # captured articles: a web page with a link in its text, and an arXiv paper
    assert c.post('/api/library/capture', json={'url': 'https://example.org/posts/robots'}).status_code == 200
    assert c.post('/api/library/capture', json={'url': 'https://arxiv.org/abs/2601.01234'}).status_code == 200
    assert c.put('/api/discover/settings', json={'interests': '机器人与劳动', 'per_run': 3}).json()['per_run'] == 3

    def run():
        view = c.post('/api/discover/run').json()
        assert view['running']
        for _ in range(400):
            view = c.get('/api/discover').json()
            if not view['running']:
                return view
            time.sleep(.02)
        raise AssertionError(view)
    assert api.discover_runtime.due() == (True, True), 'never read, never chosen'
    view = run()
    assert view['error'] == '' and view['last_pick'] and view['next_pick'] == view['last_pick'] + 3 * 86400
    assert api.discover_runtime.due() == (False, False) and api.discover_runtime.due(time.time() + 21 * 3600) == (False, False)
    assert api.discover_runtime.due(time.time() + 73 * 3600) == (True, True)
    items = {r['title']: r for r in api.store.rows('SELECT * FROM discover_items')}
    # recent entries only, no revised arXiv papers, nothing captured, the listing's first six links but not its navigation
    assert 'An old essay on looms' not in items and 'A revised paper' not in items and '机器能做什么' not in items
    assert {n for n in items if n.startswith('Note')} == {t for _, t in notes[:6]}
    # the trail: the article's link (looked up), and papers related to the captured paper but not its own journal version
    assert items['What robots cost']['status'] != 'new' and json.loads(items['What robots cost']['via'])['kind'] == 'cited'
    assert json.loads(items['Exposure to automation: a survey']['via']) == {'kind': 'related', 'document': json.loads(items['Exposure to automation: a survey']['via'])['document'], 'name': 'Jobs Exposed to Language Models'}
    assert items['Exposure to automation: a survey']['url'] == 'https://arxiv.org/pdf/2602.05555'
    assert not any(n.startswith('Jobs Exposed') or n == 'Only on Semantic Scholar' for n in items)
    assert s2('recent', 6) in seen and all(r['related'] for r in api.store.rows('SELECT related FROM discover_followed'))
    # the model saw the interests and what was captured, and every candidate with a summary
    assert calls[0]['interests'] == '机器人与劳动' and {'机器能做什么', 'Jobs Exposed to Language Models'} <= set(calls[0]['liked'])
    assert all(x['summary'] for call in calls for x in call['candidates'] if x['title'] != 'Note four')
    # three picks, the best, with their reasons; a product launch is never one
    picks = view['picks']
    assert len(picks) == 3 and all(p['score'] == 9 and p['status'] == 'picked' and p['reason'] == f'讲的是「{p["title"]}」' for p in picks)
    assert items['Product launch: RoboVac 3000']['status'] == 'scored' and items['Product launch: RoboVac 3000']['score'] == 2
    assert {p['via']['kind'] for p in view['picks']} <= {'source', 'cited', 'related'} and all(p['via']['name'] for p in picks)
    arxiv_pick = next((p for p in picks if 'arxiv' in p['url']), None)
    assert arxiv_pick is None or arxiv_pick['link'] == 'https://arxiv.org/abs/2602.05555'

    # the reader's verdicts: one kept (its capture marks it), one turned down
    kept, dropped, left = picks
    assert c.post(f'/api/discover/items/{kept["id"]}', json={'status': 'saved'}).json()['status'] == 'saved'
    assert c.post(f'/api/discover/items/{dropped["id"]}', json={'status': 'dismissed'}).json()['status'] == 'dismissed'
    pages[kept['url']] = (200, 'text/html', ARTICLE.replace('机器能做什么'.encode(), kept['title'].encode()))
    assert c.post('/api/library/capture', json={'url': kept['link']}).status_code == 200
    after = {p['id']: p for p in c.get('/api/discover').json()['picks']}
    assert (after[kept['id']]['status'], after[kept['id']]['captured'], after[dropped['id']]['status']) == ('saved', True, 'dismissed')

    # the next reading: only the listing's new link, a broken feed says why, and what was turned down is remembered
    pages['https://institute.example.org/notes'] = (200, 'text/html', listing('<a href="/notes/eighth-note"><h3>Note eight: exposure maps</h3></a>'))
    pages['https://institute.example.org/notes/eighth-note'] = (200, 'text/html', meta_page('Note eight: exposure maps', 'Maps of exposure.'))
    pages['https://econ.example.org/feed.xml'] = (500, 'text/plain', b'down')
    before = len(calls)
    view = run()
    assert 'Note seven' not in {r['title'] for r in api.store.rows('SELECT title FROM discover_items')}
    assert 'Note eight: exposure maps' in {r['title'] for r in api.store.rows('SELECT title FROM discover_items')}
    econ = next(s for s in view['sources'] if s['name'] == 'Example Economics')
    assert econ['error'].startswith('网站返回了 500') and econ['found'] == 3
    assert dropped['title'] in calls[before]['disliked'] and kept['title'] in calls[before]['liked']
    current = [p for p in view['picks'] if p['status'] == 'picked']
    assert left['id'] in {p['id'] for p in current} and len(current) == 1 + 3, 'the untouched pick stays, three more join it'
    assert len({p['id'] for p in current}) == len(current) and not any(p['captured'] for p in current)
    # turning a source off leaves it out of the next reading; deciding on an unknown pick is refused
    lab = next(s for s in view['sources'] if s['name'] == 'Example Lab')
    assert c.patch(f'/api/discover/sources/{lab["id"]}', json={'enabled': False}).json()['enabled'] is False
    asked = len(seen)
    run()
    assert 'https://lab.example.org/atom.xml' not in seen[asked:]
    assert c.post('/api/discover/items/nope', json={'status': 'saved'}).status_code == 404
    # the model away: the new candidates wait for the next round, and the schedule still asks for a choice
    from classroom.providers import ProviderError

    async def away(system, context):
        raise ProviderError('Qwen 不可用')
    monkeypatch.setattr(fake_spark, 'analyze', away)
    pages['https://institute.example.org/notes'] = (200, 'text/html', listing('<a href="/notes/ninth-note"><h3>Note nine: labor share</h3></a>'))
    pages['https://institute.example.org/notes/ninth-note'] = (200, 'text/html', meta_page('Note nine: labor share', 'The labor share.'))
    last = c.get('/api/discover').json()['last_pick']
    c.put('/api/discover/settings', json={'every': 1})
    api.store.execute("UPDATE discover_settings SET value=? WHERE key='last_pick'", (json.dumps(last - 2 * 86400),))
    view = run()
    assert view['error'] == '模型暂时不可用，候选留到下次再挑。' and view['last_pick'] == last - 2 * 86400
    assert api.store.one("SELECT status FROM discover_items WHERE title='Note nine: labor share'")['status'] == 'new'
    assert api.discover_runtime.due() == (False, True)


def test_feed_and_listing_parsing():
    from classroom.discover import parse_feed, listing_links, is_feed, arxiv_id, names
    rdf = (b'<?xml version="1.0"?><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/" '
           b'xmlns:dc="http://purl.org/dc/elements/1.1/"><channel><title>RDF feed</title></channel>'
           b'<item rdf:about="https://a.example.org/1"><title>One &amp; two</title><description>&lt;p&gt;Hello &lt;b&gt;there&lt;/b&gt;&lt;/p&gt;</description>'
           b'<dc:creator>Ada</dc:creator><dc:date>2026-09-01T10:00:00Z</dc:date></item></rdf:RDF>')
    title, entries = parse_feed(rdf)
    assert title == 'RDF feed' and entries == [{'url': 'https://a.example.org/1', 'title': 'One & two', 'summary': 'Hello there',
                                                 'author': 'Ada', 'date': 1788256800.0}]
    assert is_feed('text/xml', rdf) and is_feed('application/octet-stream', b'<rss version="2.0"></rss>') and not is_feed('text/html', b'<html>')
    with pytest.raises(ValueError):
        parse_feed(b'<html><body>not a feed</body></html>')
    # an entity that would read a file is not expanded
    _, evil = parse_feed(b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]><rss><channel><item><title>&x;</title>'
                         b'<link>https://a.example.org/2</link></item></channel></rss>')
    assert 'root:' not in evil[0]['title']
    links = listing_links('<a href="/blog/a-long-post-name">A</a><a href="/blog/tag/ai">tag</a><a href="https://other.org/x-y-z">x</a>'
                          '<a href="/2026/09/a-post">P</a><a href="/blog">Blog</a>', 'https://www.site.org/blog')
    assert links == [{'url': 'https://www.site.org/blog/a-long-post-name', 'title': 'A'}]
    assert listing_links('<a href="/2026/09/a-post">P</a><a href="/about">About</a>', 'https://site.org/news')[0]['url'] == 'https://site.org/2026/09/a-post'
    assert arxiv_id('https://arxiv.org/pdf/2303.10130v2') == '2303.10130' and arxiv_id('https://arxiv.org/abs/hep-th/9901001') == 'hep-th/9901001'
    assert names('GPTs are GPTs: Labor market impact') & names('GPTs are GPTs: An early look') and not names('AI: a') & names('AI: b')


def test_capture_browser_fallback_checks_redirects_and_size(environment, monkeypatch):
    import httpx
    from classroom import capture
    c, *_ = environment
    capture_site(monkeypatch, {}, addresses={'private.example': '10.0.0.1'})
    calls = []
    def response(profile, request):
        url = str(request.url); calls.append((profile, url))
        if profile != 'safari':
            return httpx.Response(403, headers={'cf-mitigated': 'challenge'})
        if url.endswith('/private'):
            return httpx.Response(302, headers={'location': 'http://private.example/secret'})
        if url.endswith('/article'):
            return httpx.Response(308, headers={'location': '/article/'})
        return httpx.Response(200, headers={'content-type': 'text/html'}, content=ARTICLE)
    monkeypatch.setattr(capture, 'make_client', lambda: httpx.AsyncClient(transport=httpx.MockTransport(lambda r: response('httpx', r))))
    monkeypatch.setattr(capture, 'browser_client', lambda p: httpx.AsyncClient(transport=httpx.MockTransport(lambda r: response(p, r))))
    result = c.post('/api/library/capture', json={'url': 'https://public.example/article'})
    assert result.status_code == 200, result.text
    assert result.json()['source']['final_url'] == 'https://public.example/article/'
    assert calls[:4] == [('httpx', 'https://public.example/article'), ('chrome', 'https://public.example/article'),
                         ('safari', 'https://public.example/article'), ('safari', 'https://public.example/article/')]
    result = c.post('/api/library/capture', json={'url': 'https://public.example/private'})
    assert result.status_code == 422 and '公开网站' in result.json()['detail']
    assert not any('private.example' in u for _, u in calls)
    async def oversized():
        async with capture.make_client() as client:
            await capture.fetch(client, 'https://public.example/large', 10)
    with pytest.raises(capture.HTTPException) as error:
        asyncio.run(oversized())
    assert error.value.status_code == 413


def test_capture_retries_transient_failures_and_remembers_failed_pick(environment, monkeypatch):
    import httpx
    from classroom import capture
    c, *_ = environment
    url = 'https://public.example/post'
    pages = {url: (403, 'text/html', b'challenge', {'cf-mitigated': 'challenge'})}
    capture_site(monkeypatch, pages)
    api.store.execute("INSERT INTO discover_items(id,url,title,status,picked,found) VALUES(?,?,?,?,?,?)",
                      ('retry-pick', url, 'A useful article', 'picked', time.time(), time.time()))
    result = c.post('/api/library/capture', json={'url': url})
    assert result.status_code == 422 and '浏览器验证' in result.json()['detail']
    pick = next(p for p in c.get('/api/discover').json()['picks'] if p['id'] == 'retry-pick')
    assert pick['capture_error'] == result.json()['detail'] and not pick['captured'] and pick['status'] == 'picked'
    pages[url] = (200, 'text/html', ARTICLE)
    assert c.post('/api/library/capture', json={'url': url}).status_code == 200
    pick = next(p for p in c.get('/api/discover').json()['picks'] if p['id'] == 'retry-pick')
    assert pick['captured'] and not pick['capture_error']
    attempts = []
    def transient(request):
        attempts.append(request.url)
        if len(attempts) == 1:
            return httpx.Response(429, headers={'retry-after': '0'})
        if len(attempts) == 2:
            return httpx.Response(503, headers={'retry-after': '0'})
        return httpx.Response(200, content=b'ok')
    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(transient)) as client:
            return await capture.fetch(client, url, 100)
    assert asyncio.run(check())[2] == b'ok' and len(attempts) == 3
    attempts.clear()
    def limited(request):
        attempts.append(request.url)
        return httpx.Response(429, headers={'retry-after': '120'})
    async def deferred():
        async with httpx.AsyncClient(transport=httpx.MockTransport(limited)) as client:
            await capture.fetch(client, url, 100)
    with pytest.raises(capture.FetchError) as error:
        asyncio.run(deferred())
    assert error.value.temporary and len(attempts) == 1


def test_discover_temporary_fetch_failure_waits_for_retry(environment, monkeypatch):
    c, *_ = environment
    api.store.execute('DELETE FROM discover_items')
    url = 'https://public.example/retry'
    pages = {url: (429, 'text/html', b'limited', {'retry-after': '120'})}
    seen = capture_site(monkeypatch, pages)
    api.store.execute('INSERT INTO discover_items(id,url,title,found) VALUES(?,?,?,?)', ('retry-new', url, 'Research', time.time()))
    asyncio.run(api.discover_runtime.run(read=False, choose=True))
    row = api.store.one("SELECT * FROM discover_items WHERE id='retry-new'")
    assert row['status'] == 'new'
    data = json.loads(row['data'])
    assert '429' in data['lookup_error'] and data['retry_at'] > time.time()
    before = len(seen)
    asyncio.run(api.discover_runtime.run(read=False, choose=True))
    assert len(seen) == before, 'backoff must prevent another immediate request'
    pages[url] = (200, 'text/html', ARTICLE)
    data['retry_at'] = 0
    api.store.execute("UPDATE discover_items SET data=? WHERE id='retry-new'", (json.dumps(data),))
    asyncio.run(api.discover_runtime.run(read=False, choose=True))
    data = json.loads(api.store.one("SELECT data FROM discover_items WHERE id='retry-new'")['data'])
    assert 'lookup_error' not in data and 'retry_at' not in data and 'summary' in data


def test_discover_infrastructure_paths_exclude_navigation_and_private_downloads():
    from classroom.discover import listing_links
    from classroom.capture import page_meta as research_meta
    base = 'https://www.micron.com/markets-industries/data-center-servers/data-center-storage-insights-page-1'
    blog = '/about/blog/storage/ai/ssd-inference-measurements'
    paper = '/content/dam/micron/global/public/storage/ssd-tech-brief.pdf'
    links = listing_links(''.join(f'<a href="{u}">Technical report</a>' for u in [
        '/about', '/about/blog', '/products/storage/ssds/client', blog, paper,
        paper.replace('/public/', '/secure/'), 'https://evil.example/about/blog/storage/ai/ssd-measurements',
        '/content/dam/micron/global/public/storage/product-datasheet.pdf']), base)
    assert [x['url'] for x in links] == ['https://www.micron.com' + blog, 'https://www.micron.com' + paper]
    meta = research_meta('<title>SSD research | SNIA | Experts on Data</title>'
                         '<div class="session-body-content"><p>We measured SSD I/O.</p><p>Controlled KV cache experiments.</p></div>'
                         '<div class="speaker-info">First author, Micron</div>'
                         '<h3>Related sessions</h3><div class="session-body-content">Unrelated results.</div>'
                         '<div class="speaker-info">Another author, Another vendor</div>',
                         'https://www.snia.org/sniadeveloper/session/19737')
    assert meta['description'] == 'We measured SSD I/O. Controlled KV cache experiments.'
    assert meta['author'] == 'First author, Micron' and meta['title'] == 'SSD research'
    assert meta['content_kind'] == '会议报告摘要' and meta['date'] == ''


def test_discover_snia_collects_backlog_and_scores_abstract(environment, monkeypatch):
    from classroom import discover
    c, _, _, fake_spark = environment
    for table in ('discover_items', 'discover_followed', 'discover_sources'):
        api.store.execute('DELETE FROM ' + table)
    base = 'https://www.snia.org/sniadeveloper/sessions-2026'
    target = 'https://www.snia.org/sniadeveloper/session/19737'
    def card(ident, title, track='AI - KV Cache'):
        return (f'<div class="views-view-responsive-grid__item-inner"><div class="cust_track">{track}</div>'
                f'<p>Wed Sep 30 | 10:35am</p><a href="/sniadeveloper/session/{ident}">{title}</a></div>')
    listing = '<title>SNIA sessions</title>' + ''.join(card(i, f'Inference study {i}') for i in range(7))
    listing += card(19737, 'Empirical analysis of SSD KV cache') + card(999, 'Lunch', 'Lunch')
    pages = {base: (200, 'text/html', listing.encode())}
    for ident in [*range(7), 19737]:
        pages[f'https://www.snia.org/sniadeveloper/session/{ident}'] = (200, 'text/html', (
            f'<title>Inference study {ident} | SNIA</title><div class="session-body-content">'
            + ('Background. ' * 60) + 'Micron measured NVMe SSD behavior in controlled KV cache experiments.</div>'
            '<div class="speaker-info">Researcher, Micron</div>').encode())
    capture_site(monkeypatch, pages)
    # A small batch proves unread sessions survive first collection and are fetched next time.
    monkeypatch.setattr(discover, 'PER_SOURCE', 7)
    calls = []
    async def score(system, context):
        calls.extend(context['candidates'])
        return json.dumps({'items': [{'id': x['id'], 'score': 9, 'reason': '报告摘要：SSD 的 KV 缓存实测'} for x in context['candidates']]})
    monkeypatch.setattr(fake_spark, 'analyze', score)
    assert c.post('/api/discover/sources', json={'url': base}).status_code == 200
    asyncio.run(api.discover_runtime.run(read=True, choose=False))
    assert not api.store.one('SELECT id FROM discover_items WHERE url=?', (target,))
    asyncio.run(api.discover_runtime.run(read=True, choose=True))
    row = api.store.one('SELECT * FROM discover_items WHERE url=?', (target,))
    assert row and row['status'] in ('scored', 'picked') and row['score'] == 9
    assert len(calls) == 8 and all(x['content_kind'] == '会议报告摘要' for x in calls)
    assert all(x['date'] == '2026-09-30' for x in calls)
    assert all('Micron measured NVMe SSD' in x['summary'] for x in calls), 'Do not truncate before the evidence'
    assert not api.store.one("SELECT id FROM discover_items WHERE url LIKE '%/999'")
    before = len(api.store.rows('SELECT id FROM discover_items'))
    asyncio.run(api.discover_runtime.run(read=True, choose=False))
    assert len(api.store.rows('SELECT id FROM discover_items')) == before
    assert all(p['content_kind'] == '会议报告摘要' for p in c.get('/api/discover').json()['picks'])
    api.store.execute("UPDATE discover_items SET status='scored', picked=NULL WHERE id=?", (row['id'],))
    promoted = c.post('/api/discover/items/' + row['id'], json={'status': 'picked'}).json()
    assert promoted['status'] == 'picked' and promoted['picked'] > 0


def test_capture_snia_excludes_related_reports():
    from classroom import capture
    url = 'https://www.snia.org/sniadeveloper/session/19737'
    own = ('<p>Measured SSD performance and KV cache behavior under controlled workloads. We varied cache capacity and measured request latency across repeated experiments.</p>'
           '<p>The evaluation compares sequential transfers with scattered reads. Larger objects reduced host processing overhead, while small random reads increased command counts.</p>'
           '<p>Our measurements cover several concurrency levels and report both median and tail latency. These observations depend on the tested workload and do not imply identical results on other systems.</p>')
    page = ('<title>SSD offload measurements | SNIA</title><div class="session-body-content">' + own + '</div>'
            '<div class="speaker-info">Rohan Mehta, Micron</div><h3>Related sessions</h3>'
            '<div class="session-body-content"><p>UNRELATED_OTHER_VENDOR_RESULTS</p></div>'
            '<div class="speaker-info">UNRELATED_AUTHOR</div>')
    body, links = capture.article_body(page, url)
    assert 'UNRELATED' not in body and 'Measured SSD performance' in body and '会议报告摘要' in body
    meta = capture.page_meta(page, url)
    assert meta['author'] == 'Rohan Mehta, Micron' and meta['content_kind'] == '会议报告摘要'
    with fitz.open(stream=capture.layout(meta, url, body, {}), filetype='pdf') as doc:
        assert 'UNRELATED' not in ''.join(p.get_text() for p in doc)
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        capture.article_body('<title>Session</title><p>UNRELATED_OTHER_VENDOR_RESULTS</p>', url)
    assert '未能读取' in str(exc.value)


def test_domain_search_queries_and_result_parser():
    from classroom import discovery_search as search
    queries = search.queries_from({'queries': [None, {'query': ' site:example.org research '},
        {'query': 'https://invented.example/paper'}, {'query': ' SSD  KV cache '}, {'query': 'ssd kv CACHE'},
        *[{'query': f'field {i}'} for i in range(10)]]})
    assert len(queries) == 6 and queries[0]['query'] == 'SSD KV cache'
    page = '''<div class="result__body"><a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fnewlab.example%2Fpaper">New research</a>
    <a class="result__snippet">An unverified search snippet.</a></div>
    <a class="result__a" href="https://newlab.example/paper#top">Duplicate</a>
    <a class="result__a" href="javascript:alert(1)">Bad address</a>'''
    entries = search.parse_results(page, 'https://html.duckduckgo.com/html/')
    assert entries == [{'url': 'https://newlab.example/paper', 'title': 'New research', 'search_snippet': 'An unverified search snippet.'}]
    assert search.parse_results('<div class="no-results">No results</div>', 'https://html.duckduckgo.com/') == []
    with pytest.raises(search.SearchError):
        search.parse_results('<h1>Verify you are human</h1>', 'https://html.duckduckgo.com/')


def test_discover_searches_domains_without_followed_sources(environment, monkeypatch):
    from urllib.parse import urlencode
    from classroom import discovery_search as search
    c, _, _, spark = environment
    monkeypatch.setenv('DISCOVER_WEB_SEARCH', '1')
    for table in ('discover_items', 'discover_followed', 'discover_sources', 'library_sources'):
        api.store.execute('DELETE FROM ' + table)
    # Real parsing/fetching pipeline, with local mock websites and no followed sources.
    query = 'recent SSD cache research'
    url = 'https://newlab.example/paper'
    search_url = 'https://html.duckduckgo.com/html/?' + urlencode({'q': query, 'df': 'm'})
    pages = {search_url: (200, 'text/html', (f'<div class="result__body"><a class="result__a" href="{url}">New research</a>'
        '<a class="result__snippet">UNVERIFIED_SEARCH_CLAIM</a></div>'
        '<a class="result__a" href="https://private.example/secret">Private</a>').encode()),
        url: (200, 'text/html', ARTICLE)}
    seen = capture_site(monkeypatch, pages, addresses={'private.example': '10.0.0.1'})
    calls = []
    async def local_qwen(system, context):
        calls.append(context)
        if 'candidates' not in context:
            assert context['interests'] and context['today'] and context['since']
            return json.dumps({'queries': [{'query': query, 'topic': 'SSD 推理'}]})
        assert len(context['candidates']) == 1
        candidate = context['candidates'][0]
        assert candidate['evidence_kind'] == '网页正文节选'
        assert 'UNVERIFIED_SEARCH_CLAIM' not in json.dumps(candidate)
        assert '机器人' in candidate['evidence_excerpt']
        return json.dumps({'items': [{'id': candidate['id'], 'score': 9, 'reason': '正文讨论自动化的成本与障碍'}]})
    monkeypatch.setattr(spark, 'analyze_discovery', local_qwen)
    asyncio.run(api.discover_runtime.run(read=True, choose=True))
    view = c.get('/api/discover').json()
    assert not view['error'] and view['sources'] == [] and len(calls) == 2
    assert len(view['picks']) == 1 and view['picks'][0]['url'] == url
    assert view['picks'][0]['via'] == {'kind': 'search', 'name': 'SSD 推理', 'query': query}
    report = view['web_search']
    assert report['enabled'] and report['finished'] and report['errors'] == []
    assert report['queries'][0]['results'] == 2 and report['queries'][0]['added'] == 2
    assert url in seen and not any('private.example' in x for x in seen)
    # A later blocked search is visible; previous recommendations survive unchanged.
    pages[search_url] = (200, 'text/html', b'<h1>Verify you are human</h1>')
    asyncio.run(api.discover_runtime.run(read=True, choose=True))
    after = c.get('/api/discover').json()
    assert after['web_search']['errors'] and after['web_search']['queries'][0]['error']
    assert [p['id'] for p in after['picks']] == [p['id'] for p in view['picks']]
    # An unavailable local Qwen does not silently pretend the old source list is a full web search.
    async def unavailable(*args, **kwargs):
        raise ProviderError('offline')
    monkeypatch.setattr(spark, 'analyze_discovery', unavailable)
    asyncio.run(api.discover_runtime.run(read=True, choose=True))
    after = c.get('/api/discover').json()
    assert 'Qwen' in after['web_search']['errors'][0] and after['web_search']['finished']
    assert [p['id'] for p in after['picks']] == [p['id'] for p in view['picks']]


def test_discovery_provider_uses_local_qwen_without_cloud_fallback(monkeypatch):
    from classroom.providers import Spark
    spark = Spark()
    calls = []
    async def qwen(system, context, **kwargs):
        calls.append(kwargs)
        raise ProviderError('local unavailable')
    async def cloud(*args, **kwargs):
        pytest.fail('Discovery must not silently use a cloud model')
    monkeypatch.setattr(spark, '_analyze_qwen', qwen)
    monkeypatch.setattr(spark, '_analyze_glm', cloud)
    with pytest.raises(ProviderError, match='local unavailable'):
        asyncio.run(spark.analyze_discovery('plan', {'interests': 'SSD'}))
    assert calls == [{'json_output': True, 'max_tokens': 6000}]


def test_domain_search_reads_paper_pdf_and_excludes_listing_pages(environment, monkeypatch):
    from classroom import discovery_search as search
    c, _, _, spark = environment
    monkeypatch.setenv('DISCOVER_WEB_SEARCH', '1')
    for table in ('discover_items', 'discover_followed', 'discover_sources', 'library_sources'):
        api.store.execute('DELETE FROM ' + table)
    url = 'https://arxiv.org/pdf/2609.12345'
    async def results(*args):
        return [{'url': url, 'title': 'Cache measurements'},
                {'url': 'https://newlab.example/blog/tag/inference/', 'title': 'Tag: Inference'}]
    monkeypatch.setattr(search, 'search', results)
    with fitz.open() as pdf:
        pdf.new_page().insert_text((50, 60), 'Measured cache latency. Page one.')
        pdf.new_page().insert_text((50, 60), 'Experimental comparisons. Page two.')
        body = pdf.tobytes()
    seen = capture_site(monkeypatch, {url: (200, 'application/pdf', body)})
    async def local_qwen(system, context):
        if 'candidates' not in context:
            return json.dumps({'queries': [{'query': 'cache experiments'}]})
        assert len(context['candidates']) == 1
        candidate = context['candidates'][0]
        assert candidate['evidence_kind'] == 'PDF正文节选'
        assert 'Page two' in candidate['evidence_excerpt']
        return json.dumps({'items': [{'id': candidate['id'], 'score': 8, 'reason': 'PDF正文节选包含缓存测量'}]})
    monkeypatch.setattr(spark, 'analyze_discovery', local_qwen)
    asyncio.run(api.discover_runtime.run(read=True, choose=True))
    assert seen == [url], 'Search papers should fetch the PDF, not its abstract page'
    view = c.get('/api/discover').json()
    assert not view['error'] and len(view['picks']) == 1
    assert view['web_search']['found'] == 1
    assert not api.store.one("SELECT id FROM discover_items WHERE title='Tag: Inference'")


def test_translation_math_protection():
    from classroom.translation import protect, restore
    text = r'The equation $x^2+y^2=1$ follows from (2.3) and [12].' + '\n' + r'\[\int_0^1 f(x) dx = 2\]' + '\n' + 'x + y = 7'
    masked, saved = protect(text)
    assert len(saved) == 5 and '$x^2' not in masked and 'x + y' not in masked
    assert restore(masked, saved) == text
    with pytest.raises(ProviderError, match='公式或编号'):
        restore(masked.replace(next(iter(saved)), ''), saved)
    with pytest.raises(ProviderError):
        restore(masked + next(iter(saved)), saved)


def test_translation_cache_selection_and_editions(environment, monkeypatch):
    c, doc_id, _, spark = environment
    calls = []
    async def translate(system, context):
        calls.append(context)
        return json.dumps({'blocks': [{'id': b['id'], 'translation': '中文：'+b['text']} for b in context['blocks']], 'terms': []})
    monkeypatch.setattr(spark, 'translate', translate, raising=False)
    url = '/api/documents/' + doc_id
    before = api.store.one('SELECT count(*) n FROM ask_log')['n']
    source = c.get(url+'/translation-source').json()
    assert source['lines'] and source['blocks'][0]['rect']['w'] > 0
    request = {'page':1}
    first = c.post(url+'/translate', json=request)
    assert first.status_code == 200, first.text
    assert not first.json()['cached'] and first.json()['blocks'][0]['source'].startswith('Limits')
    second = c.post(url+'/translate', json=request).json()
    assert second['cached'] and len(calls) == 1
    # Same page, a different selection cannot use the page translation.
    selected = c.post(url+'/translate', json={'page':1,'text':'Limits and continuity.', 'rect':{'x':0,'y':0,'w':.5,'h':.5}})
    assert selected.status_code == 200 and selected.json()['selection'] and len(calls) == 2
    assert selected.json()['blocks'][0]['source'] == 'Limits and continuity.'
    assert c.post(url+'/translate',json={'page':1,'text':'Invented source'}).status_code == 422
    assert c.post(url+'/translate',json={'page':1,'rect':{'x':-1,'y':0,'w':1,'h':1}}).status_code == 422
    # Retypeset content must have its own cache; replacing that PDF invalidates the cache.
    path = api.store.root/'documents'/f'{doc_id}.retypeset.pdf'
    def edition(text):
        with fitz.open() as pdf:
            pdf.new_page().insert_text((50,60),text)
            pdf.save(path)
    try:
        edition('New edition text.')
        rt = c.post(url+'/translate',json={'page':1,'variant':'retypeset'}).json()
        assert rt['blocks'][0]['source'] == 'New edition text.' and len(calls) == 3
        path.unlink(); edition('Replacement edition content is different.')
        rt = c.post(url+'/translate',json={'page':1,'variant':'retypeset'}).json()
        assert not rt['cached'] and len(calls) == 4
        assert c.post(url+'/translate',json={'page':2,'variant':'retypeset'}).status_code == 422
    finally:
        path.unlink(missing_ok=True)
    assert api.store.one('SELECT count(*) n FROM ask_log')['n'] == before



def test_translation_selected_ligatures_preserve_math_meaning(environment, monkeypatch):
    c, _, _, spark = environment
    with fitz.open() as pdf:
        pdf.new_page().insert_text((50, 60), 'The office coefficient uses x², not a plain digit.')
        doc = c.post('/api/documents', files={'file': ('ligatures.pdf', pdf.tobytes(), 'application/pdf')}).json()['id']
    async def translate(system, context):
        return json.dumps({'blocks': [{'id': b['id'], 'translation': b['text']} for b in context['blocks']]})
    monkeypatch.setattr(spark, 'translate', translate, raising=False)
    url = '/api/documents/' + doc + '/translate'
    assert c.post(url, json={'page': 1, 'text': 'ofﬁce coefﬁcient'}).status_code == 200
    assert c.post(url, json={'page': 1, 'text': 'uses x2'}).status_code == 422

def test_translation_failure_is_not_cached_and_scans_are_explicit(environment, monkeypatch):
    c, doc_id, _, spark = environment
    async def bad(*args):
        return '{"blocks":[]}'
    monkeypatch.setattr(spark, 'translate', bad, raising=False)
    url = '/api/documents/'+doc_id+'/translate'
    response = c.post(url,json={'page':1})
    assert response.status_code == 502
    assert not api.store.one('SELECT id FROM translation_cache WHERE doc_id=?',(doc_id,))
    with fitz.open() as pdf:
        pdf.new_page()
        scan=c.post('/api/documents', files={'file':('scan.pdf',pdf.tobytes(),'application/pdf')}).json()['id']
    res = c.post('/api/documents/'+scan+'/translate',json={'page':1})
    assert res.status_code == 422 and '识别整理' in res.json()['detail']
    assert not api.store.one('SELECT id FROM translation_cache WHERE doc_id=?',(scan,))


def test_translation_duplicate_requests_share_result(environment, monkeypatch):
    import concurrent.futures
    c, doc_id, _, spark = environment
    calls = []
    async def translate(system, context):
        calls.append(context)
        await asyncio.sleep(.15)
        return json.dumps({'blocks':[{'id':b['id'],'translation':b['text']} for b in context['blocks']]})
    monkeypatch.setattr(spark, 'translate', translate, raising=False)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: c.post('/api/documents/'+doc_id+'/translate', json={'page':1}), range(2)))
    assert all(r.status_code == 200 for r in results)
    assert len(calls) == 1 and sorted(r.json()['cached'] for r in results) == [False,True]


def test_translation_reuses_existing_ocr_without_calling_mathpix(environment, monkeypatch):
    c, _, _, spark = environment
    with fitz.open() as pdf:
        pdf.new_page()
        ident=c.post('/api/documents', files={'file':('ocr-scan.pdf',pdf.tobytes(),'application/pdf')}).json()['id']
    pages=[{'page':1,'text':r'The formula $x^2+y^2=1$ is preserved.','ocr':True,
            'ocr_lines':[{'x':.1,'y':.2,'w':.7,'h':.1,'text':'Recognized sentence from original scan.'}]}]
    api.store.execute('UPDATE documents SET pages=? WHERE id=?',(json.dumps(pages),ident))
    async def translate(system,context):
        return json.dumps({'blocks':[{'id':b['id'],'translation':b['text']} for b in context['blocks']]})
    monkeypatch.setattr(spark,'translate',translate,raising=False)
    endpoint='/api/documents/'+ident
    source=c.get(endpoint+'/translation-source').json()
    assert source['lines'][0]['text']=='Recognized sentence from original scan.' and source['warnings']
    whole=c.post(endpoint+'/translate',json={'page':1}).json()
    assert '$x^2+y^2=1$' in whole['blocks'][0]['translation']
    region=c.post(endpoint+'/translate',json={'page':1,'rect':{'x':0,'y':.15,'w':1,'h':.3}}).json()
    assert region['blocks'][0]['source']=='Recognized sentence from original scan.'
    assert region['warnings']


def test_translation_rejoins_physical_lines_but_keeps_paragraphs_and_headings():
    from classroom.translation import paragraphs
    def block(text,y,font=12,x=.1):
        return {'source':text,'rect':{'x':x,'y':y,'w':.7,'h':.02},'_font':font,'_line_height':.02}
    result=paragraphs([block('Heading',.08,font=18),block('First physical line',.13),block('continues the paragraph.',.152),
                       block('New paragraph.',.19),block('1. First list item',.212),block('2. Second list item',.234),
                       block('Separate column',.1,x=.55)])
    assert len(result)==6
    assert result[1]['source']=='First physical line\ncontinues the paragraph.'
    assert result[1]['rect']['h'] > .04
    assert not any('_font' in b for b in result)
    title=[block(text,y,font=20)|{'_group':1,'_line_height':.04} for text,y in [('A long academic title',.08),('continues on a second line',.114),('and on a third line',.148)]]
    for line in title:line['rect']['h']=.04
    assert len(paragraphs(title))==1, 'Preserve wrapped headings within a native PDF text block'


def translation_task_wait(c, ident, wanted=('completed','failed','cancelled')):
    for _ in range(200):
        row=c.get('/api/translation-tasks/'+ident).json()
        if row['status'] in wanted:return row
        time.sleep(.025)
    raise AssertionError(row)


def test_translation_progress_failure_retry_and_restart(environment,monkeypatch):
    c,_,_,spark=environment
    with fitz.open() as pdf:
        p=pdf.new_page()
        for y,text in [(60,'First paragraph: inference uses a cache.'),(130,'Second paragraph: offload to persistent storage.'),(200,'Third paragraph: measured latency.')]:p.insert_text((50,y),text)
        doc=c.post('/api/documents',files={'file':('progress.pdf',pdf.tobytes(),'application/pdf')}).json()['id']
    calls=[];fail=True
    async def translate(system,context):
        b=context['blocks'][0];calls.append(b['id']);await asyncio.sleep(.15)
        if fail and b['id']=='b2':raise ProviderError('temporary provider outage')
        return json.dumps({'blocks':[{'id':b['id'],'translation':b['text']}]})
    monkeypatch.setattr(spark,'translate',translate,raising=False)
    url='/api/documents/'+doc+'/translation-tasks'
    task=c.post(url,json={'page':1}).json()['id']
    assert c.post(url,json={'page':1}).json()['id']==task
    partial=None
    for _ in range(80):
        row=c.get('/api/translation-tasks/'+task).json()
        if row['status']=='running' and (row['result'] or {}).get('completed')==1:partial=row;break
        time.sleep(.015)
    assert partial and partial['result']['total']==3
    failed=translation_task_wait(c,task)
    assert failed['status']=='failed' and failed['result']['completed']==2 and failed['result']['errors'][0]['id']=='b2'
    fail=False
    c.post('/api/translation-tasks/'+task+'/retry')
    result=translation_task_wait(c,task)
    assert result['status']=='completed' and calls==['b1','b2','b3','b2']
    assert [b['id'] for b in result['result']['blocks']]==['b1','b2','b3']
    # Restart recovery finds persisted tasks even when no browser is connected.
    api.store.execute("UPDATE translation_tasks SET status='running' WHERE id=?",(task,))
    async def restart():
        await api.translation_runtime.stop();api.translation_runtime.start()
    c.portal.call(restart)
    assert translation_task_wait(c,task)['status']=='completed'
    assert len(calls)==4


def test_translation_cancel_keeps_completed_chunks(environment,monkeypatch):
    c,_,_,spark=environment
    with fitz.open() as pdf:
        p=pdf.new_page();p.insert_text((50,60),'First independent paragraph.');p.insert_text((50,160),'Second independent paragraph.')
        doc=c.post('/api/documents',files={'file':('cancel.pdf',pdf.tobytes(),'application/pdf')}).json()['id']
    calls=[];slow=True
    async def translate(system,context):
        b=context['blocks'][0];calls.append(b['id'])
        if b['id']=='b2' and slow:await asyncio.sleep(30)
        return json.dumps({'blocks':[{'id':b['id'],'translation':b['text']}]})
    monkeypatch.setattr(spark,'translate',translate,raising=False)
    task=c.post('/api/documents/'+doc+'/translation-tasks',json={'page':1}).json()['id']
    for _ in range(100):
        if len(calls)==2:break
        time.sleep(.01)
    cancelled=c.post('/api/translation-tasks/'+task+'/cancel').json()
    assert cancelled['status']=='cancelled' and cancelled['result']['completed']==1
    slow=False;c.post('/api/translation-tasks/'+task+'/retry')
    assert translation_task_wait(c,task)['status']=='completed' and calls==['b1','b2','b2']


def test_translation_academic_layout_table_footnote_and_context(environment):
    c,*_=environment
    with fitz.open() as pdf:
        p=pdf.new_page(width=600,height=800)
        p.insert_text((45,50),'A study of inference and persistent storage',fontsize=20)
        # Deliberately write interleaved rows; reading must visit the entire left column first.
        for x,y,label in [(45,120,'Left first'),(320,120,'Right first'),(45,200,'Left second'),(320,200,'Right second')]:
            p.insert_text((x,y),label+' paragraph contains measured data.',fontsize=10)
        p.insert_text((45,745),'1. Footnote explains experimental assumptions.',fontsize=7)
        for x in [45,175,300]:p.draw_line((x,400),(x,490))
        for y in [400,430,460,490]:p.draw_line((45,y),(300,y))
        for x,y,t in [(50,420,'Method'),(180,420,'Latency'),(50,450,'Baseline'),(180,450,'12.5'),(50,480,'Offload'),(180,480,'9.2')]:p.insert_text((x,y),t,fontsize=10)
        pdf.new_page().insert_text((50,60),'The next page continues the experimental discussion.')
        doc=c.post('/api/documents',files={'file':('academic.pdf',pdf.tobytes(),'application/pdf')}).json()['id']
    r=c.get('/api/documents/'+doc+'/translation-source').json();blocks=r['blocks']
    ordered=[b['source'].split(' paragraph')[0] for b in blocks if 'paragraph' in b['source']]
    assert ordered==['Left first','Left second','Right first','Right second']
    assert blocks[-1]['kind']=='footnote'
    table=next(b for b in blocks if b['kind']=='table')
    assert '| Baseline | 12.5 |' in table['source'] and '| Offload | 9.2 |' in table['source']
    assert sum('Baseline' in b['source'] for b in blocks)==1
    assert r['adjacent_context'][0]['page']==2 and 'continues' in r['adjacent_context'][0]['text']
    from classroom.translation import protect,restore
    masked,saved=protect(table['source'],True)
    assert '12.5' not in masked and restore(masked,saved)==table['source']
    with pytest.raises(ProviderError):restore(masked.replace(next(iter(saved)),''),saved)


def test_translation_questions_use_verified_original_and_inherit(environment,monkeypatch):
    c,doc,_,spark=environment
    async def translate(system,context):
        b=context['blocks'][0];return json.dumps({'blocks':[{'id':b['id'],'translation':'极限与连续。路径无关。'}]})
    monkeypatch.setattr(spark,'translate',translate,raising=False)
    ref=c.post('/api/documents/'+doc+'/translate',json={'page':1}).json()['blocks'][0]['translation_ref']
    contexts=[]
    async def answer(system,context):
        contexts.append(context)
        return json.dumps({'answer':'原文说明极限与路径无关。','cites':[{'source_id':'selection','quote':'Limits and continuity.'}]})
    monkeypatch.setattr(api.memory_runtime.spark,'analyze',answer)
    body={'doc_id':doc,'page':1,'question':'为什么这样翻译？','translation_ref':ref,'translated_selection':'路径无关'}
    r=c.post('/api/memory/ask',json=body)
    assert r.status_code==200,r.text
    result=r.json();context=contexts[-1]
    assert context['translation_view']['selected_text']=='路径无关'
    assert context['sources'][0]['text'].startswith('Limits') and context['sources'][0]['id']=='selection'
    assert result['cites'][0]['verified'] and result['grounding']['rect']==context['sources'][0]['rect']
    follow=c.post('/api/memory/ask',json={'doc_id':doc,'page':1,'question':'继续解释术语','parent_ask_id':result['id'],'inherit_selection':True})
    assert follow.status_code==200 and contexts[-1]['translation_view']['text']=='极限与连续。路径无关。'
    for extra in [{'page':2},{'rt_page':1},{'translation_ref':'forged'},{'translated_selection':'invented text'}]:
        assert c.post('/api/memory/ask',json=body|extra).status_code==422
    # Replacing the original file invalidates the persisted reference.
    path=Path(api.store.document(doc)['path']);stat=path.stat();os.utime(path,ns=(stat.st_atime_ns,stat.st_mtime_ns+1000))
    assert c.post('/api/memory/ask',json=body).status_code==409


def test_discovery_materials_verify_group_cache_and_capture(environment,monkeypatch):
    from classroom import capture,discovery_materials
    c,*_=environment
    with fitz.open() as pdf:
        pdf.new_page().insert_text((50,60),'Empirical analysis of KV cache offload. Complete presentation.')
        content=pdf.tobytes()
    root='https://research.example/report';urls=[]
    async def fetch(client,url,*args,**kwargs):
        urls.append(url)
        if url==root:
            return url,'text/html',b'<html><head><title>Report</title><meta name="citation_pdf_url" content="/paper.pdf"></head><body><a href="/paper.pdf">Paper PDF</a><a href="/slides.pdf">Slides</a><a href="/missing.pdf">Supplement</a></body></html>',{}
        if url.endswith('/missing.pdf'):raise capture.FetchError('temporary',True)
        return url,'application/pdf',content,{}
    monkeypatch.setattr(capture,'fetch',fetch)
    ident='materials-regression'
    api.store.execute('INSERT OR REPLACE INTO discover_items(id,url,title,found,status,picked) VALUES(?,?,?,?,?,?)',(ident,root,'Empirical Analysis of KV Cache Offload for Scalable Inference',time.time(),'picked',time.time()))
    res=c.post('/api/discover/items/'+ident+'/materials')
    assert res.status_code==200,res.text
    result=res.json();assert result['status']=='available' and len(result['files'])==1 and result['errors']
    asset=result['files'][0];assert asset['pages']==1 and asset['via']==root
    assert c.get(asset['download']).content==content
    assert c.get('/api/discover/materials/not-a-file.pdf').status_code==404
    pick=next(p for p in c.get('/api/discover').json()['picks'] if p['id']==ident)
    assert pick['materials']['files'][0]['id']==asset['id']
    requests=len(urls)
    saved=c.post(f'/api/discover/items/{ident}/materials/{asset["id"]}/capture')
    assert saved.status_code==200,saved.text
    assert saved.json()['source']['parent_url']==root and len(urls)==requests
    async def unavailable(*args,**kwargs):raise RuntimeError('offline')
    monkeypatch.setattr(capture,'fetch',unavailable)
    retried=c.post('/api/discover/items/'+ident+'/materials').json()
    assert retried['status']=='available' and retried['files'][0]['id']==asset['id'] and retried['errors']


def test_discovery_materials_search_requires_matching_title_and_valid_file(environment,monkeypatch):
    from classroom import capture,discovery_materials,discovery_search
    c,*_=environment
    monkeypatch.setattr(discovery_search,'enabled',lambda:True)
    title='Empirical Analysis of KV Cache Offload for Scalable AI Inference Architectures'
    calls=[]
    async def search(client,query,recent=True):
        assert recent is False
        return [{'url':'https://other.example/product.pdf','title':'New ultra fast SSD product'},
                {'url':'https://author.example/report','title':title+' author version'}]
    async def fetch(client,url,*args,**kwargs):
        calls.append(url)
        if 'author' in url:
            return url,'text/html',b'<a href="https://files.example/talk.pdf">Presentation PDF</a>',{}
        if 'files' in url:
            return url,'application/pdf',b'<html>Login required, not a PDF</html>',{}
        return url,'text/html',b'<html><title>Conference report</title><p>Abstract only.</p></html>',{}
    monkeypatch.setattr(discovery_search,'search',search);monkeypatch.setattr(capture,'fetch',fetch)
    result=asyncio.run(discovery_materials.resolve(None,'https://source.example/report',title,api.store.root/'test-assets',abstract=True))
    assert not result['files'] and result['status']=='abstract_only'
    assert 'https://author.example/report' in calls and 'https://files.example/talk.pdf' in calls
    assert not any('other.example' in u for u in calls)
    with pytest.raises(ValueError):discovery_materials.verify(b'not a PDF',api.store.root/'test-assets',{'label':'test','via':'source'},'https://x.example/file.pdf')


def test_harness_regression_selected_ode_is_answered_not_clarified(environment,monkeypatch):
    """User incident: a clearly selected pair of ODEs incorrectly asked for another selection."""
    c,_,*_=environment
    with fitz.open() as pdf:
        p=pdf.new_page(width=600,height=800)
        for y,text in [(100,'Ordinary differential equations. Exercise 1.'),(150,"(a) x'' + 3x' - 28x = 0."),(185,"(b) 9x'' - 12x' + 4x = 0."),(280,'Exercise 2. Unrelated initial value problems.')]:p.insert_text((50,y),text)
        doc=c.post('/api/documents',files={'file':('selected-ode-regression.pdf',pdf.tobytes(),'application/pdf')}).json()['id']
    contexts=[]
    async def answer(system,context):
        contexts.append(context)
        return json.dumps({'answer':'第一题特征根为4与-7，第二题为2/3重根。','cites':[{'source_id':'selection','quote':"9x'' - 12x' + 4x = 0."}]})
    monkeypatch.setattr(api.memory_runtime.spark,'analyze',answer)
    rect={'x':.05,'y':.16,'w':.85,'h':.1}
    result=c.post('/api/memory/ask',json={'doc_id':doc,'page':1,'rect':rect,'question':'给我讲一下这两道题'}).json()
    assert result['routing'].get('actual_model')!='clarification' and contexts
    assert "9x'' - 12x' + 4x = 0." in result['grounding']['selected_text']
    assert 'Exercise 2' not in result['grounding']['selected_text']
    assert result['cites'][0]['verified'] and result['cites'][0]['rect']==rect
    parent=result['id']
    follow=c.post('/api/memory/ask',json={'doc_id':doc,'page':1,'parent_ask_id':parent,'inherit_selection':True,'question':'第二题为什么有一个t？'}).json()
    assert follow['parent_ask_id']==parent and follow['grounding']['rect']==rect
    assert len(contexts[-1]['history'])==1


def replay_tool():
    import importlib.util
    spec = importlib.util.spec_from_file_location('replay_book_qa', Path(__file__).resolve().parents[1] / 'tools' / 'replay_book_qa.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def live_library(root):
    """A small library as the reader's server keeps it: three materials, and the questions asked about them."""
    from classroom.store import Store
    store = Store(root)
    for doc_id, text in (('calc', 'Total differential. dz = f_x dx + f_y dy, where f is differentiable.'),
                         ('measure', 'Theorem 2.7 Continuity of measure for increasing sequences.'), ('gone', 'A trashed book.')):
        pdf = fitz.open(); pdf.new_page().insert_text((50, 60), text); path = root / f'{doc_id}.pdf'; pdf.save(path); pdf.close()
        store.execute('INSERT INTO documents VALUES(?,?,?,?)', (doc_id, doc_id + '.pdf', str(path), json.dumps([{'page': 1, 'text': text, 'usable': True}])))
    store.execute("INSERT INTO library_subjects(id,name,created) VALUES('s','分析',0)")
    store.execute("INSERT INTO library_materials(id,subject_id,document_id,title,created,trashed_at) VALUES('m','s','gone','gone',0,1)")
    rect = {'x': .05, 'y': .05, 'w': .9, 'h': .1}
    def ask(ident, doc, question, context, parent=None, is_question=0, answer='原来的回答'):
        store.execute('INSERT INTO ask_log(id,ts,doc_id,page,selection,question,answer,cites,is_question,reader_context,parent_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                      (ident, 1000 + ident, doc, 1, '', question, answer, '[]', is_question, json.dumps(context), parent))
    ask(1, 'calc', '框选的全微分公式每一步的依据？', {'page': 1, 'rect': rect, 'grounding': {}})
    ask(2, 'calc', '那二阶全微分呢？', {'page': 1, 'rect': rect, 'grounding': {}}, parent=1)          # a follow-up keeping the selection
    ask(3, 'calc', '这一页定理的条件？', {'page': 1, 'routing': {'actual_model': 'clarification'}, 'grounding': {}}, answer='我还没能准确定位……')
    ask(4, 'measure', '定理2.7的条件和结论是什么？', {'page': 1, 'grounding': {}}, is_question=1)
    ask(5, 'measure', '译文这句什么意思？', {'page': 1, 'translation_ref': 't1'})
    ask(6, 'gone', '废纸篓里那本书的问题', {'page': 1})
    ask(7, 'measure', '扔进废纸篓的疑问', {'page': 1})
    store.execute("INSERT INTO question_bin(id,document_id,payload,trashed_at) VALUES('q','measure','{}',5)")
    store.execute("INSERT INTO question_bin_asks(ask_id,question_id) VALUES(7,'q')")
    return store


def test_replay_samples_the_readers_own_questions(tmp_path):
    tool = replay_tool(); live_library(tmp_path)
    cases = tool.sample(tmp_path, count=10)
    ids = [c['id'] for c in cases]
    assert sorted(ids) == ['a1', 'a2', 'a3', 'a4'], 'not translations, trashed materials or trashed questions'
    assert ids.index('a1') < ids.index('a2'), 'a follow-up after the turn it follows'
    by = {c['id']: c for c in cases}
    assert (by['a2']['parent'], by['a2']['inherit_selection'], by['a2']['rect']) == ('a1', True, None)
    assert by['a1']['rect']['h'] == .1 and by['a1']['parent'] is None and by['a1']['document'] == 'calc.pdf'
    assert by['a3']['original']['refused'] and by['a4']['original']['tracked'] and not by['a1']['original']['tracked']
    # a small sample is spread over the materials; in each, what was refused or left open comes first
    two = tool.sample(tmp_path, count=2)
    assert [c['id'] for c in two] == ['a3', 'a4']


def test_replay_asks_again_through_the_pipeline_and_measures(environment, monkeypatch, tmp_path):
    from classroom.routing import AskRouter
    tool = replay_tool(); live_library(tmp_path / 'live')
    c, *_ = environment
    cases = tool.sample(tmp_path / 'live', count=10)
    tool.prepare(api, tmp_path / 'live', cases, tmp_path / 'scratch')
    # the books' vectors are built before the first question, so every question is retrieved the same way
    from classroom import semantic
    monkeypatch.setattr(semantic, 'settings', lambda: {'url': 'http://embed.test/v1/embeddings', 'key': '', 'model': 'replay', 'max_blocks': 1000})
    monkeypatch.setattr(semantic.Vectors, '_embed', staticmethod(concept_embedder([])))
    built = []
    tool.ready_vectors(api, cases, built.append)
    assert built and all(line.endswith(': ready') for line in built if 'building' not in line)
    async def decide(self, context, mode='auto'):
        return {'selected': 'local', 'action': 'clarify' if '那二阶' in context['question'] else 'answer', 'task': 'routine', 'reason': 'test', 'attempts': []}
    async def answer(system, context):
        source = next(s for s in context['sources'] if s['text'].strip())
        return json.dumps({'answer': '回答：' + context['question'], 'cites': [{'source_id': source['id'], 'quote': source['text'][:14]}]})
    monkeypatch.setattr(AskRouter, 'decide', decide); monkeypatch.setattr(api.memory_runtime.spark, 'analyze', answer)
    lines = []
    summary = c.portal.call(tool.replay, api, cases, tmp_path / 'run', lines.append)
    reports = {p.stem: json.loads(p.read_text()) for p in (tmp_path / 'run').glob('a*.json')}
    assert set(reports) == {'a1', 'a2', 'a3', 'a4'} and len(lines) == 4
    assert reports['a3']['status'] == 'answered' and not reports['a3']['refused'], 'refused before, answered now'
    assert reports['a2']['refused'] and reports['a2']['context']['history'][0]['q'] == '框选的全微分公式每一步的依据？'
    assert reports['a1']['context']['selected_source'] == 'selection' and reports['a1']['cites'][0]['verified']
    assert (summary['cases'], summary['answered'], summary['refused'], summary['with_verified_citation']) == (4, 4, 1, .75)
    assert summary['models'] and summary['seconds']['max'] >= summary['seconds']['median']
    assert summary['semantic'] == {'ready': 4} and reports['a1']['retrieval'] == {'semantic': 'ready', 'rounds': []}
    assert oct((tmp_path / 'run' / 'a1.json').stat().st_mode)[-3:] == '600', 'the reader’s questions stay private'
    assert api.store.one("SELECT name FROM documents WHERE id='calc'")['name'] == 'calc.pdf'


def test_replay_judge_scores_and_compares_both_ways(tmp_path):
    tool = replay_tool()
    cases = [{'id': f'a{n}', 'question': f'q{n}', 'page': 1, 'document': 'calc.pdf', 'original': {'answer': f'原来的回答 {n}'}} for n in (1, 2)]
    run = tmp_path / 'run'; run.mkdir()
    for n, answer in ((1, '新的、更完整的回答'), (2, '新回答')):
        (run / f'a{n}.json').write_text(json.dumps({'id': f'a{n}', 'status': 'answered', 'answer': answer, 'refused': False,
            'context': {'sources': [{'id': 'selection', 'page': 1, 'text': '框选'}, {'id': 'p1-b1', 'page': 1, 'text': '教材'}], 'history': []}}))
    seen = []
    async def ask(system, material):
        seen.append((system, material))
        if system == tool.SCORE_SYSTEM:
            return {'correctness': 5 if '完整' in material['answer'] else 2, 'relevance': 4, 'rigor': 4, 'grounding': 5, 'clarity': 4, 'issues': ['缺少可微的条件']}
        if material['question'] == 'q1':    # prefers the new answer on either side
            return {'winner': 'A' if '完整' in material['A'] else 'B', 'reason': '更完整'}
        return {'winner': 'A', 'reason': '总选前一个'}     # position bias: the two orders disagree, a tie
    summary = asyncio.run(tool.judge(cases, run, ask=ask, progress=lambda line: None))
    assert summary['pairwise'] == {'new': 1, 'baseline': 0, 'tie': 1} and summary['baseline'] == '历史原回答'
    assert summary['means']['correctness'] == 3.5 and summary['judged'] == 2 and summary['errors'] == 0
    material = seen[0][1]
    assert material['selection'] == '框选' and material['sources'] == [{'id': 'p1-b1', 'page': 1, 'text': '教材'}]
    pair = next(m for s, m in seen if s == tool.PAIR_SYSTEM and m['question'] == 'q2')
    assert {pair['A'], pair['B']} == {'新回答', '原来的回答 2'}
    report = (run / 'judgement.md').read_text()
    assert '新回答更好 1 题' in report and '`a2`（正确 2）' in report and '缺少可微的条件' in report
    # against another run instead of the history; a reply out of range is an error, never a score
    other = tmp_path / 'other'; other.mkdir()
    (other / 'a1.json').write_text(json.dumps({'id': 'a1', 'status': 'answered', 'answer': '另一轮的回答'}))
    async def broken(system, material):
        return {'correctness': 9} if system == tool.SCORE_SYSTEM else {'winner': 'B', 'reason': ''}
    again = asyncio.run(tool.judge(cases, run, other, ask=broken, progress=lambda line: None))
    assert again['judged'] == 0 and again['errors'] == 2 and again['baseline'] == '另一轮运行'
    assert again['pairwise'] == {'new': 0, 'baseline': 0, 'tie': 1}, 'only a1 has a baseline in the other run'


@pytest.mark.parametrize('category', ['handout', 'exercise', 'notes', 'other'])
def test_new_categories_upload_chunk_and_file(environment, category):
    c, doc, *_ = environment
    pdf=c.get('/api/documents/'+doc+'/file').content
    subject=c.post('/api/library/subjects',json={'name':'新分类'}).json()['id']
    direct=c.post(f'/api/library/subjects/{subject}/documents',files={'file':('direct.pdf',pdf,'application/pdf')},data={'category':category})
    assert direct.status_code==200 and direct.json()['category']==category
    subject2=c.post('/api/library/subjects',json={'name':'分片分类'}).json()['id']
    upload=c.post('/api/uploads',json={'filename':'chunk.pdf','size':len(pdf)}).json()['id']
    assert c.put(f'/api/uploads/{upload}?offset=0',content=pdf,headers={'Content-Type':'application/octet-stream'}).status_code==200
    result=c.post(f'/api/uploads/{upload}/finish',json={'to':'subject','subject_id':subject2,'category':category})
    assert result.status_code==200 and result.json()['category']==category
    row=c.post('/api/library/inbox',files={'file':('inbox.pdf',pdf,'application/pdf')}).json()
    result=c.post('/api/library/inbox/'+row['id']+'/confirm',json={'title':'归档文件','subject_name':'归档分类','category':category})
    assert result.status_code==200 and result.json()['category']==category


def docx(text):
    """The smallest Word document that says `text`."""
    import io, zipfile
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        z.writestr('[Content_Types].xml', '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr('_rels/.rels', '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr('word/document.xml', '<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                   f'<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>')
    return out.getvalue()


@pytest.mark.skipif(not (shutil.which('soffice') or shutil.which('libreoffice')), reason='LibreOffice is not installed')
def test_office_documents_are_read_as_pdf(environment, monkeypatch):
    import hashlib
    from classroom import convert
    c, *_ = environment
    body = docx('Limits and continuity of functions of two variables. 二元函数的极限与连续。')
    r = c.post('/api/library/inbox', files={'file': ('第三讲讲义.docx', body, 'application/vnd.openxmlformats-officedocument.wordprocessingml.document')})
    assert r.status_code == 201, r.text
    doc = api.store.document(hashlib.sha256(body).hexdigest())
    assert doc['name'] == '第三讲讲义.pdf' and 'Limits and continuity' in doc['pages'][0]['text']
    with fitz.open(doc['path']) as pdf:
        assert pdf.page_count == 1 and pdf[0].get_text().count('二元函数') == 1
    # the same file again is the same document, and is not converted again
    def twice(*args):
        raise AssertionError('converted twice')
    with monkeypatch.context() as m:
        m.setattr(convert, 'office_pdf', twice)
        again = c.post('/api/library/inbox', files={'file': ('第三讲讲义.docx', body, 'application/octet-stream')})
    assert again.status_code == 201 and again.json()['id'] == r.json()['id']
    # a resumable upload of an RTF straight into a subject
    rtf = br'{\rtf1\ansi Partial derivatives exist but the function is not differentiable at the origin.\par}'
    subject = c.post('/api/library/subjects', json={'name': '分析'}).json()['id']
    up = c.post('/api/uploads', json={'filename': '反例.rtf', 'size': len(rtf)}).json()
    assert c.put(f"/api/uploads/{up['id']}", params={'offset': 0}, content=rtf).status_code == 200
    filed = c.post(f"/api/uploads/{up['id']}/finish", json={'to': 'subject', 'subject_id': subject})
    assert filed.status_code == 200, filed.text
    assert filed.json()['title'] == '反例' and 'not differentiable' in api.store.document(filed.json()['document_id'])['pages'][0]['text']


def test_photos_become_upright_pages_and_other_files_are_refused(environment, monkeypatch):
    import io
    from PIL import Image
    from classroom import convert
    c, *_ = environment
    # a phone photo stored sideways, with its orientation in EXIF: the page is upright, as long as an A4 page
    photo = Image.new('RGB', (400, 300), (40, 44, 52)); exif = Image.Exif(); exif[0x0112] = 6
    out = io.BytesIO(); photo.save(out, 'JPEG', exif=exif)
    r = c.post('/api/documents', files={'file': ('黑板.jpg', out.getvalue(), 'image/jpeg')})
    assert r.status_code == 200, r.text
    assert (r.json()['name'], r.json()['page_count'], r.json()['usable_pages']) == ('黑板.pdf', 1, 0), 'a photo has no text yet: it is recognised later'
    with fitz.open(api.store.document(r.json()['id'])['path']) as pdf:
        assert pdf[0].rect.height > pdf[0].rect.width and abs(pdf[0].rect.height - 11.69 * 72) < 2
    # anything else says what is accepted; a .pdf that is not one is refused as before
    zipped = c.post('/api/documents', files={'file': ('notes.zip', b'PK\x03\x04 not a document', 'application/zip')})
    assert zipped.status_code == 415 and 'PPT' in zipped.json()['detail']
    assert c.post('/api/documents', files={'file': ('x.pdf', b'hello', 'application/pdf')}).status_code == 422
    # without LibreOffice an Office file says so; photos still come in
    monkeypatch.setattr(convert.shutil, 'which', lambda name: None)
    slides = c.post('/api/documents', files={'file': ('第五讲.pptx', b'PK\x03\x04 slides', 'application/octet-stream')})
    assert slides.status_code == 503 and 'LibreOffice' in slides.json()['detail']
    png = io.BytesIO(); Image.new('RGB', (300, 200), (255, 255, 255)).save(png, 'PNG')
    assert c.post('/api/documents', files={'file': ('图.png', png.getvalue(), 'image/png')}).json()['name'] == '图.pdf'


def semantic_book(c):
    """Twelve pages: a question on the first, the theorem it needs on the tenth in other words, filler between."""
    shutil.rmtree(api.store.root / 'book-qa-vectors', ignore_errors=True)
    pdf = fitz.open()
    for n in range(12):
        page = pdf.new_page()
        text = ('Why is exchanging these two operations allowed here?' if n == 0 else
                'Theorem 4.2 (Leibniz rule): with continuous partials, differentiate under the integral sign.' if n == 9 else
                f'Sequences and their bounds, part {n}.')
        page.insert_text((50, 60), text)
    doc = c.post('/api/documents', files={'file': ('leibniz.pdf', pdf.tobytes(), 'application/pdf')}).json()['id']
    pdf.close()
    return api.store.document(doc)


def concept_embedder(calls, fail=lambda texts: False):
    """Vectors by meaning, as far as a test needs: 'swapping operations' and the Leibniz rule point the same way."""
    import httpx
    import numpy as np
    def embed(config, texts, timeout):
        calls.append(list(texts))
        if fail(texts):
            raise httpx.ConnectError('down')
        rows = [[float(any(w in t for w in ('exchang', 'swap', 'Leibniz', 'under the integral'))),
                 float('Sequences' in t), .1] for t in texts]
        m = np.asarray(rows, dtype=np.float32)
        return m / np.linalg.norm(m, axis=1, keepdims=True)
    return embed


def test_semantic_retrieval_finds_what_the_question_says_in_other_words(environment, monkeypatch):
    from classroom import semantic
    from classroom.book_qa import BookHarness
    c, *_ = environment
    book = semantic_book(c)
    question = 'Why is exchanging these two operations allowed here?'
    ask = lambda h: asyncio.run(h.evidence(book, 'original', 1, None, question, []))
    # off: keywords alone, and the theorem on page 10 shares no word with the question
    off_sources, off = ask(BookHarness(api.store))
    assert off['semantic'] == 'off' and 10 not in off['retrieved_pages']
    calls = []
    monkeypatch.setattr(semantic, 'settings', lambda: {'url': 'http://embed.test/v1/embeddings', 'key': '', 'model': 'm', 'max_blocks': 100})
    monkeypatch.setattr(semantic.Vectors, '_embed', staticmethod(concept_embedder(calls)))
    harness = BookHarness(api.store)
    # the first question starts the book's vectors and is answered exactly as before
    first_sources, first = ask(harness)
    assert first['semantic'] == 'building' and [s['id'] for s in first_sources] == [s['id'] for s in off_sources]
    index = harness._index(book, 'original')
    assert harness.vectors.wait(index, 10)
    built = sum(len(x) for x in calls)
    assert built == len(index['blocks'])
    # once they exist, the theorem is found by meaning
    sources, ready = ask(harness)
    assert ready['semantic'] == 'ready' and 10 in ready['retrieved_pages']
    assert any(s['text'].startswith('Theorem 4.2') for s in sources)
    # kept on disk: another process reads them instead of embedding the book again
    calls.clear()
    again_sources, again = ask(BookHarness(api.store))
    assert again['semantic'] == 'ready' and 10 in again['retrieved_pages'] and calls == [[question]]
    assert all(f.stat().st_mode & 0o777 == 0o600 for f in (api.store.root / 'book-qa-vectors').glob('*.npy'))
    # supplementary retrieval uses it too: page 1 alone, and the theorem comes back without a shared word
    expanded, report = asyncio.run(harness.expand(book, 'original', 1, question, [s for s in sources if s['page'] == 1], 1))
    assert report['semantic'] == 'ready' and 10 in report['pages'] and report['query_source'] == 'topics'
    # a question the service cannot embed falls back to keywords for that question
    monkeypatch.setattr(semantic.Vectors, '_embed', staticmethod(concept_embedder(calls, fail=lambda t: True)))
    failed_sources, failed = ask(BookHarness(api.store))
    assert failed['semantic'] == 'query_failed' and [s['id'] for s in failed_sources] == [s['id'] for s in off_sources]


def test_a_failed_vector_build_waits_before_trying_again(environment, monkeypatch):
    from classroom import semantic
    from classroom.book_qa import BookHarness
    c, *_ = environment
    book = semantic_book(c)
    calls = []
    monkeypatch.setattr(semantic, 'settings', lambda: {'url': 'http://embed.test/v1/embeddings', 'key': 'k', 'model': 'm', 'max_blocks': 100})
    monkeypatch.setattr(semantic.Vectors, '_embed', staticmethod(concept_embedder(calls, fail=lambda t: len(t) > 1 or 'Theorem' in t[0])))
    monkeypatch.setattr(semantic.time, 'sleep', lambda s: None)
    harness = BookHarness(api.store)
    ask = lambda: asyncio.run(harness.evidence(book, 'original', 1, None, 'Why is exchanging these two operations allowed here?', []))
    assert ask()[1]['semantic'] == 'building'
    assert harness.vectors.wait(harness._index(book, 'original'), 10)
    tried = len(calls)
    assert ask()[1]['semantic'] == 'failed' and len(calls) == tried and not list((api.store.root / 'book-qa-vectors').glob('*.npy'))
    # too large a book is not sent at all
    monkeypatch.setattr(semantic, 'settings', lambda: {'url': 'http://other.test/v1/embeddings', 'key': 'k', 'model': 'm', 'max_blocks': 3})
    assert ask()[1]['semantic'] == 'too_large' and len(calls) == tried


def test_model_written_search_phrases(environment, monkeypatch):
    """The model's phrases are only looked up in the same edition: cleaned, at most three; a failure, a slow model or
    a malformed reply falls back to the fixed table of related terms."""
    from classroom.routing import AskRouter
    from classroom.providers import ProviderError
    c, doc_id, *_ = environment
    book = semantic_book(c)
    replies = []
    class Planner:
        async def analyze(self, system, context):
            replies.append(context)
            reply = replies_queue.pop(0)
            if isinstance(reply, Exception): raise reply
            if reply == 'slow': await asyncio.sleep(3); return '{}'
            return reply
    router = AskRouter(api.store, Planner())
    context = {'question': 'Why?', 'document': 'leibniz.pdf', 'page': 1, 'history': [],
               'sources': [{'id': 'selection', 'page': 1, 'text': 'exchanging these two operations'}, {'id': 'p1-b1', 'page': 1, 'text': 'x'}],
               'retrieval_rounds': [{'queries': ['earlier'], 'pages': [3], 'added_ids': ['p3-b1']}]}
    replies_queue = ['```json\n{"queries": ["  Leibniz   rule ", "Leibniz rule", 5, "' + 'x' * 80 + '", "a", "b"]}\n```',
                     ProviderError('down'), 'not json', '{"queries": []}', 'slow']
    queries, info = asyncio.run(router.search_queries(context))
    assert queries == ['Leibniz rule', 'x' * 40, 'a'] and info['status'] == 'ok'
    sent = replies[0]
    assert sent['selected_source'] == 'exchanging these two operations' and [s['id'] for s in sent['sources']] == ['p1-b1']
    assert sent['retrieval_rounds'] == [{'queries': ['earlier'], 'pages': [3]}]
    assert asyncio.run(router.search_queries(context)) == (None, {'status': 'unavailable', 'model': None, 'ms': ANY_MS})
    assert asyncio.run(router.search_queries(context))[0] is None
    assert asyncio.run(router.search_queries(context))[0] is None     # nothing missing, by the model's judgement
    monkeypatch.setenv('BOOK_QUERY_TIMEOUT', '1')
    assert asyncio.run(router.search_queries(context))[1]['status'] == 'unavailable'
    monkeypatch.setenv('BOOK_MODEL_QUERIES', '0')
    assert asyncio.run(router.search_queries(context)) == (None, {'status': 'off'}) and len(replies) == 5
    # the phrases widen the search in the book: words a question never used find the theorem
    from classroom.book_qa import BookHarness
    harness = BookHarness(api.store)
    sources, _ = asyncio.run(harness.evidence(book, 'original', 1, None, 'Why is exchanging these two operations allowed here?', []))
    page_one = [s for s in sources if s['page'] == 1]
    plain = asyncio.run(harness.expand(book, 'original', 1, 'Why?', page_one, 1))[1]
    planned = asyncio.run(harness.expand(book, 'original', 1, 'Why?', page_one, 1, queries=['Leibniz rule']))[1]
    assert 10 not in plain['pages'] and plain['query_source'] == 'topics' and plain['queries'] == []
    assert 10 in planned['pages'] and planned['query_source'] == 'model' and planned['queries'] == ['Leibniz rule']


class _AnyMs:
    def __eq__(self, other): return isinstance(other, int) and other >= 0


ANY_MS = _AnyMs()


# ---------- pictures drawn when Jev judges they help ----------
PICTURE = '标题：$x^n$ 的一致收敛\n说明：拖动 $n$，看曲线何时整条进入带子。\n```js\nconst n = K.slider("$n$", {min: 1, max: 40, value: 4});\nK.note(() => "n = " + n.value);\n```'
JEV_QUESTIONS = ['action', 'context_sufficient', 'difficulty', 'needs_image', 'picture', 'visualize']


def jev_answers(visualize=.9, include=True, complex_picture=.2, hard=.05):
    answers = {'difficulty': {'choice': 'hard' if hard >= .5 else 'standard', 'confidence': .9,
                              'probabilities': {'basic': .05, 'standard': round(.95 - hard, 2), 'hard': hard}},
               'action': {'choice': 'answer', 'confidence': .92, 'probabilities': {'answer': .92, 'retrieve': .04, 'inspect': .02, 'clarify': .02}},
               'context_sufficient': {'noul': .9}, 'needs_image': {'noul': .05},
               'picture': {'choice': 'complex' if complex_picture >= .5 else 'simple', 'confidence': .8,
                           'probabilities': {'simple': round(1 - complex_picture, 2), 'complex': complex_picture}}}
    if include:
        answers['visualize'] = {'noul': visualize}
    return answers


def picture_setup(monkeypatch, tmp_path, visualize=.9, include=True, reply=PICTURE, delay=0, complex_picture=.2, local_reply=None):
    """Jev, both picture writers and the local answer, all simulated; returns what each was asked.
    `reply` is what either writer answers; `local_reply`, when given, what the local one does instead."""
    from classroom import visualize as viz
    from classroom.routing import AskRouter
    calls = {'jev': [], 'writer': []}
    reference = tmp_path / 'REFERENCE.md'
    reference.write_text('# K 工具包\nK.slider、K.plane、K.note……', encoding='utf-8')
    monkeypatch.setattr(viz, 'REFERENCE', reference)
    monkeypatch.setenv('BOOK_VIZ_ENABLED', '1'); monkeypatch.setenv('TYPESAFE_API_KEY', 'test'); monkeypatch.setenv('QWEN_MAX_API_KEY', 'test')
    async def jev(self, state, questions):
        calls['jev'].append(sorted(questions))
        answers = jev_answers(visualize, include, complex_picture)
        return {'model': 'jev-test', 'answers': {k: answers[k] for k in questions if k in answers}}
    def writer(name):
        async def write(router, system, state, trace):
            calls['writer'].append({'writer': name, 'system': system, 'state': state})
            trace['actual_model'] = 'qwen-max-test' if name == 'max' else 'local-test'
            if delay: await asyncio.sleep(delay)
            answer = local_reply if name == 'local' and local_reply is not None else reply
            if isinstance(answer, Exception): raise answer
            return answer(state) if callable(answer) else answer
        return write
    reply_text = json.dumps({'answer': '逐点收敛与一致收敛的区别在于 N 是否依赖 x。', 'cites': []}, ensure_ascii=False)
    async def answer(system, context): return reply_text
    async def stream(system, context): yield reply_text
    monkeypatch.setattr(AskRouter, '_jev', jev)
    monkeypatch.setattr(viz, 'model', writer('max')); monkeypatch.setattr(viz, 'local_model', writer('local'))
    monkeypatch.setattr(api.memory_runtime.spark, 'analyze', answer)
    monkeypatch.setattr(api.memory_runtime.spark, 'analyze_stream', stream, raising=False)
    return calls


def settled(c, ask_id):
    """The picture once it is no longer being written."""
    for _ in range(200):
        r = c.get(f'/api/memory/asks/{ask_id}/visual')
        if r.status_code != 200 or r.json()['status'] != 'pending':
            return r
        time.sleep(.02)
    return r


def writers(ask_id):
    return [call['writer'] for call in json.loads(api.store.one('SELECT trace FROM ask_visuals WHERE ask_id=?', (ask_id,))['trace'])['calls']]


def test_jev_decides_a_picture_and_it_is_drawn_beside_the_answer(environment, monkeypatch, tmp_path):
    c, doc_id, *_ = environment
    calls = picture_setup(monkeypatch, tmp_path)
    r = c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': '逐点收敛和一致收敛有什么区别？'})
    assert r.status_code == 200, r.text
    result = r.json()
    # one routing call, which also judged the picture and how hard it is to draw; the answer does not wait for it
    assert calls['jev'] == [JEV_QUESTIONS]
    assert result['routing']['visualize'] == .9 and result['routing']['picture_writer'] == 'local' and result['visual'] == {'status': 'pending'}
    picture = settled(c, result['id']).json()
    assert picture == {'status': 'ready', 'title': '$x^n$ 的一致收敛', 'caption': '拖动 $n$，看曲线何时整条进入带子。',
                       'code': 'const n = K.slider("$n$", {min: 1, max: 40, value: 4});\nK.note(() => "n = " + n.value);',
                       'error': '', 'repairs': 0, 'can_repair': True}
    # a simple picture: the local model drew it, from the kit's reference and the question with its passage
    sent = calls['writer'][0]
    assert sent['writer'] == 'local' and writers(result['id']) == ['local']
    assert sent['system'].endswith('K.slider、K.plane、K.note……') and '不画' in sent['system']
    assert sent['state']['question'] == '逐点收敛和一致收敛有什么区别？' and sent['state']['sources'] and set(sent['state']) == {'question', 'document', 'page', 'selected_source', 'sources', 'history'}
    # the shelf knows there is a picture; the stream ends with the same result
    ask = next(a for a in c.get('/api/studia/bootstrap').json()['asks'] if a['id'] == result['id'])
    assert ask['visual'] == {'status': 'ready'}
    streamed = sse_events(c.post('/api/memory/ask/stream', json={'doc_id': doc_id, 'page': 1, 'question': '换个问题：画一下 ε-N'}))[-1]['result']
    assert streamed['visual'] == {'status': 'pending'} and settled(c, streamed['id']).json()['status'] == 'ready'
    row = api.store.one('SELECT decision, trace FROM ask_visuals WHERE ask_id=?', (result['id'],))
    assert row['decision'] == .9 and json.loads(row['trace'])['calls'][0]['actual_model'] == 'local-test'


def test_who_draws_a_picture(environment, monkeypatch, tmp_path):
    """Simple: the local model. Complex, or 深入分析: Max. The local model failing: Max. A correction: Max when there is
    a key. No Max key at all: the local model does everything."""
    from classroom.providers import ProviderError
    from classroom.routing import AskRouter
    c, doc_id, *_ = environment
    ask = lambda **kw: c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': '一致收敛', **kw}).json()
    calls = picture_setup(monkeypatch, tmp_path, complex_picture=.8)
    complex_one = ask()
    assert complex_one['routing']['picture_writer'] == 'max' and settled(c, complex_one['id']).json()['status'] == 'ready'
    assert writers(complex_one['id']) == ['max']
    for failure in (ProviderError('Qwen 和 GLM 都不可用'), '一段没有程序的回复'):
        calls = picture_setup(monkeypatch, tmp_path, local_reply=failure)
        taken_over = ask()
        assert settled(c, taken_over['id']).json()['status'] == 'ready'
        assert [w['writer'] for w in calls['writer']] == ['local', 'max'] and writers(taken_over['id']) == ['max']
    # a local picture that fails in the browser is corrected by Max
    calls = picture_setup(monkeypatch, tmp_path)
    local_one = ask(); settled(c, local_one['id'])
    assert c.post(f"/api/memory/asks/{local_one['id']}/visual/repair", json={'errors': ['ReferenceError: x']}).json()['status'] == 'pending'
    assert settled(c, local_one['id']).json()['status'] == 'ready' and writers(local_one['id']) == ['local', 'max']
    # 深入分析 draws with Max
    async def max_answer(self, system, context, route, image):
        route['actual_model'] = 'qwen-max-test'; yield json.dumps({'answer': '深入分析。', 'cites': []}, ensure_ascii=False)
    async def review(self, context, answer, image=None): return {'status': 'accept', 'issues': []}
    monkeypatch.setattr(AskRouter, 'max_stream', max_answer); monkeypatch.setattr(AskRouter, 'review', review)
    deep = ask(model_mode='deep')
    assert settled(c, deep['id']).json()['status'] == 'ready' and writers(deep['id']) == ['max']
    # no Max key: the local model draws even a complex picture, and corrects it too
    calls = picture_setup(monkeypatch, tmp_path, complex_picture=.8)
    monkeypatch.delenv('QWEN_MAX_API_KEY'); monkeypatch.delenv('DASHSCOPE_API_KEY', raising=False)
    no_key = ask()
    assert settled(c, no_key['id']).json()['status'] == 'ready'
    c.post(f"/api/memory/asks/{no_key['id']}/visual/repair", json={'errors': ['ReferenceError: x']})
    assert settled(c, no_key['id']).json()['status'] == 'ready' and writers(no_key['id']) == ['local', 'local']


def test_no_picture_when_jev_says_no_or_one_cannot_be_drawn(environment, monkeypatch, tmp_path):
    from classroom import visualize as viz
    c, doc_id, *_ = environment
    ask = lambda q='这个记号是什么意思？': c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': q}).json()
    before = api.store.one('SELECT COUNT(*) n FROM ask_visuals')['n']
    calls = picture_setup(monkeypatch, tmp_path, visualize=.3)
    first = ask()
    assert first['routing']['visualize'] == .3 and first['visual'] is None and not calls['writer']
    # Jev without the question: routing works as before, no picture
    calls = picture_setup(monkeypatch, tmp_path, include=False)
    second = ask()
    assert 'visualize' not in second['routing'] and second['routing']['reason'] == 'jev' and second['visual'] is None
    # Jev says yes, but there is no reference beside the kit, or pictures are off
    calls = picture_setup(monkeypatch, tmp_path); monkeypatch.setattr(viz, 'REFERENCE', tmp_path / 'missing.md')
    assert ask()['visual'] is None
    calls = picture_setup(monkeypatch, tmp_path); monkeypatch.setenv('BOOK_VIZ_ENABLED', '0')
    assert ask()['visual'] is None and not calls['writer']
    assert api.store.one('SELECT COUNT(*) n FROM ask_visuals')['n'] == before


def test_deep_analysis_asks_jev_about_the_picture_alone(environment, monkeypatch, tmp_path):
    from classroom.routing import AskRouter
    c, doc_id, *_ = environment
    calls = picture_setup(monkeypatch, tmp_path)
    async def max_answer(self, system, context, route, image):
        route['actual_model'] = 'qwen-max-test'
        yield json.dumps({'answer': '深入分析：一致收敛要求同一个 N 对所有 x 都管用。', 'cites': []}, ensure_ascii=False)
    async def review(self, context, answer, image=None): return {'status': 'accept', 'issues': []}
    monkeypatch.setattr(AskRouter, 'max_stream', max_answer); monkeypatch.setattr(AskRouter, 'review', review)
    result = c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': '一致收敛', 'model_mode': 'deep'}).json()
    assert calls['jev'] == [['visualize']] and result['routing']['reason'] == 'manual' and result['routing']['visualize'] == .9
    assert settled(c, result['id']).json()['status'] == 'ready'
    # Jev off: no judgement, no picture
    monkeypatch.setenv('BOOK_JEV_ENABLED', '0')
    result = c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': '一致收敛', 'model_mode': 'deep'}).json()
    assert result['routing']['visualize'] is None and result['visual'] is None


def test_a_conversation_gets_one_picture_unless_the_reader_asks_for_another(environment, monkeypatch, tmp_path):
    c, doc_id, *_ = environment
    calls = picture_setup(monkeypatch, tmp_path)
    first = c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': '一致收敛是什么？'}).json()
    assert first['visual'] and settled(c, first['id']).json()['status'] == 'ready'
    follow = c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': '为什么 N 和 x 有关？', 'parent_ask_id': first['id']}).json()
    assert follow['visual'] is None and len(calls['writer']) == 1
    again = c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': '能再画一张图说明吗？', 'parent_ask_id': follow['id']}).json()
    assert again['visual'] == {'status': 'pending'} and settled(c, again['id']).json()['status'] == 'ready'


def test_a_picture_that_is_declined_fails_or_breaks_in_the_browser(environment, monkeypatch, tmp_path):
    from classroom.providers import ProviderError
    c, doc_id, *_ = environment
    ask = lambda: c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': '一致收敛'}).json()['id']
    picture_setup(monkeypatch, tmp_path, reply='不画：这只是查一个定义。')
    declined = settled(c, ask()).json()
    assert (declined['status'], declined['error'], declined['code']) == ('skipped', '这只是查一个定义。', '')
    picture_setup(monkeypatch, tmp_path, reply=ProviderError('down'))
    assert settled(c, ask()).json() | {'code': None} == {'status': 'failed', 'title': '', 'caption': '', 'code': None, 'error': '模型没能写出这张图。', 'repairs': 0, 'can_repair': False}
    picture_setup(monkeypatch, tmp_path, reply='一段没有程序的回复')
    assert settled(c, ask()).json()['status'] == 'failed'
    # over today's calls: no picture, and it says why
    picture_setup(monkeypatch, tmp_path); monkeypatch.setenv('BOOK_VIZ_LOCAL_DAILY_CALLS', '0')
    assert settled(c, ask()).json()['error'] == '今天的画图次数已用完。'
    monkeypatch.delenv('BOOK_VIZ_LOCAL_DAILY_CALLS')
    # the browser could not run it: one rewrite, with the program and the error; a second failure is final
    fixed = '标题：修好的图\n说明：拖动 n\n```js\nK.note("fixed");\n```'
    calls = picture_setup(monkeypatch, tmp_path, reply=lambda state: fixed if 'errors' in state else PICTURE)
    ask_id = ask(); assert settled(c, ask_id).json()['status'] == 'ready'
    assert c.post(f'/api/memory/asks/{ask_id}/visual/repair', json={'errors': []}).status_code == 422
    assert c.post(f'/api/memory/asks/{ask_id}/visual/repair', json={'errors': 'x'}).status_code == 422
    repair = c.post(f'/api/memory/asks/{ask_id}/visual/repair', json={'errors': ['SyntaxError: Unexpected token', 'x' * 900]}).json()
    assert repair['status'] == 'pending' and repair['repairs'] == 1
    sent = calls['writer'][-1]
    assert sent['state']['program'].startswith('const n') and sent['state']['errors'] == ['SyntaxError: Unexpected token', 'x' * 500]
    assert '出错' in sent['system'] and sent['system'].endswith('K.note……')
    repaired = settled(c, ask_id).json()
    assert (repaired['status'], repaired['code'], repaired['repairs'], repaired['can_repair']) == ('ready', 'K.note("fixed");', 1, False)
    final = c.post(f'/api/memory/asks/{ask_id}/visual/repair', json={'errors': ['still broken']}).json()
    assert (final['status'], final['error']) == ('failed', '这张图改过一次仍然出错。') and len(calls['writer']) == 2
    assert c.get('/api/memory/asks/999999/visual').status_code == 404
    assert c.post('/api/memory/asks/999999/visual/repair', json={'errors': ['x']}).status_code == 404


def test_a_picture_lives_and_dies_with_its_answer(environment, monkeypatch, tmp_path):
    from classroom.providers import ProviderError
    c, doc_id, *_ = environment
    calls = picture_setup(monkeypatch, tmp_path, delay=1)
    before = api.store.one('SELECT COUNT(*) n FROM ask_visuals')['n']
    async def broken(system, context): await asyncio.sleep(.3); raise ProviderError('模型不可用')
    monkeypatch.setattr(api.memory_runtime.spark, 'analyze', broken)
    monkeypatch.setattr(api.memory_runtime.spark, '_analyze_glm', broken, raising=False)
    assert c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': '一致收敛'}).status_code >= 400
    time.sleep(.2)
    assert calls['writer'] and api.store.one('SELECT COUNT(*) n FROM ask_visuals')['n'] == before, 'an unrecorded answer keeps no picture'
    # a picture still pending when the server restarted is reported as not finished
    picture_setup(monkeypatch, tmp_path)
    ask_id = c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': '一致收敛'}).json()['id']
    settled(c, ask_id)
    api.store.execute("UPDATE ask_visuals SET status='pending' WHERE ask_id=?", (ask_id,))
    assert c.get(f'/api/memory/asks/{ask_id}/visual').json()['error'] == '服务重启，这张图没有画完。'
    # a question put in the trash takes its picture out of reach
    with api.store.connect() as con:
        con.execute("INSERT INTO question_bin(id,document_id,payload,trashed_at) VALUES('q-picture',?,'{}',?)", (doc_id, time.time()))
        con.execute("INSERT INTO question_bin_asks(question_id,ask_id) VALUES('q-picture',?)", (ask_id,))
    assert c.get(f'/api/memory/asks/{ask_id}/visual').status_code == 404


def test_the_local_model_answers_what_is_not_hard_and_max_reviews_only_what_is(environment, monkeypatch, tmp_path):
    """A standard derivation goes to the local model with no Max review; a hard one to Max, reviewed."""
    from classroom.routing import AskRouter
    c, doc_id, *_ = environment
    picture_setup(monkeypatch, tmp_path, visualize=.1)
    reviews, max_answers = [], []
    async def max_answer(self, system, context, route, image):
        max_answers.append(context['question']); route['actual_model'] = 'qwen-max-test'
        yield json.dumps({'answer': 'Max 的回答。', 'cites': []}, ensure_ascii=False)
    async def review(self, context, answer, image=None): reviews.append(context['question']); return {'status': 'accept', 'issues': []}
    monkeypatch.setattr(AskRouter, 'max_stream', max_answer); monkeypatch.setattr(AskRouter, 'review', review)
    standard = c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': '这一步推导怎么来的？'}).json()
    assert standard['routing']['difficulty'] == 'standard' and standard['routing']['selected'] == 'local'
    assert standard['grounding']['verification']['status'] == 'not_requested' and not reviews and not max_answers
    async def hard_jev(self, state, questions):
        answers = jev_answers(.1, hard=.7)
        return {'model': 'jev-test', 'answers': {k: answers[k] for k in questions if k in answers}}
    monkeypatch.setattr(AskRouter, '_jev', hard_jev)
    hard = c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': '构造一个反例'}).json()
    assert hard['routing']['difficulty'] == 'hard' and hard['routing']['selected'] == 'max' and hard['routing']['actual_model'] == 'qwen-max-test'
    assert review_settled(c, hard['id']).json()['status'] == 'accept'   # after the answer
    assert max_answers == ['构造一个反例'] and reviews == ['构造一个反例']


def test_routes_counts_how_recent_answers_were_routed(tmp_path):
    tool = replay_tool(); store = live_library(tmp_path)
    now = time.time()
    def ask(ident, routing, verification='not_requested', ts=now, layout=None):
        store.execute('INSERT INTO ask_log(id,ts,doc_id,page,question,answer,cites,reader_context) VALUES(?,?,?,?,?,?,?,?)',
                      (ident, ts, 'calc', 1, 'q', 'a', '[]', json.dumps({'routing': routing, 'grounding': {'verification': {'status': verification},
                                                                                                         **({'layout': layout} if layout else {})}})))
    ask(20, {'actual_model': 'qwen3.8-flash-next', 'selected': 'local', 'recommended': 'local', 'difficulty': 'standard', 'task': 'reasoning'},
        layout={'components': ['steps', 'quiz', 'next'], 'problems': ['quiz：第 2 题不是两到六个选项、恰好一个正确'], 'refs': [1], 'unverified_refs': [1]})
    ask(21, {'actual_model': 'qwen3.8-max', 'selected': 'max', 'recommended': 'max', 'difficulty': 'hard', 'hard': .7}, 'accept',
        layout={'components': ['conditions'], 'problems': [], 'refs': [], 'unverified_refs': []})
    ask(22, {'actual_model': 'qwen3.8-max', 'selected': 'max', 'recommended': 'max', 'mode': 'deep'}, 'accept')
    ask(23, {'actual_model': 'qwen3.8-max', 'selected': 'max', 'recommended': 'max', 'task': 'reasoning'}, 'accept')    # before difficulty
    ask(24, {'actual_model': 'qwen3.8-flash-next', 'selected': 'local', 'recommended': 'local'}, ts=now - 90 * 86400)    # too old
    store.execute("INSERT INTO ask_choices(ask_id,item,choice,correct,created) VALUES(20,'0.0',1,1,0),(20,'0.1',0,0,0),(24,'0.0',0,1,0)")
    store.execute("INSERT INTO ask_visuals(ask_id,status,trace,created,updated) VALUES(20,'ready',?,0,0)", (json.dumps({'calls': [{'writer': 'local'}, {'writer': 'max'}]}),))
    def run(created, stages, updated):
        store.execute("INSERT INTO ask_executions(id,doc_id,request,status,stage,trace,created,updated) VALUES(?,?,?,?,?,?,?,?)",
                      (f'r{created}', 'calc', '{}', 'completed', 'completed', json.dumps({'stages': [{'stage': s, 'at': created + t} for s, t in stages]}), created, created + updated))
    run(now, [('grounding', 0), ('routing', 1), ('answering', 3)], 20)
    run(now + 1, [('grounding', 0), ('routing', 2), ('retrieving', 2.5), ('routing', 5), ('answering', 6)], 30)
    summary = tool.routes(tmp_path, days=30)
    assert summary.pop('seconds') == {'before_answering': {'n': 2, 'median': 4.5, 'p90': 6.0}, 'total': {'n': 2, 'median': 25.0, 'p90': 30.0},
        'stages': {'grounding': {'n': 2, 'median': 1.5, 'p90': 2.0}, 'routing': {'n': 3, 'median': 1.0, 'p90': 2.0},
                   'answering': {'n': 2, 'median': 20.5, 'p90': 24.0}, 'retrieving': {'n': 1, 'median': 2.5, 'p90': 2.5}}}
    assert summary == {'days': 30, 'answers': 4, 'models': {'qwen3.8-max': 3, 'qwen3.8-flash-next': 1}, 'max_share': .75,
                       'difficulty': {'standard': 1, 'hard': 1, '没有判断': 1, '旧规则：reasoning': 1},
                       'why_max': {'难题': 1, '深入分析': 1, '旧规则': 1}, 'reviewed_by_max': 3,
                       'pictures': {'ready': 1}, 'picture_writers': {'local': 1, 'max': 1},
                       'layout': {'qwen3.8-flash-next': {'answers': 1, 'with_components': 1, 'components': {'steps': 1, 'quiz': 1, 'next': 1},
                                                         'with_problems': 1, 'unverified_refs': 1},
                                  'qwen3.8-max': {'answers': 1, 'with_components': 1, 'components': {'conditions': 1}, 'with_problems': 0, 'unverified_refs': 0}},
                       'self_test': {'answered': 2, 'correct': 1}}


def test_a_picture_reply_may_also_come_as_json():
    """A model held to JSON output (Qwen Max with response_format json_object) answers with the same fields."""
    from classroom.visualize import parse
    assert parse('{"title": "一致收敛", "caption": "拖动 n", "code": "K.note(\\"x\\");"}') == {'title': '一致收敛', 'caption': '拖动 n', 'code': 'K.note("x");'}
    assert parse('```json\n{"skip": "只是查定义"}\n```') == {'skip': '只是查定义'}
    assert parse('{"title": "无题", "code": "K.note(1)"}')['caption'] == ''
    with pytest.raises(ValueError): parse('{"title": "没有程序"}')
    with pytest.raises(ValueError): parse('{"code": "' + 'x' * 30000 + '"}')
    assert parse('标题：文本格式\n说明：照旧\n```js\nK.note(1);\n```')['code'] == 'K.note(1);'


def test_search_phrases_are_written_while_jev_decides(environment, monkeypatch):
    """With Jev on, the phrases for a retrieval round are written during its decision, not after it; when Jev answers
    without asking for more of the book, they are dropped."""
    from classroom.routing import AskRouter
    from classroom.book_qa import BookHarness
    c, doc_id, *_ = environment
    monkeypatch.setenv('TYPESAFE_API_KEY', 'test')
    events, actions = [], iter(['retrieve', 'answer'])
    async def decide(self, context, mode='auto'):
        events.append(('decide', time.monotonic())); await asyncio.sleep(.3); events.append(('decided', time.monotonic()))
        return {'selected': 'local', 'action': next(actions, 'answer'), 'task': 'routine', 'reason': 'test', 'attempts': []}
    async def plan(self, context):
        events.append(('plan', time.monotonic()))
        try: await asyncio.sleep(.3)
        except asyncio.CancelledError: events.append(('dropped', time.monotonic())); raise
        events.append(('planned', time.monotonic())); return ['定理 2.7'], {'status': 'ok'}
    async def expand(self, doc, variant, page, q, sources, n, queries=None):
        events.append(('expand', queries)); return sources, {'round': n, 'added_ids': ['x'], 'pages': [1], 'queries': queries or []}
    async def answer(system, context): return json.dumps({'answer': '好。', 'cites': []}, ensure_ascii=False)
    monkeypatch.setattr(AskRouter, 'decide', decide); monkeypatch.setattr(AskRouter, 'search_queries', plan)
    monkeypatch.setattr(BookHarness, 'expand', expand); monkeypatch.setattr(api.memory_runtime.spark, 'analyze', answer)
    started = time.monotonic()
    assert c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': '定理2.7的条件？'}).status_code == 200
    kinds = [e[0] for e in events]
    at = {k: t for k, t in events if isinstance(t, float)}
    assert kinds[:4] == ['plan', 'decide', 'decided', 'planned'] or kinds[:4] == ['decide', 'plan', 'decided', 'planned']
    assert at['plan'] < at['decided'], 'the phrases were being written while Jev decided'
    assert ('expand', ['定理 2.7']) in events
    # the second round's phrases began during the second decision, which said answer: dropped
    assert kinds.count('plan') == 2 and 'dropped' in kinds and kinds.count('expand') == 1
    assert time.monotonic() - started < 1.4, 'two decisions and one set of phrases, overlapped'
    # 深入分析 never asks for more of the book: nothing is written ahead
    events.clear(); actions = iter(['answer'])
    async def manual(self, context, mode='auto'): return {'selected': 'local', 'action': 'answer', 'mode': mode, 'reason': 'manual', 'attempts': []}
    monkeypatch.setattr(AskRouter, 'decide', manual)
    c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': '深入', 'model_mode': 'deep'})
    assert 'plan' not in [e[0] for e in events]


def test_deep_analysis_decides_its_picture_while_max_answers(environment, monkeypatch, tmp_path):
    from classroom.routing import AskRouter
    c, doc_id, *_ = environment
    calls = picture_setup(monkeypatch, tmp_path)
    times = {}
    async def slow_jev(self, state, questions):
        times['jev'] = time.monotonic(); await asyncio.sleep(.5); times['jev_done'] = time.monotonic()
        return {'model': 'jev-test', 'answers': {'visualize': {'noul': .9}}}
    async def max_answer(self, system, context, route, image):
        times.setdefault('answer', time.monotonic()); route['actual_model'] = 'qwen-max-test'
        yield json.dumps({'answer': '深入分析。', 'cites': []}, ensure_ascii=False)
    async def review(self, context, answer, image=None): return {'status': 'accept', 'issues': []}
    monkeypatch.setattr(AskRouter, '_jev', slow_jev); monkeypatch.setattr(AskRouter, 'max_stream', max_answer); monkeypatch.setattr(AskRouter, 'review', review)
    result = c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': '一致收敛', 'model_mode': 'deep'}).json()
    assert times['answer'] < times['jev_done'], 'Max began answering before Jev had decided about the picture'
    assert result['routing']['visualize'] == .9 and result['visual'] == {'status': 'pending'}
    assert settled(c, result['id']).json()['status'] == 'ready' and [w['writer'] for w in calls['writer']] == ['max']


LAID_OUT = r'''先说结论：不能直接用。

::steps
## 写成上确界
$$\sup_{[0,1)}|x^n-0| = 1$$
这正是一致收敛要求趋于 0 的量 [[1]]
## 上确界不趋于 0
所以不一致收敛 [[2]]
::

::conditions 定理 7.1（一致收敛保持连续）
- [x] 每个 $f_n$ 连续 —— 多项式
- [ ] 一致收敛 —— $\sup = 1$，不趋于 $0$
- [?] 区间是闭的
  材料里没给出端点
::

::quiz
? $x^n$ 在 $[0,1)$ 上一致收敛吗？
- [ ] 一致收敛
- [x] 不一致收敛
> 上确界恒为 $1$。
? 坏题：两个都对
- [x] 甲
- [x] 乙
::

::next
- 举一个一致收敛的例子
- 和 Dini 定理有什么关系
::'''


def test_layout_components_are_read_as_knotera_draws_them():
    from classroom import layout
    found = layout.blocks(LAID_OUT)
    assert [b['name'] for b in found] == ['steps', 'conditions', 'quiz', 'next'] and all(b['closed'] for b in found)
    steps, conditions, quiz, follow = (layout.read(b) for b in found)
    assert [s['title'] for s in steps['steps']] == ['写成上确界', '上确界不趋于 0'] and '[[1]]' in steps['steps'][0]['body']
    assert found[1]['title'] == '定理 7.1（一致收敛保持连续）'
    assert [(i['state'], i['text'], i['why']) for i in conditions['items']] == [
        ('met', '每个 $f_n$ 连续', '多项式'), ('unmet', '一致收敛', '$\\sup = 1$，不趋于 $0$'), ('unknown', '区间是闭的', '材料里没给出端点')]
    # a question without exactly one correct option is left out, so its key is not shown; the rest are asked
    assert quiz['usable'] and [q['index'] for q in quiz['questions']] == [0] and quiz['questions'][0]['answer'] == 1
    assert quiz['questions'][0]['explain'] == '上确界恒为 $1$。' and '第 2 题' in quiz['problem']
    assert follow['items'] == ['举一个一致收敛的例子', '和 Dini 定理有什么关系']
    assert layout.quiz_question(LAID_OUT, '0.0')['options'] == ['一致收敛', '不一致收敛']
    assert layout.quiz_question(LAID_OUT, '0.1') is None and layout.quiz_question(LAID_OUT, '1.0') is None and layout.quiz_question(LAID_OUT, 'x') is None
    assert layout.summary(LAID_OUT, [{'n': [1]}]) == {'components': ['steps', 'conditions', 'quiz', 'next'],
        'problems': ['quiz：第 2 题不是两到六个选项、恰好一个正确'], 'refs': [1, 2], 'unverified_refs': [2]}
    # what cannot be shown as a component: one step, a component left open (it runs to the end), an unknown name
    assert layout.summary('::steps\n## 只有一步\n推导') == {'components': [], 'problems': ['steps：少于两步', 'steps：没有结束行'], 'refs': [], 'unverified_refs': []}
    assert layout.blocks('::table\n| a |\n::') == [] and layout.blocks('段落 ::steps 不在行首') == []
    assert layout.summary('::quiz\n? 没有正确选项\n- [ ] a\n- [ ] b\n::')['components'] == []
    # a dash inside a formula is not the separator between a condition and why
    item = layout.read(layout.blocks('::conditions\n- [x] $a -- b$ 有界 —— 因为紧\n::')[0])['items'][0]
    assert (item['text'], item['why']) == ('$a -- b$ 有界', '因为紧')
    # plain answers have no layout
    assert layout.summary('只是一段话。') == {'components': [], 'problems': [], 'refs': [], 'unverified_refs': []}


def test_answer_layout_is_chosen_by_the_model_that_answers(environment, monkeypatch):
    """The answer instructions carry the components to whichever model answers (unless BOOK_LAYOUT keeps them from it);
    the answer is stored as written, with what its layout used, and [[n]] in it refer to the verified quotations."""
    from classroom.routing import AskRouter
    from classroom import layout
    c, doc_id, *_ = environment
    systems = []
    async def decide(self, context, mode='auto'):
        return {'selected': 'local', 'action': 'answer', 'difficulty': 'standard', 'reason': 'test', 'attempts': []}
    async def answer(system, context):
        systems.append(system)
        return json.dumps({'answer': LAID_OUT, 'cites': [{'source_id': 'p1-b1', 'quote': 'Limits and continuity.'},
                                                        {'source_id': 'p1-b1', 'quote': 'not in the book'}]}, ensure_ascii=False)
    monkeypatch.setattr(AskRouter, 'decide', decide); monkeypatch.setattr(api.memory_runtime.spark, 'analyze', answer)
    r = c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': '能用定理 7.1 吗？'}).json()
    assert layout.LAYOUT in systems[-1] and '::quiz' in systems[-1]
    assert r['answer'] == LAID_OUT.strip(), 'stored as written'
    assert [c_['n'] for c_ in r['cites']] == [[1]]
    assert r['grounding']['layout'] == {'components': ['steps', 'conditions', 'quiz', 'next'],
        'problems': ['quiz：第 2 题不是两到六个选项、恰好一个正确'], 'refs': [1, 2], 'unverified_refs': [2]}
    saved = json.loads(api.store.one('SELECT reader_context FROM ask_log WHERE id=?', (r['id'],))['reader_context'])
    assert saved['grounding']['layout']['components'][0] == 'steps'
    # only Max lays answers out, or no model does
    monkeypatch.setenv('BOOK_LAYOUT', 'max')
    c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': '再问一次'})
    assert layout.LAYOUT not in systems[-1]
    assert layout.system('S', 'max') == 'S\n' + layout.LAYOUT
    monkeypatch.setenv('BOOK_LAYOUT', 'off')
    assert layout.system('S', 'max') == 'S'
    monkeypatch.setenv('BOOK_LAYOUT', 'nonsense')
    assert layout.system('S', 'local') == 'S\n' + layout.LAYOUT


def test_layout_self_test_answers_are_kept(environment, monkeypatch):
    """The reader's answer to a self-test question is checked against the answer's own key and kept (the first one);
    the bootstrap brings it back with the answer."""
    from classroom.routing import AskRouter
    c, doc_id, *_ = environment
    async def decide(self, context, mode='auto'):
        return {'selected': 'local', 'action': 'answer', 'difficulty': 'basic', 'reason': 'test', 'attempts': []}
    async def answer(system, context): return json.dumps({'answer': LAID_OUT, 'cites': []}, ensure_ascii=False)
    monkeypatch.setattr(AskRouter, 'decide', decide); monkeypatch.setattr(api.memory_runtime.spark, 'analyze', answer)
    r = c.post('/api/memory/ask', json={'doc_id': doc_id, 'page': 1, 'question': '一致收敛？'}).json()
    url = f"/api/memory/asks/{r['id']}/choice"
    assert c.post(url, json={'item': '0.0', 'choice': 0}).json() == {'item': '0.0', 'choice': 0, 'correct': False}
    assert c.post(url, json={'item': '0.0', 'choice': 1}).json() == {'item': '0.0', 'choice': 0, 'correct': False}, 'the first answer counts'
    assert c.post(url, json={'item': '0.1', 'choice': 0}).status_code == 404, 'a question left out cannot be answered'
    assert c.post(url, json={'item': '3.0', 'choice': 0}).status_code == 404
    assert c.post(url, json={'item': '0.0', 'choice': 5}).status_code == 422
    assert c.post(url, json={'item': '0.0', 'choice': True}).status_code == 422
    assert c.post(url, json={'item': 0, 'choice': 0}).status_code == 404
    assert c.post('/api/memory/asks/999999/choice', json={'item': '0.0', 'choice': 0}).status_code == 404
    asks = c.get('/api/studia/bootstrap').json()['asks']
    assert next(a for a in asks if a['id'] == r['id'])['choices'] == {'0.0': 0}
    assert all(a['choices'] == {} for a in asks if a['id'] != r['id'])


def test_layout_cases_shared_with_knotera():
    """tests/fixtures/layout_cases.json: what the server reads in each answer. knotera's renderer check
    (tools/knotera/answer-renderer-check.cjs) reads the same cases and must find the same components."""
    from classroom import layout
    for case in json.loads((Path(__file__).parent / 'fixtures' / 'layout_cases.json').read_text()):
        assert layout.summary(case['text'], [{'n': [1]}]) == case['summary'], case['name']
        assert [{'name': b['name'], 'title': b['title'], 'closed': b['closed'], 'read': layout.read(b)}
                for b in layout.blocks(case['text'])] == case['blocks'], case['name']


def test_qwen_answer_json_contract_quotes_math_and_citations(environment, monkeypatch):
    """The provider must constrain JSON; otherwise an embedded quote fails both retries."""
    import httpx
    from classroom import routing
    c, doc_id, *_ = environment
    answer = '第 7 页"可微之后能得到什么"。\n由 $\\frac{a}{b}$ 与 $\\partial_x f$ 解释。'
    valid = json.dumps({'answer': answer, 'cites': [{'source_id':'p1-b1', 'quote':'Limits and continuity.'}]}, ensure_ascii=False)
    invalid = '{"answer":"第 7 页"可微之后能得到什么"。", "cites":[]}'
    calls = []
    def handler(request):
        payload = json.loads(request.content); calls.append(payload)
        text = valid if payload.get('response_format') == {'type':'json_object'} else invalid
        events = [{'choices':[{'delta':{'content':text[i:i+7]}}]} for i in range(0,len(text),7)]
        events.append({'choices':[{'delta':{},'finish_reason':'stop'}]})
        return httpx.Response(200, text='\n\n'.join('data: '+json.dumps(e) for e in events)+'\n\ndata: [DONE]\n\n', headers={'content-type':'text/event-stream'})
    real = httpx.AsyncClient
    monkeypatch.setattr(routing.httpx,'AsyncClient',lambda **kw:real(transport=httpx.MockTransport(handler),**kw))
    monkeypatch.setenv('QWEN_MAX_API_KEY','test-only')
    async def decide(self, context, mode='auto'):
        return {'mode':mode,'selected':'max','action':'answer','task':'routine','reason':'test','attempts':[]}
    monkeypatch.setattr(routing.AskRouter,'decide',decide)
    response = c.post('/api/memory/ask/stream',json={'doc_id':doc_id,'page':1,'question':'为什么要用链式法则','model_mode':'auto'})
    events = sse_events(response)
    assert events[-1]['type']=='done',events[-1]
    result = events[-1]['result']
    assert result['answer']==answer
    assert ''.join(e['text'] for e in events if e['type']=='delta')==answer
    assert len(result['cites'])==1 and result['cites'][0]['verified'] is True
    assert len(calls)==1, 'a valid JSON contract should not regenerate the whole answer'
    assert api.store.one('SELECT answer FROM ask_log WHERE id=?',(result['id'],))['answer']==answer
