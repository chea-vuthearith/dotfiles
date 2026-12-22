{inputs, ...}: {
  flake.modules.homeManager.base = {pkgs, ...}: {
    home.packages = with pkgs; [
      nixd
      alejandra
      statix
      # abort-on-warn eval of this flake's hosts, one eval at a time per user: each takes
      # ~1 GB, and parallel agent evals on the server get killed by earlyoom.
      (writeShellApplication {
        name = "nix-eval-hosts";
        runtimeInputs = [util-linux];
        text = ''
          hosts=("$@")
          ((''${#hosts[@]})) || hosts=(laptop desktop server)
          lock=''${XDG_RUNTIME_DIR:-/tmp}/nix-eval-hosts.lock
          rc=0
          for h in "''${hosts[@]}"; do
            if drv=$(flock "$lock" nix eval --no-eval-cache --option abort-on-warn true --raw ".#nixosConfigurations.$h.config.system.build.toplevel.drvPath"); then
              echo "$h: $drv"
            else
              echo "$h: eval failed" >&2
              rc=1
            fi
          done
          exit "$rc"
        '';
      })
    ];

    nix.nixPath = ["nixpkgs=${inputs.nixpkgs}"]; # for nixd lsp
  };
}
