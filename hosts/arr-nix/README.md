# arr-nix storage maintenance

The production VM is Proxmox VM 2023 on `pve-kot` (`10.1.10.2`), with LAN
address `10.224.20.23`. Its 64 GiB system disk contains the fixed-size 44 GiB
sparse cache image `/var/lib/rclone/cache.img`, mounted at `/var/cache/rclone`.
Radarr and Sonarr use S3 media roots; their SSH bridge exposes the APIs on the
VPS loopback ports 7878 and 8989. See the
[incident and recovery runbook](../../docs/incident/2026-12-09-seerr-arr-thin-pool-full.md).

`storage-maintenance.nix` is a supplemental module for the deployed configuration.
This host is **not** a flake `nixosConfigurations` target yet. Its existing
`/etc/nixos/configuration.base.nix`, hardware configuration and
`/etc/nixos/arr-migration/arr-services.nix` remain the host's runtime baseline;
do not replace them with a different host's configuration.

## Deployment

Copy `storage-maintenance.nix` to
`/etc/nixos/arr-migration/storage-maintenance.nix` and add it to the existing
imports in `/etc/nixos/configuration.nix`:

```nix
imports = [
  ./configuration.base.nix
  ./arr-migration/arr-services.nix
  ./arr-migration/storage-maintenance.nix
];
```

Validate with `sudo nixos-rebuild dry-build`, inspect the result, then apply with
`sudo nixos-rebuild switch`. Existing Arr/S3 settings and runtime secrets are
preserved. The service runs at low I/O priority every 15 minutes after boot.
It trims the inner ext4 cache first, then the root filesystem. The ordering is
necessary to return newly punched holes in the cache image to the hypervisor.
The ordinary weekly NixOS `fstrim.timer` remains enabled.

The VM disk must use `discard=on` in Proxmox. A guest reporting a successful
TRIM does not prove that the hypervisor has reclaimed blocks: also check the
thin pool's `Data%`. Setting discard for a running VM may require a power cycle;
inspect `qm pending 2023` and the live guest's discard support.

## Operation

```sh
sudo systemctl status arr-cache-trim.timer
sudo systemctl start arr-cache-trim.service
sudo journalctl -u arr-cache-trim.service --no-pager -n 10
```

Never delete or truncate `cache.img`, the cache data tree or its metadata to
recover host space: they may hold uploads not yet committed to S3. TRIM only
releases blocks the filesystems already consider unused. It does not impose a
hard cache size limit or replace monitoring of thin-pool capacity.

## Rollback

Stop/disable `arr-cache-trim.timer`, remove the supplemental import, and rebuild
the same configuration. Keep the existing cache image and all application data.
Disabling the timer does not require restoring data or rolling back databases.
