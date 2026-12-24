# The omp profiles, and `omp` in the profile of the project it starts in. Which project uses which one is not here but on
# the server, beside the project's Beads list: `dispatch profile` (../dispatcher.nix) shows and sets it.
{
  lib,
  config,
  ...
}: let
  cfg = config.ompProfiles;
  inherit (lib) mkOption types;
in {
  options.ompProfiles = {
    names = mkOption {
      type = types.listOf (types.strMatching "[a-z0-9][a-z0-9._-]{0,63}");
      description = "Every omp profile. Each gets our settings, skills and agents, and a dispatcher on the server; its logins are made by hand.";
    };
    inEach = mkOption {
      type = types.raw;
      readOnly = true;
      default = files:
        lib.mergeAttrsList (map (name: let
          dir =
            if name == "default"
            then ".omp/agent"
            else ".omp/profiles/${name}/agent";
        in
          lib.mapAttrs' (path: lib.nameValuePair "${dir}/${path}") files)
        cfg.names);
      description = "Turns `home.file` entries relative to an agent folder into entries for every profile's: a named profile sees none of the default one's files.";
    };
  };

  config.ompProfiles.names = ["default" "personal"];

  config.flake.modules.homeManager.base = {pkgs, ...}: let
    ompProfile = pkgs.writeShellApplication {
      name = "omp-profile";
      # ssh comes from the system
      runtimeInputs = [pkgs.git pkgs.coreutils pkgs.gawk pkgs.jq];
      text =
        builtins.readFile ../beads/project.sh
        + builtins.replaceStrings ["@server@"] ["server"] (builtins.readFile ./omp-profile.sh);
    };
    launcher = pkgs.writeShellApplication {
      name = "omp";
      text =
        builtins.replaceStrings ["@omp@" "@omp-profile@"] ["${pkgs.omp}/bin/omp" (lib.getExe ompProfile)]
        (builtins.readFile ./omp-launcher.sh);
    };
  in {
    home.packages = [ompProfile];
    home.file = cfg.inEach {"extensions/project-profile.ts".source = ./omp/extensions/project-profile.ts;};
    programs.omp.package = pkgs.symlinkJoin {
      name = "omp-by-project-${pkgs.omp.version}";
      paths = [launcher pkgs.omp]; # the first one's bin/omp wins
      meta.mainProgram = "omp";
    };
  };
}
