{
  # code-index: per-worktree code index (ctags symbols + SQLite FTS5) that agents query before grepping;
  # the rule is in ../agent-rules.md ("Code questions"), usage in code-index.py's docstring.
  flake.modules.homeManager.base = {pkgs, ...}: let
    py = pkgs.writers.writePython3Bin "code-index-py" {flakeIgnore = ["E501"];} (builtins.readFile ./code-index.py);
  in {
    home.packages = [
      (pkgs.writeShellApplication {
        name = "code-index";
        runtimeInputs = [pkgs.git pkgs.universal-ctags];
        text = ''exec ${py}/bin/code-index-py "$@"'';
      })
    ];
  };
}
