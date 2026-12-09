{config, ...}: let
  inherit (config) username;
in {
  # What waits on kuro (./commitments.py): Gmail + Google Chat (daily, local Ollama digests them
  # into Calendar/Tasks reminders), Gemini meeting notes and GitHub notifications (every 10 min)
  # go into a triage queue; a Telegram bot posts each with Do / Skip / Snooze, and Do hands it to
  # the repo's orchestrator agent in Tern (tab orch-<repo>, spawned with omp if missing).
  # `commitments run` (also over ssh) starts a scan now. Mail never leaves the server.
  #
  # Google side: project chea-commitments (Gmail, Chat, Calendar, Tasks, People, Drive APIs on),
  # Internal OAuth consent screen, Desktop OAuth client commitments-cli, and the Chat API
  # "Configuration" page filled in (required even for user-auth calls).
  #
  # sops secret commitments-google (owned by kuro): authorized-user JSON (client_id,
  # client_secret, refresh_token; scopes include drive.readonly for the meeting notes) merged
  # with {calendarId, taskListId} of the "Commitments" calendar and task list.
  # GitHub uses the server's `gh` login (kuro is a groundup-ai collaborator without admin, so
  # notifications are polled; webhooks need repo admin).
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
      flakeIgnore = ["E501" "W503" "E203"];
    } (builtins.readFile ./commitments.py);
    env = [
      "CREDENTIALS=${secrets.commitments-google.path}"
      "MODEL=qwen2.5:3b"
      "GH=${pkgs.gh}/bin/gh"
      "TELEGRAM_TOKEN_FILE=${secrets.telegram-bot-token.path}"
      "TELEGRAM_CHAT_ID=1176935257" # as in base/ai/telegram.nix
      # dispatch runs tern, tern-msg (socat, jq) and omp from the user profile
      "PATH=/etc/profiles/per-user/${username}/bin:/run/current-system/sw/bin"
    ];
    # One StateDirectory for all three: queue.json is shared (flock'd).
    service = description: mode: extra: {
      Unit = {
        Description = description;
        # Skip until the host can decrypt the Google credentials.
        ConditionPathExists = secrets.commitments-google.path;
      };
      Service =
        {
          ExecStart = "${commitments}/bin/commitments ${mode}";
          StateDirectory = "commitments";
          Environment = env;
        }
        // extra;
    };
  in {
    home.packages = [commitments];

    systemd.user.services = {
      commitments = service "Digest Gmail and Google Chat into reminders and the triage queue" "scan" {Type = "oneshot";};
      commitments-watch = service "Queue new Gemini meeting notes and GitHub notifications" "watch" {Type = "oneshot";};
      commitments-bot =
        service "Telegram triage of the commitments queue" "bot" {
          Restart = "always";
          RestartSec = "30s";
        }
        // {Install.WantedBy = ["default.target"];};
    };

    systemd.user.timers = {
      commitments = {
        Unit.Description = "Scan Gmail and Google Chat daily at midnight";
        Timer = {
          OnCalendar = "*-*-* 00:00:00";
          Persistent = true;
        };
        Install.WantedBy = ["timers.target"];
      };
      commitments-watch = {
        Unit.Description = "Check for new meeting notes and GitHub notifications every 10 minutes";
        Timer = {
          OnCalendar = "*:0/10";
          Persistent = true;
        };
        Install.WantedBy = ["timers.target"];
      };
    };
  };
}
