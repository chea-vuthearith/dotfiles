# Restart crashed omp agent blocks in Tern (tern/revive.sh), polled every 15s by a user timer.
# Depends on the Tern session daemon (tern-daemon, in tern.nix) running: `tern ls`/`split`
# talk to its socket. Outside a pane, tern acts on the first window's sessions.
{...}: {
  flake.modules.homeManager.base = {pkgs, ...}: let
    revive = pkgs.writeShellApplication {
      name = "tern-omp-revive";
      runtimeInputs = [pkgs.tern pkgs.jq pkgs.findutils pkgs.coreutils];
      text = builtins.readFile ./tern/revive.sh;
    };
  in {
    home.packages = [revive];
    systemd.user.services.tern-omp-revive = {
      Unit.Description = "Restart crashed omp blocks in Tern";
      Service = {
        Type = "oneshot";
        ExecStart = "${revive}/bin/tern-omp-revive";
      };
    };
    systemd.user.timers.tern-omp-revive = {
      Unit.Description = "Poll Tern for crashed omp blocks";
      Install.WantedBy = ["timers.target"];
      Timer = {
        OnBootSec = "1min";
        OnUnitActiveSec = "15s";
        AccuracySec = "5s";
      };
    };
  };
}
