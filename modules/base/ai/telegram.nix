{config, ...}: let
  inherit (config) username;
in {
  # One bot (@cheaserverbot) shared by every host. `telegram read` calls getUpdates, and the update queue is
  # per bot: whichever host reads first gets (and downloads) the messages; the others never see them.
  flake.modules.nixos.base = {
    sops.secrets.telegram-bot-token.owner = username;
  };
  # omp `telegram` tool: urgent blocking pings while kuro is away, and reading what he sends the bot (see the .ts header).
  flake.modules.homeManager.base = {
    pkgs,
    lib,
    osConfig,
    ...
  }: let
    filled = pkgs.replaceVars ./omp/extensions/telegram.ts {
      tokenFile = osConfig.sops.secrets.telegram-bot-token.path;
      chatId = "1176935257"; # kuro's user id (= private chat id); not secret
      # lid closed = away, only on the laptop; the server is an old laptop that stays shut
      checkLid = lib.boolToString (osConfig.networking.hostName == "laptop");
    };
    # Next to the rest of ./omp in one store dir: `checkin` imports ../lib/board.ts, and Bun resolves
    # imports from the module's real path (see ./omp/tools/README.md, `board`).
    extension = "${pkgs.runCommand "omp-telegram-extension" {} ''
      cp -r ${./omp} $out
      chmod u+w $out/extensions
      cp ${filled} $out/extensions/telegram.ts
    ''}/extensions/telegram.ts";
  in {
    # default profile and the `personal` profile (default.nix mirrors the rest of ~/.omp/agent)
    home.file.".omp/agent/extensions/telegram.ts".source = extension;
    home.file.".omp/profiles/personal/agent/extensions/telegram.ts".source = extension;
  };
}
