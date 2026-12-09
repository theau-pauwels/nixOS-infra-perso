#!/usr/bin/env python3
"""Run as root on jellyfin-kot. Stage parallel readers; never restart Jellyfin."""
import pathlib
import shutil
import subprocess

def run(*args):
    return subprocess.check_output(args, text=True).strip()
def write(path, data, mode=0o644):
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(data)
    p.chmod(mode)
assert run('hostname') == 'jellyfin-kot'
assert run('systemctl', 'is-active', 'jellyfin') == 'active'
assert subprocess.run(['mountpoint', '-q', '/var/cache/s3read']).returncode != 0, 'Cache already mounted; do not reinstall live'
backup = pathlib.Path('/var/lib/jellyfin-playback-tuning/before-cache')
backup.mkdir(parents=True, mode=0o700, exist_ok=True)
for name in ['prepare-mounts.sh', 'unmount.sh']:
    dest = backup / name
    if not dest.exists():
        shutil.copy2('/etc/jellyfin-s3-compat/' + name, dest)
units = '/etc/systemd/system.control/'
write(units + 'srv-s3cache.mount', '''[Unit]
Description=NAS backing store for disposable Jellyfin S3 read cache
Wants=network-online.target
After=network-online.target
[Mount]
What=//10.224.20.10/nas
Where=/srv/s3cache
Type=cifs
Options=guest,vers=3.1.1,hard,nosuid,nodev,noexec,uid=0,gid=0,file_mode=0600,dir_mode=0700
TimeoutSec=60
[Install]
WantedBy=multi-user.target
''')
# The preliminary probe mount has no consumers; recreate it with persistent options.
if subprocess.run(['mountpoint', '-q', '/srv/s3cache']).returncode == 0:
    assert run('findmnt', '-rn', '-M', '/srv/s3cache', '-o', 'FSTYPE') == 'cifs'
    subprocess.run(['umount', '/srv/s3cache'], check=True)
subprocess.run(['systemctl', 'daemon-reload'], check=True)
subprocess.run(['systemctl', 'start', 'srv-s3cache.mount'], check=True)
assert run('findmnt', '-rn', '-M', '/srv/s3cache', '-o', 'FSTYPE') == 'cifs'
assert run('findmnt', '-rn', '-M', '/srv/s3cache', '-o', 'SOURCE') == '//10.224.20.10/nas'
folder = pathlib.Path('/srv/s3cache/.cache-jellyfin-s3')
folder.mkdir(mode=0o700, exist_ok=True)
probe = folder / 'sparse-probe'
if probe.exists():
    assert probe.stat().st_size == 1024**3
    probe.unlink()
image = folder / 'cache.img'
if not image.exists():
    with image.open('xb') as f:
        f.truncate(256 * 1024**3)
    subprocess.run(['mkfs.ext4', '-q', '-F', '-m', '0', '-E',
                    'lazy_itable_init=1,lazy_journal_init=1', str(image)], check=True)
else:
    assert image.stat().st_size == 256 * 1024**3
    assert run('blkid', '-p', '-s', 'TYPE', '-o', 'value', str(image)) == 'ext4'
pathlib.Path('/var/cache/s3read').mkdir(exist_ok=True)
write(units + 'var-cache-s3read.mount', '''[Unit]
Description=Bounded 256 GiB disposable S3 read cache on NAS
Requires=srv-s3cache.mount
After=srv-s3cache.mount
BindsTo=srv-s3cache.mount
[Mount]
What=/srv/s3cache/.cache-jellyfin-s3/cache.img
Where=/var/cache/s3read
Type=ext4
Options=loop,_netdev,nosuid,nodev,noexec,noatime
TimeoutSec=90
''')
old = pathlib.Path('/root/.config/systemd/user/rclone-wd40@.service').read_text()
rclone = next(x for x in old.splitlines() if x.startswith('ExecStart=')).split('=', 1)[1].split()[0]
assert pathlib.Path(rclone).is_file()
subprocess.run(['nix-store', '--add-root', '/var/lib/jellyfin-playback-tuning/rclone-package',
                '--indirect', '--realise', str(pathlib.Path(rclone).parent.parent)], check=True)
write(units + 'jellyfin-s3-reader@.service', f'''[Unit]
Description=Cached read-only WD40 S3 reader %i
Requires=var-cache-s3read.mount
After=network-online.target var-cache-s3read.mount
BindsTo=var-cache-s3read.mount
StartLimitIntervalSec=0
[Service]
Type=notify
Environment=PATH=/run/wrappers/bin:/run/current-system/sw/bin
Environment=SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt
ExecStartPre=/run/current-system/sw/bin/install -d -m 0700 /var/cache/s3read/%i /run/jellyfin-s3-reader
ExecStartPre=/run/current-system/sw/bin/install -d -m 0755 /srv/wd40-cache/%i
ExecStart={rclone} mount wd40:%i /srv/wd40-cache/%i --config=/etc/rclone/wd40.conf --cache-dir=/var/cache/s3read/%i --vfs-cache-mode=full --vfs-cache-max-size=96Gi --vfs-cache-max-age=24h --vfs-cache-min-free-space=16Gi --vfs-cache-poll-interval=1m --buffer-size=16Mi --vfs-read-ahead=128Mi --vfs-read-chunk-size=32Mi --vfs-read-chunk-size-limit=256Mi --dir-cache-time=5m --poll-interval=0 --allow-other --default-permissions --uid=1000 --gid=992 --file-perms=0444 --dir-perms=0555 --umask=0022 --s3-no-check-bucket --read-only --tpslimit=1.5 --tpslimit-burst=1 --rc --rc-addr=unix:///run/jellyfin-s3-reader/%i.sock --rc-no-auth --log-level=NOTICE
ExecStop=/run/wrappers/bin/fusermount3 -u /srv/wd40-cache/%i
Restart=on-failure
RestartSec=15
TimeoutStartSec=120
TimeoutStopSec=120
UMask=0077
[Install]
WantedBy=multi-user.target
''')
subprocess.run(['systemctl', 'daemon-reload'], check=True)
subprocess.run(['systemd-analyze', 'verify', units + 'srv-s3cache.mount',
                units + 'var-cache-s3read.mount', units + 'jellyfin-s3-reader@.service'], check=True)
for kind in ['movies', 'shows']:
    subprocess.run(['systemctl', 'start', f'jellyfin-s3-reader@jellyfin-{kind}'], check=True)
print('Parallel cached readers started. Existing media paths and playback untouched.')
print(run('df', '-h', '/var/cache/s3read'))
