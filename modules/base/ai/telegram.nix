{config, ...}: let
  inherit (config) username;
in {
  # One bot (@cheaserverbot) shared by every host. `telegram read` calls getUpdates, and the update queue is
  # per bot: whichever host reads first gets (and downloads) the messages; the others never see them.
  # The omp extension (`telegram` and `checkin` tools, see the .ts header) is linked by ./default.nix with the
  # rest of ./omp: it imports from ./omp/lib.
  flake.modules.nixos.base = {
    config,
    pkgs,
    ...
  }: {
    sops.secrets.telegram-bot-token.owner = username;
    # chatId: the user's Telegram user id (= private chat id), not secret.
    environment.etc."telegram-bot.json".text = builtins.toJSON {
      tokenFile = config.sops.secrets.telegram-bot-token.path;
      chatId = "1176935257";
    };
    environment.systemPackages = [pkgs.telegram-send];
    # `echo text | telegram-send`, for scripts and units (hosts/server/failure-alerts.nix, ./omp/crash-resume.zsh)
    nixpkgs.overlays = [
      (final: _: {
        telegram-send = final.writeShellScriptBin "telegram-send" ''
          exec ${final.lib.getExe final.bun} ${./omp/lib}/telegram-send.ts
        '';
      })
    ];
  };
}
