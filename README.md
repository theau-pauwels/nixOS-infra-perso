# nixOS-infra-perso

Personal infrastructure repository for the current Ubuntu 24.04 + Nix VPS
deployment target and the future multi-site declarative Nix infrastructure.

## Current state summary

The production path is still the legacy-compatible VPS bundle:

- Nix builds `.#theau-vps-bundle` locally.
- `deploy/push-generation.sh` copies the bundle to the Ubuntu VPS Nix store.
- `deploy/activate-generation.sh` writes configs and systemd units on Ubuntu.
- `/opt/theau-vps/current` points to the active generation.

Do not treat the new NixOS skeleton modules as active production config yet.

## Target architecture

The target architecture is documented in:

- [`docs/architecture.md`](/home/theau/Documents/vscode/NixOS-migration/docs/architecture.md)
- [`docs/addressing.md`](/home/theau/Documents/vscode/NixOS-migration/docs/addressing.md)
- [`docs/security-model.md`](/home/theau/Documents/vscode/NixOS-migration/docs/security-model.md)
- [`docs/migration-plan.md`](/home/theau/Documents/vscode/NixOS-migration/docs/migration-plan.md)
- [`docs/disaster-recovery.md`](/home/theau/Documents/vscode/NixOS-migration/docs/disaster-recovery.md)
- [`docs/implementation/current-vps-bundle.md`](/home/theau/Documents/vscode/NixOS-migration/docs/implementation/current-vps-bundle.md)
- [`docs/implementation/future-personal-ssh-access-platform.md`](/home/theau/Documents/vscode/NixOS-migration/docs/implementation/future-personal-ssh-access-platform.md)
- [`docs/implementation/jellyfin-kot-seedbox.md`](/home/theau/Documents/vscode/NixOS-migration/docs/implementation/jellyfin-kot-seedbox.md)
- [`docs/implementation/sonarr.md`](/home/theau/Documents/vscode/NixOS-migration/docs/implementation/sonarr.md)
- [`docs/implementation/radarr.md`](/home/theau/Documents/vscode/NixOS-migration/docs/implementation/radarr.md)
- [`docs/implementation/storage-kot-nas.md`](/home/theau/Documents/vscode/NixOS-migration/docs/implementation/storage-kot-nas.md)
- [`docs/implementation/vps-headscale.md`](/home/theau/Documents/vscode/NixOS-migration/docs/implementation/vps-headscale.md)
- [`docs/implementation/vps-caddy.md`](/home/theau/Documents/vscode/NixOS-migration/docs/implementation/vps-caddy.md)
- [`docs/implementation/nas-kot-zfs.md`](/home/theau/Documents/vscode/NixOS-migration/docs/implementation/nas-kot-zfs.md)
- [`docs/implementation/mom-edge.md`](/home/theau/Documents/vscode/NixOS-migration/docs/implementation/mom-edge.md)
- [`docs/implementation/mom-nvr.md`](/home/theau/Documents/vscode/NixOS-migration/docs/implementation/mom-nvr.md)
- [`docs/implementation/dad-edge.md`](/home/theau/Documents/vscode/NixOS-migration/docs/implementation/dad-edge.md)
- [`docs/implementation/smtp.md`](/home/theau/Documents/vscode/NixOS-migration/docs/implementation/smtp.md)
- [`docs/implementation/git-selfhosted.md`](/home/theau/Documents/vscode/NixOS-migration/docs/implementation/git-selfhosted.md)
- [`docs/implementation/joal.md`](/home/theau/Documents/vscode/NixOS-migration/docs/implementation/joal.md)
- [`docs/implementation/wiki-offline.md`](/home/theau/Documents/vscode/NixOS-migration/docs/implementation/wiki-offline.md)
- [`docs/implementation/prowlarr.md`](/home/theau/Documents/vscode/NixOS-migration/docs/implementation/prowlarr.md)
- [`docs/implementation/coolify-paas.md`](/home/theau/Documents/vscode/NixOS-migration/docs/implementation/coolify-paas.md)

## Arr / Seerr recovery (December 2026)

Radarr and Sonarr currently run on `arr-nix` (`10.224.20.23`, Proxmox VM 2023),
with an SSH bridge to the VPS loopback ports. See the
[thin-pool saturation incident and recovery runbook](docs/incident/2026-12-09-seerr-arr-thin-pool-full.md)
and the [Arr cache maintenance module](hosts/arr-nix/README.md) before changing
these services or their cache. The older host skeletons below do not describe
that live Arr deployment. Never remove the persistent rclone cache to free space.

## Production warning

The current VPS bundle is the legacy production path and must remain working
until a later phase replaces it with a tested rollback plan. Do not run
infrastructure deployment commands unless you intend to mutate the live VPS.

## Migration phase status

| Phase | Status | Notes |
| --- | --- | --- |
| Phase 0: preserve current VPS bundle | Complete | Current bundle documented and build verified |
| Phase 1: docs and skeleton modules | Complete | Adds target docs, disabled modules, and future host skeletons |
| Phase 2: Jellyfin Kot declarative | Complete | Adds initial Kot media NixOS host configs |
| Phase 2.5: Kot media split and SSO | Complete | Splits Jellyfin, Seedbox, and Jellyseerr VMs; adds identity provider skeleton |
| Phase 3: Headscale and Caddy | Complete | Enables native VPS Headscale, Caddy, LLDAP, and central Authelia authorization |
| Phase 4: NAS ZFS | Complete | Adds NAS Kot ZFS, LAN-only shares, Sanoid, Restic, and sops-nix secrets |
| Phase 5: Mom edge | Complete | Adds Mom site VPN edge, monitoring exporters, disabled Frigate module, and secrets skeleton |
| Phase 6: Dad edge | Complete | Adds outbound-only Dad WireGuard edge for Starlink CGNAT |
| Phase 6.5: self-hosted services | Complete | Adds disabled SMTP, Forgejo, Kiwix, Prowlarr, and Coolify modules with host imports and implementation docs |
| Phase 7: VPS NixOS native | Not started | Future work |

## Target model

- the OS stays Ubuntu 24.04 on the VPS
- Nix builds a reproducible deployment bundle locally
- `nix copy` pushes the bundle to the VPS store
- activation scripts install configs and `systemd` units on Ubuntu
- each deployment creates a generation under `/opt/theau-vps/generations/<timestamp>`
- `/opt/theau-vps/current` points to the active generation

## Current infrastructure

- source VPS: `IONOS-VPS`
  - public IP: `87.106.38.127`
  - current DuckDNS target for `theau-vps.duckdns.org`
  - current rollback host
- target VPS: `IONOS-VPS2-DEPLOY`
  - public IP: `82.165.20.195`
  - hostname target: `theau-vps`
  - timezone target: `Europe/Brussels`
- domain: `theau-vps.duckdns.org`
- admin user on target: `theau`
- WireGuard subnet: `10.8.0.0/24`
- WireGuard listen port: `51820/udp`
- iperf3 port: `5201/tcp`

## Managed services on the target

- native WireGuard via `wg-quick`
- WGDashboard behind local Gunicorn on `127.0.0.1:10086`
- RustDesk Server OSS with `hbbs` and `hbbr`
- Nginx reverse proxy on `80` and `443`
- LLDAP on `127.0.0.1:17170` with LDAP on `127.0.0.1:3890`
- Authelia on `127.0.0.1:9091`
- Prowlarr on `127.0.0.1:9696`
- Sonarr on `127.0.0.1:8989` (TV shows, managed by Prowlarr/qBittorrent)
- Radarr on `127.0.0.1:7878` (movies, managed by Prowlarr/qBittorrent)
- Lidarr on `127.0.0.1:8686` (music, managed by Prowlarr/qBittorrent)
- Navidrome on `127.0.0.1:4533` (music streaming, serves `/srv/nas/jellyfin/music`)
- MusicSeerr on `127.0.0.1:5056` (music request UI, connects Lidarr + Navidrome)
- Seerr on `127.0.0.1:5055`
- public vhosts for `authelia.theau.net`, `coolify.theau.net`,
  `file.theau.net`, `joal.theau.net`, `lidarr.theau.net`,
  `music.theau.net`, `musicseerr.theau.net`, `prowlarr.theau.net`,
  `radarr.theau.net`, `seer.theau.net`, `sonarr.theau.net`,
  `users.theau.net`, and `wg.theau.net`
  (`jellyfin.theau.net` and `qbit.theau.net` are served by the Kot-side nginx
  with separate certificates, not by this VPS)
- Authelia group policies backed by LLDAP (`wg-admin` for WGDashboard,
  `paas-admins` for Coolify, `admins`/`media-admins`/`media-users` for
  qBittorrent/Jellyfin/Seerr/FileBrowser, `admins` for administration)
- FileBrowser at `file.theau.net` with Authelia proxy auth (Remote-User
  header) — serves `/srv/nas` from storage-kot
- Samba shares on storage-kot: `jellyfin` (media) and `downloads` (seedbox),
  mounted via CIFS on jellyfin-kot and seedbox-kot
- JOAL torrent ratio booster on `joal.theau.net` (Docker, patched JAR),
  watches torrents from `seedbox-kot:/srv/nas/torrents/joal`
- a default Nginx vhost returning 404 for unlisted hostnames
- nftables firewall
- iperf3
- certbot renewal timer (daily) plus a bimonthly `theau-net-services`
  reissue backstop (`theau-vps-cert-reissue.timer` on the VPS)

## Disabled NixOS service modules

Phase 6.5 adds declarative modules for future self-hosted services. These are
imported into target NixOS hosts but disabled until intentionally enabled:

- SMTP Gmail relay on `hosts/vps`
- Forgejo self-hosted Git on `hosts/vps`
- Coolify PaaS on `hosts/vps`
- Kiwix offline wiki on `hosts/nas-kot`
- Prowlarr on `hosts/seedbox-kot`

## Safety rules

- do not commit raw backups
- do not commit live WireGuard exports
- do not commit local SSH client config
- do not commit cleartext secrets
- keep `~/.config/sops/age/keys.txt` backed up and private
- keep `local-secrets/` private and out of Git

## Important paths

- flake entrypoint: [`flake.nix`](/home/theau/Documents/vscode/NixOS-migration/flake.nix)
- target host spec: [`hosts/theau-vps/default.nix`](/home/theau/Documents/vscode/NixOS-migration/hosts/theau-vps/default.nix)
- encrypted deployable secrets: [`hosts/theau-vps/secrets.enc.yaml`](/home/theau/Documents/vscode/NixOS-migration/hosts/theau-vps/secrets.enc.yaml)
- bundle builder: [`packages/bundle/default.nix`](/home/theau/Documents/vscode/NixOS-migration/packages/bundle/default.nix)
- WGDashboard package: [`packages/wgdashboard/default.nix`](/home/theau/Documents/vscode/NixOS-migration/packages/wgdashboard/default.nix)
- activation script: [`deploy/activate-generation.sh`](/home/theau/Documents/vscode/NixOS-migration/deploy/activate-generation.sh)
- deploy script: [`deploy/push-generation.sh`](/home/theau/Documents/vscode/NixOS-migration/deploy/push-generation.sh)
- rollback script: [`deploy/rollback.sh`](/home/theau/Documents/vscode/NixOS-migration/deploy/rollback.sh)
- ACME issuance script: [`deploy/issue-certificate.sh`](/home/theau/Documents/vscode/NixOS-migration/deploy/issue-certificate.sh)
- DuckDNS cutover script: [`deploy/cutover-duckdns.sh`](/home/theau/Documents/vscode/NixOS-migration/deploy/cutover-duckdns.sh)
- DuckDNS propagation checker: [`deploy/wait-for-duckdns.sh`](/home/theau/Documents/vscode/NixOS-migration/deploy/wait-for-duckdns.sh)

## Local prerequisites

Install Nix in multi-user mode on the laptop:

```bash
bash <(curl --proto '=https' --tlsv1.2 -L https://nixos.org/nix/install) --daemon
sudo sh -c 'printf "\nexperimental-features = nix-command flakes\n" >> /etc/nix/nix.conf'
. /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh
nix --version
nix flake --help >/dev/null && echo FLAKES_OK
```

Create or verify the `age` key used by `sops`:

```bash
mkdir -p ~/.config/sops/age
chmod 700 ~/.config/sops ~/.config/sops/age
grep '^# public key:' ~/.config/sops/age/keys.txt
```

## Target VPS bootstrap

Install Nix on the Ubuntu target:

```bash
scp scripts/install-nix-ubuntu.sh IONOS-VPS2-DEPLOY:/tmp/install-nix-ubuntu.sh
ssh IONOS-VPS2-DEPLOY 'chmod 700 /tmp/install-nix-ubuntu.sh && bash /tmp/install-nix-ubuntu.sh'
ssh IONOS-VPS2-DEPLOY 'sudo sh -c '\''printf "\nexperimental-features = nix-command flakes\n" >> /etc/nix/nix.conf'\'''
ssh IONOS-VPS2-DEPLOY 'nix --version'
```

## Build and deploy

Build the deployment bundle locally:

```bash
cd /home/theau/Documents/vscode/NixOS-migration
nix build .#theau-vps-bundle
readlink -f result
```

Push a generation to the target:

```bash
cd /home/theau/Documents/vscode/NixOS-migration
export SOPS_AGE_KEY_FILE="$HOME/.config/sops/age/keys.txt"
./deploy/push-generation.sh
```

Verify the deployed generation:

```bash
ssh IONOS-VPS2-DEPLOY 'systemctl is-active ssh theau-vps-firewall.service theau-vps-wireguard.service theau-vps-nginx.service theau-vps-wgdashboard.service theau-vps-iperf3.service'
ssh IONOS-VPS2-DEPLOY 'hostnamectl --static; timedatectl show -p Timezone --value'
ssh IONOS-VPS2-DEPLOY 'curl -fsSI -H "Host: theau-vps.duckdns.org" http://127.0.0.1/'
ssh IONOS-VPS2-DEPLOY 'curl -fsS http://127.0.0.1:10086/ >/tmp/wgdashboard.html && head -n 5 /tmp/wgdashboard.html'
ssh IONOS-VPS2-DEPLOY 'sudo awk '\''/^ListenPort = /{print} /^# Name = /{count++; print} END{print "PEER_COUNT=" count}'\'' /etc/wireguard/wg0.conf'
ssh IONOS-VPS2-DEPLOY 'systemctl is-active theau-vps-rustdesk-hbbs.service theau-vps-rustdesk-hbbr.service'
```

## Rollback

Rollback to the previous generation:

```bash
cd /home/theau/Documents/vscode/NixOS-migration
export SOPS_AGE_KEY_FILE="$HOME/.config/sops/age/keys.txt"
./deploy/rollback.sh
```

Rollback to a specific generation:

```bash
cd /home/theau/Documents/vscode/NixOS-migration
export SOPS_AGE_KEY_FILE="$HOME/.config/sops/age/keys.txt"
./deploy/rollback.sh /opt/theau-vps/generations/20260406225233
```

External rollback remains available after cutover, but the old VPS must be reached by its fixed IP:

```bash
ssh root@87.106.38.127 'hostnamectl --static; curl -fsS ifconfig.me; echo'
ssh IONOS-VPS2-DEPLOY 'hostnamectl --static; curl -fsS ifconfig.me; echo'
getent hosts theau-vps.duckdns.org
```

## DuckDNS cutover

The DuckDNS token was not found on `IONOS-VPS` during audit.

Checked and not found:

- `/opt/wireguard/docker-compose.yml`
- `/opt/reverse-proxy/docker-compose.yml`
- Docker container env for `wg-easy`
- Docker metadata under `/var/lib/docker`
- `/etc/environment`
- root environment variables
- `/root/.profile`
- `/root/.bashrc`
- `/root/.bash_history`
- `/root/README`
- cron entries under `/etc/cron.*` and root crontab
- `systemd` units and timers
- cloud-init paths under `/var/lib/cloud` and `/etc/cloud`
- root and user dotfiles under `/root` and `/home`

So the cutover script expects the token from your local environment.

Cut over DuckDNS to the new VPS:

```bash
cd /home/theau/Documents/vscode/NixOS-migration
export DUCKDNS_TOKEN='YOUR_DUCKDNS_TOKEN'
./deploy/cutover-duckdns.sh
./deploy/wait-for-duckdns.sh
```

Immediate DNS rollback to the old VPS:

```bash
cd /home/theau/Documents/vscode/NixOS-migration
export DUCKDNS_TOKEN='YOUR_DUCKDNS_TOKEN'
TARGET_IP=87.106.38.127 ./deploy/cutover-duckdns.sh
./deploy/wait-for-duckdns.sh
```

## HTTPS cutover

After DuckDNS points to `82.165.20.195`, issue the certificate and redeploy to switch Nginx to HTTPS mode:

```bash
cd /home/theau/Documents/vscode/NixOS-migration
./deploy/issue-certificate.sh
export SOPS_AGE_KEY_FILE="$HOME/.config/sops/age/keys.txt"
./deploy/push-generation.sh
curl -I https://theau-vps.duckdns.org
```

Current production status:

- `theau-vps.duckdns.org` now resolves to `82.165.20.195`
- Nginx redirects HTTP to HTTPS
- Let's Encrypt is active for `theau-vps.duckdns.org`
- the DuckDNS certificate is renewed automatically (currently valid until
  `2026-11-04`)

## theau.net service domains

The `theau-net-services` certificate covers the domains served by the VPS.
Every name in it must resolve to `82.165.20.195`, otherwise the HTTP-01
challenge fails and the whole cert stops renewing. Current DNS records:

```text
authelia.theau.net  A 82.165.20.195
coolify.theau.net   A 82.165.20.195
file.theau.net      A 82.165.20.195
joal.theau.net      A 82.165.20.195
lidarr.theau.net    A 82.165.20.195
music.theau.net     A 82.165.20.195
musicseerr.theau.net A 82.165.20.195
prowlarr.theau.net  A 82.165.20.195
radarr.theau.net    A 82.165.20.195
seer.theau.net      A 82.165.20.195
sonarr.theau.net    A 82.165.20.195
users.theau.net     A 82.165.20.195
wg.theau.net        A 82.165.20.195

jellyfin.theau.net  A 193.190.211.21   # Kot site, own cert, Kot nginx
qbit.theau.net      A 193.190.211.21   # Kot site, own cert, Kot nginx
```

To issue or update the VPS certificate:

```bash
cd /home/theau/Documents/vscode/NixOS-migration
./deploy/issue-theau-net-services-certificate.sh
```

Renewal is automatic on the VPS (daily `certbot renew` timer). A bimonthly
reissue backstop (`theau-vps-cert-reissue.timer`, 1st of odd months) keeps the
cert in sync with the pinned domain list. If a domain moves off the VPS,
remove it from the SAN list and reissue the same day.

LLDAP and Authelia bootstrap credentials are generated on IONOS-VPS2 at:

```text
/opt/theau-vps/state/lldap/admin-credentials.txt
/opt/theau-vps/state/authelia/admin-credentials.txt
```

The bootstrap username is `theau`; the password is generated at activation
time and remains only on the VPS.

Authelia currently uses a filesystem notifier. One-time verification codes are
written on IONOS-VPS2 at:

```text
/opt/theau-vps/state/authelia/notification.txt
```

Current deployed edge behavior:

- `https://authelia.theau.net/` serves Authelia directly.
- `https://users.theau.net/` redirects to Authelia, then shows the LLDAP UI
  login.
- `https://coolify.theau.net/`, `https://wg.theau.net/`,
  `https://prowlarr.theau.net/`, `https://seer.theau.net/` and the
  `sonarr`/`radarr`/`lidarr`/`music`/`musicseerr`/`joal`/`file` vhosts
  redirect to Authelia before reaching their upstream apps.
- `https://jellyfin.theau.net/` and `https://qbit.theau.net/` are served by
  the Kot-side nginx with their own certificates (no Authelia).
- undeclared HTTPS hostnames return `404`.

The `theau-net-services` certificate is updated (expanded or shrunk) whenever
service domains are added or removed.

## RustDesk OSS

RustDesk Server OSS runs directly on `IONOS-VPS2` with a persistent keypair in `/var/lib/rustdesk-server`.

Required public ports:

- `21115/tcp`
- `21116/tcp`
- `21116/udp`
- `21117/tcp`

Intentionally not exposed publicly:

- `21118/tcp`
- `21119/tcp`

Client configuration:

- `ID Server`: `theau-vps.duckdns.org`
- `Relay Server`: `theau-vps.duckdns.org`
- `Key`: the content of `/var/lib/rustdesk-server/id_ed25519.pub`

Retrieve the current public key:

```bash
ssh IONOS-VPS2-DEPLOY 'sudo cat /var/lib/rustdesk-server/id_ed25519.pub'
```

## SSH public key inventory

Trusted user public keys are versioned per host in:

- [`hosts/theau-vps/ssh-public-keys.json`](/home/theau/Documents/vscode/NixOS-migration/hosts/theau-vps/ssh-public-keys.json)

Rotatable deployment automation keys stay encrypted in:

- [`hosts/theau-vps/secrets.enc.yaml`](/home/theau/Documents/vscode/NixOS-migration/hosts/theau-vps/secrets.enc.yaml)

Register or rotate a trusted machine key:

```bash
cd /home/theau/Documents/vscode/NixOS-migration
./scripts/register-ssh-public-key.py \
  --host-id theau-vps \
  --id theau-desktop \
  --file ~/.ssh/id_ed25519_desktop.pub \
  --description "Desktop SSH key" \
  --role admin
```

Redeploy after updating the inventory:

```bash
cd /home/theau/Documents/vscode/NixOS-migration
nix build .#theau-vps-bundle
export SOPS_AGE_KEY_FILE="$HOME/.config/sops/age/keys.txt"
./deploy/push-generation.sh
```

Inspect the deployed inventory and authorized keys on the VPS:

```bash
ssh IONOS-VPS2-DEPLOY 'sudo cat /etc/theau-vps/ssh-public-keys.json'
ssh IONOS-VPS2-DEPLOY 'sudo cat /home/theau/.ssh/authorized_keys'
```

Safety model:

- keep one stable break-glass admin key in the inventory
- rotate deployment keys through `hosts/theau-vps/secrets.enc.yaml`
- never sync private keys through the VPS
- if one machine is compromised, remove only its public key entry and redeploy

## Secrets workflow

Decrypt the host secrets:

```bash
cd /home/theau/Documents/vscode/NixOS-migration
export SOPS_AGE_KEY_FILE="$HOME/.config/sops/age/keys.txt"
./.tools/sops/sops-v3.12.2.linux.amd64 --decrypt hosts/theau-vps/secrets.enc.yaml
```

Files that must stay private:

- `~/.config/sops/age/keys.txt`
- `local-secrets/theau-vps-wgdashboard-bootstrap.txt`
- any local file containing `DUCKDNS_TOKEN`

Useful local hardening and backup commands:

```bash
cd /home/theau/Documents/vscode/NixOS-migration
./scripts/harden-local-secrets.sh
./scripts/build-local-secret-vault.sh
```

## Jellyfin VM seedbox

> **Legacy section.** The declarative replacement is `seedbox-kot` (NixOS,
> qBittorrent + gluetun with AirVPN egress) — see
> `docs/implementation/jellyfin-kot-seedbox.md`. The compose stack below
> documents the old imperative VM.

The Jellyfin VM stack lives on `jellyfin_kot` under `/opt/seedbox`.

Current target state:

- `gluetun` uses `WIREGUARD_ENDPOINT_IP=82.165.20.195`
- `qbittorrent` still uses `network_mode: "service:gluetun"`
- the peer `10.8.0.20/32` handshakes successfully on `theau-vps`

Useful commands:

```bash
ssh jellyfin_kot 'cd /opt/seedbox && sed -n "1,80p" docker-compose.yml'
ssh jellyfin_kot 'docker ps --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"'
ssh jellyfin_kot 'docker logs --tail 80 gluetun 2>&1'
ssh IONOS-VPS2-DEPLOY 'current=$(readlink -f /opt/theau-vps/current); sudo $current/share/theau-vps/wireguard-tools-package/bin/wg show wg0 dump'
```

Manual rollback to the old VPS endpoint if needed:

```bash
ssh jellyfin_kot 'sudo sed -i "s/WIREGUARD_ENDPOINT_IP=82\\.165\\.20\\.195/WIREGUARD_ENDPOINT_IP=87.106.38.127/" /opt/seedbox/docker-compose.yml && cd /opt/seedbox && sudo docker compose up -d gluetun qbittorrent'
```

## Current status

- target VPS deployment is active
- active generation is `/opt/theau-vps/generations/20260430134153`
- active bundle is `/nix/store/wxhrrifyxhc13qrxv5vxf4lmiazxyzyl-theau-vps-bundle`
- `hostname` is `theau-vps`
- `timezone` is `Europe/Brussels`
- WireGuard, WGDashboard, Nginx, firewall, LLDAP, Authelia, Prowlarr, Seerr,
  and iperf3 are active on `IONOS-VPS2`
- WGDashboard is reachable at `https://wg.theau.net` behind Authelia
- Coolify is reachable at `https://coolify.theau.net` behind Authelia
- Jellyfin is reachable at `https://jellyfin.theau.net` behind Authelia
- Prowlarr is reachable at `https://prowlarr.theau.net` behind Authelia
- qBittorrent is reachable at `https://qbit.theau.net` behind Authelia
- Seerr is reachable at `https://seer.theau.net` behind Authelia
- LLDAP is reachable at `https://users.theau.net` behind Authelia, then uses
  LLDAP's own UI login
- Authelia default post-login fallback is `https://users.theau.net`
- DuckDNS now points to the new VPS at `82.165.20.195`
- HTTP returns `301` to HTTPS
- Jellyfin VM `gluetun` and `qbittorrent` now use the new WireGuard endpoint on `82.165.20.195`
- RustDesk OSS now runs on `IONOS-VPS2` with only the necessary public ports opened in `nftables`: `21115/tcp`, `21116/tcp+udp`, and `21117/tcp`
- `iperf3` remains exposed on `5201/tcp`
- RustDesk websocket ports `21118/tcp` and `21119/tcp` are intentionally listening locally but blocked by the firewall
- the old VPS remains a manual rollback host, but not via the old DuckDNS alias
- to reach the old VPS after cutover, use its fixed IP directly

Example old-VPS access after cutover:

```bash
ssh root@87.106.38.127
```

### Jellyfin S3 playback cache

See [live cache, request budgets and rollback](docs/implementation/jellyfin-s3-playback-cache.md).
The .21 cache uses a dedicated NAS-backed ext4 image; the historical catalogue
paths remain unchanged. The VPS `jellyfin-import-refresh.timer` follows committed
Arr imports without a full scan every 30 minutes.

Jellyfin now records [native playback timings and bounded S3/cache traces](docs/implementation/jellyfin-playback-tracing.md)
under `/var/log/jellyfin-playback/` on .21. The same runbook covers the authorized
restart, current 12 req/s allocation, Breaking Bad replay findings and rollback.

### C411 API pacing

The production VPS Prowlarr uses a [shared six-second C411 rate limit](docs/implementation/prowlarr-c411-rate-limit.md),
with FIFO handling and Retry-After/backoff for Sonarr, Radarr, interactive searches
and RSS. Source configuration and idempotent deploy/rollback live in
`hosts/theau-vps/prowlarr-c411/`; the lightweight relay listens only on 127.0.0.1:9697.
