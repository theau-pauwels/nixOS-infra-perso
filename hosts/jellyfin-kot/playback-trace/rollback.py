#!/usr/bin/env python3
"""Explicit maintenance rollback; interrupts playback. Never called by the collector."""
import pathlib
import shutil
import subprocess

ROOT = pathlib.Path('/var/lib/jellyfin-playback-trace')
BACKUP = ROOT/'before-activation'
UNITS = pathlib.Path('/etc/systemd/system.control')
CONFIG = pathlib.Path('/srv/jellyfin/config')

def run(*args, check=True):
    return subprocess.run(args,check=check,capture_output=True,text=True)

def main():
    assert run('hostname').stdout.strip()=='jellyfin-kot'
    assert (BACKUP/'reader.service').is_file()
    run('systemctl','stop','jellyfin-playback-metrics',check=False)
    run('systemctl','stop','jellyfin-s3-compat.target')
    run('systemctl','stop','jellyfin-s3-reader@jellyfin-movies','jellyfin-s3-reader@jellyfin-shows')
    shutil.copy2(BACKUP/'reader.service',UNITS/'jellyfin-s3-reader@.service')
    for name in ['logging.json','encoding.xml']:
        if (BACKUP/name).exists():shutil.copy2(BACKUP/name,CONFIG/name)
        elif (BACKUP/(name+'.absent')).exists() and (CONFIG/name).exists():(CONFIG/name).unlink()
    drop=UNITS/'multi-user.target.d/93-playback-metrics.conf'
    if drop.exists():drop.unlink()
    run('systemctl','daemon-reload')
    run('systemctl','start','jellyfin-s3-compat.target')
    print('Previous logging, keyframe settings and 1.5 req/s cached readers restored.')
    print('Legacy user readers remain stopped. Sustained budget now 10 req/s; cache and catalogue preserved.')

if __name__ == '__main__':main()
