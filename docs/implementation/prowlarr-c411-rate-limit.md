# Shared C411 API pacing for production Prowlarr

## Live deployment and verified limits

Deployed on **2026-12-12** to Ubuntu `theau.net`, not the future NixOS seedbox
module. Production is native `theau-vps-prowlarr.service`, Prowlarr **2.3.5.5327**,
with state under `/var/lib/prowlarr`, listening on VPS loopback 9696.
Radarr 6.1.1.10360 and Sonarr 4.0.17.2952 run on **10.224.20.23**, and reach that
listener through their existing SSH tunnel on local port 9696. Both applications
have C411 indexers pointing at Prowlarr IDs **5 and 6**, using different tracker
keys. ID **1** was disabled and remains disabled. Names, IDs, keys, tags, app
profile 1 and automatic/interactive/RSS flags were preserved.

The deployed upstream C411 definition used `requestDelay: 4.1` with the comment
`15req/min`. The [current community documentation](https://c411.dev/docs/automatisation/)
corroborates **15 Torznab searches/minute per key**. It also distinguishes torrent
download and aggregate API budgets. The authenticated tracker profile remains
the authority for account-specific or changed limits; its documentation is not
publicly readable without login. We did **not** deliberately hit a quota to infer
it. The selected policy is stricter: **at least six seconds between all C411 API
requests across both keys and both applications**, including retries and grabs.

## Why a native definition plus a small relay

The installed version exposes no editable native Request Delay field. A custom
Cardigann definition is supported and supplies `requestDelay: 6.0`. Native
`HttpClient` shares scheduling by URL host, so independent indexer IDs do not get
independent budgets when using this same loopback host.

Native-only configuration was insufficient for the requested 429 behavior:

- [HttpClient, exact production version](https://github.com/Prowlarr/Prowlarr/blob/v2.3.5.5327/src/NzbDrone.Common/Http/HttpClient.cs)
  passes `request.Url.Host` to the shared rate-limit service.
- [HttpIndexerBase](https://github.com/Prowlarr/Prowlarr/blob/v2.3.5.5327/src/NzbDrone.Core/Indexers/HttpIndexerBase.cs)
  retries server errors and 408, but excludes **429** from that retry policy.
  A 429 instead becomes an exception and indexer backoff; the originating search
  is not transparently retried by that policy.
- [Custom definition loader](https://github.com/Prowlarr/Prowlarr/blob/v2.3.5.5327/src/NzbDrone.Core/IndexerVersions/IndexerDefinitionUpdateService.cs)
  loads a separate `Definitions/Custom` file, avoiding daily upstream overwrite.

A small Python-standard-library relay therefore handles the missing behavior:

```text
Radarr / Sonarr / Prowlarr UI or RSS
    -> Prowlarr :9696, existing indexer IDs 1/5/6
    -> c411-throttled.yml (requestDelay: 6.0)
    -> 127.0.0.1:9697, one shared FIFO worker
    -> https://c411.org/api...
```

This adds **one lightweight service** because Prowlarr alone could not meet the
429 requirement. There is no new container, public listener, Redis, database or
external proxy. The future disabled NixOS Prowlarr module and VPS bundle were not
replaced. Supplemental systemd/JSON/YAML sources are declarative, tracked, and
installed by an idempotent script. No `.nix` files changed, so full flake and VPS
bundle builds were not required.

## Configuration and request handling

Sources: `hosts/theau-vps/prowlarr-c411/`.

| Source | Installed location |
|---|---|
| `c411-throttled.yml` | `/var/lib/prowlarr/Definitions/Custom/c411-throttled.yml` |
| `relay.py` | `/usr/local/lib/theau-prowlarr-c411/relay.py` |
| `config.json` | `/etc/theau-vps/c411-rate-limit.json` |
| relay service | `/etc/systemd/system/theau-vps-c411-relay.service` |
| Prowlarr startup dependency | `/etc/systemd/system/theau-vps-prowlarr.service.d/30-c411.conf` |

The custom YAML is a derivative of the deployed definition. It preserves parsing,
categories, search modes, language options, credentials fields and seed rules.
Its API base is loopback. Download URL extraction rewrites C411 `.torrent` URLs
to the same relay; website detail links remain C411 links. Same-origin HTTP
redirects from the relay are made relative so subsequent C411 API hops remain
paced. Redirects do not get followed invisibly by the relay's HTTP library.
Only relative `/api` or `/api/...` GET paths are accepted; arbitrary upstreams,
CONNECT, non-API paths and encoded/dot path traversal are rejected. External
non-C411 redirect destinations retain Prowlarr's existing handling.

The worker is FIFO across all callers and API keys. Native spacing is a first
layer; the relay waits at least **six seconds after the previous upstream
response** before starting another call. This is intentionally conservative:
response/transport time makes effective throughput slightly less than 10/minute.
A logical title/season search can issue several API calls; both existing active
C411 entries were preserved, so throughput in titles/minute may be lower.
Slots are not a burst allowance and cannot compress after scheduler delays.

On 429 it keeps the same job, pauses all other C411 jobs, and waits for the
maximum of:

- the six-second minimum;
- exponential backoff 15, 30, 60... seconds, capped at 900 seconds;
- valid `Retry-After`, parsed as integer seconds **or an HTTP date**.

The backoff cap never truncates a longer valid `Retry-After`. A success resets
the consecutive-429 streak. There are five retries after the initial attempt;
a persistently failing job eventually returns 429 with a numeric remaining
cooldown instead of monopolizing the worker forever. The next eligible time and
streak are atomically persisted **before dispatch and after response** in
`/var/lib/prowlarr-c411/limiter.json`. A service restart honors the remaining
cooldown instead of resetting a ban window.

Excess normal searches wait in the native scheduler and relay FIFO. Identical
relay requests, including their key, share an in-flight future and successful
result for 30 seconds; different keys never share results. A caller timing out
after 80 seconds does **not** cancel accepted work; the relay returns 503 with
`Retry-After: 6`, and an identical retry joins that work/result. Server errors
are not cached, preserving native server-error retries. 403 is passed through
without retry or attempts to bypass access controls.

These are finite synchronous APIs, not an unlimited durable job system. The
relay limits pending jobs to 128, concurrent HTTP handlers to 64 and cached
responses to approximately 32 MiB (plus one bounded response), with a 128 MiB
service memory cap. Very large caller backlogs can still exceed Sonarr/Radarr
or HTTP timeouts; overload returns 503 rather than flooding C411. Pending query
strings/results exist **only in memory** and do not survive relay termination.
Apps must retry interrupted calls. The persistent file contains timing/streak
only. Batch search commands are preferable to an unbounded flood of simultaneous
interactive HTTP calls. These limits are not API bans or per-hour query counters.

## Secrets and network preservation

No key is copied into YAML, JSON configuration, unit text or Nix store. Existing
keys remain in Prowlarr settings; the request containing a key is forwarded in
memory. Logs contain status, byte count, queue length and cooldown, never request
URLs, queries, bodies, cookies or credentials. Core dumps are disabled. The
loopback health endpoint exposes counters and allowlisted numeric rate headers,
not keys or target queries.

The relay uses `DynamicUser=yes` and supplementary group `c411-relay-code`.
Its code directory is root/group 0750, code and configuration root/group 0640;
custom definitions are owned by Prowlarr in a 0700 directory with a 0600 file.
The unit/drop-in are root-only. State uses systemd's private 0700 StateDirectory.
The service has no capabilities, uses `NoNewPrivileges`, filesystem protection,
a 128 MiB cap and no public bind.

Production Prowlarr had no global or tagged outbound proxy; the relay keeps its
existing direct HTTPS indexer egress and does not inherit ambient HTTP_PROXY.
Deployment refuses to proceed if such a proxy appears, rather than silently
changing it. Torrent payload transfer still occurs in qBittorrent's Gluetun
network namespace on .22; Podman inspection confirmed `networkMode=container:...`.
No qBittorrent, Gluetun, firewall, VPN or Arr service configuration was changed.
Prowlarr only `Wants` the relay: a relay failure disables C411 connectivity,
without making other indexers depend on its health or falling back to unpaced
C411 access.

## Validation performed

1. Nine unit tests: concurrent FIFO/spacing, shared 429 blocking and retry,
   integer/HTTP-date Retry-After, long cooldown persistence/restart, request
   deduplication, non-success cache exclusion, same-origin redirects, bounded completed-response memory, and
   rejected SSRF/path targets.
2. Full integration with **the same Prowlarr 2.3.5.5327 binary**, two independent
   Cardigann indexers, real HTTP transport, the relay and a fake C411. It runs on
   .21 in systemd `PrivateNetwork=yes`, with no Internet interface and capped
   resources. No production DB/config is copied into it.
3. Four concurrent Torznab searches all completed, with observed inter-request
   gaps **6.004–6.006 seconds** in the first run (final run: 6.008, 6.004,
   6.004 seconds). A simulated 429/HTTP-date led to
   a shared **15.008-second** pause (15.141 seconds in the final run), then the same query was successfully retried.
   Another indexer could not jump ahead during that cooldown. A fake `.torrent`
   was delivered byte-for-byte through the protected Prowlarr download path.
4. Runtime access preflight under an isolated dynamic user, systemd verification,
   live Prowlarr/relay health, and a second deployment execution reporting no
   restart, no settings change, and no search.
5. Live C411/Prowlarr traffic was paced. Final memory use was about 15 MiB,
   no pending work, no failures or live 429s, and last upstream status 200. No
   quota headers were exposed by the live responses. Two direct Python diagnostic probes
   returned 403 and were not retried; they do not prove a quota violation.
   The actual native Prowlarr path returned upstream 200, including the controlled
   nonexistent-title search (empty valid RSS). No live 429 was deliberately
   produced. Public limit verification is based on the maintained definition and
   current community documentation, not a stress test of the tracker.
6. Sonarr and Radarr retained C411 endpoints `http://127.0.0.1:9696/5/` and `/6/`
   and automatic/interactive/RSS enabled for both active indexers. Disabled ID 1
   remained disabled. Other indexers and application profiles were preserved.

Two initial activation attempts failed safely on new directory ownership/mode:
a root 0700 code directory blocked the dynamic user, and the same issue on
`Definitions/Custom` caused provider-update errors. The first automatic rollback
restored all original resources; after the subsequent error the originals were
verified intact. A proposed public 0755 permission fix was rejected by automatic
approval review. The final solution uses the restricted ownership/group modes
above and a dynamic-user preflight. The final deployment succeeded. No database
was overwritten to recover, and no secret-bearing logs were exported.

## Deploy, inspect and rollback

Local checks:

```sh
python3 -m unittest discover -s hosts/theau-vps/prowlarr-c411 -p 'test_*.py'
python3 -m py_compile hosts/theau-vps/prowlarr-c411/*.py
```

Run `integration.py <path-to-production-version-Prowlarr>` inside a disposable
private network namespace. The script starts its own mock/relay/empty Prowlarr
and performs all checks without Internet. It prints only fictitious fixture
information, never production keys.

For deployment, copy the five source files `relay.py`, `config.json`,
`theau-vps-c411-relay.service`, `c411-throttled.yml`, `deploy.py` into root-only
`/var/lib/theau-prowlarr-c411/` on the VPS and run:

```sh
sudo python3 /var/lib/theau-prowlarr-c411/deploy.py
```

The script validates host, version, proxies and idle command/relay state. It
makes a consistent SQLite backup and config/resource copies before changing
anything, pauses the existing C411 entries for a short migration window, installs
the managed files and dependency, validates under a dynamic user, starts the
relay, briefly restarts Prowlarr, and restores original enabled states on the
custom definition. API `forceSave=true` skips external connection tests; schema
validation and explicit integration/live checks supply validation without
uncontrolled tracker searches. A forced application-indexer sync follows.
Already-converged state produces no restart or searches. The installer will not
silently update an untested Prowlarr version. Do not edit API keys in the custom
YAML, enable the unmanaged stock C411 definition, or add direct C411 indexers to
Arr while expecting the shared budget to cover them.

Inspect:

```sh
sudo systemctl status theau-vps-c411-relay theau-vps-prowlarr
curl -fsS http://127.0.0.1:9697/healthz
sudo journalctl -u theau-vps-c411-relay --since '15 minutes ago' --no-pager
```

`rate_limited` counts real 429 responses handled, `active` identifies the worker
currently processing a job, and `pending` excludes that active job. A successful
Torznab HTTP response alone is insufficient proof: inspect upstream status too,
because Prowlarr can return an empty RSS after indexer failures.

Backups live under `/var/lib/theau-prowlarr-c411/backup-<UTC timestamp>/`, mode
0700; contained files are 0600. The main database snapshot, config XML and
indexer JSON **contain secrets** and must not enter Git or public logs.
`last-backup` points to the most recent activation backup. To roll back, first
identify and review the intended backup, then explicitly run:

```sh
sudo python3 /var/lib/theau-prowlarr-c411/deploy.py --rollback /var/lib/theau-prowlarr-c411/backup-<UTC timestamp>
```

This restores saved indexer resources through the API and prior managed files,
restarts the needed services and resynchronizes apps. It does not replace the
current database with the snapshot, so unrelated newer app data is retained.
Automatic activation failure uses the same restoration path. The restricted
code group and empty managed directories may remain; they contain no credentials.
