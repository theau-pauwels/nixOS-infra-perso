#!/usr/bin/env python3
"""Run as root on arr-nix. Change only the idle film writer; preserve series uploads."""
import pathlib
import subprocess

def run(*args):
    return subprocess.check_output(args, text=True).strip()
assert run('hostname') == 'arr-nix'
cache = pathlib.Path('/var/cache/rclone/movies')
assert run('findmnt', '-rn', '-M', '/var/cache/rclone', '-o', 'FSTYPE') == 'ext4'
# No open cache objects, dirty data, or metadata: otherwise do not touch the writer.
assert not any(p.is_file() for p in cache.rglob('*')), 'Film cache is not empty'
unit = run('systemctl', 'show', '-p', 'FragmentPath', '--value', 'rclone-wd40-movies')
line = next(x for x in pathlib.Path(unit).read_text().splitlines() if x.startswith('ExecStart='))
assert '--tpslimit=4 ' in line
pin = pathlib.Path('/var/lib/jellyfin-playback-tuning')
pin.mkdir(mode=0o700, exist_ok=True)
subprocess.run(['nix-store', '--add-root', str(pin / 'rclone-package'), '--indirect',
                '--realise', str(pathlib.Path(line.split('=', 1)[1].split()[0]).parent.parent)], check=True)
folder = pathlib.Path('/etc/systemd/system.control/rclone-wd40-movies.service.d')
folder.mkdir(parents=True, exist_ok=True)
subprocess.run(['systemctl', 'stop', 'radarr'], check=True)
try:
    assert not any(p.is_file() for p in cache.rglob('*')), 'Film cache changed; abort'
    (folder / '80-playback-budget.conf').write_text(
        '[Service]\nExecStart=\n' + line.replace('--tpslimit=4 ', '--tpslimit=2 ') + '\n')
    subprocess.run(['systemctl', 'daemon-reload'], check=True)
    subprocess.run(['systemctl', 'restart', 'rclone-wd40-movies'], check=True)
finally:
    subprocess.run(['systemctl', 'start', 'radarr'], check=True)
print('Film writer 2 req/s; series writer unchanged at 4 req/s. Cache preserved.')
