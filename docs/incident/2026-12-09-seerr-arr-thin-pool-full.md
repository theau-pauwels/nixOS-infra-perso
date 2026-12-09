# Seerr cannot reach Arr: Proxmox thin pool full

## Incident and evidence

On 2026-12-09 Seerr reported:

> Unable to connect to radarr, sonarr. Some information may be unavailable.

Seerr itself was running as `theau-vps-seerr.service` on the Ubuntu VPS
`theau.net` (`82.165.20.195`). Its configured destinations were still correct:
`127.0.0.1:7878` and `127.0.0.1:8989`. Both refused connections because the
reverse SSH forwards were absent. The restricted VPS account `arr-tunnel`, its
authorized key and effective forwarding permissions were intact.

The Arr VM `10.224.20.23` was unreachable, including from Jellyfin on the same
VLAN (ARP neighbour state `FAILED`). Hypervisor access then established the
underlying storage problem:

| Observation | Result before recovery |
| --- | --- |
| Hypervisor | `pve-kot`, `10.1.10.2`, Proxmox 8.3.0 |
| Arr VM | VM 2023, running QEMU process but unresponsive guest |
| Thin pool | `pve/data`, 141.55 GiB, **100% data used** |
| Pool metadata | Approximately 4.18%, not exhausted |
| Unallocated VG space | 16 GiB |
| Arr cache | 44 GiB sparse ext4 image on its 64 GiB system disk |
| Virtual SCSI disks | No explicit `discard=on` |
| Management symptoms | QMP timeouts; graceful shutdown could not complete for Arr/seedbox |

A running VM status did not imply a functioning guest. The full shared thin pool
blocked VM storage, taking the Arr tunnel and services out of reach. The Arr
cache could have free space internally while its backing file and the hypervisor
continued to account for allocated blocks. Jellyfin also had approximately 45 GiB
free in its guest filesystem while its 64 GiB thin volume was 97.82% allocated.

## Production recovery

1. Saved VM configurations and LVM metadata under
   `/root/arr-incident-20261209/` on the hypervisor.
2. Extended the existing pool by **8 GiB** from the unallocated reserve:

   ```sh
   vgcfgbackup -f /root/arr-incident-20261209/pve.vgcfg pve
   lvextend -L +8G pve/data
   ```

   The pool became 149.55 GiB, with about 8 GiB still unallocated. This restored
   initial headroom; it did not alone clear the frozen guests.
3. Requested a clean shutdown of Arr, with forced termination only after it did
   not respond. Enabled `discard=on`, guest-agent support and `onboot=1`, then
   started the same VM and disk. No disk recreation or database rollback.
4. Radarr, Sonarr, both rclone mounts and `arr-vps-link` restarted. From the VPS,
   API requests using Seerr's own configured keys and destinations returned:

   | Service | API result | Version |
   | --- | --- | --- |
   | Radarr | HTTP 200 | 6.1.1.10360 |
   | Sonarr | HTTP 200 | 4.0.17.2952 |

5. Trimmed the Arr cache, **then** root. Preserved all cache files, including
   pending uploads, which rclone rediscovered after boot.
6. The seedbox was also unresponsive. After explicit user approval, attempted a
   clean shutdown and then forced termination when necessary. Enabled discard,
   restarted VM 2022 and verified qBittorrent active with port 8080 listening.
   Guest TRIM reported 39.8 GiB of unused ranges; this is not a measurement of
   newly reclaimed physical space.
7. A Jellyfin playback was in progress, so its reboot required and received
   separate user approval. VM 2021 shut down cleanly, was started with discard
   enabled, and returned with `jellyfin` and `jellyfin-s3-compat` active. Guest
   TRIM reported 47.5 GiB of unused ranges. The shared pool subsequently fell to
   **67.27%** data usage, with no media files removed.

The hardware-reset warning for Jellyfin's passed-through GPU was emitted by
Proxmox at startup; startup continued and the guest and Jellyfin became active.

## Preventing recurrence

### Hypervisor

The production SCSI configuration now explicitly uses `discard=on` for VMs
2021, 2022 and 2023. A power cycle was performed so the setting is effective.
Arr also now has its QEMU guest-agent channel and automatic boot enabled.

The tracked profile
[`hosts/pve-kot/pve-data-autoextend.profile`](../../hosts/pve-kot/pve-data-autoextend.profile)
is installed as `/etc/lvm/profile/pve-data-autoextend.profile`, attached to
`pve/data`, with monitoring active. It sets an extension threshold of 90% and
increments of 5%. Validate and apply this host-specific profile with:

```sh
lvmconfig --file /tmp/pve-data-autoextend.profile --validate
install -m 0644 /tmp/pve-data-autoextend.profile /etc/lvm/profile/pve-data-autoextend.profile
lvchange --metadataprofile pve-data-autoextend --monitor y pve/data
lvs -o lv_name,lv_size,data_percent,metadata_percent,lv_profile,seg_monitor pve/data
vgs -o vg_name,vg_free
```

This is a finite emergency reserve, not additional physical capacity. During
recovery, `lvextend --use-policies pve/data` attempted to get an already highly
utilized pool below its threshold and reported:

```text
Insufficient free space: 3829 extents needed, but only 2049 available
```

No extension was performed by that attempt. Reclaiming unused guest blocks was
necessary. After reclamation, the same policy command returned successfully
without extending the pool (56.12% data use, 8 GiB VG reserve). A profile cannot extend a pool if the required extents exceed the VG
reserve. Continue monitoring both data and metadata use; add physical capacity
before allowing the thin pool or VG reserve to become exhausted again.

### Arr nested cache

[`hosts/arr-nix/storage-maintenance.nix`](../../hosts/arr-nix/storage-maintenance.nix)
adds `arr-cache-trim.service` and a timer every 15 minutes. It calls FITRIM on
`/var/cache/rclone` first, then `/`. This releases free ext4 blocks from the loop
image before passing newly freed outer-filesystem blocks to Proxmox. It never
removes cached files, metadata or uploads. The existing weekly fstrim timer
remains enabled. See the [deployment and rollback notes](../../hosts/arr-nix/README.md).

The cache image has a fixed logical size, but that alone does not bound physical
allocation of the whole shared thin pool. Do not truncate the image or delete
rclone's cache to recover space: pending uploads can be the only durable copy.

## Validation and an additional VPS issue

- The actual Arr configuration plus the supplemental module passed
  `sudo nixos-rebuild dry-build -I nixos-config=/tmp/arr-storage-candidate.nix`.
  Only five derivations were needed: the service, timer, unit collection, `/etc`
  and the system wrapper. Arr versions and application units were unchanged.
- Repository-wide `nix flake check` and bundle build were initially launched on
  the VPS. The VPS subsequently stopped responding to new SSH banner exchanges.
  Resource exhaustion is suspected, but its memory and logs were not accessible
  to confirm an OOM. The local validation SSH processes were terminated; closing
  an SSH client did not establish that its remote task had exited. The subsequent
  VPS reboot cleared the previous-boot validation processes.
- The checks were moved to Jellyfin in `arr-repo-validation.service`, limited to
  4 GiB RAM, zero swap and one CPU at low priority. `nix flake check` passed for
  x86_64-linux; other architectures were reported as omitted.
- Existing evaluation warnings included the ZFS force-import default, the
  repository's explicit manual-pool-creation warning and the nixfmt attribute
  rename. They were not changed during this incident.
- The bounded bundle build passed and produced
  `/nix/store/h423s75la0b9fxsq9xrg9c89l1z8llwx-theau-vps-bundle`. It was not
  activated on the VPS.
- The supplemental Arr module was activated successfully at 15:01 CET. The new
  system is `/nix/store/qh921c12f8v4zvgk3wk1w79bvyivn7pp-nixos-system-arr-nix-25.11.11278.b77b3de87756`.
  Its timer is enabled and waiting; an actual run completed with cache TRIM first
  and root TRIM second (root reported 7.7 GiB of unused ranges).
- Initial activation through the QEMU agent lacked the login shell's `NIX_PATH`.
  The two failed attempts reported respectively `file 'nixpkgs/nixos' was not
  found in the Nix search path` and `file 'nixos-config' was not found in the Nix
  search path`. No configuration was activated by those attempts. The successful
  retry set `HOME=/root`, `NIX_PATH=nixpkgs=/nix/var/nix/profiles/per-user/root/channels/nixos:nixos-config=/etc/nixos/configuration.nix`
  and explicitly passed `-I nixos-config=/etc/nixos/configuration.nix`.
- The VPS was confirmed to have only 2 GiB RAM in IONOS. A provider restart was
  explicitly approved by the user; its panel advertised maintenance and initially
  left the restart action pending. The server subsequently returned to SSH with
  Seerr and Prowlarr active. Another approved restart confirmation was submitted
  through the panel at 15:02 CET while verifying that provider state. The IONOS
  log for the initial action eventually showed `Terminé`, start 14:52:54 and end
  15:01:22 (8 min 28 s).
- At 15:03–15:05 CET, both VPS-forwarded Arr status APIs and queue APIs returned
  HTTP 200 using Seerr's credentials. Seerr's own backend endpoints
  `/api/v1/service/radarr/{id}` and `/api/v1/service/sonarr/{id}` also returned
  HTTP 200 with profiles and root folders, confirming the actual app-to-Arr
  connection. Seerr's minute-by-minute download sync ran without new
  Radarr/Sonarr connection errors. No OOM line was returned by the
  previous-boot kernel-log query, so memory exhaustion remains an inference.
- Post-recovery pool usage was 56.12%, with metadata at 3.06%. Both Arr apps,
  their S3 mounts, the tunnel, the new timer, Jellyfin and qBittorrent were active.
  An unauthenticated qBittorrent version request returned HTTP 403 as expected;
  its port was reachable again. No media or pending-upload cache files were
  removed during recovery.

Do not run unrestricted repository-wide Nix evaluations on the small production
VPS. Use an adequately sized builder or a resource-limited validation service.
These checks validate artifacts; they do not justify activating the unrelated
legacy VPS bundle during an Arr incident.

## Recovery checks

On Proxmox:

```sh
lvs -o lv_name,lv_size,data_percent,metadata_percent,lv_profile,seg_monitor pve/data
vgs -o vg_name,vg_free
qm config 2023
qm agent 2023 ping
```

On Arr:

```sh
sudo systemctl is-active radarr sonarr arr-vps-link rclone-wd40-movies rclone-wd40-shows
sudo systemctl status arr-cache-trim.timer
sudo journalctl -u arr-cache-trim.service -n 10 --no-pager
```

On the VPS, verify listeners on loopback ports 7878/8989, then request
`/api/v3/system/status` from each using Seerr's settings in memory. Never print
API keys. Check subsequent `theau-vps-seerr` download-sync logs as well as direct
Arr API reachability.

## Rollback and boundaries

- VM configurations saved before recovery are in the hypervisor incident folder.
  Do not disable discard as a routine rollback: doing so prevents reclamation.
- Remove the supplemental Arr import and rebuild to remove its timer; no media or
  database restoration is needed. Retain the cache image and its metadata.
- `lvchange --detachprofile pve/data` detaches the extension policy if required;
  it does not undo a completed extension.
- Do **not** shrink the thin pool to undo the emergency allocation, and do not
  treat `vgcfgbackup` as a backup of thin-pool data or metadata contents.
- Media remain on S3; NAS data cleanup and torrent removal are outside this task.

Primary references: [Proxmox LVM-thin storage](https://github.com/proxmox/pve-docs/blob/master/pve-storage-lvmthin.adoc)
and the [Proxmox administration guide](https://pve.proxmox.com/pve-docs/pve-admin-guide.pdf).
