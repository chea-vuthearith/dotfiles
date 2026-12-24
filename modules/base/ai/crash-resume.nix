{config, ...}: let
  inherit (config) ompProfiles;
in {
  # A crashed omp comes back in the same pane and goes on with its work (see ./omp/crash-resume.zsh).
  flake.modules.homeManager.base = {
    programs.zsh.initContent = builtins.readFile ./omp/crash-resume.zsh;
    # from the whole ./omp because it imports ../lib
    home.file = ompProfiles.inEach {"extensions/crash-resume.ts".source = "${./omp}/extensions/crash-resume.ts";};
  };
}
