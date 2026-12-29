{...}: {
  flake.modules.homeManager.desktop = {lib, ...}: let
    # earlyoom's SIGTERM is a clean exit, which on-failure (the module's default) does not restart.
    alwaysRestart = {
      Unit.StartLimitIntervalSec = 0;
      Service = {
        Restart = lib.mkForce "always";
        RestartSec = "10s";
      };
    };
  in {
    services = {
      cliphist = {
        enable = true;
        systemdTargets = ["hyprland-session.target"];
      };

      hyprpolkitagent.enable = true;
    };
    systemd.user.services = {
      cliphist = alwaysRestart;
      cliphist-images = alwaysRestart;
    };
  };
}
