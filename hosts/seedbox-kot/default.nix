{ modulesPath, pkgs, ... }:

{
  imports = [
    (modulesPath + "/profiles/qemu-guest.nix")
    ../../modules/common/base.nix
    ../../modules/common/ssh.nix
    ../../modules/common/security.nix
    ../../modules/networking/firewall.nix
    ../../modules/services/prowlarr.nix
    ../../modules/services/seedbox.nix
    ../../modules/observability/exporters.nix
    ../../modules/backup/restic.nix
  ];

  personalInfra.common.base = {
    enable = true;
    hostName = "seedbox-kot";
  };

  personalInfra.common.security.enable = true;
  personalInfra.common.ssh.enable = true;

  personalInfra.common.ssh.adminAuthorizedKeys = [
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIJq35mLFxKBWuUJiawrAW9Sd+e8p8KIuOOZNmXE9f+2q theau-vps deploy 2026-04-06"
  ];

  networking.networkmanager.enable = true;
  networking.nameservers = [ "10.224.20.1" ];
  security.sudo.wheelNeedsPassword = false;

  personalInfra.networking.firewall = {
    enable = true;
    allowedTCPPorts = [
      22
      8080
      8082
    ];
  };

  networking.wg-quick.interfaces.theau-vps = {
    address = [ "10.8.0.22/32" ];
    privateKeyFile = "/var/lib/wireguard/theau-vps/private-key";
    peers = [
      {
        publicKey = "Yp43qdK8PrYR+SYZ6s9dGsYkbsgLZEk4c6NTVZcETBc=";
        presharedKeyFile = "/var/lib/wireguard/theau-vps/preshared-key";
        allowedIPs = [ "10.8.0.0/24" ];
        endpoint = "82.165.20.195:51820";
        persistentKeepalive = 21;
      }
    ];
  };

  personalInfra.services.seedbox = {
    enable = true;
    dataRoot = "/srv/seedbox";
    gluetun = {
      endpointPort = 47107;
      environmentFile = "/var/lib/seedbox/gluetun/wg0.conf";
      wgConfigFile = "/var/lib/seedbox/gluetun/wg0.conf";
    };
  };

  systemd.services.seedbox-vpn-refresh = {
    description = "Refresh AirVPN and qBittorrent network namespace";
    after = [ "network-online.target" ];
    wants = [ "network-online.target" ];
    path = [
      pkgs.coreutils
      pkgs.podman
      pkgs.systemd
    ];
    unitConfig.ConditionPathExists = "/var/lib/seedbox/gluetun/wg0.conf";
    serviceConfig = {
      Type = "oneshot";
      TimeoutStartSec = "5min";
    };
    script = ''
      systemctl stop podman-seedbox-qbittorrent.service
      systemctl restart podman-seedbox-gluetun.service

      vpn_ready=0
      for attempt in $(seq 1 24); do
        if podman exec seedbox-gluetun \
          wget -qO- --timeout=5 https://ipinfo.io/ip >/dev/null 2>&1
        then
          vpn_ready=1
          break
        fi
        sleep 5
      done

      systemctl start podman-seedbox-qbittorrent.service

      if [ "$vpn_ready" -ne 1 ]; then
        echo "AirVPN did not recover before the timeout" >&2
        exit 1
      fi
    '';
  };

  systemd.timers.seedbox-vpn-refresh = {
    description = "Refresh AirVPN and qBittorrent every six hours";
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnCalendar = "*-*-* 00,06,12,18:00:00";
      Persistent = true;
      AccuracySec = "1min";
    };
  };

  services.rpcbind.enable = false;

  services.filebrowser = {
    enable = true;
    openFirewall = false;
    settings = {
      address = "0.0.0.0";
      port = 8082;
      root = "/srv/nas";
      database = "/var/lib/filebrowser/database.db";
    };
  };

  # Migrated database from storage-kot — switch from proxy auth to noauth for LAN access.
  systemd.services.filebrowser.preStart = ''
    if [ -f /var/lib/filebrowser/database.db ]; then
      PATH=${pkgs.filebrowser}/bin:$PATH
      filebrowser config set --auth.method=noauth --database /var/lib/filebrowser/database.db 2>/dev/null || true
      filebrowser users update 1 --username=theau --perm.admin=true --database /var/lib/filebrowser/database.db 2>/dev/null || true
    fi
  '';

  users.users.filebrowser.extraGroups = [ "users" ];

  systemd.tmpfiles.rules = [
    "d /var/lib/wireguard 0700 root root - -"
    "d /var/lib/wireguard/theau-vps 0700 root root - -"
  ];

  personalInfra.services.prowlarr.enable = false;
  personalInfra.observability.exporters.enable = false;
  personalInfra.backup.restic.enable = false;

  boot.initrd.availableKernelModules = [
    "uhci_hcd"
    "ehci_pci"
    "ahci"
    "virtio_pci"
    "virtio_scsi"
    "sd_mod"
    "sr_mod"
  ];
  boot.kernelModules = [ "kvm-intel" ];

  services.qemuGuest.enable = true;
  services.fstrim.enable = true;

  systemd.services.fix-nas-perms = {
    description = "Fix /srv/nas permissions";
    after = [ "srv-nas.mount" ];
    requires = [ "srv-nas.mount" ];
    serviceConfig.Type = "oneshot";
    script = ''
      chmod -R 0777 /srv/nas
    '';
  };

  systemd.timers.fix-nas-perms = {
    description = "Fix /srv/nas permissions every hour";
    timerConfig.OnCalendar = "hourly";
    wantedBy = [ "timers.target" ];
  };

  boot.growPartition = true;
  boot.loader.systemd-boot.enable = true;
  boot.loader.efi.canTouchEfiVariables = true;

  fileSystems."/srv/nas" = {
    device = "//10.224.20.10/nas";
    fsType = "cifs";
    options = [
      "guest"
      "uid=991"
      "gid=991"
      "forceuid"
      "forcegid"
      "file_mode=0664"
      "dir_mode=0775"
      "noperm"
      "hard"
      "rsize=1048576"
      "wsize=1048576"
      "echo_interval=15"
      "actimeo=1"
      "nofail"
      "_netdev"
      "x-systemd.requires=network-online.target"
    ];
  };

  fileSystems."/" = {
    device = "/dev/disk/by-label/nixos";
    fsType = "ext4";
  };

  fileSystems."/boot" = {
    device = "/dev/disk/by-label/NIXBOOT";
    fsType = "vfat";
    options = [
      "fmask=0022"
      "dmask=0022"
    ];
  };

  system.stateVersion = "25.11";
}
