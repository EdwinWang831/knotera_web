import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time

import bcrypt
from cryptography.fernet import Fernet
from fastapi import HTTPException

PROVIDERS = {
    'dashscope': 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    'bigmodel': 'https://open.bigmodel.cn/api/paas/v4',
    'deepseek': 'https://api.deepseek.com/v1',
    'siliconflow': 'https://api.siliconflow.cn/v1',
    'openai': 'https://api.openai.com/v1',
    'openrouter': 'https://openrouter.ai/api/v1',
}


def email_address(value):
    value = str(value).strip().lower()
    if len(value) > 254 or not re.fullmatch(r'[a-z0-9.!#$%&\'*+/=?^_`{|}~-]+@[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.[a-z]{2,63}', value):
        raise HTTPException(422, '请输入有效的邮箱地址。')
    return value


def password_hash(value):
    if not isinstance(value, str) or not 12 <= len(value) <= 64 or len(value.encode()) > 72:
        raise HTTPException(422, '密码需要 12–64 个字符，最多 72 字节。')
    if value.lower() in ('password123456', '123456789012', 'qwerty12345678'):
        raise HTTPException(422, '请换一个不容易猜到的密码。')
    return bcrypt.hashpw(value.encode(), bcrypt.gensalt(rounds=12)).decode()


MODEL_NAME = re.compile(r'[A-Za-z0-9_.:/-]{1,160}')


def model_setting(value, previous):
    """Validate one model tier. A blank key keeps the saved key of the same provider."""
    provider = value.get('provider')
    model = str(value.get('model', '')).strip()
    if not isinstance(provider, str) or provider not in PROVIDERS or not MODEL_NAME.fullmatch(model):
        raise HTTPException(422, '请选择服务商并填写有效的模型名称。')
    key = str(value.get('key', '')).strip() or (previous.get('key', '') if previous.get('provider') == provider else '')
    if not key or len(key) > 512 or any(ord(ch) < 33 or ord(ch) > 126 for ch in key):
        raise HTTPException(422, '请填写这个服务商的 API Key。')
    return {'provider': provider, 'model': model, 'key': key}


MAX_EMAIL_ACCOUNTS = 10
# Per email account; the account page shows the same numbers the gateway and workers enforce.
DEFAULT_STORAGE_LIMIT = 10 * 1024**3
UPLOAD_LIMIT = 500 * 1024**2  # per request; workers also cap each PDF at 500 MB (classroom/api.py)
STRONG_DAILY_CALLS = 100


class State:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.db = self.root / 'accounts.sqlite3'
        key = self.root / 'encryption.key'
        if not key.exists():
            fd = os.open(key, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, 'wb') as f:
                f.write(Fernet.generate_key())
        self.cipher = Fernet(key.read_bytes())
        self.hmac_key = hashlib.sha256(key.read_bytes()).digest()
        self.dummy_hash = bcrypt.hashpw(secrets.token_bytes(24), bcrypt.gensalt()).decode()
        with self.connect() as c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY, email TEXT UNIQUE, login TEXT UNIQUE,
                password TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'user',
                status TEXT NOT NULL DEFAULT 'pending', reason TEXT NOT NULL DEFAULT '',
                created REAL NOT NULL, backend TEXT, identity TEXT,
                settings TEXT, desired INTEGER NOT NULL DEFAULT 0, applied INTEGER NOT NULL DEFAULT 0,
                worker_status TEXT NOT NULL DEFAULT 'waiting', error TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY, user_id TEXT NOT NULL, csrf TEXT NOT NULL,
                expires REAL NOT NULL, created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS challenges (
                email TEXT NOT NULL, purpose TEXT NOT NULL, digest TEXT NOT NULL,
                expires REAL NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(email,purpose));
            CREATE TABLE IF NOT EXISTS rate_limits (
                key TEXT NOT NULL, bucket INTEGER NOT NULL, count INTEGER NOT NULL, expires REAL NOT NULL,
                PRIMARY KEY(key,bucket));
            CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS audit (
                id INTEGER PRIMARY KEY, actor TEXT, action TEXT NOT NULL,
                target TEXT, created REAL NOT NULL);
            ''')
        os.chmod(self.db, 0o600)
        # Keep WAL files open across root-supervisor transactions, so their
        # ownership remains with the gateway instead of being recreated by root.
        self._keeper = self.connect()
        self._keeper.execute('SELECT count(*) FROM users').fetchone()

    def connect(self):
        c = sqlite3.connect(self.db, timeout=15)
        c.row_factory = sqlite3.Row
        c.execute('PRAGMA journal_mode=WAL')
        return c

    def seal(self, value):
        return self.cipher.encrypt(json.dumps(value, ensure_ascii=False).encode()).decode()

    def unseal(self, value):
        return json.loads(self.cipher.decrypt(value.encode())) if value else {}

    def digest(self, value):
        return hmac.new(self.hmac_key, str(value).encode(), hashlib.sha256).hexdigest()

    def limit(self, key, count, seconds):
        bucket = int(time.time()) // seconds
        key = self.digest(key)
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            c.execute('INSERT INTO rate_limits VALUES(?,?,1,?) ON CONFLICT(key,bucket) DO UPDATE SET count=count+1', (key, bucket, (bucket + 2) * seconds))
            used = c.execute('SELECT count FROM rate_limits WHERE key=? AND bucket=?', (key, bucket)).fetchone()[0]
            c.execute('DELETE FROM rate_limits WHERE expires < ?', (time.time(),))
        if used > count:
            raise HTTPException(429, '操作过于频繁，请稍后再试。')

    def config(self, key, default=None):
        with self.connect() as c:
            row = c.execute('SELECT value FROM config WHERE key=?', (key,)).fetchone()
        return self.unseal(row[0]) if row else default

    def set_config(self, key, value):
        with self.connect() as c:
            c.execute('INSERT INTO config VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, self.seal(value)))

    def storage_limit(self):
        """Per email account; the owner changes it on the account page."""
        return self.config('storage_limit', DEFAULT_STORAGE_LIMIT)

    def user(self, id):
        with self.connect() as c:
            row = c.execute('SELECT * FROM users WHERE id=?', (id,)).fetchone()
        return dict(row) if row else None

    def audit(self, actor, action, target=None):
        with self.connect() as c:
            c.execute('INSERT INTO audit(actor,action,target,created) VALUES(?,?,?,?)', (actor, action, target, time.time()))

    def challenge(self, email, purpose, code):
        with self.connect() as c:
            # a code not used in time is not kept, nor the address it was sent to
            c.execute('DELETE FROM challenges WHERE expires<?', (time.time(),))
            c.execute('INSERT OR REPLACE INTO challenges VALUES(?,?,?,?,0)',
                      (email, purpose, self.digest(email + ':' + purpose + ':' + code), time.time() + 600))

    def consume_challenge(self, c, email, purpose, code):
        row = c.execute('SELECT * FROM challenges WHERE email=? AND purpose=?', (email, purpose)).fetchone()
        valid = row and row['expires'] > time.time() and row['attempts'] < 5 and hmac.compare_digest(
            row['digest'], self.digest(email + ':' + purpose + ':' + str(code)))
        if not valid:
            c.execute('UPDATE challenges SET attempts=attempts+1 WHERE email=? AND purpose=?', (email, purpose))
            # Persist the failed attempt even though the caller raises an error.
            c.commit()
            raise HTTPException(422, '验证码无效或已过期，请重新获取。')
        c.execute('DELETE FROM challenges WHERE email=? AND purpose=?', (email, purpose))

    def new_session(self, id):
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        now = time.time()
        with self.connect() as c:
            c.execute('DELETE FROM sessions WHERE expires<?', (now,))
            c.execute('DELETE FROM challenges WHERE expires<?', (now,))
            c.execute('INSERT INTO sessions VALUES(?,?,?,?,?)', (self.digest(token), id, csrf, now + 7 * 86400, now))
        return token, csrf

    def session(self, token):
        with self.connect() as c:
            row = c.execute('SELECT u.*,s.csrf FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.expires>?',
                            (self.digest(token or ''), time.time())).fetchone()
        return dict(row) if row else None

    def public(self, user):
        settings = self.unseal(user.get('settings'))
        def model(tier):
            v = settings.get(tier, {})
            return {'provider': v.get('provider', 'dashscope'), 'model': v.get('model', ''), 'configured': bool(v.get('key'))}
        return {'id': user['id'], 'email': user['email'], 'login': user['login'], 'role': user['role'],
                'status': user['status'], 'worker_status': user['worker_status'],
                'reason': user['reason'], 'created': user['created'], 'error': user['error'],
                'settings': {'weak': model('weak'), 'strong': model('strong'),
                             'mathpix': {'app_id': settings.get('mathpix', {}).get('app_id', ''),
                                         'configured': bool(settings.get('mathpix', {}).get('key'))}},
                'legacy': bool(user['login'] and user['role'] == 'admin')}

    def update_settings(self, user, incoming):
        old = self.unseal(user.get('settings'))
        for tier in ('weak', 'strong'):
            if tier not in incoming:
                continue
            v = incoming[tier]
            if not isinstance(v, dict):
                raise HTTPException(422, '模型配置格式不正确。')
            if v.get('clear'):
                old.pop(tier, None)
                continue
            old[tier] = model_setting(v, old.get(tier, {}))
        if 'mathpix' in incoming:
            v = incoming['mathpix']
            if not isinstance(v, dict):
                raise HTTPException(422, 'Mathpix 配置格式不正确。')
            if v.get('clear'):
                old.pop('mathpix', None)
            elif v.get('app_id') or v.get('key'):
                app_id = str(v.get('app_id', '')).strip()
                key = str(v.get('key', '')).strip() or old.get('mathpix', {}).get('key', '')
                if not re.fullmatch(r'[A-Za-z0-9_-]{1,160}', app_id) or not re.fullmatch(r'[A-Za-z0-9_-]{1,512}', key):
                    raise HTTPException(422, '请填写有效的 Mathpix App ID 和 App Key。')
                old['mathpix'] = {'app_id': app_id, 'key': key}
        with self.connect() as c:
            c.execute('UPDATE users SET settings=?,desired=desired+1 WHERE id=?', (self.seal(old), user['id']))
        self.audit(user['id'], 'settings_changed')
