{
  # A crashed omp comes back in the same pane and goes on with its work (see ./omp/crash-resume.zsh).
  flake.modules.homeManager.base = {
    programs.zsh.initContent = builtins.readFile ./omp/crash-resume.zsh;
    # default profile and the `personal` profile, like session-host.nix; from the whole ./omp because it imports ../lib
    home.file.".omp/agent/extensions/crash-resume.ts".source = "${./omp}/extensions/crash-resume.ts";
    home.file.".omp/profiles/personal/agent/extensions/crash-resume.ts".source = "${./omp}/extensions/crash-resume.ts";
  };

  # Two fixes omp 18.20.3 lacks. Drop each once nixpkgs' omp has it: it then no longer applies.
  flake.modules.nixos.base.nixpkgs.overlays = [
    (final: prev: {
      omp = prev.omp.overrideAttrs (o: {
        # Bun's recursive fs.watch reports a watched directory that was deleted or moved with an undefined
        # filename, and omp's LSP file watcher crashed on it.
        patches =
          (o.patches or [])
          ++ [
            (final.fetchpatch2 {
              url = "https://github.com/can1357/oh-my-pi/commit/21ff25c0a6bc41e6b40810e630e08b00a52c8d14.patch?full_index=1";
              includes = ["packages/coding-agent/src/lsp/watched-files.ts"];
              hash = "sha256-7WZhu3GdpnhGmmCvdn0dOK/snX7VkbZRr4Jgz51Jo3M=";
            })
          ];
        # A crash while the model was answering was recorded like the user's own interrupt, so `--restore`
        # left the turn unfinished. Same rule as upstream's cutsTurnOff().
        postPatch =
          (o.postPatch or "")
          + ''
            substituteInPlace packages/coding-agent/src/session/agent-session.ts --replace-fail \
              'options.reason === postmortem.Reason.EXIT ? INTERRUPTED_TURN_ERROR' \
              '![undefined, postmortem.Reason.MANUAL, postmortem.Reason.SIGINT].includes(options.reason) ? INTERRUPTED_TURN_ERROR'
          '';
      });
    })
  ];
}
