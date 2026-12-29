{...}: {
  flake.modules.nixos.host-desktop = {pkgs, ...}: {
    services = {xserver.videoDrivers = ["modesetting"];};
    boot.kernelParams = ["amdgpu.ppfeaturemask=0xffffffff"];

    systemd.packages = [pkgs.lact];
    systemd.services.lactd = {
      wantedBy = ["multi-user.target"];
      unitConfig.StartLimitIntervalSec = 0;
      # earlyoom's SIGTERM is a clean exit, which on-failure (the packaged unit's default) does not restart.
      serviceConfig = {
        Restart = "always";
        RestartSec = "10s";
      };
    };

    hardware.graphics.extraPackages = with pkgs; [
      rocmPackages.clr.icd
      rocmPackages.rocminfo
      rocmPackages.hipblas
    ];

    environment = {
      sessionVariables = {HSA_OVERRIDE_GFX_VERSION = "10.3.1";};
      systemPackages = with pkgs; [lact clinfo];
    };
  };
}
