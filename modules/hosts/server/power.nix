{...}: {
  flake.modules.nixos.host-server = {...}: {
    # Don't suspend when lid closes (server must keep running)
    services.logind.settings.Login = {
      HandleLidSwitch = "ignore";
      HandleLidSwitchExternalPower = "ignore";
    };

    # Blank/restore backlight hardware on lid events
    services.acpid = {
      enable = true;
      handlers = {
        lid-close = {
          event = "button/lid LID close";
          action = ''
            for f in /sys/class/backlight/*/brightness; do
              echo 0 > "$f" 2>/dev/null || true
            done
          '';
        };
        lid-open = {
          event = "button/lid LID open";
          action = ''
            for f in /sys/class/backlight/*/max_brightness; do
              cat "$f" > "''${f%max_brightness}brightness" 2>/dev/null || true
            done
          '';
        };
      };
    };
    # The module sets no Restart, so any exit, also a clean one after earlyoom's SIGTERM, would leave the lid events unhandled.
    systemd.services.acpid = {
      unitConfig.StartLimitIntervalSec = 0;
      serviceConfig = {
        Restart = "always";
        RestartSec = "10s";
      };
    };
  };
}
