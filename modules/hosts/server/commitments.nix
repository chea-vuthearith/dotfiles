{config, ...}: let
  inherit (config) username;
in {
  # What waits on the user (./commitments.py): Google Chat (read-only) and Gemini meeting notes become
  # cards on the Vikunja board (repo project, else "Inbox") nightly at midnight, and Chat cards
  # answered later in the conversation move to Done. GitHub review requests go straight to Tasked:
  # the repo's orchestrator drafts a pending review and hands the card to the user in Review. A card in
  # Tasked goes to the repo's orchestrator agent in Tern (tab orch-<repo>, revived or spawned with
  # omp if dead or missing). `commitments run` polls now.
  #
  # Google side: project chea-commitments (Chat, People, Drive APIs on), Internal OAuth consent
  # screen, Desktop OAuth client commitments-cli, Chat API "Configuration" page filled in.
  # sops secret commitments-google (owned by kuro): authorized-user JSON from `commitments auth`
  # (scopes: drive.readonly, chat.messages.readonly, chat.spaces.readonly, directory.readonly,
  # openid email profile). Refresh tokens of this custom client survive Workspace session
  # control (the Nov 6 token still refreshed on Dec 19); gcloud's own client would not.
  # GitHub uses the server's `gh` login (no repo admin, so notifications are polled).
  flake.modules.nixos.host-server = {
    sops.secrets.commitments-google.owner = username;
  };

  flake.modules.homeManager.host-server = {
    osConfig,
    pkgs,
    ...
  }: let
    script = pkgs.writers.writePython3Bin "commitments" {
      flakeIgnore = ["E501" "W503" "E203"];
    } (builtins.readFile ./commitments.py);
    # The build fails unless the Chat read-only guard refuses writes.
    commitments = pkgs.runCommand "commitments-checked" {} ''
      ${script}/bin/commitments selftest
      ln -s ${script} $out
    '';
    env = [
      "CREDENTIALS=${osConfig.sops.secrets.commitments-google.path}"
      # Claude Haiku on the user's personal Pro login (`claude /login` with this config dir).
      "CLAUDE=${pkgs.claude-code}/bin/claude"
      "CLAUDE_CONFIG_DIR=/home/${username}/.config/commitments/claude"
      "MODEL=haiku"
      "GH=${pkgs.gh}/bin/gh"
      # The board lib is the only Vikunja client; it imports only node builtins, so the lone file runs.
      # A wrapper: systemd splits Environment= values at spaces.
      "BOARD=${pkgs.writeShellScript "board" ''exec ${pkgs.bun}/bin/bun ${../../base/ai/omp/lib/board.ts} "$@"''}"
      # dispatch runs tern, tern-msg (socat, jq) and omp from the user profile
      "PATH=/etc/profiles/per-user/${username}/bin:/run/current-system/sw/bin"
    ];
    service = description: mode: {
      Unit = {
        Description = description;
        # A changed unit must not be restarted on activation: a poll can run for many minutes, and
        # home-manager's switch blocks on the restarted oneshot until it ends.
        X-SwitchMethod = "keep-old";
      };
      Service = {
        Type = "oneshot";
        # A user unit cannot be ordered after the system's vikunja.service, so wait until the board answers.
        ExecStartPre = "${pkgs.curl}/bin/curl -fsS -o /dev/null --max-time 5 --retry 60 --retry-delay 1 --retry-max-time 60 --retry-all-errors http://localhost:${toString osConfig.services.vikunja.port}/api/v1/info";
        ExecStart = "${commitments}/bin/commitments ${mode}";
        StateDirectory = "commitments";
        Environment = env;
      };
    };
    timer = description: calendar: {
      Unit.Description = description;
      Timer = {
        OnCalendar = calendar;
        Persistent = true;
      };
      Install.WantedBy = ["timers.target"];
    };
  in {
    home.packages = [commitments];

    systemd.user.services = {
      commitments = service "File Chat, meeting and GitHub commitments as board cards" "poll";
      commitments-dispatch = service "Send board cards moved to Tasked to repo orchestrators" "dispatch";
    };
    systemd.user.timers = {
      commitments = timer "Poll commitments nightly at midnight" "*-*-* 00:00:00";
      commitments-dispatch = timer "Dispatch Tasked board cards every minute" "*:*";
    };
  };
}
