{...}: {
  flake.modules.nixos.desktop = {pkgs, ...}: {
    hardware.i2c.enable = true;
    programs.gpu-screen-recorder.enable = true;
    services.atd.enable = true;
    # The module sets no Restart, so any exit, also a clean one after earlyoom's SIGTERM, would leave at jobs waiting.
    systemd.services.atd = {
      unitConfig.StartLimitIntervalSec = 0;
      serviceConfig = {
        Restart = "always";
        RestartSec = "10s";
      };
    };
    environment.systemPackages = with pkgs; [
      gpu-screen-recorder
    ];
  };
}
