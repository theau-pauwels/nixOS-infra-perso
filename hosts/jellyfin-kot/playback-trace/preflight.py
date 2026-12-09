#!/usr/bin/env python3
"""Verify native timing and redaction on an isolated instance, before touching production."""
import importlib.util
import json
import os
import re
import pathlib
import subprocess
import time

TOOLS = pathlib.Path('/var/lib/jellyfin-playback-trace')
WORK = pathlib.Path('/var/tmp/jellyfin-log-preflight-20261209')

def main():
    spec = importlib.util.spec_from_file_location('logging_config',TOOLS/'make-logging.py')
    m = importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    WORK.mkdir(mode=0o700,exist_ok=True)
    for d in ['config','data','cache','log','trace']:(WORK/d).mkdir(exist_ok=True)
    default=json.load(open('/srv/jellyfin/config/logging.default.json'))
    (WORK/'config/logging.default.json').write_text(json.dumps(default))
    (WORK/'config/logging.json').write_text(json.dumps(m.configuration(default,str(WORK/'trace'))))
    for path in [WORK,*WORK.rglob('*')]:os.chown(path,999,999)
    for path in (WORK/'trace').glob('*.log'):path.unlink()
    offsets={f:f.stat().st_size for f in (WORK/'log').glob('*.log')}
    unit='jellyfin-log-preflight-'+str(int(time.time()))
    subprocess.run(['systemd-run','--unit='+unit,'-p','User=jellyfin','-p','Group=jellyfin',
        '-p','PrivateNetwork=yes','-p','MemoryMax=768M','-p','MemorySwapMax=0','-p','CPUQuota=100%',
        '-p','Nice=15','-p','RuntimeMaxSec=100','-p','TimeoutStopSec=15','-p','LimitCORE=0',
        '/nix/store/0w6h8ia13fnkjh6y1xxv329x8q551ajs-jellyfin-10.11.11/bin/jellyfin',
        '--datadir',str(WORK/'data'),'--configdir',str(WORK/'config'),
        '--cachedir',str(WORK/'cache'),'--logdir',str(WORK/'log'),'--nowebclient'],check=True)
    try:
        for n in range(65):
            recent=''
            for f in (WORK/'log').glob('*.log'):
                with f.open() as stream:
                    stream.seek(offsets.get(f,0));recent+=stream.read()
            if 'Main: Startup complete' in recent:break
            time.sleep(1)
        else:raise RuntimeError('Full server startup not observed')
        pid=subprocess.check_output(['systemctl','show',unit,'-p','MainPID','--value'],text=True).strip()
        subprocess.run(['nsenter','-t',pid,'-n','curl','-s','-o','/dev/null',
            'http://127.0.0.1:8096/System/Info/Public?api_key=PLAYBACK_TRACE_CANARY_ONLY'],check=True)
        time.sleep(2)
        trace='\n'.join(f.read_text(errors='replace') for f in (WORK/'trace').glob('*.log'))
        ordinary='\n'.join(f.read_text(errors='replace') for f in (WORK/'log').glob('*.log'))
        assert 'source=Microsoft.AspNetCore.Hosting.Diagnostics' in trace and re.search(r'elapsed_ms=[0-9]',trace),'HTTP timing sink missing'
        assert 'PLAYBACK_TRACE_CANARY_ONLY' not in trace+ordinary,'Query redaction failed'
        assert 'Failed to create/read logger configuration' not in ordinary
        (TOOLS/'preflight-passed').write_text('HTTP request timing and query redaction validated on isolated 10.11.11\n')
        print('PREFLIGHT PASS',flush=True)
        print('\n'.join(trace.splitlines()[-4:]),flush=True)
    finally:subprocess.run(['systemctl','stop',unit],check=True)

if __name__ == '__main__':main()
