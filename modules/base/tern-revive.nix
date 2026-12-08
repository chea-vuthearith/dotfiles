# Resume crashed omp agents in Tern (tern/revive.sh): a user timer scans every block for omp's
# crash recovery line (`Main: omp --resume <session>`) and types `omp --restore <session>` there.
# Needs the Tern session daemon (tern-daemon, in tern.nix): `tern ls`/`capture`/`run` talk to its
# socket; outside a pane, tern acts on the first window's sessions.
{...}: {
  flake.modules.homeManager.base = {pkgs, ...}: let
    revive = pkgs.writeShellApplication {
      name = "tern-omp-revive";
      runtimeInputs = [pkgs.tern pkgs.jq pkgs.gnugrep pkgs.gawk pkgs.coreutils];
      text = builtins.readFile ./tern/revive.sh;
    };
  in {
    home.packages = [revive];
    systemd.user.services.tern-omp-revive = {
      Unit.Description = "Resume crashed omp agents in Tern";
      Service = {
        Type = "oneshot";
        ExecStart = "${revive}/bin/tern-omp-revive";
      };
    };
    systemd.user.timers.tern-omp-revive = {
      Unit.Description = "Poll Tern for crashed omp agents";
      Install.WantedBy = ["timers.target"];
      Timer = {
        OnBootSec = "1min";
        OnUnitActiveSec = "5min";
        AccuracySec = "30s";
      };
    };
  };
}
