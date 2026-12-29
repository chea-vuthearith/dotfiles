{config, ...}: {
  flake.modules.nixos.base = {lib, ...}: {
    users.users.${config.username}.extraGroups = ["networkmanager"];
    networking = {
      networkmanager = {
        enable = true;
      };
      firewall = {
        enable = true;
      };
      wg-quick.interfaces = {
        wg0 = {
          configFile = "/etc/wireguard/wg0.conf";
          autostart = lib.mkDefault false; # host-server turns it on
        };
      };
    };

    systemd.network.wait-online.enable = false; # network dont block boot

    # earlyoom's SIGTERM is a clean exit, which on-failure (the packaged unit's default) does not restart.
    systemd.services.NetworkManager = {
      unitConfig.StartLimitIntervalSec = 0;
      serviceConfig = {
        Restart = "always";
        RestartSec = "10s";
      };
    };
    # The module sets no Restart, and NetworkManager waits a minute before it asks D-Bus to start this again.
    systemd.services.wpa_supplicant = {
      unitConfig.StartLimitIntervalSec = 0;
      serviceConfig = {
        Restart = "always";
        RestartSec = "10s";
      };
    };
  };
  flake.modules.homeManager.base = {...}: {
    programs.zsh.shellAliases = {
      wgu = "sudo systemctl start wg-quick-wg0.service";
      wgd = "sudo systemctl stop wg-quick-wg0.service";
    };
  };
}
