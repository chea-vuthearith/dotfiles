{...}: {
  flake.modules.nixos.host-laptop = {...}: let
    # earlyoom's SIGTERM is a clean exit, which the units' defaults (on-failure for upower, none for thermald) do not restart.
    alwaysRestart = {
      unitConfig.StartLimitIntervalSec = 0;
      serviceConfig = {
        Restart = "always";
        RestartSec = "10s";
      };
    };
  in {
    powerManagement.enable = true;
    services = {
      power-profiles-daemon.enable = false;
      tuned.enable = false;
      upower.enable = true;
      thermald.enable = true;
      logind = {
        settings.Login = {
          HoldoffTimeoutSec = "0s";
          HandleLidSwitch = "suspend-then-hibernate";
        };
      };
      tlp = {
        enable = true;
        settings = {
          STOP_CHARGE_THRESH_BAT0 = 80;
        };
      };
    };

    systemd = {
      sleep.settings.Sleep = {
        HibernateDelaySec = "60min";
      };
      services = {
        thermald = alwaysRestart;
        upower = alwaysRestart // {after = ["multi-user.target"];};
      };
    };
  };
}
