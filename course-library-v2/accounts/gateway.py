"""Public authentication gateway. Classroom processes keep separate OS/data identities."""
import asyncio
from contextlib import asynccontextmanager
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import time
from urllib.parse import urlsplit

import bcrypt
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
import httpx

from .state import (State, MAX_EMAIL_ACCOUNTS, MODEL_NAME, PROVIDERS, STRONG_DAILY_CALLS, UPLOAD_LIMIT,
                    email_address, model_setting, password_hash)

COOKIE = '__Host-knotera_session'
PUBLIC_HOST = os.getenv('KNOTERA_PUBLIC_HOST', 'book.knotera.cn')
PUBLIC_HOSTS = frozenset(host.strip() for host in os.getenv('KNOTERA_PUBLIC_HOSTS', PUBLIC_HOST).split(',') if host.strip())
PROXY_SECRET = os.environ['KNOTERA_GATEWAY_SECRET']
# The judges' demo (classroom/demo.py, docs/DEMO.md): its own host, open to anyone without an account, answered by one
# demo worker. Each browser gets a cookie; the worker is told only an opaque visitor id derived from it.
DEMO_HOST = os.getenv('KNOTERA_DEMO_HOST', '').strip().lower()
DEMO_BACKEND = os.getenv('KNOTERA_DEMO_BACKEND', '').strip()
DEMO_IDENTITY = os.getenv('KNOTERA_DEMO_IDENTITY', '').strip()
DEMO_COOKIE = '__Host-knotera_demo'
if DEMO_HOST:
    PUBLIC_HOSTS |= {DEMO_HOST}
state = State(os.environ['KNOTERA_ACCOUNTS_DIR'])
STATIC = Path(__file__).parent
busy = {}


@asynccontextmanager
async def lifespan(app):
    async with httpx.AsyncClient(timeout=httpx.Timeout(600, connect=10), trust_env=False, follow_redirects=False) as c:
        app.state.client = c
        yield


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


@app.middleware('http')
async def security(request, call_next):
    host = request.headers.get('host', '')
    if host not in PUBLIC_HOSTS or not secrets.compare_digest(request.headers.get('x-knotera-gateway', ''), PROXY_SECRET):
        return JSONResponse({'detail': '访问地址未授权。'}, status_code=403)
    if request.method not in ('GET', 'HEAD', 'OPTIONS'):
        if request.headers.get('origin') != 'https://' + host or request.headers.get('sec-fetch-site') == 'cross-site':
            return JSONResponse({'detail': '请求来源不匹配。'}, status_code=403)
    if request.headers.get('sec-fetch-site') == 'cross-site' and request.url.path.startswith('/account/'):
        return JSONResponse({'detail': '不接受跨站请求。'}, status_code=403)
    if DEMO_HOST and host == DEMO_HOST:
        response = await demo(request)
        # the reader's scripts and fonts, which the demo worker lets browsers keep for a few minutes
        cache = response.headers.get('cache-control') if request.url.path.startswith(('/assets/', '/vendor/')) else None
    else:
        response, cache = await call_next(request), None
    response.headers.update({'Cache-Control': cache or 'no-store', 'X-Content-Type-Options': 'nosniff',
                             'Referrer-Policy': 'same-origin', 'X-Frame-Options': 'DENY'})
    if request.url.path.startswith('/account'):
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
    return response


def ip(request):
    # Caddy overwrites this header; no client-provided X-Forwarded-For is trusted.
    try:
        return str(ipaddress.ip_address(request.headers.get('x-knotera-client-ip', '')))
    except ValueError:
        raise HTTPException(403, '访问来源未授权。') from None


def current(request, *, admin=False, mutation=False):
    user = state.session(request.cookies.get(COOKIE))
    if not user or user['status'] in ('suspended', 'deleting'):
        raise HTTPException(401, '请重新登录。')
    if admin and user['role'] != 'admin':
        raise HTTPException(403, '需要管理员权限。')
    if mutation and not secrets.compare_digest(request.headers.get('x-csrf-token', ''), user['csrf']):
        raise HTTPException(403, '页面已过期，请刷新后重试。')
    return user


async def body(request):
    if int(request.headers.get('content-length', '0')) > 16384:
        raise HTTPException(413, '提交内容过大。')
    raw = bytearray()
    async for piece in request.stream():
        raw.extend(piece)
        if len(raw) > 16384:
            raise HTTPException(413, '提交内容过大。')
    try:
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError()
        return value
    except ValueError:
        raise HTTPException(422, '提交格式不正确。') from None


def mail_status():
    cfg = state.config('mail', {})
    return {'sender': cfg.get('sender', ''), 'configured': bool(cfg.get('key')),
            'tested': bool(cfg.get('tested')), 'enabled': bool(cfg.get('enabled') and cfg.get('tested') and cfg.get('key'))}


async def send_mail(email, subject, text):
    cfg = state.config('mail', {})
    if not cfg.get('key') or not cfg.get('sender'):
        raise HTTPException(503, '管理员尚未配置邮件服务。')
    try:
        async with httpx.AsyncClient(timeout=20, trust_env=False) as client:
            r = await client.post('https://api.resend.com/emails',
                                  headers={'Authorization': 'Bearer ' + cfg['key']},
                                  json={'from': cfg['sender'], 'to': [email], 'subject': subject, 'text': text})
        r.raise_for_status()
        if not r.json().get('id'):
            raise ValueError()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, '邮件发送失败，请检查域名验证、发信 Key 和发信额度。') from None


@app.get('/account')
@app.get('/account/')
async def account_page():
    return FileResponse(STATIC / 'index.html')


@app.get('/account/privacy')
async def privacy_page():
    return FileResponse(STATIC / 'privacy.html')


@app.get('/account/terms')
async def terms_page():
    return FileResponse(STATIC / 'terms.html')


@app.get('/account/{asset}')
async def asset(asset: str):
    if asset == 'favicon.svg':
        return FileResponse(STATIC.parent / 'assets' / 'knotera' / 'brand' / 'favicon.svg')
    if asset not in ('account.js', 'account.css', 'session.js'):
        raise HTTPException(404)
    return FileResponse(STATIC / asset)


@app.get('/account/api/status')
async def status():
    cfg=mail_status()
    return {'registration_enabled': cfg['enabled'], 'reset_available': cfg['configured'] and cfg['tested']}


@app.get('/account/api/me')
async def me(request: Request):
    user = current(request)
    value = {**state.public(user), 'csrf': user['csrf']}
    with state.connect() as c:
        value['sessions'] = c.execute('SELECT count(*) FROM sessions WHERE user_id=? AND expires>?', (user['id'], time.time())).fetchone()[0]
    if user['role'] == 'user':
        # Storage is measured by the supervisor about once a minute.
        value['usage'] = {'storage': state.config('quota:' + user['id'], 0), 'storage_limit': state.storage_limit(),
                          'upload_limit': UPLOAD_LIMIT, 'strong_daily_calls': STRONG_DAILY_CALLS}
    return value


@app.post('/account/api/code')
async def code(request: Request):
    state.limit('mail-ip-minute:' + ip(request), 2, 60)
    state.limit('mail-ip-day:' + ip(request), 8, 86400)
    data = await body(request)
    email = email_address(data.get('email', ''))
    purpose = data.get('purpose')
    if purpose not in ('register', 'reset'):
        raise HTTPException(422, '验证码用途不正确。')
    cfg=mail_status()
    if (purpose=='register' and not cfg['enabled']) or (purpose=='reset' and not (cfg['configured'] and cfg['tested'])):
        raise HTTPException(503, '邮件服务暂未开放，请联系管理员。')
    state.limit('mail-email:' + email, 1, 60)
    state.limit('mail-total-day', 80, 86400)
    with state.connect() as c:
        if purpose == 'register' and c.execute("SELECT count(*) FROM users WHERE login IS NULL AND status='approved'").fetchone()[0] >= MAX_EMAIL_ACCOUNTS:
            raise HTTPException(503, '当前注册名额已满，请稍后再试。')
        exists = c.execute('SELECT id,status FROM users WHERE email=?', (email,)).fetchone()
    message = '如果邮箱符合条件，验证码将发送到邮箱，10 分钟内有效。未收到时请检查垃圾邮件。'
    if (purpose == 'reset' and (not exists or exists['status'] == 'deleting')) or (purpose == 'register' and exists):
        return {'message': message}
    value = f'{secrets.randbelow(1000000):06d}'
    state.challenge(email, purpose, value)
    try:
        await send_mail(email, 'Knotera ' + ('注册' if purpose == 'register' else '重置密码') + '验证码',
                        f'你的验证码是 {value}，10 分钟内有效。请勿向他人提供验证码。如果不是你本人操作，请忽略本邮件。')
    except HTTPException:
        with state.connect() as c:
            c.execute('DELETE FROM challenges WHERE email=? AND purpose=?', (email, purpose))
        raise
    return {'message': message}


@app.post('/account/api/register')
async def register(request: Request):
    state.limit('register:' + ip(request), 5, 3600)
    if not mail_status()['enabled']:
        raise HTTPException(503, '邮箱注册暂未开放。')
    data = await body(request)
    email = email_address(data.get('email', ''))
    hashed = await asyncio.to_thread(password_hash, data.get('password'))
    id = secrets.token_hex(16)
    try:
        with state.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            count = c.execute("SELECT count(*) FROM users WHERE login IS NULL AND status='approved'").fetchone()[0]
            if count >= MAX_EMAIL_ACCOUNTS:
                raise HTTPException(503, '当前注册名额已满，请稍后再试。')
            state.consume_challenge(c, email, 'register', data.get('code', ''))
            c.execute("INSERT INTO users(id,email,password,status,created) VALUES(?,?,?,'approved',?)", (id, email, hashed, time.time()))
    except sqlite3.IntegrityError:
        raise HTTPException(422, '无法完成注册，请尝试登录或重新获取验证码。') from None
    state.audit(id, 'registered')
    token, _ = state.new_session(id)
    response = JSONResponse({'message': '注册成功，正在准备你的独立书库。你可以先配置自己的模型服务。'})
    response.set_cookie(COOKIE, token, secure=True, httponly=True, samesite='lax', path='/', max_age=7 * 86400)
    return response


@app.post('/account/api/login')
async def login(request: Request):
    state.limit('login-ip:' + ip(request), 20, 900)
    data = await body(request)
    login = str(data.get('email', '')).strip().lower()[:254]
    state.limit('login-user:' + login, 10, 900)
    with state.connect() as c:
        row = c.execute('SELECT * FROM users WHERE email=? OR login=?', (login, login)).fetchone()
    value = data.get('password', '')
    try:
        valid = await asyncio.to_thread(bcrypt.checkpw, str(value).encode()[:72], (row['password'] if row else state.dummy_hash).encode())
        valid = valid and len(str(value).encode()) <= 72
    except ValueError:
        valid = False
    if not valid or not row or row['status'] in ('suspended', 'deleting'):
        raise HTTPException(401, '账号或密码不正确。')
    token, _ = state.new_session(row['id'])
    state.audit(row['id'], 'login')
    response = JSONResponse({'message': '登录成功。'})
    response.set_cookie(COOKIE, token, secure=True, httponly=True, samesite='lax', path='/', max_age=7 * 86400)
    return response


@app.post('/account/api/logout')
async def logout(request: Request):
    current(request, mutation=True)
    with state.connect() as c:
        c.execute('DELETE FROM sessions WHERE token=?', (state.digest(request.cookies.get(COOKIE)),))
    response = JSONResponse({'message': '已退出。'})
    response.delete_cookie(COOKIE, secure=True, httponly=True, samesite='lax', path='/')
    return response


@app.post('/account/api/reset')
async def reset(request: Request):
    state.limit('reset:' + ip(request), 5, 900)
    data = await body(request)
    email = email_address(data.get('email', ''))
    hashed = await asyncio.to_thread(password_hash, data.get('password'))
    with state.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        state.consume_challenge(c, email, 'reset', data.get('code', ''))
        row = c.execute('SELECT id,status FROM users WHERE email=?', (email,)).fetchone()
        if not row or row['status'] == 'deleting':
            raise HTTPException(422, '无法重置密码。')
        c.execute('UPDATE users SET password=? WHERE id=?', (hashed, row['id']))
        c.execute('DELETE FROM sessions WHERE user_id=?', (row['id'],))
    state.audit(row['id'], 'password_reset')
    return {'message': '密码已更新，请重新登录。'}


@app.post('/account/api/password')
async def change_password(request: Request):
    user = current(request, mutation=True)
    state.limit('password:' + user['id'], 5, 900)
    data = await body(request)
    try:
        valid = await asyncio.to_thread(bcrypt.checkpw, str(data.get('current', '')).encode(), user['password'].encode())
    except ValueError:
        valid = False
    if not valid:
        raise HTTPException(422, '原密码不正确。')
    hashed = await asyncio.to_thread(password_hash, data.get('password'))
    with state.connect() as c:
        c.execute('UPDATE users SET password=? WHERE id=?', (hashed, user['id']))
        c.execute('DELETE FROM sessions WHERE user_id=?', (user['id'],))
    state.audit(user['id'], 'password_changed')
    response = JSONResponse({'message': '密码已更新，请重新登录。'})
    response.delete_cookie(COOKIE, secure=True, httponly=True, samesite='lax', path='/')
    return response


@app.post('/account/api/settings')
async def settings(request: Request):
    user = current(request, mutation=True)
    if user['role'] == 'admin' and user['login']:
        raise HTTPException(422, '现有账号保留原有服务配置；个人服务设置适用于邮箱注册账号。')
    state.limit('settings:' + user['id'], 10, 3600)
    state.update_settings(user, await body(request))
    return {'message': '已保存，服务将在当前任务完成后更新。'}


async def check_model(provider, model, key):
    """One tiny completion with the user's own key, so a wrong key or model name shows before any reading task."""
    base, headers, models = PROVIDERS[provider], {'Authorization': 'Bearer ' + key}, []
    async with httpx.AsyncClient(timeout=httpx.Timeout(30, connect=10), trust_env=False, follow_redirects=False) as client:
        try:
            listed = await client.get(base + '/models', headers=headers)
            if listed.status_code == 200:
                models = sorted({m['id'] for m in listed.json().get('data', []) if isinstance(m, dict) and isinstance(m.get('id'), str) and MODEL_NAME.fullmatch(m['id'])})[:500]
        except (httpx.HTTPError, ValueError, AttributeError, TypeError):
            pass  # Not every provider lists its models; the completion below is what counts.
        try:
            r = await client.post(base + '/chat/completions', headers=headers,
                                  json={'model': model, 'messages': [{'role': 'user', 'content': '请只回答：好'}], 'max_tokens': 8, 'stream': False})
        except httpx.HTTPError:
            return {'ok': False, 'message': '无法连接服务商，请稍后再试。', 'models': models}
    if r.status_code in (401, 403):
        message = 'API Key 无效，或这个 Key 没有使用该模型的权限。'
    elif r.status_code == 402:
        message = '服务商账号余额不足。'
    elif r.status_code == 429:
        message = '服务商限流或额度已用完，请稍后再试。'
    elif r.status_code in (400, 404, 422):
        missing = r.status_code == 404 or (models and model not in models)
        message = '找不到这个模型，请检查模型名称。' if missing else '服务商拒绝了请求，请确认这个模型支持对话。'
    elif r.status_code >= 300:
        message = '服务商暂时不可用，请稍后再试。'
    else:
        try:
            r.json()['choices'][0]['message']
            return {'ok': True, 'message': '连接成功，模型可以正常回答。', 'models': models}
        except (ValueError, KeyError, IndexError, TypeError):
            message = '服务商返回的内容无法识别，请确认它兼容 OpenAI 接口。'
    return {'ok': False, 'message': message, 'models': models}


@app.post('/account/api/settings/test')
async def test_model(request: Request):
    user = current(request, mutation=True)
    if user['role'] == 'admin' and user['login']:
        raise HTTPException(422, '现有账号保留原有服务配置；个人服务设置适用于邮箱注册账号。')
    state.limit('model-test:' + user['id'], 12, 3600)
    data = await body(request)
    tier = data.get('tier')
    if tier not in ('weak', 'strong'):
        raise HTTPException(422, '模型配置格式不正确。')
    item = model_setting(data, state.unseal(user.get('settings')).get(tier, {}))
    return await check_model(item['provider'], item['model'], item['key'])


@app.post('/account/api/sessions/others')
async def logout_others(request: Request):
    user = current(request, mutation=True)
    with state.connect() as c:
        removed = c.execute('DELETE FROM sessions WHERE user_id=? AND token!=?', (user['id'], state.digest(request.cookies.get(COOKIE)))).rowcount
    state.audit(user['id'], 'other_sessions_revoked')
    return {'message': f'已退出其他 {removed} 处登录。' if removed else '没有其他登录中的设备。'}


@app.post('/account/api/delete')
async def delete_account(request: Request):
    """An email account deletes itself, with its password. It is signed out everywhere and its keys are dropped at
    once; the supervisor then removes its service, its library's files and its system user, and last its row
    (`provision.teardown`), usually within a minute. The owner's and other pre-existing accounts are not deleted here."""
    user = current(request, mutation=True)
    if user['role'] == 'admin' or user['login']:
        raise HTTPException(422, '这是书库原有的账号，不能在这里删除，请联系管理员。')
    state.limit('delete:' + user['id'], 5, 900)
    data = await body(request)
    value = str(data.get('password', ''))
    try:
        valid = await asyncio.to_thread(bcrypt.checkpw, value.encode()[:72], user['password'].encode())
        valid = valid and len(value.encode()) <= 72
    except ValueError:
        valid = False
    if not valid:
        raise HTTPException(422, '密码不正确。')
    with state.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        c.execute("UPDATE users SET status='deleting',settings=NULL WHERE id=?", (user['id'],))
        c.execute('DELETE FROM sessions WHERE user_id=?', (user['id'],))
        c.execute('DELETE FROM challenges WHERE email=?', (user['email'],))
    state.audit(user['id'], 'account_deletion_requested')
    response = JSONResponse({'message': '账号已删除。书库里的资料会在几分钟内从服务器上清除。'})
    response.delete_cookie(COOKIE, secure=True, httponly=True, samesite='lax', path='/')
    return response


@app.get('/account/api/admin/users')
async def admin_users(request: Request):
    current(request, admin=True)
    with state.connect() as c:
        rows = c.execute('SELECT * FROM users ORDER BY created DESC LIMIT 300').fetchall()
    return {'users': [state.public(dict(r)) for r in rows]}


@app.post('/account/api/admin/users/{id}')
async def decision(id: str, request: Request):
    admin = current(request, admin=True, mutation=True)
    data = await body(request)
    user = state.user(id)
    status = data.get('status')
    if not user or user['role'] == 'admin' or user['status'] == 'deleting' or status not in ('approved', 'rejected', 'suspended'):
        raise HTTPException(422, '无法修改这个账号。')
    if user['login'] and status == 'rejected':
        raise HTTPException(422, '现有账号无需审核。')
    with state.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        if not user['login'] and status == 'approved' and user['status'] != 'approved':
            count = c.execute("SELECT count(*) FROM users WHERE login IS NULL AND status='approved'").fetchone()[0]
            if count >= MAX_EMAIL_ACCOUNTS:
                raise HTTPException(422, f'当前服务器最多开放 {MAX_EMAIL_ACCOUNTS} 个邮箱账号。')
        c.execute('UPDATE users SET status=? WHERE id=?', (status, id))
        if status != 'approved':
            c.execute('DELETE FROM sessions WHERE user_id=?', (id,))
    state.audit(admin['id'], 'account_' + status, id)
    return {'message': '已更新。'}


@app.get('/account/api/admin/quota')
async def admin_quota(request: Request):
    current(request, admin=True)
    disk = shutil.disk_usage(state.root)
    with state.connect() as c:
        ids = [r[0] for r in c.execute("SELECT id FROM users WHERE role='user'")]
    return {'storage_limit': state.storage_limit(), 'used': sum(state.config('quota:' + id, 0) for id in ids),
            'accounts': MAX_EMAIL_ACCOUNTS, 'upload_limit': UPLOAD_LIMIT, 'disk': {'total': disk.total, 'free': disk.free}}


@app.post('/account/api/admin/quota')
async def set_quota(request: Request):
    admin = current(request, admin=True, mutation=True)
    gb = (await body(request)).get('storage_gb')
    if type(gb) is not int or not 1 <= gb <= 500:
        raise HTTPException(422, '请填写 1–500 之间的整数（GB）。')
    state.set_config('storage_limit', gb * 1024**3)
    state.audit(admin['id'], 'storage_limit_changed')
    return {'message': f'每个账号的存储上限已改为 {gb} GB。'}


@app.get('/account/api/admin/mail')
async def admin_mail(request: Request):
    current(request, admin=True)
    return mail_status()


@app.post('/account/api/admin/mail')
async def configure_mail(request: Request):
    admin = current(request, admin=True, mutation=True)
    data = await body(request)
    old = state.config('mail', {})
    sender = email_address(data.get('sender', ''))
    key = str(data.get('key', '')).strip() or old.get('key', '')
    if not key.startswith('re_') or len(key) > 512 or any(ord(ch) < 33 or ord(ch) > 126 for ch in key):
        raise HTTPException(422, '请填写有效的 Resend 发信 Key。')
    tested = bool(old.get('tested') and key == old.get('key') and sender == old.get('sender'))
    enabled = bool(data.get('enabled'))
    if enabled and not tested:
        raise HTTPException(422, '请先保存配置并成功发送测试邮件，再开放注册。')
    state.set_config('mail', {'sender': sender, 'key': key, 'tested': tested, 'enabled': enabled})
    state.audit(admin['id'], 'mail_configured')
    return mail_status()


@app.post('/account/api/admin/mail/test')
async def test_mail(request: Request):
    admin = current(request, admin=True, mutation=True)
    state.limit('test-mail:' + admin['id'], 3, 3600)
    data = await body(request)
    cfg = state.config('mail', {})
    await send_mail(email_address(data.get('email', '')), 'Knotera 邮件服务测试', '这是一封 Knotera 发信配置测试邮件。收到后，可在管理员页面开放邮箱注册。')
    if state.config('mail', {}) == cfg:
        cfg['tested'] = True
        state.set_config('mail', cfg)
    state.audit(admin['id'], 'mail_test_sent')
    return {'message': '测试邮件已提交，请确认收到了邮件，再开放注册。'}


@app.get('/account/api/health')
async def gateway_health():
    return {'status': 'ok', 'registration_enabled': mail_status()['enabled']}


@app.get('/account/api/internal/activity')
async def activity():
    # Only the local supervisor knows the proxy secret; Caddy strips this path.
    return {'active': [id for id, count in busy.items() if count]}


@app.api_route('/{path:path}', methods=['GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE'])
async def proxy(path: str, request: Request):
    user = state.session(request.cookies.get(COOKIE))
    if not user or user['status'] != 'approved' or not user['backend'] or user['worker_status'] != 'ready':
        if path.startswith('api/'):
            raise HTTPException(401 if not user else 403, '请登录并等待个人服务准备完成；暂停的账号请联系管理员。')
        return RedirectResponse('/account/', status_code=303)
    if path.startswith('account'):
        raise HTTPException(404)
    origin = request.headers.get('origin')
    if origin and origin != 'https://' + request.headers.get('host', ''):
        raise HTTPException(403, '请求来源不匹配。')
    account_header = request.headers.get('x-knotera-account')
    if account_header and account_header != user['id']:
        raise HTTPException(409, '账号已切换，请刷新页面。')
    if path.startswith('api/') and request.method not in ('GET', 'HEAD') and account_header != user['id']:
        raise HTTPException(403, '页面身份已过期，请刷新后重试。')
    state.limit('requests:' + user['id'], 600, 600)
    count = busy.get(user['id'], 0)
    if count >= 32 or sum(busy.values()) >= 96:
        raise HTTPException(429, '正在处理其他请求，请稍后重试。')
    max_bytes = UPLOAD_LIMIT
    if int(request.headers.get('content-length', '0')) > max_bytes:
        raise HTTPException(413, f'单个文件不能超过 {UPLOAD_LIMIT // 1024**2} MB。')
    if user['role'] != 'admin' and path.startswith('api/') and request.method not in ('GET', 'HEAD'):
        state.limit('work:' + user['id'], 120, 3600)
        limit = state.storage_limit()
        if state.config('quota:' + user['id'], 0) >= limit and path.startswith(('api/documents', 'api/uploads', 'api/capture')):
            raise HTTPException(413, f'个人存储已达到 {limit / 1024**3:g} GB 上限，请先删除不需要的资料。')
    # Validate fixed upstreams even if a state entry is damaged.
    url = urlsplit(user['backend'])
    if url.scheme != 'http' or url.hostname not in ('127.0.0.1', '172.17.0.1') or url.path not in ('', '/') or not url.port:
        raise HTTPException(503, '服务配置异常，请联系管理员。')
    headers = {k: v for k, v in request.headers.items() if k.lower() in
               ('content-type', 'accept', 'range', 'if-range', 'if-none-match', 'last-event-id', 'origin', 'sec-fetch-site')}
    headers.update({'Host': PUBLIC_HOST, 'Tailscale-User-Login': user['identity'], 'Accept-Encoding': 'identity'})
    # The gateway validates the browser's public origin above. Workers use a
    # fixed internal host, so their same-origin check must see that same host.
    if origin:
        headers['origin'] = 'https://' + PUBLIC_HOST
    async def upload():
        size = 0
        async for piece in request.stream():
            size += len(piece)
            if size > max_bytes:
                raise HTTPException(413, '上传文件过大。')
            yield piece
    busy[user['id']] = count + 1
    def release():
        busy[user['id']] = max(0, busy.get(user['id'], 1) - 1)
    try:
        query = request.url.query
        target = user['backend'].rstrip('/') + '/' + path + ('?' + query if query else '')
        upstream = await app.state.client.send(app.state.client.build_request(request.method, target, headers=headers, content=upload()), stream=True)
    except httpx.HTTPError:
        release()
        raise HTTPException(503, '个人服务正在启动，请稍后再试。') from None
    except BaseException:
        release()
        raise
    out_headers = {k: v for k, v in upstream.headers.items() if k.lower() in
                   ('content-type', 'content-range', 'accept-ranges', 'etag', 'last-modified', 'content-disposition', 'location')}
    if 'text/html' in upstream.headers.get('content-type', ''):
        try:
            raw = await upstream.aread()
            script = ('<script src="/account/session.js" data-account="' + user['id'] + '" data-owner="' + ('1' if user['role']=='admin' else '0') + '"></script>').encode()
            raw = raw.replace(b'<head>', b'<head>' + script, 1)
            return Response(raw, status_code=upstream.status_code, headers=out_headers)
        finally:
            await upstream.aclose()
            release()
    async def stream():
        try:
            async for chunk in upstream.aiter_bytes():
                yield chunk
        finally:
            await upstream.aclose()
            release()
    return StreamingResponse(stream(), status_code=upstream.status_code, headers=out_headers)


DEMO_PATH = re.compile(r'/|/(?:assets|vendor|api)/[A-Za-z0-9_./-]+')
DEMO_ASK = re.compile(r'/api/memory/ask(?:/stream)?|/api/memory/asks/\d+/visual/repair')
DEMO_ASKS_PER_IP_HOUR = int(os.getenv('KNOTERA_DEMO_ASKS_PER_IP_HOUR', '60'))
DEMO_ASKS_PER_IP_DAY = int(os.getenv('KNOTERA_DEMO_ASKS_PER_IP_DAY', '200'))
DEMO_REQUESTS_PER_VISITOR = int(os.getenv('KNOTERA_DEMO_REQUESTS_PER_VISITOR', '48'))
DEMO_REQUESTS_TOTAL = int(os.getenv('KNOTERA_DEMO_REQUESTS_TOTAL', '192'))
DEMO_NEW_VISITORS_PER_IP_HOUR = int(os.getenv('KNOTERA_DEMO_NEW_VISITORS_PER_IP_HOUR', '120'))
DEMO_NEW_VISITORS_PER_IP_DAY = int(os.getenv('KNOTERA_DEMO_NEW_VISITORS_PER_IP_DAY', '400'))
DEMO_AI_REQUESTS_TOTAL = int(os.getenv('KNOTERA_DEMO_AI_REQUESTS_TOTAL', '16'))
demo_busy = {}
demo_ai_busy = 0


async def demo(request):
    """The judges' demo: no account, a cookie per browser, and the demo worker told only which visitor a request is
    for. Questions are capped per network here; per visitor, for everyone, and the models' daily budgets in the worker."""
    global demo_ai_busy
    path, method = request.url.path, request.method
    if not DEMO_PATH.fullmatch(path) or '..' in path or method not in ('GET', 'HEAD', 'POST', 'PATCH'):
        return JSONResponse({'detail': '演示里没有这个功能。'}, status_code=404)
    url = urlsplit(DEMO_BACKEND)
    if url.scheme != 'http' or url.hostname not in ('127.0.0.1', '172.17.0.1') or url.path not in ('', '/') or not url.port \
            or len(DEMO_IDENTITY) < 32:
        return JSONResponse({'detail': '演示暂未开放。'}, status_code=503)
    cookie = request.cookies.get(DEMO_COOKIE, '')
    token, _, signature = cookie.partition('.')
    fresh = not (re.fullmatch(r'[A-Za-z0-9_-]{43}', token)
                 and re.fullmatch(r'[0-9a-f]{64}', signature)
                 and secrets.compare_digest(signature, state.digest('demo-cookie:' + token)))
    if fresh and path.startswith('/api/'):
        return JSONResponse({'detail': '请刷新页面后再试。'}, status_code=403)   # the page gives the cookie
    if fresh and path == '/':
        # Re-sign an old browser's token on reload, preserving its learner state.
        token = token if re.fullmatch(r'[A-Za-z0-9_-]{43}', token) else secrets.token_urlsafe(32)
    visitor = None if fresh and path != '/' else state.digest('demo:' + token)[:32]
    try:
        address = ip(request)
    except HTTPException:
        return JSONResponse({'detail': '访问来源未授权。'}, status_code=403)
    try:
        state.limit('demo-ip:' + address, 1200, 600)
        if fresh and path == '/':
            state.limit('demo-new-hour:' + address, DEMO_NEW_VISITORS_PER_IP_HOUR, 3600)
            state.limit('demo-new-day:' + address, DEMO_NEW_VISITORS_PER_IP_DAY, 86400)
        if method == 'POST' and DEMO_ASK.fullmatch(path):
            state.limit('demo-ask-hour:' + address, DEMO_ASKS_PER_IP_HOUR, 3600)
            state.limit('demo-ask-day:' + address, DEMO_ASKS_PER_IP_DAY, 86400)
    except HTTPException:
        return JSONResponse({'detail': '这个网络的实时体验次数暂时用完了，请稍后再来；推荐问题还有预先准备的回答。', 'code': 'demo_limit'},
                            status_code=429)
    key = visitor or 'ip:' + address
    if demo_busy.get(key, 0) >= DEMO_REQUESTS_PER_VISITOR or sum(demo_busy.values()) >= DEMO_REQUESTS_TOTAL:
        return JSONResponse({'detail': '演示正忙，请稍后再试。', 'code': 'demo_busy'}, status_code=429)
    ai_request = method == 'POST' and bool(DEMO_ASK.fullmatch(path))
    if ai_request and demo_ai_busy >= DEMO_AI_REQUESTS_TOTAL:
        return JSONResponse({'detail': '回答服务正忙，请稍后再试。', 'code': 'demo_busy'},
                            status_code=429, headers={'Retry-After': '10'})
    if int(request.headers.get('content-length', '0')) > 262144:
        return JSONResponse({'detail': '提交内容过大。'}, status_code=413)
    headers = {k: v for k, v in request.headers.items() if k.lower() in
               ('content-type', 'accept', 'range', 'if-range', 'if-none-match', 'last-event-id', 'sec-fetch-site')}
    headers.update({'Host': DEMO_HOST, 'Tailscale-User-Login': DEMO_IDENTITY, 'Accept-Encoding': 'identity'})
    if request.headers.get('origin'):
        headers['Origin'] = 'https://' + DEMO_HOST
    if visitor:
        headers['X-Knotera-Visitor'] = visitor
    async def body():
        size = 0
        async for piece in request.stream():
            size += len(piece)
            if size > 262144:
                raise HTTPException(413, '提交内容过大。')
            yield piece
    demo_busy[key] = demo_busy.get(key, 0) + 1
    if ai_request:
        demo_ai_busy += 1
    def release():
        global demo_ai_busy
        if ai_request:
            demo_ai_busy -= 1
        demo_busy[key] = max(0, demo_busy.get(key, 1) - 1)
        if not demo_busy[key]:
            demo_busy.pop(key, None)
    try:
        query = request.url.query
        target = DEMO_BACKEND.rstrip('/') + path + ('?' + query if query else '')
        upstream = await app.state.client.send(app.state.client.build_request(method, target, headers=headers, content=body()), stream=True)
    except httpx.HTTPError:
        release()
        return JSONResponse({'detail': '演示服务正在启动，请稍后再试。'}, status_code=503)
    except BaseException:
        release()
        raise
    out_headers = {k: v for k, v in upstream.headers.items() if k.lower() in
                   ('content-type', 'content-range', 'accept-ranges', 'etag', 'last-modified', 'cache-control')}
    async def stream():
        try:
            async for chunk in upstream.aiter_bytes():
                yield chunk
        finally:
            await upstream.aclose()
            release()
    if 'content-security-policy' in upstream.headers:
        out_headers['content-security-policy'] = upstream.headers['content-security-policy']
    response = StreamingResponse(stream(), status_code=upstream.status_code, headers=out_headers)
    if fresh and path == '/':
        response.set_cookie(DEMO_COOKIE, token + '.' + state.digest('demo-cookie:' + token),
                            secure=True, httponly=True, samesite='lax', path='/', max_age=30 * 86400)
    return response
