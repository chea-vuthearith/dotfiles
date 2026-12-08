# tern-omp-revive (tern/revive.sh): resume omp in a Tern block from its newest transcript.
# Needs the Tern session daemon (tern-daemon, in tern.nix): `tern ls`/`run` talk to its socket.
# No timer yet: what a crashed agent block looks like is still unconfirmed.
{...}: {
  flake.modules.homeManager.base = {pkgs, ...}: {
    home.packages = [
      (pkgs.writeShellApplication {
        name = "tern-omp-revive";
        runtimeInputs = [pkgs.tern pkgs.jq pkgs.findutils pkgs.coreutils];
        text = builtins.readFile ./tern/revive.sh;
      })
    ];
  };
}
