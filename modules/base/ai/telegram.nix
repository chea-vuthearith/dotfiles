{config, ...}: let
  inherit (config) username;
in {
  # One bot (@cheaserverbot) shared by every host. `telegram read` calls getUpdates, and the update queue is
  # per bot: whichever host reads first gets (and downloads) the messages; the others never see them.
  # The omp extension (`telegram` and `checkin` tools, see the .ts header) is linked by ./default.nix with the
  # rest of ./omp: its `checkin` imports ./omp/lib/board.ts.
  flake.modules.nixos.base = {
    sops.secrets.telegram-bot-token.owner = username;
  };
}
