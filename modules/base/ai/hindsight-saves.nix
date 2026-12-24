{config, ...}: let
  inherit (config) ompProfiles;
in {
  # omp extension: saves conversations to Hindsight in place of omp's auto-retain (see the .ts header).
  flake.modules.homeManager.base = {
    programs.omp.settings.hindsight.autoRetain = false;
    home.file = ompProfiles.inEach {"extensions/hindsight-saves.ts".source = ./omp/extensions/hindsight-saves.ts;};
  };
}
