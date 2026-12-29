{...}: {
  flake.modules.nixos.host-laptop = {...}: {
    hardware = {
      bluetooth = {
        enable = true;
        powerOnBoot = false;
      };
    };
    systemd = {
      services.bluetooth = {
        after = ["multi-user.target"];
        # The unit sets no Restart, so any exit, also a clean one after earlyoom's SIGTERM, would leave Bluetooth off.
        unitConfig.StartLimitIntervalSec = 0;
        serviceConfig = {
          Restart = "always";
          RestartSec = "10s";
        };
      };
    };
  };
}
