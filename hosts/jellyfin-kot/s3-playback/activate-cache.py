#!/usr/bin/env python3
"""Overlay the catalogue paths without unmounting old readers or open file descriptors."""
import os
import pathlib
import subprocess

def run(*args):
    return subprocess.check_output(args, text=True).strip()
assert run('hostname') == 'jellyfin-kot'
pid = run('systemctl', 'show', '-p', 'MainPID', '--value', 'jellyfin')
assert int(pid) > 0
for kind in ['movies', 'shows']:
    source = f'/srv/wd40-cache/jellyfin-{kind}'
    assert run('findmnt', '-rn', '-M', source, '-o', 'FSTYPE') == 'fuse.rclone'
    assert os.access(source, os.R_OK)
# Persist future startup through the existing catalogue compatibility service.
prepare = '''#!/bin/sh
set -eu
export PATH=/run/current-system/sw/bin:/run/wrappers/bin
systemctl start jellyfin-s3-reader@jellyfin-movies.service jellyfin-s3-reader@jellyfin-shows.service
mkdir -p /srv/nas/jellyfin/movies /srv/nas/jellyfin/shows
for kind in movies shows; do
 source=/srv/wd40-cache/jellyfin-$kind
 test "$(findmnt -rn -M "$source" -o FSTYPE)" = fuse.rclone
 for target in /srv/wd40/jellyfin-$kind /srv/nas/jellyfin/_NEED-REWORK/$kind; do
  mkdir -p "$target"
  if ! findmnt -rn -M "$target" >/dev/null; then
   mount --bind "$source" "$target"
   mount -o remount,bind,ro "$target"
  fi
 done
done
'''
pathlib.Path('/etc/jellyfin-s3-compat/prepare-mounts.sh').write_text(prepare)
cleanup = '''#!/bin/sh
set -eu
export PATH=/run/current-system/sw/bin:/run/wrappers/bin
for kind in shows movies; do
 for target in /srv/nas/jellyfin/_NEED-REWORK/$kind /srv/wd40/jellyfin-$kind; do
  while findmnt -rn -M "$target" >/dev/null; do
   test "$(findmnt -rn -M "$target" -o FSTYPE | head -n 1)" = fuse.rclone
   umount "$target"
  done
 done
done
'''
pathlib.Path('/etc/jellyfin-s3-compat/unmount.sh').write_text(cleanup)
# Hot transition: leave both original mounts and their active descriptors alive.
for kind in ['movies', 'shows']:
    source = f'/srv/wd40-cache/jellyfin-{kind}'
    target = f'/srv/nas/jellyfin/_NEED-REWORK/{kind}'
    if os.stat(source).st_dev != os.stat(target).st_dev:
        subprocess.run(['mount', '--bind', source, target], check=True)
        subprocess.run(['mount', '-o', 'remount,bind,ro', target], check=True)
    assert os.stat(source).st_dev == os.stat(target).st_dev
    # Verify propagation into the already-running Jellyfin mount namespace.
    assert os.stat('/proc/' + pid + '/root' + target).st_dev == os.stat(source).st_dev
subprocess.run(['systemctl', '--user', '--machine=root@.host', 'disable',
                'rclone-wd40@jellyfin-movies', 'rclone-wd40@jellyfin-shows'], check=True)
assert run('systemctl', 'show', '-p', 'MainPID', '--value', 'jellyfin') == pid
print('Cached catalogue paths active; Jellyfin PID unchanged:', pid)
print('Old readers retained until shutdown; do not stop them during playback.')
