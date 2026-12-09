# Jellyfin startup timing and follow-up optimizations

## Scope and reason

The Mentalist S01E01 showed a 28-second gap before FFmpeg at 20:30 on
2026-12-09. Existing logs did not distinguish HTTP preparation, HLS playlist
construction and filesystem reads. The user explicitly authorized an immediate
restart, including interruption of active playback, to enable instrumentation
and finish the optimizations that could not be applied to open files.

At **22:08 Europe/Brussels**, the deployment restarted Jellyfin and both cached
S3 readers on **10.224.20.21**. It did not reboot the VM or modify Arr writers.
The original root user readers were stopped and remain disabled. Their remaining
2 req/s was reassigned: cached readers now use 2.5 each, Arr uses 2+4, secondary
reader uses 0.5+0.5: configured sustained total **12 req/s**, bursts 1 per process.
Independent token buckets still cannot guarantee a centralized rolling-window
ceiling. Do not run additional S3 clients outside this budget.

The NAS read cache, historical catalogue paths and local metadata remain in
place. No cache data was deleted. Full scans remain at 04:00 and committed new
paths are followed by the existing import-refresh timer.

## Additional optimization

`encoding.xml` now contains an empty
`AllowOnDemandMetadataBasedKeyframeExtractionForExtensions` list. Previously it
contained `mkv`. For remuxing, Jellyfin synchronously reads keyframe metadata to
construct a main HLS playlist; this may seek over the remote MKV before FFmpeg
starts. With extraction disabled the existing equal-length playlist fallback is
used. This avoids that remote preparation step, but does **not** disable FFmpeg's
normal stream probing or all subtitle work. It also does not prove that the
original 28 seconds were exclusively keyframe extraction.

Sources for the installed version:
[playlist generator, Jellyfin 10.11.11](https://github.com/jellyfin/jellyfin/blob/v10.11.11/src/Jellyfin.MediaEncoding.Hls/Playlist/DynamicHlsPlaylistGenerator.cs),
[Serilog expression enrichment](https://github.com/serilog/serilog-expressions).
Fixed-duration playlists can have different seek/segment alignment on some
clients. Segment delivery and seeking were smoke-tested; monitor real client
playback and restore the old encoding XML if regressions appear. Hardware
encoding, subtitle extraction and FFmpeg analyze/probe limits were not changed.

## Instrumentation

Sources live in `hosts/jellyfin-kot/playback-trace/`. These are supplemental
runtime files, not a NixOS rebuild or VPS bundle deployment.

| File on .21 | Contents | Limit |
|---|---|---|
| `/var/log/jellyfin-playback/http_*.log` | HTTP start/finish and MVC/endpoint timings, request/connection IDs | 25 MB per file, 5 retained files |
| `/var/log/jellyfin-playback/rclone-jellyfin-movies*.log` | JSON debug FUSE/cache/range-read operations | 25 MiB, 2 backups, max backup age 7 days |
| `/var/log/jellyfin-playback/rclone-jellyfin-shows*.log` | Same for series | Same |
| `/var/log/jellyfin-playback/cache.jsonl*` | Local RC counters and first observed HLS output, sampled every 2 seconds | 10 MB, 3 backups |

Additional logs are bounded to roughly 325 MB in aggregate, apart from the
existing Jellyfin logs. The directory is mode 0700 owned by Jellyfin. Rclone and
metrics files are root-owned 0600; the native HTTP file is Jellyfin-owned 0600.
Do not export raw existing FFmpeg logs blindly: those retain their original
format and were not globally rewritten by this change.

`logging.json` preserves the stock console/file sinks and adds three narrowly
scoped ASP.NET Core Information overrides: hosting diagnostics, controller
invocation, and endpoint middleware. A separate file emits a fixed allowlist:
time, source, event ID, request/connection ID, method, path, status, elapsed
milliseconds and action name. Numeric event IDs 1/2 denote hosting start/finish;
.NET does not always emit the corresponding symbolic names.

`QueryString` and `RequestQueryString` are overwritten with empty values by
`Serilog.Expressions.WithComputed` **before all sinks**, so standard hosting
messages cannot render API tokens in their URL query. HTTP headers and bodies
are not enabled. Rclone debug uses neither `--dump` nor header/auth dumps.
Its files contain media object names, offsets and operation details, so remain
private even though they are not credential dumps.

The metrics service queries existing private Unix RC sockets. It does not
list/read S3 objects or consume S3 request budget. Only selected numeric counters
are logged, not RC configuration, object names or tokens. `first_hls_observed`
records the first non-empty local init/media/playlist file observed for a stream,
plus filesystem mtime; it is a polling observation with about 2-second
resolution, not an exact timestamp of first client rendering. HTTP finish time
includes response processing; it is not browser time-to-first-frame.

No passive network observer was deployed. A wireshark-cli package was downloaded
during the earlier no-restart investigation, but the user's restart authorization
made native application logs preferable. It is not a running capture service or
a new GC root and can be collected normally by Nix.

## Validation and findings

Local checks:

```sh
python3 -m unittest discover -s hosts/jellyfin-kot/playback-trace -p 'test_*.py'
python3 -m py_compile hosts/jellyfin-kot/playback-trace/*.py
```

The three tests cover preserved stock sinks, query redaction configuration,
counter field allowlisting and first non-empty HLS-file detection. No `.nix`
files changed; full flake/bundle builds were not required.

`preflight.py` uses a temporary empty Jellyfin 10.11.11 instance in a private
network namespace, capped at 768 MiB RAM and 1 CPU. It waits for full startup,
sends a fictitious query-token canary, confirms native elapsed/request fields
and rejects any canary occurrence in HTTP or ordinary logs. Early checks initially
ran before full startup or expected a symbolic `RequestFinished` event name;
they failed safely and production remained untouched. The final preflight uses
numeric event output and passed before deployment. The same canary check passed
in production after restart. Private namespace plugin-update network errors in
preflight are expected and do not describe the production instance.

The Mentalist test session used an independent diagnostic device/session and was
stopped explicitly. Its profile caused **H.264 software video conversion**, so
its timings are not a controlled comparison with the earlier HEVC video-copy
playback: PlaybackInfo 1.68 s, playlists 0.11/0.13 s, HLS init 5.82 s, first
segment 0.20 s, seek around 5m13 5.58 s and next segment 1.06 s. Cache was already
partially warm. Do not claim a cold-cache improvement factor from this sample.

The user's subsequent **Breaking Bad S05E07** replay at 22:12 provides a real
video-copy/audio-AAC case, item `390c23b145df0dc248b56ebc1c6236ab`:

| Phase | Server elapsed |
|---|---:|
| PlaybackInfo | 52 ms |
| Master playlist | 18 ms |
| Main playlist | 20 ms |
| Init segment | 4.403 s |
| First resumed segment, index 377 | 4.893 s |
| Following segment, index 378 | 21 ms |

The first FFmpeg instance started from zero at 22:12:03. The browser then
requested the resume segment, causing a second instance at 22:12:07 with
`-ss 00:37:42.500`. Its video was copied, E-AC3 converted to AAC, processing
about 9.8x real time. From PlaybackInfo arrival to the first resumed segment
response took about **10.03 seconds**. This demonstrates two preparation passes
on that attempt, not CPU saturation during steady playback.

Rclone recorded previously uncached ranges at the beginning, footer and resume
position, with no transfer/cache errors. The shows reader counter increased by
approximately 235 MB during the attempt including read-ahead; no out-of-space
flag appeared. This is not the encoded data size needed for those few seconds.
The footer range was requested at 22:12:03.895 and a later read appeared at
22:12:06.170, but these debug messages are not a precise per-HTTP S3 latency
measurement. Use correlated API, FUSE and byte-counter traces rather than
attributing every wait exclusively to Cloudflare or NAS bandwidth.

## Deployment and operation

On the local checkout, stream `make-logging.py` and `cache-metrics.py` into
`/var/lib/jellyfin-playback-trace/` on .21 (root mode 0700 directory). Run
`preflight.py` with the deployed interpreter:

```text
/nix/store/60m4rxhg2fldqaak400c0lry96ijrzqn-python3-3.13.13/bin/python3
```

Only after it passes, run `apply.py` as root. This intentionally interrupts
playback. It requires the initial 1.5 req/s/NOTICE reader baseline, the correct
host and a preflight marker. It saves the reader unit, prior encoding and any
logging override to `/var/lib/jellyfin-playback-trace/before-activation/`, stops
the compatibility target and old readers, changes the two cached readers, and
starts the compatibility target and telemetry service. It refuses to overwrite
a prior backup. Failed activation restores the prior reader/logging/encoding
configuration before attempting to start Jellyfin again.

Current metrics service is
`/etc/systemd/system.control/jellyfin-playback-metrics.service`; persistent
multi-user startup is attached by `multi-user.target.d/93-playback-metrics.conf`.
The interpreter package has a GC root at
`/var/lib/jellyfin-playback-trace/python-package`. The original rclone package
pin from the cache deployment remains. Regenerate pinned paths when upgrading.

Useful commands on .21:

```sh
sudo systemctl status jellyfin jellyfin-playback-metrics
sudo tail -n 40 /var/log/jellyfin-playback/http_*.log
sudo tail -n 10 /var/log/jellyfin-playback/cache.jsonl
sudo tail -n 30 /var/log/jellyfin-playback/rclone-jellyfin-shows.log
sudo systemctl show jellyfin -p MainPID -p ActiveEnterTimestamp
```

Find a `PlaybackInfo` path/item ID, follow its HLS requests and pair hosting
start/finish by `request=`. Match action timings using the same request ID, then
inspect rclone object/range operations at those timestamps. Cache metrics use
UTC `+00:00`; other logs include explicit local offsets. FFmpeg filenames carry
item IDs and stream commands carry HLS output hashes. Distinguish client gaps
between requests from server elapsed time. Do not launch a full scan to reproduce
a playback startup issue.

## Rollback

`rollback.py` is an explicit maintenance operation that interrupts playback.
Run it as root on .21 only when rollback is authorized. It stops metrics and the
compatibility target/readers, restores the backed-up logging/encoding/reader
unit, removes metrics auto-start, and starts the cached stack again. The old user
readers remain disabled; there is no need to reintroduce the retired transition
mounts. Cached readers revert to 1.5 req/s each, for a safe total of 10 req/s.
Cache contents, catalogue and the earlier daily scan schedule remain intact.
Keep backup files and logs for diagnosis. Stopping only the metrics service does
not disable the native HTTP/rclone logs; full logging rollback needs the saved
configuration and a Jellyfin/reader restart.
