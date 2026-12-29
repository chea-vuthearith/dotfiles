{...}: {
  flake.modules.nixos.host-desktop = {...}: {
    systemd.sleep.settings.Sleep = {
      HibernateDelaySec = "120min";
    };
    services.power-profiles-daemon.enable = true;
    # earlyoom's SIGTERM is a clean exit, which the unit's on-failure does not restart.
    systemd.services.power-profiles-daemon = {
      unitConfig.StartLimitIntervalSec = 0;
      serviceConfig = {
        Restart = "always";
        RestartSec = "10s";
      };
    };
    swapDevices = [
      {
        device = "/var/lib/swapfile";
        size = 34 * 1024;
      }
    ];
    boot.kernelParams = ["resume_offset=89729024"];
    boot.resumeDevice = "/dev/nvme0n1p2";
  };
}
