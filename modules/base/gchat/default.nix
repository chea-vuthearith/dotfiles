# gchat: read-only Google Chat CLI (GET requests only). Usage in gchat.py's docstring or
# `gchat --help`. Reads an OAuth refresh token (scopes chat.spaces.readonly +
# chat.messages.readonly) from ~/.config/commitments/google.json, or $GCHAT_CREDENTIALS.
{...}: {
  flake.modules.homeManager.base = {pkgs, ...}: {
    home.packages = [
      (pkgs.writers.writePython3Bin "gchat" {flakeIgnore = ["E501" "W503"];} (builtins.readFile ./gchat.py))
    ];
  };
}
