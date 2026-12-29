{...}: {
  flake.modules.nixos.base = {lib, ...}: let
    # earlyoom's SIGTERM is a clean exit, which the modules' defaults (on-failure, none for automatic-timezoned) do not restart.
    alwaysRestart = {
      unitConfig.StartLimitIntervalSec = 0;
      serviceConfig = {
        Restart = lib.mkForce "always";
        RestartSec = "10s";
      };
    };
  in {
    # Timezone follows location (geoclue), so it changes when travelling.
    services.automatic-timezoned.enable = true;
    systemd.services = {
      automatic-timezoned = alwaysRestart;
      automatic-timezoned-geoclue-agent = alwaysRestart;
    };
    systemd.user.services.geoclue-agent = alwaysRestart;
    # The NixOS geoclue module omits the [ip] source, leaving hosts without wifi
    # (desktop on ethernet) without a location and stuck on UTC. BeaconDB also
    # answers from the public IP (city-level, plenty for a timezone).
    environment.etc."geoclue/conf.d/90-ip.conf".text = ''
      [ip]
      enable=true
      method=ichnaea
    '';
    services.logind.settings.Login.HandlePowerKey = "ignore";
    system.stateVersion = "24.11";
  };
  flake.modules.homeManager.base = {...}: {
    home = {
      stateVersion = "24.11";
      preferXdgDirectories = true;
    };
  };
}
