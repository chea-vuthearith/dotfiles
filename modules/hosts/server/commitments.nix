{config, ...}: let
  inherit (config) username;
in {
  # Commitment tracker: reads Gmail + Google Chat, asks the local Ollama (ollama.nix)
  # what kuro owes people and what people owe him, adds Calendar reminders linking the
  # source message and posts a digest to a Chat space (./commitments.py). Mail never
  # leaves the server.
  #
  # Google side: project chea-commitments (Gmail, Chat, Calendar, Tasks, People APIs on),
  # Internal OAuth consent screen, Desktop OAuth client commitments-cli, and the Chat
  # API "Configuration" page filled in (required even for user-auth calls).
  #
  # sops secret commitments-google (owned by kuro): authorized-user JSON (client_id,
  # client_secret, refresh_token) merged with {calendarId, taskListId} of the
  # "Commitments" secondary calendar and task list the items are filed into.
  flake.modules.nixos.host-server = {
    sops.secrets.commitments-google.owner = username;
  };

  flake.modules.homeManager.host-server = {
    osConfig,
    pkgs,
    ...
  }: let
    secrets = osConfig.sops.secrets;
    commitments = pkgs.writers.writePython3Bin "commitments" {
      flakeIgnore = ["E501" "W503"];
    } (builtins.readFile ./commitments.py);
  in {
    home.packages = [commitments];

    systemd.user.services.commitments = {
      Unit = {
        Description = "File owed replies from Gmail and Google Chat as Calendar events and Tasks";
        # Skip until the host can decrypt the Google credentials.
        ConditionPathExists = secrets.commitments-google.path;
      };
      Service = {
        Type = "oneshot";
        ExecStart = "${commitments}/bin/commitments";
        StateDirectory = "commitments";
        Environment = [
          "CREDENTIALS=${secrets.commitments-google.path}"
          "MODEL=qwen2.5:3b"
        ];
      };
    };

    systemd.user.timers.commitments = {
      Unit.Description = "Check for owed replies every two hours during the day";
      Timer = {
        OnCalendar = "*-*-* 08..20/2:00:00";
        Persistent = true;
      };
      Install.WantedBy = ["timers.target"];
    };
  };
}
