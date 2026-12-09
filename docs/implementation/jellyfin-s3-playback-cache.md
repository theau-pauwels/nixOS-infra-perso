# Jellyfin S3 playback cache (2026-12-09)

Follow-up: an explicitly authorized Jellyfin restart at 22:08 retired the old
readers and activated native HTTP timing. See [playback tracing and current
optimizations](jellyfin-playback-tracing.md); initial hot-transition details below
remain historical context.

## Context and live scope

Jellyfin on `10.224.20.21` serves the existing catalogue from historical paths
`/srv/nas/jellyfin/_NEED-REWORK/{movies,shows}`. These are read-only S3 bind
mounts in a tmpfs compatibility namespace; **`/srv/nas` on this VM is not the
SMB share**. Catalogue paths and IDs must remain unchanged.

Startup was delayed by S3 probes, subtitle extraction, uncached repeated reads,
and nearly continuous full scans: the scan interval was 30 minutes whereas one
scan took 162 minutes. FFmpeg copied HEVC video but converted unsupported audio
for the web client. The observed startup included approximately 16 seconds before
the first initialization segment; subsequent processing was much faster than
real time. This change does not claim an end-to-end startup benchmark.

Applied live without restarting Jellyfin or its original readers:

- Full library scan daily at 04:00 **Jellyfin server local time**, instead of every
  30 minutes. Already-running/queued scans were cancelled separately.
- Disable LUFS analysis, embedded image/screen-grab extraction, chapter/trickplay
  extraction and NFO saving for the movie/series libraries. Existing metadata and
  images remain local under `/srv/jellyfin`; downloaded subtitles are also saved
  locally. Existing library roots, metadata providers and user preferences stay.
- Two parallel read-only S3 mounts with full VFS cache, disk read-ahead and a
  five-minute directory cache. Existing open files retain their original FUSE
  mount; new opens through catalogue paths use the cached mounts.
- A VPS timer checks Arr history every five minutes and submits file-specific
  Jellyfin updates only after the imported path is visible on the reader mount.
  Arr completion alone is insufficient: write-back uploads can still be queued.

No change to the encoder or `EnableSubtitleExtraction` was made: disabling
subtitle extraction can force expensive subtitle burn-in. A compatible native
Jellyfin client remains a client-side option to avoid audio conversion and
on-demand subtitle work. Mass subtitle extraction was not launched during viewing.

## Cache layout and lifecycle

| Component | Location |
|---|---|
| Separate NAS mount, root access | `/srv/s3cache` → `//10.224.20.10/nas` |
| Disposable backing image | `/srv/s3cache/.cache-jellyfin-s3/cache.img` |
| Bounded ext4 loop filesystem | `/var/cache/s3read`, image size 256 GiB |
| Parallel read mounts | `/srv/wd40-cache/jellyfin-{movies,shows}` |
| Cache per reader | `/var/cache/s3read/jellyfin-{movies,shows}` |
| Private RC sockets, no TCP listener | `/run/jellyfin-s3-reader/jellyfin-{movies,shows}.sock` |

A direct sparse-file probe over CIFS reported a full 1 GiB allocation for a file
with only one byte written. Full VFS cache needs sparse-file support, so an ext4
image on the NAS provides that behavior. It also bounds total cache allocation;
large films (up to 39 GiB observed) cannot safely fit in an 8–12 GiB system-disk
cache. The NAS had about 2.6 TiB free before setup. The image may eventually
consume its full 256 GiB on the NAS and is **disposable, not a backup**.

Each reader uses `full`, a **soft** limit of 96 GiB, maximum age 24 hours,
16 GiB minimum free space, cleanup every minute, 16 MiB RAM buffer and 128 MiB
read-ahead. Ranged reads start at 32 MiB and grow to 256 MiB. Open files cannot be
evicted; soft limits can be exceeded until they close. The image is the hard
limit. More than several simultaneous very large films can still exhaust it;
monitor free space and `vfs/stats` rather than promising unlimited concurrency.

The CIFS backing mount uses `hard`, and the ext4 mount is marked `_netdev`.
Without `_netdev`, preflight found a local-fs/network ordering cycle; this was
fixed before starting the readers. The services require the ext4 mount, so a
missing NAS cannot silently redirect cache writes onto the 64 GiB system disk.
A NAS outage can stall reads; it does not make the cache an authoritative copy.
Do not share this image between machines or mount it concurrently elsewhere.

## S3 request budget

All instances have `--tpslimit-burst=1`. The configured sustained budgets are:

| Client | Movies | Shows | Total requests/s |
|---|---:|---:|---:|
| Jellyfin cached readers, .21 (after 22:08 restart) | 2.5 | 2.5 | 5 |
| Original .21 readers, now stopped and disabled | 0 | 0 | 0 |
| Arr writers, .23 | 2 | 4 | 6 |
| Secondary reader, .100 | 0.5 | 0.5 | 1 |
| **Total** | | | **12** |

These are per-process token buckets, not a centralized rolling-window limiter.
Do not start extra S3 CLI copies/checks without reserving budget. Bursts from
separate clients can coincide. During the initial hot transition the original readers retained a reserved
2 req/s and the new readers used 1.5 each. At the authorized 22:08 restart the
old readers were stopped and disabled, then the cached readers increased to
2.5 each. Do not start the old readers: their budget is now reassigned. The
compatibility preparation script starts only cached readers on future boots.

Only the **empty film write cache** was checked and its writer restarted, with
Radarr stopped during the operation and restarted afterwards. A persistent
systemd override sets films to 2 req/s. Sonarr/the series writer were not
restarted: they had active/pending uploads. During the work the existing Arr
44 GiB cache also reported `no space left on device` for Fargo imports. This is
a separate **write/import cache capacity issue**, not solved by the read cache;
never delete its pending data to make room. The refresh queue correctly waits
for files not yet visible on S3. Keep this issue in view when assessing whether
new episodes have actually reached S3.

## Sources and deployment

Sources: `hosts/jellyfin-kot/s3-playback/`. These are supplemental persistent
runtime units/API changes for the already-deployed S3 compatibility stack,
**not a replacement NixOS host configuration**. Do not rebuild the older host
skeleton over this live migration. NixOS settings and VPS bundle outputs were
not changed, so no full Nix evaluation/build was needed for this change.

1. Run `python3 -m unittest discover -s hosts/jellyfin-kot/s3-playback -p 'test_*.py'`
   and `python3 -m py_compile hosts/jellyfin-kot/s3-playback/*.py`.
2. On the VPS, run `configure-library.py` as root. It uses Seerr's existing key
   in memory; the original options and schedule are saved root-only in
   `/var/lib/jellyfin-playback-tuning/library-before.json`.
3. Run `arr-film-budget.py` as root on **arr-nix**, only when the film cache is
   empty. It checks the host and cache, stops Radarr, installs
   `/etc/systemd/system.control/rclone-wd40-movies.service.d/80-playback-budget.conf`,
   restarts only that writer, then starts Radarr. It preserves all cache files.
4. Run `install-cache.py` as root on **jellyfin-kot**. On the deployed host the
   available Python interpreter is
   `/nix/store/60m4rxhg2fldqaak400c0lry96ijrzqn-python3-3.13.13/bin/python3`.
   This is a first-install script: it refuses to reinstall an already-mounted
   cache. It never formats an existing image. It installs units under
   `/etc/systemd/system.control`, runs `systemd-analyze verify`, then starts
   the parallel readers. The rclone executable is discovered from the old unit
   and retained by a Nix GC root under `/var/lib/jellyfin-playback-tuning/`.
5. Test actual reads, matching sizes/content and permissions as user `jellyfin`
   on both mounts. Only then run `activate-cache.py` on .21. It backs the old
   open descriptors with the unchanged readers and bind-overlays the historical
   paths. It checks propagation into Jellyfin's existing mount namespace and
   confirms its PID did not change. Original compatibility scripts are saved in
   `/var/lib/jellyfin-playback-tuning/before-cache/` by the installer.
6. Install `refresh-imports.py` on the VPS at
   `/usr/local/lib/jellyfin-playback/refresh-imports.py`, the service/timer under
   `/etc/systemd/system/`, run `systemd-analyze verify`, `systemctl daemon-reload`,
   `systemctl enable --now jellyfin-import-refresh.timer`, and start the service.
   This reads `/var/lib/seerr/settings.json`; no tokens are copied into Git,
   systemd unit text or Nix derivations. Initial run establishes history cursors;
   the nightly scan handles older imports. Subsequent runs queue new imports,
   wait at least ten minutes, retry missing S3 files, and checkpoint atomically.
   Visibility checks establish path existence, not an object-version checksum:
   same-path replacements may initially expose the previous object. The nightly
   scan remains the reconciliation backstop for these and for deletions/renames.

Keep the package GC roots while these runtime units reference pinned store paths.
When updating rclone/NixOS, regenerate the overrides against the new package and
update the pins. Removing the Arr override without replacing its budget restores
4 req/s for films and violates the transition budget.

## Operations and verification

On .21:

```sh
sudo systemctl status jellyfin jellyfin-s3-reader@jellyfin-movies jellyfin-s3-reader@jellyfin-shows
sudo systemctl show jellyfin -p MainPID -p ActiveEnterTimestamp
findmnt /var/cache/s3read
findmnt /srv/nas/jellyfin/_NEED-REWORK/movies
sudo df -h /var/cache/s3read
sudo curl --unix-socket /run/jellyfin-s3-reader/jellyfin-movies.sock -X POST http://localhost/vfs/stats
```

On the VPS:

```sh
sudo systemctl list-timers jellyfin-import-refresh.timer
sudo journalctl -u jellyfin-import-refresh --no-pager -n 20
```

Observed after hot activation: Jellyfin PID 1478 and session identity unchanged,
playback position advancing, FFmpeg PID 4239 retaining media descriptor mount ID
518. Both new readers had zero cache errors and no out-of-space flag. All 133
movie and 48 series root entries matched the old mounts. A file in each bucket
was readable by the Jellyfin account and matched the old size and initial bytes.
This is a mount/content smoke test, **not a fresh full-bucket integrity audit**.
A controlled existing-movie notification completed through the import timer API
(1 targeted refresh), while genuine not-yet-visible imports remained queued.

## Rollback

No rollback is required just to finish a viewing session; the old readers remain
available. **Do not stop/restart the original root user readers during playback**:
their legacy `ExecStopPost` stops `jellyfin-s3-compat.target`, which stops Jellyfin.

During this same transition boot, removing only the top cached bind at each
historical path exposes its retained original bind. Keep both reader generations
running for any still-open descriptors. Restore the saved compatibility scripts
and re-enable the old root user reader instances for future startup. Do not
remove cache files or raise the Arr budget while new readers can still run.

For a complete rollback after a reboot, schedule an idle maintenance window:
stop `jellyfin-s3-compat.target` using the current cleanup script, stop both new
reader instances, restore the two saved compatibility scripts, re-enable old
root user instances, then start `jellyfin-s3-compat.target`. Verify both historical
paths and playback before removing the new units. Keep the NAS image until all
new readers are stopped and the ext4 loop filesystem is unmounted.

Restore library/API settings by streaming `configure-library.py` to the VPS root
Python with `--rollback`. Disable the new VPS timer with
`systemctl disable --now jellyfin-import-refresh.timer`. Once new readers are
stopped, the Arr film override can be removed and its idle writer restarted to
restore the previous request budget. Do not restart the active series writer or
delete its write cache as part of this rollback.
