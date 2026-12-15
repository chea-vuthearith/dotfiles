{
  # wt: the only way to create and remove git worktrees; keeps one registry of every worktree on every host
  # (wt.sh). Hosts without Nix get a plain copy via `wt install-remote <host>`.
  flake.modules.homeManager.base = {pkgs, ...}: {
    home.packages = [
      (pkgs.writeShellApplication {
        name = "wt";
        runtimeInputs = [pkgs.git pkgs.jq pkgs.openssh pkgs.util-linux pkgs.gnutar pkgs.gzip pkgs.coreutils pkgs.gawk];
        text = builtins.readFile ./wt.sh;
      })
    ];
  };
}
