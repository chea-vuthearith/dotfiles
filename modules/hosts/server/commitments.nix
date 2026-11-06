{config, ...}: let
  inherit (config) username;
in {
  # Commitment tracker: reads Gmail + Google Chat, asks omp what kuro owes people,
  # adds Calendar reminders and posts a digest to a Chat space (./commitments.py).
  # Runs as kuro (user unit) because omp's model logins live in ~/.omp.
  #
  # sops secrets (owned by kuro):
  #   commitments-google   authorized-user JSON from
  #                        `gcloud auth application-default login --client-id-file=...`
  #                        (Google Cloud project chea-commitments, Internal OAuth app)
  #   commitments-webhook  incoming-webhook URL of the digest Chat space
  flake.modules.nixos.host-server = {
    sops.secrets.commitments-google.owner = username;
    sops.secrets.commitments-webhook.owner = username;
  };

  flake.modules.homeManager.host-server = {
    config,
    osConfig,
    pkgs,
    ...
  }: let
    secrets = osConfig.sops.secrets;
    commitments = pkgs.writers.writePython3Bin "commitments" {
      flakeIgnore = ["E501"];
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
          "MODEL=sonnet"
          "PATH=${config.programs.omp.package}/bin"
          "HOME=${config.home.homeDirectory}"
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
