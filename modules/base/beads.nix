# Beads (https://github.com/gastownhall/beads): task lists for agents, one per repo plus `personal`. Everything is on
# the server in ~/.local/share/beads and nothing in any repo; ./beads/bd.sh is the `bd` command on every host.
#   lists/<name>/   the list's folder; its .beads/hooks links to ~/.config/beads/hooks, shared by all lists
#   dolt/           the databases, one per list, served by the user service `beads` on localhost
#   password        the database password, made on first start; other local users can reach the port
# Nightly backup to /srv/storage/backup/beads. To restore a lost list: copy its folder back into lists/, stop the
# service, then in dolt/ (<db> is `dolt_database` in the folder's .beads/metadata.json):
#   DOLT_ROOT_PATH=$PWD nix run nixpkgs#dolt -- backup restore file:///srv/storage/backup/beads/databases/<db> <db>
_: let
  server = "server";
  port = 3308;
  fill = builtins.replaceStrings ["@server@" "@port@" "@mount@" "@dest@"] [server (toString port) "/srv/storage" "/srv/storage/backup/beads"];
in {
  flake.modules.homeManager.base = {pkgs, ...}: {
    home.packages = [
      (pkgs.writeShellApplication {
        name = "bd";
        # ssh comes from the system
        runtimeInputs = [pkgs.beads pkgs.git pkgs.coreutils pkgs.util-linux pkgs.jq];
        text = fill (builtins.readFile ./beads/project.sh + builtins.readFile ./beads/bd.sh);
      })
    ];
  };

  flake.modules.homeManager.host-server = {
    lib,
    pkgs,
    ...
  }: let
    start = pkgs.writeShellApplication {
      name = "beads-server";
      runtimeInputs = [pkgs.dolt pkgs.coreutils];
      text = fill (builtins.readFile ./beads/server.sh);
    };
    backup = pkgs.writeShellApplication {
      name = "beads-backup";
      runtimeInputs = [pkgs.dolt pkgs.jq pkgs.rsync pkgs.coreutils pkgs.util-linux];
      text = fill (builtins.readFile ./beads/backup.sh);
    };
  in {
    systemd.user = {
      services = {
        beads = {
          Unit.Description = "Beads task lists (Dolt server)";
          Service = {
            ExecStart = lib.getExe start;
            Restart = "always";
            RestartSec = 5;
          };
          Install.WantedBy = ["default.target"];
        };
        beads-backup = {
          Unit = {
            Description = "Back up the Beads task lists to the storage disk";
            After = ["beads.service"];
          };
          Service = {
            Type = "oneshot";
            ExecStart = lib.getExe backup;
          };
        };
      };
      timers.beads-backup = {
        Unit.Description = "Nightly backup of the Beads task lists";
        Timer = {
          OnCalendar = "03:30";
          Persistent = true;
        };
        Install.WantedBy = ["timers.target"];
      };
    };
  };
}
