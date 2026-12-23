{config, ...}: {
  # Raspberry Pi 4 (4 GB), headless, one job: the camera recorder (frigate.nix). `core` only:
  # no agent tooling, language servers or desktop parts.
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
    # The SD image module also defines the root filesystem and the U-Boot/extlinux boot, so the
    # flashed card (or USB SSD: same image) and later deploys are the same configuration. Mainline kernel: it is in the
    # binary cache, the vendor kernel (nixos-hardware) would be compiled here.
    # Image: scripts/pi-image.sh.
    imports = [
      "${modulesPath}/installer/sd-card/sd-image-aarch64.nix"
      "${modulesPath}/profiles/minimal.nix"
    ];
    # Rescue tools and extra filesystems the image module brings in.
    disabledModules = ["profiles/base.nix"];

    time.timeZone = "Asia/Phnom_Penh";
    system.stateVersion = "26.11";

    # Less wear on an SD card: logs stay in RAM, metadata is flushed once a minute.
    services.journald.settings.Journal.Storage = "volatile";
    fileSystems."/".options = ["noatime" "commit=60"];

    users.users.${config.username} = {
      # zsh is configured by home-manager in `base`, which this host does not have.
      shell = lib.mkForce pkgs.bashInteractive;
      # Placed on the card or SSD by hand before the first boot (INSTALL.md); read when the user is created.
      hashedPasswordFile = "/var/lib/${config.username}-password";
    };
  };

  flake.modules.homeManager.host-pi.home.stateVersion = "26.11";
}
