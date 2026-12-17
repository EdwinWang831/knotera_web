"""Provision per-account Knotera workers behind the existing Caddy Basic auth.
Run prepare/activate as root with the owner's existing Python runtime. Secrets stay
outside Git in the root-only instance configuration. No owner database is copied.
"""
import argparse
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import shutil
import subprocess
import tarfile
import tempfile
import time


def block_span(text, pattern):
    matches = list(re.finditer(pattern, text, re.M))
    if len(matches) != 1:
        raise ValueError('Expected exactly one configuration block')
    match = matches[0]
    start = match.start()
    depth = 0
    opened = False
    for line in text[match.start():].splitlines(keepends=True):
        opened = opened or '{' in line
        depth += line.count('{') - line.count('}')
        start += len(line)
        if opened and depth == 0:
            return match.start(), start
    raise ValueError('Unclosed configuration block')


def account_name(value):
    if not re.fullmatch(r'[a-z][a-z0-9_-]{0,23}', value):
        raise ValueError('Use a lowercase account name of at most 24 characters')
    return value


def add_account(site, username, password_hash, upstream, identity):
    """Keep existing credentials, headers, redirects and logs; match verified auth identity."""
    account_name(username)
    if '# Knotera isolated account:' in site:
        raise ValueError('Already isolated; additional accounts require an explicit routing update')
    if not re.fullmatch(r'\$2[aby]\$[0-9]{2}\$[./A-Za-z0-9]{53}', password_hash):
        raise ValueError('Expected bcrypt password hash')
    if not re.fullmatch(r'[A-Za-z0-9_.:-]+', upstream) or not re.fullmatch(r'[A-Za-z0-9_-]+', identity):
        raise ValueError('Unsafe upstream or backend identity')
    a, b = block_span(site, r'^\s*basic_auth(?:\s+[^\n{]+)?\s*\{')
    auth = site[a:b]
    if re.search(r'^\s*' + re.escape(username) + r'\s+', auth, re.M):
        raise ValueError('Account already exists; do not overwrite credentials')
    closing = auth.rfind('}')
    auth = auth[:closing] + f'    {username} {password_hash}\n\t' + auth[closing:]
    site = site[:a] + auth + site[b:]
    a, b = block_span(site, r'^\s*reverse_proxy\s+[^\n{]+\{')
    owner_proxy = site[a:b].strip()
    route = f'''\t# Knotera isolated account: {username}
\t@beta_{username.replace('-', '_')} expression {{http.auth.user.id}} == "{username}"
\thandle @beta_{username.replace('-', '_')} {{
\t\treverse_proxy {upstream} {{
\t\t\theader_up Tailscale-User-Login {identity}
\t\t}}
\t}}
\thandle {{
''' + '\n'.join('\t\t' + l.strip() for l in owner_proxy.splitlines()) + '\n\t}\n'
    return site[:a] + route + site[b:]


def run(args, **kw):
    result = subprocess.run(args, capture_output=True, text=True, **kw)
    if result.returncode:
        raise RuntimeError(f'Command failed: {args[0]} {args[1] if len(args)>1 else ""}; inspect private deployment logs')
    return result.stdout.strip()


def private_write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write(value)
    os.chmod(path, 0o600)


def ensure_firewall(args):
    host = ipaddress.ip_address(args.host)
    subnet = ipaddress.ip_network(args.proxy_subnet)
    if not host.is_private or not subnet.is_private:
        raise ValueError('Worker and Caddy subnet must be private addresses')
    if shutil.which('ufw') and 'Status: active' in run(['ufw','status']):
        run(['ufw','allow','from',str(subnet),'to',str(host),'port',str(args.port),
             'proto','tcp','comment','knotera-'+args.username+' caddy only'])


def prepare(args):
    from dotenv import dotenv_values
    root = Path(args.root)
    private = root / 'private'
    private.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(private, 0o700)
    state_file = private / (args.username + '.json')
    if state_file.exists():
        state = json.loads(state_file.read_text())
        ensure_firewall(args)
        run(['systemctl','daemon-reload'])
        run(['systemctl','enable','--now',state['unit']])
        print(json.dumps({'prepared':args.username,'commit':state['commit'],'resumed':True}))
        return
    site_text = Path(args.caddyfile).read_text()
    a, b = block_span(site_text, r'^book\.knotera\.cn\s*\{')
    original_site = site_text[a:b]
    if re.search(r'^\s*'+re.escape(args.username)+r'\s+', original_site, re.M):
        raise RuntimeError('That account already exists')
    repo = Path(args.repo).resolve()
    commit = run(['git', '-c', f'safe.directory={repo}', '-C', str(repo), 'rev-parse', args.commit+'^{commit}'])
    runtime = root / 'runtime'
    if not runtime.exists():
        run(['/usr/bin/python3', '-m', 'venv', str(runtime)])
        source = Path(args.owner_repo) / 'course-library-v2/.venv/lib'
        for packages in source.glob('python*/site-packages'):
            dest = runtime / 'lib' / packages.parent.name / 'site-packages'
            shutil.copytree(packages, dest, dirs_exist_ok=True)
    release = root / 'releases' / commit
    if not release.exists():
        release.mkdir(parents=True)
        process = subprocess.Popen(['git','-c',f'safe.directory={repo}','-C',str(repo),'archive',commit,'course-library-v2'],stdout=subprocess.PIPE)
        with tarfile.open(fileobj=process.stdout, mode='r|') as archive:
            archive.extractall(release, filter='data')
        if process.wait():
            raise RuntimeError('Release archive failed')
    # A separate Unix identity cannot traverse the owner's 0700 data directory or 0750 home.
    unix_user = 'knotera-' + args.username
    try:
        user = pwd.getpwnam(unix_user)
    except KeyError:
        run(['useradd','--system','--user-group','--home-dir',str(root/'data'/args.username),'--shell','/usr/sbin/nologin',unix_user])
        user = pwd.getpwnam(unix_user)
    data = root / 'data' / args.username
    data.mkdir(parents=True, exist_ok=True)
    os.chown(data,user.pw_uid,user.pw_gid);os.chmod(data,0o700)
    password = secrets.token_urlsafe(24)
    identity = secrets.token_urlsafe(32)
    password_hash = run(['docker','exec','-i',args.container,'caddy','hash-password'],input=password+'\n')
    candidate_site = add_account(original_site,args.username,password_hash,f'host.docker.internal:{args.port}',identity)
    owner_env = dotenv_values(Path(args.owner_repo)/'.env')
    # Personal recording credentials, SSH credentials and .env files are never inherited.
    permitted = {'BIGMODEL_API_KEY','GLM_API_KEY','QWEN_MAX_API_KEY','DASHSCOPE_API_KEY',
        'QWEN_MAX_BASE_URL','QWEN_MAX_MODEL','TYPESAFE_API_KEY','TYPESAFE_BASE_URL','TYPESAFE_DEFAULT_MODEL'}
    env = {k:v for k,v in owner_env.items() if k in permitted and v}
    env.update(CLASSROOM_DATA_DIR=str(data),CLASSROOM_ALLOWED_HOSTS='book.knotera.cn',
        CLASSROOM_TAILSCALE_LOGIN=identity,CLASSROOM_TICNOTE_ENABLED='0',TICNOTE_APPKEY='',
        CLASSROOM_REQUIRE_KNOWN_DOCUMENTS='1',
        CLASSROOM_LLM_URL='http://127.0.0.1:18001',CLASSROOM_ASR_URL='http://127.0.0.1:18003',
        BOOK_JEV_DAILY_CALLS='100',BOOK_MAX_DAILY_CALLS='30',DISCOVER_AUTO='0',PYTHONDONTWRITEBYTECODE='1')
    env_file = Path('/etc/knotera-beta')/(args.username+'.env')
    # systemd EnvironmentFile accepts double quoted values with escaped quotes/backslashes.
    private_write(env_file,'\n'.join(k+'="'+str(v).replace('\\','\\\\').replace('"','\\"').replace('\n','\\n')+'"' for k,v in env.items())+'\n')
    unit = f'''[Unit]
Description=Knotera isolated account {args.username}
After=network.target
[Service]
User={unix_user}
Group={unix_user}
WorkingDirectory={release}/course-library-v2
EnvironmentFile={env_file}
ExecStart={runtime}/bin/python -m uvicorn classroom.api:app --host {args.host} --port {args.port} --log-level warning --no-access-log
Restart=on-failure
RestartSec=3
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths={data}
MemoryMax=1500M
TasksMax=128
[Install]
WantedBy=multi-user.target
'''
    unit_file=Path('/etc/systemd/system')/('knotera-'+args.username+'.service')
    unit_file.write_text(unit);os.chmod(unit_file,0o644)
    private_write(private/(args.username+'.credentials.json'),json.dumps({'url':'https://book.knotera.cn/course-library-v2/','username':args.username,'password':password},ensure_ascii=False))
    state={'username':args.username,'commit':commit,'unit':unit_file.stem,'port':args.port,'host':args.host,'data':str(data),'backend_identity':identity,
        'site_digest':hashlib.sha256(original_site.encode()).hexdigest(),'candidate_site':candidate_site,'caddyfile':args.caddyfile,'container':args.container,'activated':False}
    private_write(state_file,json.dumps(state))
    ensure_firewall(args)
    run(['systemctl','daemon-reload']);run(['systemctl','enable','--now',unit_file.stem])
    print(json.dumps({'prepared':args.username,'commit':commit,'data':str(data),'credentials_file':str(private/(args.username+'.credentials.json'))}))


def activate(args):
    import base64
    import urllib.request
    root=Path(args.root);state_file=root/'private'/(args.username+'.json');state=json.loads(state_file.read_text())
    if state['activated']:
        print('Already activated; existing credentials preserved');return
    request=urllib.request.Request(f"http://{state['host']}:{state['port']}/api/health",headers={'Host':'book.knotera.cn','Tailscale-User-Login':state['backend_identity']})
    with urllib.request.urlopen(request,timeout=15) as response:
        if json.load(response).get('status')!='ok':raise RuntimeError('New worker not healthy')
    config=Path(state['caddyfile']);text=config.read_text();a,b=block_span(text,r'^book\.knotera\.cn\s*\{')
    if hashlib.sha256(text[a:b].encode()).hexdigest()!=state['site_digest']:
        raise RuntimeError('Public site changed since preparation; do not overwrite it')
    candidate=text[:a]+state['candidate_site']+text[b:]
    stamp=time.strftime('%Y%m%dT%H%M%SZ',time.gmtime());backup=root/'private'/('Caddyfile.before-'+stamp)
    private_write(backup,text);temp=root/'private'/'Caddyfile.candidate';private_write(temp,candidate)
    container=state['container'];run(['docker','cp',str(temp),container+':/tmp/knotera-beta.Caddyfile'])
    run(['docker','exec',container,'caddy','validate','--config','/tmp/knotera-beta.Caddyfile','--adapter','caddyfile'])
    def reload_config(value):
        if re.search(r'(?m)^\s*admin\s+off\s*$', value):
            # Caddy 2.10 does not implement SIGUSR1. With admin disabled,
            # restart the validated configuration (brief shared-gateway downtime).
            run(['docker','restart',container])
        else:
            run(['docker','exec',container,'caddy','reload','--config','/etc/caddy/Caddyfile','--adapter','caddyfile'])
    # Preserve the bind-mounted inode; replacing the file would leave Caddy viewing the old inode.
    try:
        config.write_text(candidate)
        reload_config(candidate)
        credentials=json.loads((root/'private'/(args.username+'.credentials.json')).read_text())
        auth=base64.b64encode((credentials['username']+':'+credentials['password']).encode()).decode()
        live=urllib.request.Request('https://book.knotera.cn/api/health',headers={'Authorization':'Basic '+auth})
        for attempt in range(20):
            try:
                with urllib.request.urlopen(live,timeout=3) as response:
                    if json.load(response).get('status')=='ok':break
            except OSError:
                pass
            time.sleep(.25)
        else:
            raise RuntimeError('Public friend login did not become healthy after reload')
    except BaseException:
        config.write_text(text)
        reload_config(text)
        raise
    finally:
        run(['docker','exec',container,'rm','-f','/tmp/knotera-beta.Caddyfile'])
    state.update(activated=True,backup=str(backup));private_write(state_file,json.dumps(state))
    print(json.dumps({'activated':args.username,'backup':str(backup)}))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','activate']);p.add_argument('--username',type=account_name,default='friend');p.add_argument('--root',default='/srv/knotera-beta');p.add_argument('--repo',default='/srv/knotera/web');p.add_argument('--owner-repo',default='/srv/knotera/web');p.add_argument('--commit',default='HEAD');p.add_argument('--host',default='172.17.0.1');p.add_argument('--proxy-subnet',default='172.18.0.0/16');p.add_argument('--port',type=int,default=8870);p.add_argument('--caddyfile',default='/etc/caddy/Caddyfile');p.add_argument('--container',default='caddy');args=p.parse_args()
    if os.geteuid()!=0:raise SystemExit('Run as root; secrets and service files need private permissions')
    (prepare if args.mode=='prepare' else activate)(args)
