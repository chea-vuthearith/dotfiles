{
  # A crashed omp comes back in the same pane and goes on with its work (see ./omp/crash-resume.zsh).
  flake.modules.homeManager.base = {
    programs.zsh.initContent = builtins.readFile ./omp/crash-resume.zsh;
    # default profile and the `personal` profile, like session-host.nix; from the whole ./omp because it imports ../lib
    home.file.".omp/agent/extensions/crash-resume.ts".source = "${./omp}/extensions/crash-resume.ts";
    home.file.".omp/profiles/personal/agent/extensions/crash-resume.ts".source = "${./omp}/extensions/crash-resume.ts";
  };
}
