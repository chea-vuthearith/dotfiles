{config, ...}: let
  inherit (config) username;
in {
  flake.modules.nixos.base = {...}: {
    nixpkgs.config.allowUnfree = true;
    nix = {
      settings = {
        trusted-users = ["root" username];
        experimental-features = ["nix-command" "flakes"];
        max-jobs = "auto";
        cores = 0;
        keep-outputs = true;
        keep-derivations = true;
        extra-substituters = [
          "https://cache.nixos.org"
          "https://nix-community.cachix.org"
          "https://cache.numtide.com"
        ];
        extra-trusted-public-keys = [
          "cache.nixos.org-1:6NCHdD59X431o0gWypbMrAURkbJ16ZPMQFGspcDSg+E="
          "nix-community.cachix.org-1:mB9FSh9qf2dCimDSUo8Zy7bkq5CX+/rkCWyvRCYg3Fs="
          "niks3.numtide.com-1:DTx8wZduET09hRmMtKdQDxNNthLQETkc/yaX7M4qK0g="
        ];
        warn-dirty = false;
        build-use-substitutes = true;
        # A build that leaves less than 10 GiB free deletes unused store paths until 30 GiB is free. Old
        # generations are not unused; those go weekly (programs.nh.clean below).
        min-free = 10 * 1024 * 1024 * 1024;
        max-free = 30 * 1024 * 1024 * 1024;
      };

      # Builds yield CPU and disk to interactive work.
      daemonCPUSchedPolicy = "idle";
      daemonIOSchedClass = "idle";

      # Weekly dedup instead of auto-optimise-store, which slows every build.
      optimise = {
        automatic = true;
        dates = ["weekly"];
      };
    };
    # Weekly: delete system and home generations older than 7 days, then collect garbage. nh instead of nix.gc,
    # whose --delete-older-than cannot also keep the last 5 on a host that was not deployed for a while.
    programs.nh = {
      enable = true;
      clean = {
        enable = true;
        dates = "weekly";
        # Without --no-gcroots it would also delete `result` links and direnv shells in the repos.
        extraArgs = "--keep-since 7d --keep 5 --no-gcroots";
      };
    };
  };
  flake.modules.homeManager.base = {...}: {
    home.sessionVariables.NIXPKGS_ALLOW_UNFREE = 1;
  };
}
