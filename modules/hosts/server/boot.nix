{lib, ...}: {
  flake.modules.nixos.host-server = {...}: {
    # /tmp on the SSD, not tmpfs (base/storage.nix): RAM is the server's scarce resource (Frigate,
    # hindsight, local nix builds); still wiped on boot, and tmpfiles ages out 10-day-old files meanwhile
    boot.tmp = {
      useTmpfs = lib.mkForce false;
      cleanOnBoot = true;
    };
    boot.loader = {
      systemd-boot = {
        enable = true;
        configurationLimit = 3;
      };
      efi.canTouchEfiVariables = true;
      timeout = 3;
    };
  };
}
