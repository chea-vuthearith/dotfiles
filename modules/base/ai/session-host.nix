{
  # omp extension: one `Host: <name> (<role>).` line in every session's system prompt (see the .ts header).
  flake.modules.homeManager.base = {
    pkgs,
    osConfig,
    ...
  }: let
    hostName = osConfig.networking.hostName;
    extension = pkgs.replaceVars ./omp/extensions/session-host.ts {
      inherit hostName;
      role =
        {
          laptop = "the user's laptop: no builds here, build on desktop or server";
          desktop = "workstation, builds and heavy jobs OK";
          server = "headless server, no GUI, low on RAM: nix builds OK, heavy jobs (test suites, browsers, containers, model runs) go to desktop";
        }
        .${
          hostName
        };
    };
  in {
    # default profile and the `personal` profile, like telegram.nix
    home.file.".omp/agent/extensions/session-host.ts".source = extension;
    home.file.".omp/profiles/personal/agent/extensions/session-host.ts".source = extension;
  };
}
