"""Prepare/release the session gateway for an existing Caddy installation; root required.
Secrets, Caddy backups and existing account hashes never enter the release archive.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from accounts.state import State
from accounts.provision import private_write, environment
from dotenv import dotenv_values


def run(args):
    r=subprocess.run(args,capture_output=True,text=True,timeout=120)
    if r.returncode:
        raise RuntimeError('Deployment command failed; inspect private logs')
    return r.stdout.strip()


def parse_site(text):
    spec=importlib.util.spec_from_file_location('beta_accounts',Path(__file__).with_name('beta_accounts.py'))
    beta=importlib.util.module_from_spec(spec);spec.loader.exec_module(beta)
    a,b=beta.block_span(text,r'^book\.knotera\.cn\s*\{')
    return a,b,beta


def prepare(args):
    root=Path(args.root);control=root/'control';private=root/'private'
    private.mkdir(parents=True,exist_ok=True,mode=0o700)
    state=State(control)
    try: user=pwd.getpwnam('knotera-gateway')
    except KeyError:
        run(['useradd','--system','--user-group','--home-dir',str(control),'--shell','/usr/sbin/nologin','knotera-gateway'])
        user=pwd.getpwnam('knotera-gateway')
    text=Path(args.caddyfile).read_text();a,b,beta=parse_site(text);site=text[a:b]
    saved=private/'deployment.json'
    previous=json.loads(saved.read_text()) if saved.exists() else None
    secret=state.config('gateway_secret') or secrets.token_urlsafe(48)
    state.set_config('gateway_secret',secret)
    if not previous:
        x,y=beta.block_span(site,r'^\s*basic_auth\s*\{')
        credentials=dict(re.findall(r'(?m)^\s*(owner|friend)\s+(\$2[aby]\$\S+)\s*$',site[x:y]))
        if set(credentials)!={'owner','friend'}:
            raise RuntimeError('Expected the current owner/friend authentication block')
        fstart,fend=beta.block_span(site,r'^\s*handle @beta_friend\s*\{')
        ostart,oend=beta.block_span(site,r'^\s*handle\s*\{')
        def endpoint(block):
            port=re.search(r'reverse_proxy host\.docker\.internal:(\d+)',block).group(1)
            identity=re.search(r'header_up\s+tailscale-user-login\s+"?([^\s"}]+)',block,re.I).group(1)
            return 'http://172.17.0.1:'+port,identity
        owner_url,owner_id=endpoint(site[ostart:oend]);friend_url,friend_id=endpoint(site[fstart:fend])
        with state.connect() as c:
            for name,role,backend,identity in [('owner','admin',owner_url,owner_id),('friend','user',friend_url,friend_id)]:
                id=hashlib.sha256(('knotera-legacy:'+name).encode()).hexdigest()[:32]
                c.execute("INSERT OR IGNORE INTO users(id,login,password,role,status,created,backend,identity,desired,worker_status) VALUES(?,?,?,?,'approved',?,?,?,?, 'ready')",
                          (id,name,credentials[name],role,time.time(),backend,identity,1 if name=='friend' else 0))
        shared=dotenv_values(Path(args.owner_repo)/'.env')
        state.set_config('shared_jev',{k:v for k,v in shared.items() if k in ('TYPESAFE_API_KEY','TYPESAFE_BASE_URL','TYPESAFE_DEFAULT_MODEL') and v})
        private_write(private/'Caddyfile.before',text)
        friendunit=Path('/etc/systemd/system/knotera-friend.service')
        private_write(private/'knotera-friend.service.before',friendunit.read_text())
        auth_start=site.index('basic_auth')
        auth_start=site.rfind('\n',0,auth_start)+1
        log_start=site.index('\n\tlog {',auth_start)
        route=f'''\t@internal_accounts path /account/api/internal/*
\thandle @internal_accounts {{
\t\trespond 404
\t}}
\thandle {{
\t\treverse_proxy host.docker.internal:8871 {{
\t\t\theader_up X-Knotera-Gateway {secret}
\t\t\theader_up X-Knotera-Client-IP {{remote_host}}
\t\t\theader_up -Tailscale-User-Login
\t\t\theader_up -Authorization
\t\t}}
\t}}
'''
        candidate=text[:a]+site[:auth_start]+route+site[log_start:]+text[b:]
        private_write(private/'Caddyfile.candidate',candidate)
        previous={'site_digest':hashlib.sha256(site.encode()).hexdigest(),'activated':False}
    commit=run(['git','-C',args.repo,'rev-parse',args.commit+'^{commit}'])
    if previous.get('commit') and previous['commit'] != commit:
        with state.connect() as c:
            c.execute("UPDATE users SET desired=desired+1 WHERE role='user'")
    release=root/'releases'/commit
    if not release.exists():
        release.mkdir(parents=True)
        archive=subprocess.Popen(['git','-C',args.repo,'archive',commit,'course-library-v2'],stdout=subprocess.PIPE)
        with tarfile.open(fileobj=archive.stdout,mode='r|') as f:f.extractall(release,filter='data')
        if archive.wait():raise RuntimeError('Release export failed')
    runtime=root/'runtime'
    if not runtime.exists():
        run(['/usr/bin/python3','-m','venv',str(runtime)])
        for packages in (Path(args.owner_repo)/'course-library-v2/.venv/lib').glob('python*/site-packages'):
            shutil.copytree(packages,runtime/'lib'/packages.parent.name/'site-packages',dirs_exist_ok=True)
    code=release/'course-library-v2'
    envfile=Path('/etc/knotera-accounts/gateway.env')
    # The judges' demo is configured by hand in this file (docs/DEMO.md); a new release keeps it.
    demo={k:v for k,v in (dotenv_values(envfile) if envfile.exists() else {}).items() if k.startswith('KNOTERA_DEMO_') and v}
    private_write(envfile,environment({'KNOTERA_ACCOUNTS_DIR':str(control),'KNOTERA_GATEWAY_SECRET':secret,'KNOTERA_PUBLIC_HOSTS':'book.knotera.cn,knotera.cn','PYTHONDONTWRITEBYTECODE':'1',**demo}))
    unit=f'''[Unit]
Description=Knotera account and session gateway
After=network.target
[Service]
User=knotera-gateway
Group=knotera-gateway
WorkingDirectory={code}
EnvironmentFile={envfile}
ExecStart={runtime}/bin/python -m uvicorn accounts.gateway:app --host 172.17.0.1 --port 8871 --no-access-log --log-level warning
Restart=on-failure
RestartSec=3
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths={control}
MemoryMax=600M
TasksMax=96
[Install]
WantedBy=multi-user.target
'''
    Path('/etc/systemd/system/knotera-gateway.service').write_text(unit)
    provision_unit=f'''[Unit]
Description=Knotera isolated account worker supervisor
After=knotera-gateway.service
Requires=knotera-gateway.service
[Service]
WorkingDirectory={code}
ExecStart={runtime}/bin/python -m accounts.provision --code {code} --runtime {runtime} --root {root} --control {control}
Restart=on-failure
RestartSec=5
UMask=0077
[Install]
WantedBy=multi-user.target
'''
    Path('/etc/systemd/system/knotera-account-supervisor.service').write_text(provision_unit)
    for p in [control,*control.iterdir()]:os.chown(p,user.pw_uid,user.pw_gid)
    run(['systemctl','daemon-reload']);run(['systemctl','enable','knotera-gateway'])
    run(['systemctl','restart','knotera-gateway'])
    if previous.get('activated'):
        run(['systemctl','restart','knotera-account-supervisor'])
    run(['ufw','allow','from','172.18.0.0/16','to','172.17.0.1','port','8871','proto','tcp','comment','knotera account gateway caddy only'])
    previous.update(commit=commit,code=str(code),root=str(root))
    private_write(saved,json.dumps(previous))
    print(json.dumps({'prepared':True,'commit':commit,'registration_enabled':False,'control':str(control)}))


def activate(args):
    root=Path(args.root);private=root/'private';state=State(root/'control')
    saved=private/'deployment.json';deployment=json.loads(saved.read_text())
    if deployment['activated']:
        print('Gateway already active; no proxy configuration overwritten');return
    config=Path(args.caddyfile);text=config.read_text();a,b,_=parse_site(text)
    if hashlib.sha256(text[a:b].encode()).hexdigest()!=deployment['site_digest']:
        raise RuntimeError('Site changed since preparation; refusing to overwrite it')
    candidate=(private/'Caddyfile.candidate').read_text()
    run(['docker','cp',str(private/'Caddyfile.candidate'),'caddy:/tmp/knotera-accounts.Caddyfile'])
    run(['docker','exec','caddy','caddy','validate','--config','/tmp/knotera-accounts.Caddyfile','--adapter','caddyfile'])
    try:
        config.write_text(candidate)
        run(['docker','restart','caddy'])
        for _ in range(30):
            try:
                with urllib.request.urlopen('https://book.knotera.cn/account/api/health',timeout=3) as r:
                    if json.load(r).get('status')=='ok':break
            except OSError:pass
            time.sleep(.5)
        else:raise RuntimeError('Gateway health failed')
    except BaseException:
        config.write_text(text);run(['docker','restart','caddy']);raise
    finally:run(['docker','exec','caddy','rm','-f','/tmp/knotera-accounts.Caddyfile'])
    run(['systemctl','enable','--now','knotera-account-supervisor'])
    deployment['activated']=True;private_write(saved,json.dumps(deployment))
    print(json.dumps({'activated':True,'registration_enabled':False,'commit':deployment['commit']}))


def beta_domain(args):
    """Expose the same authenticated gateway on the explicitly configured beta domain."""
    private=Path(args.root)/'private'
    config=Path(args.caddyfile);text=config.read_text()
    if re.search(r'^knotera\.cn\s*\{',text,re.M):
        print('Beta domain already configured; no proxy configuration overwritten');return
    a,b,_=parse_site(text)
    site=text[a:b]
    if 'host.docker.internal:8871' not in site:
        raise RuntimeError('Expected the active account gateway')
    candidate=text+'\n\n'+site.replace('book.knotera.cn {','knotera.cn {',1)+'\n'
    staged=private/'Caddyfile.beta-domain'
    private_write(staged,candidate)
    run(['docker','cp',str(staged),'caddy:/tmp/knotera-beta-domain.Caddyfile'])
    run(['docker','exec','caddy','caddy','validate','--config','/tmp/knotera-beta-domain.Caddyfile','--adapter','caddyfile'])
    private_write(private/('Caddyfile.before-beta-domain-'+str(time.time_ns())),text)
    try:
        config.write_text(candidate)
        run(['docker','restart','caddy'])
    except BaseException:
        config.write_text(text);run(['docker','restart','caddy']);raise
    finally:
        run(['docker','exec','caddy','rm','-f','/tmp/knotera-beta-domain.Caddyfile'])
    print(json.dumps({'beta_domain':'knotera.cn','owner_domain':'book.knotera.cn','proxy_configured':True,'dns_and_https_verification_required':True}))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','activate','beta-domain']);p.add_argument('--repo',default='/srv/knotera/web-accounts');p.add_argument('--commit',default='HEAD');p.add_argument('--owner-repo',default='/srv/knotera/web');p.add_argument('--root',default='/srv/knotera-accounts');p.add_argument('--caddyfile',default='/etc/caddy/Caddyfile');args=p.parse_args()
    if os.geteuid()!=0:raise SystemExit('Root required')
    {'prepare':prepare,'activate':activate,'beta-domain':beta_domain}[args.mode](args)
