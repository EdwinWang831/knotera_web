"""Exercise two real API processes with separate data roots and proxy identities."""
import hashlib
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import time

import fitz
import httpx
import pytest

APP = Path(__file__).resolve().parents[1]

@pytest.fixture(scope='module')
def workers(tmp_path_factory):
    root = tmp_path_factory.mktemp('isolated-beta')
    processes, clients = [], []
    try:
        for name in ('owner', 'friend'):
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
            env = dict(os.environ, CLASSROOM_DATA_DIR=str(root/name), CLASSROOM_TAILSCALE_LOGIN=name+'-secret',
                CLASSROOM_ALLOWED_HOSTS='testserver', CLASSROOM_TICNOTE_ENABLED='0', CLASSROOM_REQUIRE_KNOWN_DOCUMENTS='1',
                CLASSROOM_LLM_URL='http://127.0.0.1:1', CLASSROOM_ASR_URL='http://127.0.0.1:1',
                DISCOVER_AUTO='0', DISCOVER_WEB_SEARCH='0', BOOK_EMBEDDING='0', TICNOTE_APPKEY='')
            log = (root/(name+'.log')).open('w')
            proc = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'classroom.api:app', '--host', '127.0.0.1', '--port', str(port)], cwd=APP, env=env, stdout=log, stderr=log)
            processes.append((proc,log))
            client = httpx.Client(base_url=f'http://127.0.0.1:{port}', headers={'Host':'testserver','Tailscale-User-Login':name+'-secret'},timeout=15)
            clients.append(client)
            for _ in range(200):
                if proc.poll() is not None: pytest.fail((root/(name+'.log')).read_text())
                try:
                    if client.get('/api/health').status_code == 200: break
                except httpx.TransportError: pass
                time.sleep(.1)
            else: pytest.fail('API worker failed to become healthy')
        yield clients, root
    finally:
        for c in clients: c.close()
        for proc,log in processes:
            proc.terminate()
            try: proc.wait(timeout=10)
            except subprocess.TimeoutExpired: proc.kill();proc.wait()
            log.close()


def pdf_bytes(text):
    with fitz.open() as pdf:
        page=pdf.new_page();page.insert_text((50,60),text)
        return pdf.tobytes()


def test_process_data_isolation(workers):
    (owner,friend),root=workers
    assert friend.get('/api/studia/bootstrap').json()['materials'] == []
    sid=owner.post('/api/library/subjects',json={'name':'Private owner course'}).json()['id']
    uploaded=owner.post(f'/api/library/subjects/{sid}/documents',files={'file':('private.pdf',pdf_bytes('Owner private content'),'application/pdf')})
    assert uploaded.status_code==200,uploaded.text
    record=uploaded.json();doc=record['document_id']
    boot=owner.get('/api/studia/bootstrap').json()
    mid=next(m['material_id'] for m in boot['materials'] if m['document_id']==doc)
    for path in (f'/api/documents/{doc}', f'/api/documents/{doc}/file', f'/api/documents/{doc}/page/1.png', f'/api/documents/{doc}/reader-state', '/api/jobs/owner-private-job'):
        assert friend.get(path).status_code==404,path
    state={'page':1,'annotations':[],'bookmarks':[]}
    assert friend.put(f'/api/documents/{doc}/reader-state',json=state).status_code==404
    assert friend.patch(f'/api/documents/{doc}/reader-state',json={'ops':[{'op':'page','page':1}]}).status_code==404
    assert friend.patch(f'/api/library/materials/{mid}',json={'title':'Changed'}).status_code==404
    assert friend.delete(f'/api/library/materials/{mid}').status_code==404
    assert owner.get('/api/studia/bootstrap').json()==boot
    assert friend.get('/api/studia/bootstrap').json()['materials']==[]
    # Identical PDF digests can exist in both stores without sharing notes or answers.
    body=pdf_bytes('Same PDF in two accounts')
    ids=[c.post('/api/documents',files={'file':('same.pdf',body,'application/pdf')}).json()['id'] for c in (owner,friend)]
    assert ids[0]==ids[1]==hashlib.sha256(body).hexdigest()
    for i,c in enumerate((owner,friend)):
        state={'page':1,'annotations':[{'id':'note','page':1,'text':str(i)}],'bookmarks':[]}
        assert c.put(f'/api/documents/{ids[i]}/reader-state',json=state).status_code==200
        with sqlite3.connect(root/('owner' if i==0 else 'friend')/'classroom.sqlite3') as db:
            db.execute('INSERT INTO ask_log(ts,doc_id,page,question,answer) VALUES(?,?,?,?,?)',(time.time(),ids[i],1,'Question',f'Answer {i}'))
    for i,c in enumerate((owner,friend)):
        assert c.get(f'/api/documents/{ids[i]}/reader-state').json()['annotations'][0]['text']==str(i)
        history=c.get('/api/memory/ask/history',params={'doc_id':ids[i]}).json()['items']
        assert [item['answer'] for item in history]==[f'Answer {i}']


def test_private_integration_and_identity(workers):
    (owner,friend),_=workers
    assert friend.get('/api/health').json()['ticnote_configured'] is False
    for path in ('/api/ticnote/projects','/api/ticnote/projects/123/recordings'):
        assert friend.get(path).status_code==403
    assert friend.post('/api/jobs',json={'document_id':'a'*64,'record_id':'123','mode':'pilot'}).status_code==403
    assert friend.get('/api/health',headers={'Tailscale-User-Login':'owner-secret'}).status_code==403
    assert friend.get('/api/health',headers={'Host':'attacker.example'}).status_code==403
    assert friend.get('/api/studia/bootstrap',headers={'Sec-Fetch-Site':'cross-site'}).status_code==403
