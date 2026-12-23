{config, ...}: let
  inherit (config) username;
in {
  # Raspberry Pi 4 (4 GB), headless, one job: the camera recorder (frigate.nix). `core` only:
  # no agent tooling, language servers or desktop parts. Installed with scripts/pi-install.sh.
  hosts.pi = {
    system = "aarch64-linux";
    profiles = ["core"];
  };

  flake.modules.nixos.host-pi = {
    lib,
    modulesPath,
    pkgs,
    ...
  }: {
    imports = ["${modulesPath}/profiles/minimal.nix"];

    fileSystems = {
      # Metadata is flushed once a minute, to wear the disk less.
      "/" = {
        device = "/dev/disk/by-label/pi-root";
        fsType = "ext4";
        options = ["noatime" "commit=60"];
      };
      "/boot" = {
        device = "/dev/disk/by-label/PI-BOOT";
        fsType = "vfat";
        # Mounted only while a deploy writes to it: FAT does not survive a power cut mid-write.
        options = ["umask=0077" "nofail" "noauto" "x-systemd.automount" "x-systemd.idle-timeout=1min"];
      };
    };
    services.journald.settings.Journal.Storage = "volatile";

    # The Pi's network, USB and SD controllers.
    boot.initrd.availableKernelModules = [
      "pcie-brcmstb"
      "xhci_pci"
      "usbhid"
      "uas"
      "sd_mod"
      "mmc_block"
      "sdhci-iproc"
    ];

    # Network cable only. A route is not waited for: the Pi has to boot without a router too.
    networking = {
      useNetworkd = true;
      useDHCP = false;
      wireless.enable = false;
    };
    systemd.network.networks."10-lan" = {
      matchConfig.Name = "en* eth*";
      networkConfig = {
        DHCP = "yes";
        MulticastDNS = true; # pi.local, and server.local for the link (link.nix)
      };
    };
    systemd.network.wait-online.enable = false;

    # Way in on the home network when Tailscale is logged out: `ssh pi.local`, keys only.
    services.openssh = {
      enable = true;
      settings = {
        PasswordAuthentication = false;
        KbdInteractiveAuthentication = false;
        PermitRootLogin = "no";
        AllowUsers = [username];
      };
    };

    time.timeZone = "Asia/Phnom_Penh";
    system.stateVersion = "26.11";

    users.users.${username} = {
      # zsh is configured by home-manager in `base`, which this host does not have.
      shell = lib.mkForce pkgs.bashInteractive;
      openssh.authorizedKeys.keys = [
        "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIIDUA3TmXCEB9VcvbBtOKKuPYHLGD+FVWE1WB+UvbP53 ${username}"
      ];
      # Written by scripts/pi-install.sh; read when the user is created on the first boot.
      hashedPasswordFile = "/var/lib/${username}-password";
    };
  };

  flake.modules.homeManager.host-pi.home.stateVersion = "26.11";
}
