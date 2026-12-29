{config, ...}: {
  flake.modules.nixos.desktop = {...}: {
    users.users.${config.username}.extraGroups = ["audio"];
    security.rtkit.enable = true;
    # The unit sets no Restart; D-Bus would start it only on the next request, without its watchdog until then.
    systemd.services.rtkit-daemon = {
      unitConfig.StartLimitIntervalSec = 0;
      serviceConfig = {
        Restart = "always";
        RestartSec = "10s";
      };
    };
    services.pipewire = {
      enable = true;
      alsa.enable = true;
      alsa.support32Bit = true;
      pulse.enable = true;
      wireplumber.enable = true;
    };
  };
}
