#!/usr/bin/env python3
"""Root-only, idempotent Ubuntu VPS supplement. Does not rebuild the VPS bundle."""
import argparse
import copy
import datetime
import grp
import pwd
import json
import os
import pathlib
import shutil
import socket
import sqlite3
import subprocess
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

HERE=pathlib.Path(__file__).parent
APP=pathlib.Path('/var/lib/prowlarr')
ROOT=pathlib.Path('/var/lib/theau-prowlarr-c411')
UNIT=pathlib.Path('/etc/systemd/system/theau-vps-c411-relay.service')
DROP=pathlib.Path('/etc/systemd/system/theau-vps-prowlarr.service.d/30-c411.conf')
DEFINITION=APP/'Definitions/Custom/c411-throttled.yml'
PUBLIC={
    pathlib.Path('/usr/local/lib/theau-prowlarr-c411/relay.py'):HERE/'relay.py',
    pathlib.Path('/etc/theau-vps/c411-rate-limit.json'):HERE/'config.json',
    UNIT:HERE/'theau-vps-c411-relay.service',
    DEFINITION:HERE/'c411-throttled.yml',
}

class API:
    def __init__(self):self.key=ET.parse(APP/'config.xml').findtext('ApiKey')
    def call(self,path,body=None,method=None):
        data=None if body is None else json.dumps(body).encode()
        req=urllib.request.Request('http://127.0.0.1:9696/api/v1/'+path,data=data,method=method,
            headers={'X-Api-Key':self.key,'Content-Type':'application/json'})
        with urllib.request.urlopen(req,timeout=40) as response:
            raw=response.read();return json.loads(raw) if raw else None

def run(*args,check=True):return subprocess.run(args,check=check,capture_output=True,text=True)
def wait_api(api):
    for _ in range(60):
        try:return api.call('system/status')
        except Exception:time.sleep(1)
    raise RuntimeError('Prowlarr startup timeout')
def fields(item):return {f['name']:f.get('value') for f in item['fields']}
def candidates(items):
    return [i for i in items if i.get('definitionName') in ['c411','c411-throttled']
            or fields(i).get('definitionFile') in ['c411','c411-throttled']]
def desired(item):
    i=copy.deepcopy(item);i['definitionName']='c411-throttled'
    for f in i['fields']:
        if f['name']=='definitionFile':f['value']='c411-throttled'
        if f['name']=='baseUrl':f['value']='http://127.0.0.1:9697/'
    return i

def backup(items):
    dest=ROOT/('backup-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
    dest.mkdir(mode=0o700,parents=True)
    (dest/'indexers.json').write_text(json.dumps(items))
    shutil.copy2(APP/'config.xml',dest/'config.xml')
    source=sqlite3.connect('file:'+str(APP/'prowlarr.db')+'?mode=ro',uri=True)
    target=sqlite3.connect(dest/'prowlarr.db');source.backup(target);source.close();target.close()
    originals=[]
    for n,p in enumerate([*PUBLIC,DROP]):
        name='file-'+str(n)
        originals.append({'path':str(p),'file':name,'existed':p.exists()})
        if p.exists():shutil.copy2(p,dest/name)
    (dest/'files.json').write_text(json.dumps(originals))
    for p in dest.iterdir():p.chmod(0o600)
    link=ROOT/'last-backup'
    if link.is_symlink():link.unlink()
    link.symlink_to(dest)
    print('BACKUP',str(dest),flush=True)
    return dest

def restore(dest):
    api=API()
    # Restore native indexer resources before removing a relay still used by them.
    for item in json.loads((dest/'indexers.json').read_text()):
        api.call('indexer/'+str(item['id'])+'?forceSave=true',item,method='PUT')
    originals=json.loads((dest/'files.json').read_text())
    previous_relay=next(x['existed'] for x in originals if x['path']==str(UNIT))
    if previous_relay:run('systemctl','stop','theau-vps-c411-relay',check=False)
    else:run('systemctl','disable','--now','theau-vps-c411-relay',check=False)
    for entry in originals:
        p=pathlib.Path(entry['path'])
        if entry['existed']:
            p.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(dest/entry['file'],p)
        elif p.exists():p.unlink()
    run('systemctl','daemon-reload')
    if previous_relay:run('systemctl','restart','theau-vps-c411-relay')
    run('systemctl','restart','theau-vps-prowlarr')
    wait_api(api)
    api.call('command',{'name':'ApplicationIndexerSync','forceSync':True})
    print('Restored original C411 resources; database contents were not replaced.',flush=True)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--rollback',type=pathlib.Path);args=parser.parse_args()
    os.umask(0o077)
    assert os.geteuid()==0 and socket.gethostname()=='theau-vps'
    ROOT.mkdir(mode=0o700,exist_ok=True)
    account=pwd.getpwnam('prowlarr')
    DEFINITION.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    os.chown(DEFINITION.parent,account.pw_uid,account.pw_gid)
    DEFINITION.parent.chmod(0o700)
    if args.rollback:restore(args.rollback.resolve());return
    api=API();status=wait_api(api)
    assert status['version']=='2.3.5.5327','Revalidate integration tests for the deployed version'
    items=candidates(api.call('indexer'));assert items,'No C411 resources found'
    host=api.call('config/host')
    assert not host['proxyEnabled'],'Proxy egress must be reviewed before using direct relay transport'
    proxies=api.call('indexerproxy')
    for item in items:
        assert not any(set(item.get('tags',[])) & set(p.get('tags',[])) for p in proxies), 'Preserve tagged proxy egress first'
    desired_drop='[Unit]\nWants=theau-vps-c411-relay.service\nAfter=theau-vps-c411-relay.service\n'
    files_changed=any(not p.exists() or p.read_bytes()!=s.read_bytes() for p,s in PUBLIC.items())
    files_changed |= not DROP.exists() or DROP.read_text()!=desired_drop
    settings_changed=any(fields(i).get('definitionFile')!='c411-throttled' or fields(i).get('baseUrl')!='http://127.0.0.1:9697/' for i in items)
    if not files_changed and not settings_changed:
        run('systemctl','is-active','theau-vps-c411-relay','theau-vps-prowlarr')
        print('Already configured; no restart, no API searches, no settings changes.',flush=True);return
    if run('systemctl','is-active','theau-vps-c411-relay',check=False).returncode==0:
        with urllib.request.urlopen('http://127.0.0.1:9697/healthz',timeout=5) as response:
            health=json.load(response)
        busy=health.get('active',health['dispatched']!=health['completed']+health['failed'])
        assert not busy and not health['pending'],'Drain the existing relay before updating its code'
    active=[c for c in api.call('command') if c.get('status') in ['started','queued']]
    assert not active,'Let active Prowlarr commands finish before deployment'
    dest=backup(items)
    try:
        # Short maintenance window: prevent legacy direct C411 requests while changing definitions.
        for item in items:
            if item.get('enable'):
                paused=copy.deepcopy(item);paused['enable']=False
                api.call('indexer/'+str(item['id'])+'?forceSave=true',paused,method='PUT')
        try:group=grp.getgrnam('c411-relay-code')
        except KeyError:
            run('groupadd','--system','c411-relay-code');group=grp.getgrnam('c411-relay-code')
        for p,s in PUBLIC.items():
            p.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            p.write_bytes(s.read_bytes())
            if p==DEFINITION:
                os.chown(p,account.pw_uid,account.pw_gid);p.chmod(0o600)
            elif p==UNIT:
                os.chown(p,0,0);p.chmod(0o600)
            else:
                if p.name=='relay.py':
                    os.chown(p.parent,0,group.gr_gid);p.parent.chmod(0o750)
                os.chown(p,0,group.gr_gid);p.chmod(0o640)
        DROP.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        DROP.write_text(desired_drop);DROP.chmod(0o600)
        run('systemd-analyze','verify',str(UNIT))
        run('systemd-run','--unit=c411-runtime-preflight','--wait','--pipe','--collect',
            '-p','DynamicUser=yes','-p','SupplementaryGroups=c411-relay-code','-p','PrivateNetwork=yes','/usr/bin/python3','-c',
            "import json; compile(open('/usr/local/lib/theau-prowlarr-c411/relay.py').read(),'relay.py','exec'); json.load(open('/etc/theau-vps/c411-rate-limit.json'))")
        run('systemctl','daemon-reload')
        was_active=run('systemctl','is-active','theau-vps-c411-relay',check=False).returncode==0
        run('systemctl','enable','--now','theau-vps-c411-relay')
        if was_active:run('systemctl','restart','theau-vps-c411-relay')
        for attempt in range(30):
            try:
                with urllib.request.urlopen('http://127.0.0.1:9697/healthz',timeout=1) as r:
                    assert json.load(r)['min_interval_seconds']==6.0
                break
            except (OSError,urllib.error.URLError):time.sleep(1)
        else:raise RuntimeError('Relay startup timeout')
        run('systemctl','restart','theau-vps-prowlarr')
        wait_api(api)
        templates=api.call('indexer/schema');assert any(x.get('definitionName')=='c411-throttled' for x in templates)
        for item in items:
            api.call('indexer/'+str(item['id'])+'?forceSave=true',desired(item),method='PUT')
        final={i['id']:i for i in candidates(api.call('indexer'))}
        for original in items:
            current=final[original['id']]
            for k in ['enable','name','tags','appProfileId']:
                assert original.get(k)==current.get(k),k+' changed'
            assert fields(original).get('apikey')==fields(current).get('apikey'),'Credential changed'
            assert fields(current)['baseUrl']=='http://127.0.0.1:9697/'
        api.call('command',{'name':'ApplicationIndexerSync','forceSync':True})
        print('Configured C411 IDs', [i['id'] for i in items], 'with original enabled states, names, profiles, tags and credentials.',flush=True)
        print('No tracker test searches were issued by the deployment.',flush=True)
    except BaseException:
        print('Activation failed; restoring backed-up indexer resources.',flush=True)
        restore(dest)
        raise

if __name__=='__main__':main()
