"""Root-only supervisor for approved workers. Never runs user-supplied commands."""
import argparse
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import shutil
import subprocess
import time
import urllib.request

from dotenv import dotenv_values

from .state import State, PROVIDERS, STRONG_DAILY_CALLS


SYSTEMD = Path('/etc/systemd/system')
ENV_DIR = Path('/etc/knotera-accounts')


def run(args):
    result = subprocess.run(args, capture_output=True, timeout=60)
    if result.returncode:
        raise RuntimeError('Service operation failed')


def attempt(args):
    """A service operation that may find nothing left to do (a unit already gone, a uid already out of the set)."""
    subprocess.run(args, capture_output=True, timeout=60)


def private_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write(text)
    os.chmod(path, 0o600)


def environment(values):
    return '\n'.join(k + '="' + str(v).replace('\\', '\\\\').replace('"', '\\"') + '"' for k, v in values.items()) + '\n'


def safe_secret(value):
    if not isinstance(value, str) or len(value) > 512 or any(ord(ch) < 33 or ord(ch) > 126 for ch in value):
        raise ValueError('Invalid setting')
    return value


def isolate_worker_network(uid):
    # Native nftables works without the legacy xt_owner/xt_multiport modules.
    # An inet output hook protects both IPv4 and IPv6 before UFW accepts traffic.
    prefix=['nft']
    def exists(args):
        return subprocess.run(prefix+args,capture_output=True).returncode==0
    if not exists(['list','table','inet','knotera_accounts']):
        run(prefix+['add','table','inet','knotera_accounts'])
    if not exists(['list','chain','inet','knotera_accounts','workers_out']):
        run(prefix+['add','chain','inet','knotera_accounts','workers_out','{ type filter hook output priority -10; policy accept; }'])
    if not exists(['list','set','inet','knotera_accounts','worker_uids']):
        run(prefix+['add','set','inet','knotera_accounts','worker_uids','{ type uid; }'])
    chain=subprocess.run(prefix+['-j','list','chain','inet','knotera_accounts','workers_out'],capture_output=True,text=True,check=True)
    if 'knotera_worker_isolation' not in chain.stdout:
        run(prefix+['add','rule','inet','knotera_accounts','workers_out','meta','skuid','@worker_uids','tcp','dport',
                    '{ 8766, 8870, 8871, 8900-8999 }','reject','comment','knotera_worker_isolation'])
    entries=subprocess.run(prefix+['-j','list','set','inet','knotera_accounts','worker_uids'],capture_output=True,text=True,check=True)
    current=[]
    for item in json.loads(entries.stdout).get('nftables',[]):
        current.extend(item.get('set',{}).get('elem',[]))
    if uid not in current:
        run(prefix+['add','element','inet','knotera_accounts','worker_uids','{ '+str(uid)+' }'])


def worker_env(state, user, data):
    shared = state.config('shared_jev', {})
    env = {'CLASSROOM_DATA_DIR': str(data), 'CLASSROOM_ALLOWED_HOSTS': 'book.knotera.cn',
           'CLASSROOM_TAILSCALE_LOGIN': user['identity'], 'CLASSROOM_SELF_SERVICE': '1',
           'CLASSROOM_TICNOTE_ENABLED': '0', 'CLASSROOM_REQUIRE_KNOWN_DOCUMENTS': '1',
           'CLASSROOM_ASR_URL': 'http://127.0.0.1:18003', 'CLASSROOM_LLM_URL': 'http://127.0.0.1:1',
           'BOOK_JEV_DAILY_CALLS': '100', 'BOOK_MAX_DAILY_CALLS': str(STRONG_DAILY_CALLS), 'DISCOVER_AUTO': '0',
           'PYTHONDONTWRITEBYTECODE': '1', 'BOOK_MAX_OUTPUT_TOKENS': '12000'}
    for key in ('TYPESAFE_API_KEY', 'TYPESAFE_BASE_URL', 'TYPESAFE_DEFAULT_MODEL'):
        if shared.get(key):
            env[key] = safe_secret(shared[key])
    settings = state.unseal(user['settings'])
    for tier in ('weak', 'strong'):
        item = settings.get(tier, {})
        if not item:
            continue
        if item.get('provider') not in PROVIDERS or not re.fullmatch(r'[A-Za-z0-9_.:/-]{1,160}', item.get('model', '')):
            raise ValueError('Invalid model setting')
        prefix = 'BOOK_USER_' + tier.upper()
        env[prefix + '_BASE'] = PROVIDERS[item['provider']]
        env[prefix + '_MODEL'] = item['model']
        env[prefix + '_KEY'] = safe_secret(item['key'])
    math = settings.get('mathpix', {})
    if math:
        env['MATHPIX_APP_ID'] = safe_secret(math['app_id'])
        env['MATHPIX_APP_KEY'] = safe_secret(math['key'])
    return env


def provision(state, user, code, runtime, root):
    id = user['id']
    if not re.fullmatch(r'[0-9a-f]{32}', id) or user['login'] not in (None, 'friend') or user['role'] != 'user':
        raise ValueError('Invalid account identity')
    unix_name = 'kb-' + id[:20]
    unit_name = 'knotera-account-' + id
    data = root / 'data' / id
    friend = user['login'] == 'friend'
    if friend:
        unix_name = 'knotera-friend'
        unit_name = 'knotera-friend'
        data = Path('/srv/knotera-beta/data/friend')
    else:
        # The supervisor's 0077 umask must not block traversal to tenant-owned
        # children. Other workers cannot list this parent or enter a 0700 child.
        data.parent.mkdir(parents=True,exist_ok=True,mode=0o711)
        os.chmod(data.parent,0o711)
    try:
        unix = pwd.getpwnam(unix_name)
    except KeyError:
        run(['useradd', '--system', '--user-group', '--home-dir', str(data), '--shell', '/usr/sbin/nologin', unix_name])
        unix = pwd.getpwnam(unix_name)
    data.mkdir(parents=True, exist_ok=True)
    os.chown(data, unix.pw_uid, unix.pw_gid)
    os.chmod(data, 0o700)
    isolate_worker_network(unix.pw_uid)
    if not user['backend']:
        with state.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            used = {int(r[0].rsplit(':', 1)[-1]) for r in c.execute('SELECT backend FROM users WHERE login IS NULL AND backend IS NOT NULL')}
            port = next(p for p in range(8900, 9000) if p not in used)
            c.execute('UPDATE users SET backend=?,identity=? WHERE id=?',
                      ('http://127.0.0.1:' + str(port), secrets.token_urlsafe(32), id))
        user = state.user(id)
    port = int(user['backend'].rsplit(':', 1)[-1])
    if (port != 8870 if friend else not 8900 <= port < 9000) or not re.fullmatch(r'[A-Za-z0-9_-]{40,64}', user['identity']):
        raise ValueError('Invalid worker endpoint')
    envfile = ENV_DIR / (id + '.env')
    private_write(envfile, environment(worker_env(state, user, data)))
    unit = f'''[Unit]
Description=Knotera email account {id}
After=network.target
[Service]
User={unix_name}
Group={unix_name}
WorkingDirectory={code}
EnvironmentFile={envfile}
ExecStart={runtime}/bin/python -m uvicorn classroom.api:app --host {'172.17.0.1' if friend else '127.0.0.1'} --port {port} --no-access-log --log-level warning
Restart=on-failure
RestartSec=5
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
ReadWritePaths={data}
InaccessiblePaths={root}/control
MemoryMax=700M
CPUQuota=75%
TasksMax=96
[Install]
WantedBy=multi-user.target
'''
    (SYSTEMD / (unit_name + '.service')).write_text(unit)
    run(['systemctl', 'daemon-reload'])
    run(['systemctl', 'enable', unit_name])
    run(['systemctl', 'restart', unit_name])
    request = urllib.request.Request(user['backend'] + '/api/health', headers={'Host': 'book.knotera.cn', 'Tailscale-User-Login': user['identity']})
    for _ in range(30):
        try:
            with urllib.request.urlopen(request, timeout=2) as response:
                if json.load(response).get('status') == 'ok':
                    with state.connect() as c:
                        c.execute("UPDATE users SET worker_status='ready',applied=?,error='' WHERE id=?", (user['desired'], id))
                    return
        except OSError:
            pass
        time.sleep(.5)
    raise RuntimeError('Worker did not become healthy')


def teardown(state, user, root):
    """Removes an email account that deleted itself (`status='deleting'`, gateway `delete_account`) for good: its
    service and unit, the environment file with its keys, every file of its library, its system user and its place in
    the workers' firewall set, then its sessions, codes, quota and row. Each step finds nothing to do when it is done
    already, so an interrupted teardown is finished on the next round."""
    id = user['id']
    if not re.fullmatch(r'[0-9a-f]{32}', id) or user['login'] is not None or user['role'] != 'user' or user['status'] != 'deleting':
        raise ValueError('Invalid account identity')
    unit_name = 'knotera-account-' + id
    unit = SYSTEMD / (unit_name + '.service')
    if unit.exists():
        attempt(['systemctl', 'disable', '--now', unit_name])
        unit.unlink()
        run(['systemctl', 'daemon-reload'])
    (ENV_DIR / (id + '.env')).unlink(missing_ok=True)
    data = Path(root) / 'data' / id
    if data.is_symlink():
        data.unlink()
    elif data.exists():
        shutil.rmtree(data)
    unix_name = 'kb-' + id[:20]
    try:
        uid = pwd.getpwnam(unix_name).pw_uid
    except KeyError:
        uid = None
    if uid is not None:
        attempt(['nft', 'delete', 'element', 'inet', 'knotera_accounts', 'worker_uids', '{ ' + str(uid) + ' }'])
        run(['userdel', unix_name])
    with state.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        c.execute('DELETE FROM sessions WHERE user_id=?', (id,))
        if user['email']:
            c.execute('DELETE FROM challenges WHERE email=?', (user['email'],))
        c.execute('DELETE FROM config WHERE key=?', ('quota:' + id,))
        c.execute("DELETE FROM users WHERE id=? AND status='deleting'", (id,))
    state.audit('system', 'account_deleted', id)


def active_accounts(secret):
    request = urllib.request.Request('http://172.17.0.1:8871/account/api/internal/activity',
                                    headers={'Host': 'book.knotera.cn', 'X-Knotera-Gateway': secret})
    with urllib.request.urlopen(request, timeout=3) as response:
        return set(json.load(response)['active'])


def has_background_job(user):
    if not user['backend']:
        return False
    request = urllib.request.Request(user['backend'] + '/api/health', headers={'Host': 'book.knotera.cn', 'Tailscale-User-Login': user['identity']})
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            return bool(json.load(response).get('active_job'))
    except OSError:
        return False


def serve(args):
    state = State(args.control)
    secret = state.config('gateway_secret')
    retry_after = {}
    quota_after = {}
    network_after = {}
    while True:
        try:
            active = active_accounts(secret)
            with state.connect() as c:
                users = [dict(r) for r in c.execute("SELECT * FROM users WHERE role='user'")]
            for user in users:
                id = user['id']
                if not re.fullmatch(r'[0-9a-f]{32}', id):
                    continue
                if user['status'] == 'deleting':
                    # a request still going through the gateway finishes first
                    if id in active or retry_after.get(id, 0) > time.time():
                        continue
                    try:
                        teardown(state, user, Path(args.root))
                    except Exception as exc:
                        print('Account teardown retry: ' + type(exc).__name__, flush=True)
                        retry_after[id] = time.time() + 60
                    continue
                if user['status'] != 'approved':
                    if user['backend'] and user['worker_status'] != 'stopped':
                        run(['systemctl', 'stop', 'knotera-friend' if user['login']=='friend' else 'knotera-account-' + id])
                        with state.connect() as c:
                            c.execute("UPDATE users SET worker_status='stopped' WHERE id=?", (id,))
                    continue
                if network_after.get(id,0) < time.time():
                    name='knotera-friend' if user['login']=='friend' else 'kb-'+id[:20]
                    try:
                        isolate_worker_network(pwd.getpwnam(name).pw_uid)
                        network_after[id]=time.time()+60
                    except KeyError:
                        pass
                if id in active or retry_after.get(id, 0) > time.time():
                    continue
                if quota_after.get(id, 0) < time.time():
                    data = Path('/srv/knotera-beta/data/friend') if user['login']=='friend' else Path(args.root) / 'data' / id
                    size = sum(p.stat().st_size for p in data.rglob('*') if p.is_file() and not p.is_symlink()) if data.exists() else 0
                    state.set_config('quota:' + id, size)
                    quota_after[id] = time.time() + 60
                if user['worker_status'] != 'ready' or user['desired'] != user['applied']:
                    if has_background_job(user):
                        continue
                    try:
                        with state.connect() as c:
                            c.execute("UPDATE users SET worker_status='preparing',error='' WHERE id=?", (id,))
                        provision(state, user, Path(args.code), Path(args.runtime), Path(args.root))
                        state.audit('system', 'worker_updated', id)
                    except Exception:
                        retry_after[id] = time.time() + 180
                        with state.connect() as c:
                            c.execute("UPDATE users SET worker_status='error',error='个人服务启动失败，管理员可检查服务日志。' WHERE id=?", (id,))
        except Exception as exc:
            # Only the exception class is logged; settings/credentials never are.
            print('Account supervisor retry: ' + type(exc).__name__, flush=True)
        time.sleep(5)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--control', default='/srv/knotera-accounts/control')
    parser.add_argument('--root', default='/srv/knotera-accounts')
    parser.add_argument('--code', required=True)
    parser.add_argument('--runtime', required=True)
    args = parser.parse_args()
    if os.geteuid() != 0:
        raise SystemExit('Root required for isolated services')
    serve(args)
