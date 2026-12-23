{
  # omp extension: saves conversations to Hindsight in place of omp's auto-retain (see the .ts header).
  flake.modules.homeManager.base = {
    programs.omp.settings.hindsight.autoRetain = false;
    # default profile and the `personal` profile, like session-host.nix
    home.file.".omp/agent/extensions/hindsight-saves.ts".source = ./omp/extensions/hindsight-saves.ts;
    home.file.".omp/profiles/personal/agent/extensions/hindsight-saves.ts".source = ./omp/extensions/hindsight-saves.ts;
  };
}
