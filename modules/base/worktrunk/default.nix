# Worktrunk (`wt`, https://worktrunk.dev): the only way to create and remove git worktrees. Agents set a purpose
# and an owner per branch with `wt config state vars set`; `wt list` shows them. ai/omp/extensions/worktree-guard.ts
# refuses raw `git worktree` commands.
{lib, ...}: {
  flake.modules.homeManager.base = {pkgs, ...}: {
    programs.worktrunk = {
      enable = true;
      settings = {
        worktree-path = "~/worktrees/{{ repo }}/{{ branch | sanitize }}";
        list.custom-columns = {
          Purpose = {
            template = "{{ vars.purpose }}";
            width = 60;
          };
          Owner = {
            template = "{{ vars.owner }}";
            width = 20;
          };
        };
        pre-remove =
          {detached = "sh ~/.config/worktrunk/refuse-detached.sh";}
          # from 0.82 on, `wt remove --force` saves uncommitted work itself
          // lib.optionalAttrs (lib.versionOlder pkgs.worktrunk.version "0.82") {
            backup = "sh ~/.config/worktrunk/backup-uncommitted.sh";
          };
      };
    };
    xdg.configFile = {
      "worktrunk/refuse-detached.sh".source = ./refuse-detached.sh;
      "worktrunk/backup-uncommitted.sh".source = ./backup-uncommitted.sh;
    };
  };
}
