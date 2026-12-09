{ pkgs, ... }:

{
  # The cache is an ext4 filesystem in a sparse file on the system filesystem.
  # Trim the inner filesystem first so the outer trim can release its holes to
  # the Proxmox thin pool. This never removes cached files or pending uploads.
  systemd.services.arr-cache-trim = {
    description = "Return unused Arr cache and system blocks to Proxmox";
    after = [ "var-cache-rclone.mount" ];
    unitConfig = {
      ConditionPathIsMountPoint = "/var/cache/rclone";
      RequiresMountsFor = [ "/var/cache/rclone" ];
    };
    serviceConfig = {
      Type = "oneshot";
      ExecStart = [
        "${pkgs.util-linux}/bin/fstrim --verbose /var/cache/rclone"
        "${pkgs.util-linux}/bin/fstrim --verbose /"
      ];
      Nice = 19;
      IOSchedulingClass = "idle";
      PrivateTmp = true;
      TimeoutStartSec = "10min";
    };
  };

  systemd.timers.arr-cache-trim = {
    description = "Periodically reclaim thin-pool space after Arr cache eviction";
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnBootSec = "15min";
      OnUnitActiveSec = "15min";
      RandomizedDelaySec = "1min";
      Unit = "arr-cache-trim.service";
    };
  };
}
