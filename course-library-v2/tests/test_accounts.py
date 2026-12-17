"""Security boundary tests use disposable account state and a fake mail transport."""
import json
import os
import secrets
import time

import bcrypt
from fastapi.testclient import TestClient
import httpx
import pytest

os.environ.setdefault('KNOTERA_GATEWAY_SECRET', 'test-proxy-secret')
os.environ.setdefault('KNOTERA_ACCOUNTS_DIR', '/tmp/knotera-test-import-' + secrets.token_hex(8))
from accounts import gateway as g
from accounts.state import State
from accounts.provision import worker_env


@pytest.fixture
def client(tmp_path, monkeypatch):
    s=State(tmp_path)
    monkeypatch.setattr(g,'state',s)
    monkeypatch.setattr(g,'busy',{})
    s.set_config('mail',{'key':'re_fake_key','sender':'noreply@notify.example.com','tested':True,'enabled':True})
    with TestClient(g.app,base_url='https://book.knotera.cn',headers={'X-Knotera-Gateway':g.PROXY_SECRET,'X-Knotera-Client-IP':'203.0.113.1','Origin':'https://book.knotera.cn'}) as c:
        yield c,s


def add_user(s,id='user1',role='user',status='approved',email='test@example.com'):
    with s.connect() as c:
        c.execute('INSERT INTO users(id,email,password,role,status,created,backend,identity,worker_status) VALUES(?,?,?,?,?,?,?,?,?)',
                  (id,email,bcrypt.hashpw(b'a-long-test-password',bcrypt.gensalt(rounds=4)).decode(),role,status,time.time(),'http://127.0.0.1:8900','fixed-secret','ready'))
    return s.user(id)


def login(c,s,id='user1'):
    token,csrf=s.new_session(id)
    c.cookies.set(g.COOKIE,token,domain='book.knotera.cn',path='/')
    c.headers['X-CSRF-Token']=csrf
    c.headers['X-Knotera-Account']=id
    return token


def test_closed_registration_and_origin(client):
    c,s=client;s.set_config('mail',{})
    assert c.get('/account/api/status').json()['registration_enabled'] is False
    assert c.post('/account/api/register',json={}).status_code==503
    assert c.post('/account/api/login',json={},headers={'Origin':'https://evil.example'}).status_code==403
    assert c.get('/account/api/me',headers={'X-Knotera-Gateway':'spoof'}).status_code==403
    assert c.get('/course-library-v2/',follow_redirects=False).status_code==303


def test_account_page_is_public_but_its_assets_are_fixed(client):
    c,_=client
    page=c.get('/account/')
    assert page.status_code==200 and "style-src 'self'" in page.headers['content-security-policy']
    assert c.get('/account/favicon.svg').headers['content-type'].startswith('image/svg+xml')
    assert c.get('/account/mark.svg').status_code==404
    assert c.get('/account/state.py').status_code==404


def test_beta_host_requires_its_own_origin_and_cookie(client, monkeypatch):
    c,s=client
    monkeypatch.setattr(g,'PUBLIC_HOSTS',frozenset({'book.knotera.cn','knotera.cn'}))
    add_user(s);login(c,s)
    assert c.get('https://knotera.cn/account/api/status').status_code==200
    assert c.get('https://knotera.cn/account/api/me').status_code==401
    assert c.get('/account/api/status',headers={'Host':'evil.example'}).status_code==403
    data={'email':'test@example.com','password':'a-long-test-password'}
    assert c.post('https://knotera.cn/account/api/login',json=data).status_code==403
    r=c.post('https://knotera.cn/account/api/login',json=data,headers={'Origin':'https://knotera.cn'})
    assert r.status_code==200
    cookie=r.headers['set-cookie'].lower()
    assert 'domain=' not in cookie and 'secure' in cookie and 'httponly' in cookie
    assert c.get('https://knotera.cn/account/api/me').json()['id']=='user1'
    assert c.post('/account/api/login',json=data,headers={'Origin':'https://knotera.cn'}).status_code==403
    assert c.post('https://knotera.cn/account/api/login',json=data,headers={'Origin':'https://knotera.cn','Sec-Fetch-Site':'cross-site'}).status_code==403


def test_verification_required_and_replay_blocked(client):
    c,s=client
    data={'email':'Friend@example.com','password':'very-long-test-password','code':'123456','role':'admin','backend':'http://127.0.0.1:8766'}
    assert c.post('/account/api/register',json=data).status_code==422
    s.challenge('friend@example.com','register','123456')
    assert c.post('/account/api/register',json=data).status_code==200
    u=c.get('/account/api/me').json()
    assert u['status']=='approved' and u['email']=='friend@example.com'
    assert u['role']=='user' and not s.user(u['id'])['backend']
    assert u['worker_status']=='waiting' and not u['reason']
    assert bcrypt.checkpw(data['password'].encode(), s.user(u['id'])['password'].encode())
    assert c.get('/api/library').status_code==403
    assert c.get('/account/api/admin/users').status_code==403
    assert c.post('/account/api/register',json=data).status_code==422


def test_direct_registrants_are_visible_only_to_admin(client):
    c,s=client
    s.challenge('new@example.com','register','123456')
    assert c.post('/account/api/register',json={'email':'new@example.com','password':'very-long-test-password','code':'123456'}).status_code==200
    registered=c.get('/account/api/me').json()
    assert c.get('/account/api/admin/users').status_code==403
    add_user(s,'admin','admin',email='admin@example.com');login(c,s,'admin')
    response=c.get('/account/api/admin/users')
    row=next(u for u in response.json()['users'] if u['id']==registered['id'])
    assert row['email']=='new@example.com' and row['status']=='approved'
    assert row['created']==registered['created'] and row['worker_status']=='waiting'
    assert 'password' not in row and 'very-long-test-password' not in response.text
    assert s.user(row['id'])['password'] not in response.text
    assert c.get('/account/api/admin/users',headers={'Host':'knotera.cn'}).status_code==403


def test_registration_capacity_is_atomic_and_does_not_consume_losing_code(client,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    c,s=client
    monkeypatch.setattr(g,'MAX_EMAIL_ACCOUNTS',1)
    emails=['first@example.com','second@example.com']
    for email in emails:s.challenge(email,'register','123456')
    barrier=Barrier(2)
    def register(email):
        with TestClient(g.app,base_url='https://book.knotera.cn',headers=dict(c.headers)) as other:
            barrier.wait(timeout=10)
            return email,other.post('/account/api/register',json={'email':email,'password':'very-long-test-password','code':'123456'}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(register,emails))
    assert sorted(status for _,status in results)==[200,503]
    loser=next(email for email,status in results if status==503)
    with s.connect() as con:
        assert con.execute("SELECT count(*) FROM users WHERE status='approved'").fetchone()[0]==1
        assert con.execute('SELECT count(*) FROM challenges WHERE email=?',(loser,)).fetchone()[0]==1
    assert c.post('/account/api/code',json={'email':'third@example.com','purpose':'register'}).status_code==503
    with s.connect() as con:con.execute("UPDATE users SET status='suspended'")
    assert c.post('/account/api/register',json={'email':loser,'password':'very-long-test-password','code':'123456'}).status_code==200


def test_restore_respects_direct_registration_capacity(client,monkeypatch):
    c,s=client
    monkeypatch.setattr(g,'MAX_EMAIL_ACCOUNTS',1)
    add_user(s,'admin','admin',email='admin@example.com')
    with s.connect() as con:con.execute("UPDATE users SET login='owner' WHERE id='admin'")
    add_user(s);add_user(s,'stopped',status='suspended',email='stopped@example.com');login(c,s,'admin')
    assert c.post('/account/api/admin/users/stopped',json={'status':'approved'}).status_code==422
    assert s.user('stopped')['status']=='suspended'


def test_verification_attempt_budget(client):
    c,s=client;s.challenge('test@example.com','reset','123456')
    for _ in range(5):
        with s.connect() as con:
            with pytest.raises(Exception):s.consume_challenge(con,'test@example.com','reset','000000')
    with s.connect() as con:
        with pytest.raises(Exception):s.consume_challenge(con,'test@example.com','reset','123456')
        assert con.execute('SELECT attempts FROM challenges').fetchone()[0]==6


def test_email_code_is_not_returned_and_expiry_is_enforced(client,monkeypatch):
    c,s=client;sent=[]
    async def fake_mail(email,subject,text):sent.append((email,text))
    monkeypatch.setattr(g,'send_mail',fake_mail)
    r=c.post('/account/api/code',json={'email':'test@example.com','purpose':'register'})
    assert r.status_code==200 and len(sent)==1 and 'code' not in r.json()
    with s.connect() as con:
        row=con.execute('SELECT * FROM challenges').fetchone()
        import re
        code=re.search(r'\b[0-9]{6}\b',sent[0][1]).group()
        assert code not in row['digest'] and code not in r.text
        con.execute('UPDATE challenges SET expires=?',(time.time()-1,))
    assert c.post('/account/api/register',json={'email':'test@example.com','password':'very-long-password','reason':'这是一个测试申请','code':code}).status_code==422


def test_secrets_encrypted_and_ssrf_denied(client):
    c,s=client;add_user(s);login(c,s)
    data={'weak':{'provider':'deepseek','model':'deepseek-chat','key':'test-secret-must-not-be-readable'},'mathpix':{'app_id':'my-app','key':'my-math-secret'}}
    assert c.post('/account/api/settings',json=data).status_code==200
    public=c.get('/account/api/me').text
    assert 'test-secret-must-not-be-readable' not in public and 'my-math-secret' not in public
    with s.connect() as con:
        assert 'test-secret' not in con.execute('SELECT settings FROM users').fetchone()[0]
    assert b'test-secret-must-not-be-readable' not in s.db.read_bytes()
    data['weak']['provider']='http://169.254.169.254'
    assert c.post('/account/api/settings',json=data).status_code==422
    assert c.post('/account/api/settings',json={},headers={'X-CSRF-Token':'spoof'}).status_code==403
    settings=s.unseal(s.user('user1')['settings']);assert settings['weak']['provider']=='deepseek'
    s.set_config('shared_jev',{'TYPESAFE_API_KEY':'shared-jev'})
    user=s.user('user1');env=worker_env(s,user,s.root/'isolated')
    assert env['BOOK_USER_WEAK_KEY']=='test-secret-must-not-be-readable'
    assert env['TYPESAFE_API_KEY']=='shared-jev'
    assert 'BIGMODEL_API_KEY' not in env and 'QWEN_MAX_API_KEY' not in env and 'TICNOTE_APPKEY' not in env


def test_user_sees_own_usage_and_can_sign_out_other_devices(client):
    c,s=client;add_user(s);login(c,s);other,_=s.new_session('user1')
    s.set_config('quota:user1',512*1024**2)
    me=c.get('/account/api/me').json()
    assert me['sessions']==2 and me['usage']=={'storage':512*1024**2,'storage_limit':10*1024**3,'upload_limit':g.UPLOAD_LIMIT,'strong_daily_calls':g.STRONG_DAILY_CALLS}
    assert c.post('/account/api/sessions/others',json={},headers={'X-CSRF-Token':'spoof'}).status_code==403
    assert c.post('/account/api/sessions/others',json={}).status_code==200
    assert s.session(other) is None and c.get('/account/api/me').json()['sessions']==1
    assert c.post('/account/api/admin/quota',json={'storage_gb':20}).status_code==403
    add_user(s,'admin','admin',email='admin@example.com');login(c,s,'admin')
    assert 'usage' not in c.get('/account/api/me').json()
    quota=c.get('/account/api/admin/quota').json()
    assert quota['storage_limit']==10*1024**3 and quota['used']==512*1024**2 and quota['disk']['total']>0
    for bad in (0,501,'20',2.5,True):
        assert c.post('/account/api/admin/quota',json={'storage_gb':bad}).status_code==422
    assert c.post('/account/api/admin/quota',json={'storage_gb':20}).status_code==200
    login(c,s,'user1')
    assert c.get('/account/api/me').json()['usage']['storage_limit']==20*1024**3
    s.set_config('quota:user1',20*1024**3)
    r=c.post('/api/uploads',content=b'x')
    assert r.status_code==413 and '20 GB' in r.json()['detail']
    r=c.post('/api/uploads',content=b'x',headers={'Content-Length':str(g.UPLOAD_LIMIT+1)})
    assert r.status_code==413 and '500 MB' in r.json()['detail']


def test_model_check_uses_own_key_and_explains_failures(client,monkeypatch):
    c,s=client;add_user(s);login(c,s)
    assert c.post('/account/api/settings',json={'weak':{'provider':'deepseek','model':'deepseek-chat','key':'sk-saved'}}).status_code==200
    seen=[]
    def handler(request):
        seen.append(request)
        if request.headers['authorization']!='Bearer sk-saved':
            return httpx.Response(401,json={})
        if request.url.path.endswith('/models'):
            return httpx.Response(200,json={'data':[{'id':'deepseek-chat'},{'id':'deepseek-reasoner'},{'id':'<b>bad</b>'}]})
        if json.loads(request.content)['model']!='deepseek-chat':
            return httpx.Response(400,json={})
        return httpx.Response(200,json={'choices':[{'message':{'content':'好'}}]})
    original=httpx.AsyncClient
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kw: original(transport=httpx.MockTransport(handler),**kw))
    check=lambda **v: c.post('/account/api/settings/test',json={'tier':'weak','provider':'deepseek','model':'deepseek-chat','key':'',**v})
    r=check().json()
    assert r=={'ok':True,'message':'连接成功，模型可以正常回答。','models':['deepseek-chat','deepseek-reasoner']}
    assert {str(v.url) for v in seen}=={'https://api.deepseek.com/v1/models','https://api.deepseek.com/v1/chat/completions'}
    r=check(model='deepseek-chta').json()
    assert not r['ok'] and '找不到这个模型' in r['message']
    r=check(key='sk-typed-but-wrong').json()
    assert not r['ok'] and 'API Key' in r['message'] and 'sk-' not in json.dumps(r)
    # A saved key never travels to another provider, and only listed providers are reachable.
    assert check(provider='openai').status_code==422
    assert check(provider='http://169.254.169.254',key='k').status_code==422
    assert check(tier='mathpix').status_code==422
    assert check(provider=['deepseek']).status_code==422
    assert len(seen)==6


def test_password_reset_revokes_all_sessions(client):
    c,s=client;add_user(s);token=login(c,s);other,_=s.new_session('user1')
    s.challenge('test@example.com','reset','123456')
    assert c.post('/account/api/reset',json={'email':'test@example.com','code':'123456','password':'new-very-long-password'}).status_code==200
    assert s.session(token) is None and s.session(other) is None
    assert c.get('/account/api/me').status_code==401
    assert c.post('/account/api/login',json={'email':'test@example.com','password':'new-very-long-password'}).status_code==200


def test_admin_suspend_and_mail_test_gate(client):
    c,s=client;add_user(s,'admin','admin',email='admin@example.com');add_user(s);login(c,s,'admin')
    token,_=s.new_session('user1')
    assert c.post('/account/api/admin/users/user1',json={'status':'suspended'}).status_code==200
    assert s.session(token) is None
    assert c.post('/account/api/admin/users/admin',json={'status':'suspended'}).status_code==422
    assert c.post('/account/api/admin/mail',json={'sender':'different@example.com','key':'re_new_key','enabled':True}).status_code==422
    assert 're_fake_key' not in c.get('/account/api/admin/mail').text


def test_upstream_identity_headers_and_stale_tab(client):
    c,s=client;add_user(s);login(c,s)
    seen=[]
    def upstream(request):
        seen.append(request)
        return httpx.Response(200,content=b'<html><head></head><body>private</body></html>',headers={'Content-Type':'text/html'})
    with TestClient(g.app,base_url='https://book.knotera.cn',headers=dict(c.headers),cookies=c.cookies) as second:
        import asyncio
        old=g.app.state.client
        g.app.state.client=httpx.AsyncClient(transport=httpx.MockTransport(upstream))
        try:
            r=second.get('/course-library-v2/',headers={'Tailscale-User-Login':'owner-spoof','Authorization':'Basic private'})
            assert r.status_code==200 and 'data-account="user1"' in r.text
            assert seen[-1].headers['Tailscale-User-Login']=='fixed-secret'
            assert 'cookie' not in seen[-1].headers and 'authorization' not in seen[-1].headers
            assert second.post('/api/documents',headers={'X-Knotera-Account':'another-user'},content=b'x').status_code==409
            second.headers.pop('X-Knotera-Account')
            assert second.post('/api/documents',content=b'x').status_code==403
        finally:g.app.state.client=old


def test_beta_origin_is_validated_before_canonical_upstream_forwarding(client, monkeypatch):
    c,s=client
    monkeypatch.setattr(g,'PUBLIC_HOSTS',frozenset({'book.knotera.cn','knotera.cn'}))
    add_user(s)
    token,_=s.new_session('user1')
    c.cookies.set(g.COOKIE,token,domain='knotera.cn',path='/')
    c.headers['X-Knotera-Account']='user1'
    seen=[]
    def upstream(request):
        seen.append(request)
        if request.headers.get('origin') != 'https://' + request.headers['host']:
            return httpx.Response(403,json={'detail':'请求来源不匹配。'})
        return httpx.Response(200,json={'materials':[]})
    old=g.app.state.client
    g.app.state.client=httpx.AsyncClient(transport=httpx.MockTransport(upstream))
    try:
        for method in ('GET','POST'):
            r=c.request(method,'https://knotera.cn/api/studia/bootstrap',headers={'Origin':'https://knotera.cn'})
            assert r.status_code==200, (method,r.text,[dict(v.headers) for v in seen])
            assert seen[-1].headers['host']==g.PUBLIC_HOST
            assert seen[-1].headers['origin']=='https://'+g.PUBLIC_HOST
            assert seen[-1].headers['tailscale-user-login']=='fixed-secret'
        assert c.get('https://knotera.cn/api/studia/bootstrap',headers={'Origin':'https://evil.example'}).status_code==403
        assert c.post('https://knotera.cn/api/studia/bootstrap',headers={'Origin':'https://book.knotera.cn'}).status_code==403
        assert len(seen)==2
    finally:g.app.state.client=old


def test_rate_limit_and_pending_cannot_select_worker(client):
    c,s=client;add_user(s,status='pending');login(c,s)
    assert c.get('/api/health',headers={'Tailscale-User-Login':'owner','X-Knotera-Account':'owner'}).status_code==403
    s.limit('test',1,60)
    with pytest.raises(Exception):s.limit('test',1,60)


def test_personal_model_does_not_fallback_to_owner(monkeypatch):
    import asyncio
    from classroom.providers import Spark,ProviderError
    from classroom.routing import max_key
    monkeypatch.setenv('CLASSROOM_SELF_SERVICE','1')
    monkeypatch.setenv('BIGMODEL_API_KEY','owner-secret')
    monkeypatch.setenv('QWEN_MAX_API_KEY','owner-strong-secret')
    monkeypatch.delenv('BOOK_USER_WEAK_KEY',raising=False)
    monkeypatch.delenv('BOOK_USER_STRONG_KEY',raising=False)
    assert max_key()==''
    with pytest.raises(ProviderError,match='自己的轻量模型'):
        asyncio.run(Spark().analyze('test',{}))


def test_personal_weak_and_strong_keys_are_used(monkeypatch,tmp_path):
    import asyncio,json
    from classroom.providers import Spark
    from classroom.routing import AskRouter
    from classroom.store import Store
    monkeypatch.setenv('CLASSROOM_SELF_SERVICE','1')
    for tier,model,key in [('WEAK','small-model','my-weak-key'),('STRONG','large-model','my-strong-key')]:
        monkeypatch.setenv('BOOK_USER_'+tier+'_BASE','https://api.deepseek.com/v1')
        monkeypatch.setenv('BOOK_USER_'+tier+'_MODEL',model)
        monkeypatch.setenv('BOOK_USER_'+tier+'_KEY',key)
    seen=[]
    def handler(request):
        payload=json.loads(request.content);seen.append((payload['model'],request.headers['Authorization']))
        if payload.get('stream'):
            return httpx.Response(200,text='data: '+json.dumps({'choices':[{'delta':{'content':'answer'},'finish_reason':'stop'}]})+'\n\ndata: [DONE]\n\n')
        return httpx.Response(200,json={'choices':[{'message':{'content':'answer'},'finish_reason':'stop'}]})
    original=httpx.AsyncClient
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kw: original(transport=httpx.MockTransport(handler),**kw))
    async def check():
        spark=Spark();assert await spark.analyze('sys',{})=='answer'
        router=AskRouter(Store(tmp_path/'worker'),spark)
        route={'attempts':[]}
        assert ''.join([p async for p in router.max_stream('sys',{},route,None)])=='answer'
    asyncio.run(check())
    assert seen==[('small-model','Bearer my-weak-key'),('large-model','Bearer my-strong-key')]


def test_an_email_account_deletes_itself_with_its_password(client,monkeypatch):
    c,s=client;add_user(s);token=login(c,s);other,_=s.new_session('user1')
    s.update_settings(s.user('user1'),{'weak':{'provider':'deepseek','model':'deepseek-chat','key':'sk-user-secret'}})
    s.challenge('test@example.com','reset','123456')
    assert c.post('/account/api/delete',json={'password':'a-long-test-password'},headers={'X-CSRF-Token':'spoof'}).status_code==403
    r=c.post('/account/api/delete',json={'password':'not-the-password'})
    assert r.status_code==422 and s.user('user1')['status']=='approved'
    r=c.post('/account/api/delete',json={'password':'a-long-test-password'})
    assert r.status_code==200 and '删除' in r.json()['message']
    assert g.COOKIE in r.headers['set-cookie'] and 'Max-Age=0' in r.headers['set-cookie']
    user=s.user('user1')
    assert user['status']=='deleting' and user['settings'] is None
    assert s.session(token) is None and s.session(other) is None
    with s.connect() as con:
        assert con.execute('SELECT count(*) FROM challenges').fetchone()[0]==0
    # nothing lets it back in while its library is being removed
    assert c.get('/account/api/me').status_code==401
    assert c.get('/api/studia/bootstrap').status_code==401
    assert c.post('/account/api/login',json={'email':'test@example.com','password':'a-long-test-password'}).status_code==401
    sent=[]
    async def fake_mail(email,subject,text):sent.append(email)
    monkeypatch.setattr(g,'send_mail',fake_mail)
    assert c.post('/account/api/code',json={'email':'test@example.com','purpose':'reset'}).status_code==200 and sent==[]
    s.challenge('test@example.com','reset','654321')
    assert c.post('/account/api/reset',json={'email':'test@example.com','code':'654321','password':'new-very-long-password'}).status_code==422
    add_user(s,'admin','admin',email='admin@example.com');login(c,s,'admin')
    assert c.post('/account/api/admin/users/user1',json={'status':'approved'}).status_code==422
    assert s.user('user1')['status']=='deleting'


def test_the_owner_and_older_accounts_are_not_deleted_here(client):
    c,s=client;add_user(s,'admin','admin',email='admin@example.com');login(c,s,'admin')
    assert c.post('/account/api/delete',json={'password':'a-long-test-password'}).status_code==422
    assert s.user('admin')['status']=='approved'
    add_user(s,'friend1',email=None)
    with s.connect() as con:
        con.execute("UPDATE users SET login='friend' WHERE id='friend1'")
    login(c,s,'friend1')
    assert c.post('/account/api/delete',json={'password':'a-long-test-password'}).status_code==422
    assert s.user('friend1')['status']=='approved'


def test_the_supervisor_removes_a_deleted_account_for_good(tmp_path,monkeypatch):
    import types
    from accounts import provision as p
    s=State(tmp_path/'control');root=tmp_path/'root';id='a'*32
    add_user(s,id,status='deleting',email='gone@example.com')
    s.new_session(id);s.set_config('quota:'+id,5);s.challenge('gone@example.com','register','123456')
    add_user(s,'b'*32,email='stays@example.com');s.set_config('quota:'+'b'*32,7)
    data=root/'data'/id;(data/'documents').mkdir(parents=True);(data/'documents'/'book.pdf').write_bytes(b'%PDF')
    (data/'link').symlink_to(tmp_path/'control')
    neighbour=root/'data'/('b'*32);neighbour.mkdir();(neighbour/'keep.pdf').write_bytes(b'%PDF')
    monkeypatch.setattr(p,'SYSTEMD',tmp_path/'systemd');monkeypatch.setattr(p,'ENV_DIR',tmp_path/'env')
    unit=tmp_path/'systemd'/('knotera-account-'+id+'.service');unit.parent.mkdir();unit.write_text('[Unit]')
    env=tmp_path/'env'/(id+'.env');env.parent.mkdir();env.write_text('BOOK_USER_WEAK_KEY="sk-user-secret"')
    calls=[];users={'kb-'+id[:20]:4242}
    monkeypatch.setattr(p,'run',lambda args:calls.append(args))
    monkeypatch.setattr(p,'attempt',lambda args:calls.append(args))
    def getpwnam(name):
        if name not in users:raise KeyError(name)
        return types.SimpleNamespace(pw_uid=users[name])
    monkeypatch.setattr(p.pwd,'getpwnam',getpwnam)
    p.teardown(s,s.user(id),root)
    assert not data.exists() and not unit.exists() and not env.exists()
    # a link inside the library is removed, not followed
    assert (tmp_path/'control'/'accounts.sqlite3').exists()
    assert (neighbour/'keep.pdf').exists() and s.user('b'*32) is not None and s.config('quota:'+'b'*32)==7
    assert s.user(id) is None and s.config('quota:'+id) is None
    with s.connect() as con:
        assert con.execute('SELECT count(*) FROM sessions WHERE user_id=?',(id,)).fetchone()[0]==0
        assert con.execute('SELECT count(*) FROM challenges').fetchone()[0]==0
    assert ['systemctl','disable','--now','knotera-account-'+id] in calls and ['systemctl','daemon-reload'] in calls
    assert ['nft','delete','element','inet','knotera_accounts','worker_uids','{ 4242 }'] in calls and ['userdel','kb-'+id[:20]] in calls
    # finishing an interrupted teardown finds nothing left to remove
    users.clear();calls.clear()
    p.teardown(s,{'id':id,'login':None,'role':'user','status':'deleting','email':'gone@example.com'},root)
    assert calls==[]
    for wrong in ({'login':'friend'},{'role':'admin'},{'status':'approved'},{'id':'../../etc'}):
        with pytest.raises(ValueError):
            p.teardown(s,{**{'id':'b'*32,'login':None,'role':'user','status':'deleting','email':None},**wrong},root)
    assert neighbour.exists()


def test_codes_not_used_in_time_do_not_keep_the_address(client):
    c,s=client
    s.challenge('left@example.com','register','123456')
    with s.connect() as con:
        con.execute('UPDATE challenges SET expires=?',(time.time()-1,))
    s.challenge('other@example.com','register','654321')
    with s.connect() as con:
        assert [r[0] for r in con.execute('SELECT email FROM challenges')]==['other@example.com']
        con.execute('UPDATE challenges SET expires=?',(time.time()-1,))
    add_user(s);s.new_session('user1')
    with s.connect() as con:
        assert con.execute('SELECT count(*) FROM challenges').fetchone()[0]==0


def test_the_privacy_policy_and_terms_are_public_pages(client):
    c,s=client
    c.cookies.clear()
    for path,title in (('/account/privacy','隐私政策'),('/account/terms','使用条款')):
        r=c.get(path)
        assert r.status_code==200 and 'text/html' in r.headers['content-type'] and title in r.text
        # the account pages' strict policy: nothing inline runs
        assert "script-src 'self'" in r.headers['content-security-policy'] and '<script' not in r.text and 'style=' not in r.text
    assert '/account/privacy' in c.get('/account/').text and '/account/terms' in c.get('/account/').text
    assert c.get('/account/privacy.html').status_code==404
