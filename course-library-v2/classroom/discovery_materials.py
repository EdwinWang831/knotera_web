"""Resolve linked research files, verify their bytes, and retain provenance.

Search results are leads only. Only matching titles are followed; verified files
linked from the source are attachments, never automatically called the full paper.
"""
import asyncio
import hashlib
import io
import json
import re
import time
import zipfile
import uuid
from types import SimpleNamespace
from urllib.parse import urljoin

import fitz
from fastapi import HTTPException
from fastapi.responses import FileResponse
from lxml import html

from . import capture, discovery_search
from .store import dump

LIMIT = 30 * 1024**2
MAX_FILES = 6
LABELS = {'available': '已获取附件', 'abstract_only': '目前仅找到摘要',
          'not_found': '尚未找到附件', 'failed': '材料获取未完成'}


def candidates(text, base):
    root = html.fromstring(text[:3*1024**2])
    found = {}
    for node in root.xpath('//meta[@content] | //link[@href] | //a[@href]'):
        name = (node.get('name') or node.get('property') or '').lower()
        url = node.get('content') if node.tag == 'meta' else node.get('href')
        label = ' '.join(node.text_content().split())[:160]
        direct = name == 'citation_pdf_url' or node.get('type') == 'application/pdf'
        if not url or not (direct or re.search(r'(?i)\.pdf(?:[?#]|$)|\.pptx(?:[?#]|$)|download|slides|presentation|full.?text|supplement|author.?version|下载|全文|附件|演示文稿', url+' '+label)):
            continue
        try: url = capture.normalize(urljoin(base,url))
        except HTTPException: continue
        if url == base: continue
        found.setdefault(url, {'url':url,'label':label or ('论文 PDF' if direct else '附件'), 'via':base})
    return list(found.values())[:MAX_FILES]


def matching_title(a,b):
    words=lambda s:set(re.findall(r'[a-z0-9]{3,}',s.casefold()))
    x,y=words(a),words(b)
    if len(x)>=5:return len(x&y)/len(x)>=.85
    chinese=lambda s:''.join(re.findall(r'[\u3400-\u9fff]',s))
    x,y=chinese(a),chinese(b)
    return len(x)>=8 and x in y


def verify(body, folder, candidate, final):
    pages=None
    if body.startswith(b'%PDF-'):
        with fitz.open(stream=body,filetype='pdf') as pdf:
            if pdf.needs_pass or not len(pdf): raise ValueError('unreadable PDF')
            pages=len(pdf)
            # Read all page objects, without forcing expensive rendering.
            for page in pdf: _=page.rect
        extension='pdf';kind='PDF'
    elif body.startswith(b'PK'):
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            names=archive.namelist()
            if 'ppt/presentation.xml' not in names or '[Content_Types].xml' not in names: raise ValueError('not PPTX')
            if sum(x.file_size for x in archive.infolist())>200*1024**2: raise ValueError('oversized presentation')
            if not archive.read('ppt/presentation.xml'): raise ValueError('empty presentation')
        extension='pptx';kind='演示文稿'
    else: raise ValueError('not a supported file')
    digest=hashlib.sha256(body).hexdigest();filename=digest+'.'+extension
    folder.mkdir(parents=True,exist_ok=True)
    target=folder/filename
    if not target.exists():
        temporary=folder/(filename+'.'+uuid.uuid4().hex+'.part')
        try:temporary.write_bytes(body);temporary.replace(target)
        finally:temporary.unlink(missing_ok=True)
    return {'id':digest,'file':filename,'label':candidate['label'],'kind':kind,'pages':pages,
            'url':final,'via':candidate['via'],'bytes':len(body),'verified':time.time(),
            'download':'/api/discover/materials/'+filename}


async def resolve(client, url, title, folder, abstract=False):
    files=[];errors=[];seen=set();requests=0
    async def visit(candidate, depth=0):
        nonlocal requests,abstract
        if candidate['url'] in seen or requests>=10 or len(files)>=MAX_FILES:return
        seen.add(candidate['url']);requests+=1
        try:
            final,kind,body,headers=await asyncio.wait_for(capture.fetch(client,candidate['url'],LIMIT),timeout=40)
            if body.startswith((b'%PDF-',b'PK')):
                asset=await asyncio.to_thread(verify,body,folder,candidate,final)
                if not any(x['id']==asset['id'] for x in files):files.append(asset)
            elif 'html' in kind or body.lstrip().startswith(b'<'):
                text=capture.decode(body,headers)
                meta=capture.page_meta(text,final)
                abstract=abstract or '摘要' in meta.get('content_kind','')
                if depth<2:
                    for child in candidates(text,final):await visit(child,depth+1)
            else:raise ValueError('unsupported material')
        except asyncio.CancelledError:raise
        except Exception:
            errors.append({'url':candidate['url'],'message':'未能获取有效文件，可重试或打开来源查看。'})
    await visit({'url':url,'label':'原文 PDF','via':url})
    if not files and discovery_search.enabled():
        try:
            # No recency restriction: older author versions and slides may be relevant.
            results=await discovery_search.search(client,'"'+title[:240]+'" PDF slides',recent=False)
            for item in results:
                if matching_title(title,item['title']):
                    await visit({'url':item['url'],'label':item['title'],'via':'title_search'},1)
        except Exception:errors.append({'url':'','message':'补充材料搜索未完成，可稍后重试。'})
    status='available' if files else 'failed' if errors else 'abstract_only' if abstract else 'not_found'
    label='目前仅有摘要 · 补充检索未完成' if abstract and not files and errors else LABELS[status]
    return {'status':status,'label':label,'checked':time.time(),'files':files,'errors':errors}


def install(app, store, register_bytes, inbox_add):
    folder=store.root/'discovery-assets';gate=asyncio.Semaphore(2);locks={}
    async def complete(ident,force=False,client=None):
        lock=locks.setdefault(ident,asyncio.Lock())
        async with lock:
            row=store.one('SELECT * FROM discover_items WHERE id=?',(ident,))
            if not row:raise HTTPException(404,'没有这条推荐。')
            data=json.loads(row['data']);prior=data.get('materials',{})
            if not force and prior.get('checked',0)>time.time()-3*86400:return prior
            async with gate:
                async def run(c):
                    return await resolve(c,row['url'],row['title'],folder,'摘要' in data.get('content_kind',''))
                if client is None:
                    async with capture.make_client() as c:result=await run(c)
                else:result=await run(client)
            # Keep already verified downloads when an upstream site is temporarily unavailable.
            for old in prior.get('files',[]):
                if (folder/old['file']).exists() and not any(x['id']==old['id'] for x in result['files']):result['files'].append(old)
            if result['files']:result.update(status='available',label=LABELS['available'])
            current=store.one('SELECT data FROM discover_items WHERE id=?',(ident,))
            if current:store.execute('UPDATE discover_items SET data=? WHERE id=?',(dump(json.loads(current['data'])|{'materials':result}),ident))
            return result

    @app.post('/api/discover/items/{ident}/materials')
    async def refresh(ident:str):return await complete(ident,force=True)

    @app.get('/api/discover/materials/{filename}')
    async def download(filename:str):
        if not re.fullmatch(r'[a-f0-9]{64}\.(?:pdf|pptx)',filename) or not (folder/filename).is_file():raise HTTPException(404,'文件不存在。')
        return FileResponse(folder/filename,media_type='application/pdf' if filename.endswith('.pdf') else 'application/vnd.openxmlformats-officedocument.presentationml.presentation',filename=filename)

    @app.post('/api/discover/items/{ident}/materials/{asset_id}/capture')
    async def save(ident:str,asset_id:str):
        row=store.one('SELECT * FROM discover_items WHERE id=?',(ident,))
        if not row:raise HTTPException(404,'没有这条推荐。')
        asset=next((x for x in json.loads(row['data']).get('materials',{}).get('files',[]) if x['id']==asset_id),None)
        if not asset or not re.fullmatch(r'[a-f0-9]{64}\.pdf',asset['file']) or not (folder/asset['file']).is_file():raise HTTPException(422,'只能收藏已获取的 PDF 附件。')
        content=(folder/asset['file']).read_bytes()
        if hashlib.sha256(content).hexdigest()!=asset_id:raise HTTPException(409,'文件已变化，请重新获取。')
        known=store.document(asset_id)
        if known:
            document={'id':known['id'],'name':known['name'],'page_count':len(known['pages']),'usable_pages':sum(bool(p.get('usable')) for p in known['pages'])}
        else:
            document=await asyncio.to_thread(register_bytes,content,row['title']+' · '+asset['label']+'.pdf')
        source={'kind':'pdf','title':row['title'],'parent_url':row['url'],'final_url':asset['url'],'verified':asset['verified']}
        store.execute('INSERT INTO library_sources(document_id,url,data,captured) VALUES(?,?,?,?) ON CONFLICT(document_id) DO NOTHING',(document['id'],asset['url'],dump(source),time.time()))
        return inbox_add(document)|{'source':source}
    return SimpleNamespace(complete=complete)
