{config, ...}: let
  inherit (config) username;
in {
  # Commitment tracker: reads Gmail + Google Chat, asks the local Ollama (ollama.nix)
  # what kuro owes people and what people owe him, adds Calendar reminders linking the
  # source message and posts a digest to a Chat space (./commitments.py). Mail never
  # leaves the server.
  #
  # Google side: project chea-commitments (Gmail, Chat, Calendar, People APIs on),
  # Internal OAuth consent screen, a Desktop OAuth client, and the Chat API
  # "Configuration" page filled in (required even for user-auth calls).
  #
  # sops secrets (owned by kuro):
  #   commitments-google   authorized-user JSON from
  #                        `gcloud auth application-default login --client-id-file=client.json --scopes=
  #                        openid,email,profile,gmail.readonly,chat.messages.readonly,chat.spaces.readonly,
  #                        calendar.events,calendar.settings.readonly,directory.readonly` (full URLs)
  #   commitments-webhook  incoming-webhook URL of the digest Chat space
  flake.modules.nixos.host-server = {
    sops.secrets.commitments-google.owner = username;
    sops.secrets.commitments-webhook.owner = username;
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
        Description = "Turn owed replies in Gmail and Google Chat into Calendar reminders";
        # Skip until the host can decrypt the Google credentials.
        ConditionPathExists = [secrets.commitments-google.path secrets.commitments-webhook.path];
      };
      Service = {
        Type = "oneshot";
        ExecStart = "${commitments}/bin/commitments";
        StateDirectory = "commitments";
        Environment = [
          "CREDENTIALS=${secrets.commitments-google.path}"
          "WEBHOOK_FILE=${secrets.commitments-webhook.path}"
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
