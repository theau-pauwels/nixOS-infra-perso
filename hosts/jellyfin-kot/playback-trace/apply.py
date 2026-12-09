#!/usr/bin/env python3
"""Run as root on .21 after isolated Serilog preflight. Restarts the media stack."""
import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET

TOOLS = pathlib.Path('/var/lib/jellyfin-playback-trace')
UNITS = pathlib.Path('/etc/systemd/system.control')
CONFIG = pathlib.Path('/srv/jellyfin/config')
READERS = ['jellyfin-s3-reader@jellyfin-' + k for k in ['movies','shows']]
UNIT = UNITS / 'jellyfin-s3-reader@.service'
BACKUP = TOOLS / 'before-activation'

def run(*args, check=True):
    return subprocess.run(args, check=check, capture_output=True, text=True)

def main():
    assert run('hostname').stdout.strip() == 'jellyfin-kot'
    assert (TOOLS/'preflight-passed').exists(), 'Isolated HTTP logging preflight required'
    assert not BACKUP.exists(), 'Backup already exists; inspect before another activation'
    # Reject unexpected baselines before stopping anything.
    old_unit = UNIT.read_text()
    assert '--tpslimit=1.5 ' in old_unit and '--log-level=NOTICE' in old_unit
    for k in ['movies','shows']:
        assert run('findmnt','-rn','-M','/srv/wd40-cache/jellyfin-'+k,'-o','FSTYPE').stdout.strip()=='fuse.rclone'
    default = json.loads((CONFIG/'logging.default.json').read_text())
    spec = importlib.util.spec_from_file_location('logging_config',TOOLS/'make-logging.py')
    module = importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    logging = module.configuration(default, '/var/log/jellyfin-playback')
    encoding = ET.parse(CONFIG/'encoding.xml')
    keyframes = encoding.getroot().find('AllowOnDemandMetadataBasedKeyframeExtractionForExtensions')
    assert keyframes is not None
    keyframes.clear()
    BACKUP.mkdir(mode=0o700)
    for name in ['logging.json','encoding.xml']:
        source = CONFIG/name
        if source.exists():shutil.copy2(source,BACKUP/name)
        else:(BACKUP/(name+'.absent')).touch()
    shutil.copy2(UNIT,BACKUP/'reader.service')
    logdir = pathlib.Path('/var/log/jellyfin-playback')
    logdir.mkdir(mode=0o700,exist_ok=True);os.chown(logdir,999,999);logdir.chmod(0o700)
    python = pathlib.Path('/nix/store/60m4rxhg2fldqaak400c0lry96ijrzqn-python3-3.13.13/bin/python3')
    run('nix-store','--add-root',str(TOOLS/'python-package'),'--indirect','--realise',str(python.parent.parent))
    # Stop Jellyfin before its compatibility binds and original FUSE readers.
    run('systemctl','stop','jellyfin-s3-compat.target')
    try:
        run('systemctl','--user','--machine=root@.host','stop',
            'rclone-wd40@jellyfin-movies','rclone-wd40@jellyfin-shows',check=False)
        for k in ['movies','shows']:
            assert run('systemctl','--user','--machine=root@.host','is-active','rclone-wd40@jellyfin-'+k,check=False).returncode != 0
        run('systemctl','--user','--machine=root@.host','reset-failed',
            'rclone-wd40@jellyfin-movies','rclone-wd40@jellyfin-shows',check=False)
        run('systemctl','stop',*READERS)
        new = old_unit.replace('--tpslimit=1.5 ', '--tpslimit=2.5 ').replace('--log-level=NOTICE',
            '--log-level=DEBUG --use-json-log --log-file=/var/log/jellyfin-playback/rclone-%i.log '
            '--log-file-max-size=25Mi --log-file-max-backups=2 --log-file-max-age=7d')
        UNIT.write_text(new)
        (CONFIG/'logging.json').write_text(json.dumps(logging,indent=2)+'\n')
        os.chown(CONFIG/'logging.json',999,999);(CONFIG/'logging.json').chmod(0o600)
        encoding.write(CONFIG/'encoding.xml',encoding='utf-8',xml_declaration=True)
        os.chown(CONFIG/'encoding.xml',999,999)
        metrics = UNITS/'jellyfin-playback-metrics.service'
        metrics.write_text(f'''[Unit]
Description=Local cache telemetry for Jellyfin playback diagnosis
After=jellyfin-s3-reader@jellyfin-movies.service jellyfin-s3-reader@jellyfin-shows.service
[Service]
ExecStart={python} {TOOLS}/cache-metrics.py
Restart=on-failure
RestartSec=10
UMask=0077
Nice=10
MemoryMax=64M
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ReadWritePaths=/var/log/jellyfin-playback
[Install]
WantedBy=multi-user.target
''')
        drop = UNITS/'multi-user.target.d/93-playback-metrics.conf'
        drop.parent.mkdir(exist_ok=True)
        drop.write_text('[Unit]\nWants=jellyfin-playback-metrics.service\n')
        run('systemctl','daemon-reload')
        run('systemd-analyze','verify',str(UNIT),str(metrics))
        run('systemctl','start','jellyfin-s3-compat.target')
        run('systemctl','start','jellyfin-playback-metrics')
        assert run('systemctl','is-active','jellyfin').stdout.strip()=='active'
        print('Activated HTTP timing, bounded S3/cache logs, 2.5 req/s per reader and no on-demand MKV keyframe extraction.')
    except BaseException:
        # Restore the known configuration before starting the cached stack again.
        run('systemctl','stop','jellyfin-s3-compat.target',check=False)
        run('systemctl','stop',*READERS,check=False)
        shutil.copy2(BACKUP/'reader.service',UNIT)
        for name in ['logging.json','encoding.xml']:
            if (BACKUP/name).exists():shutil.copy2(BACKUP/name,CONFIG/name)
            elif (CONFIG/name).exists():(CONFIG/name).unlink()
        run('systemctl','daemon-reload')
        run('systemctl','start','jellyfin-s3-compat.target',check=False)
        raise

if __name__ == '__main__':main()
