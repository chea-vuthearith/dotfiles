# Gives the tasks kuro released in Beads (./beads.nix) to workers: ./dispatcher/dispatcher.py. `dispatch`, `t`, `tm`
# and `tmd` work on every host, the service runs on the server.
{config, ...}: let
  inherit (config) username;
in {
  flake.modules.homeManager.base = {pkgs, ...}: {
    home.packages = [
      (pkgs.writeShellScriptBin "dispatch" ''exec ${pkgs.python3}/bin/python3 ${./dispatcher/dispatcher.py} "$@"'')
    ];
    # noglob: the text may hold ? and *
    programs.zsh.shellAliases = {
      t = "noglob dispatch quick review";
      tm = "noglob dispatch quick merge";
      tmd = "noglob dispatch quick deploy";
    };
  };

  flake.modules.homeManager.host-server = {
    config,
    lib,
    pkgs,
    ...
  }: let
    omp = config.programs.omp;
    overlay = (pkgs.formats.yaml {}).generate "dispatcher-omp.yml" {
      autolearn = {
        enabled = false;
        autoContinue = false;
      };
      # omp hands its Python kernel only the variables it knows
      eval.envPassthrough.names = ["NOTIFY_SOCKET" "DISPATCHER_STRONG_MODEL"];
      # omp stops a subagent after 300 requests by default, in the middle of a long task; 0 is no limit
      task.agentSoftRequestBudget = {
        worker = 0;
        feature-reviewer = 0;
      };
    };
    session = pkgs.writeShellApplication {
      name = "dispatcher-session";
      runtimeInputs = [omp.package];
      text =
        builtins.replaceStrings ["@config@" "@model@" "@dir@"] ["${overlay}" omp.settings.modelRoles.smol "${./dispatcher}"]
        (builtins.readFile ./dispatcher/session.sh);
    };
    path = "PATH=/run/wrappers/bin:/etc/profiles/per-user/${username}/bin:/run/current-system/sw/bin";
    ringer = pkgs.writeShellScript "ring-dispatcher" ''
      # The dispatcher's own changes do not ring. The path unit below sees the file and rings until it is answered.
      [ -n "$DISPATCHER" ] || ${pkgs.coreutils}/bin/touch "/run/user/$(${pkgs.coreutils}/bin/id -u)/dispatcher/pending"
    '';
  in {
    xdg.configFile =
      lib.genAttrs ["beads/hooks/on_create" "beads/hooks/on_update" "beads/hooks/on_close"] (_: {source = ringer;})
      // {
        # The dispatcher reports a failed deploy itself: this empty file replaces the drop-in of failure-alerts.nix.
        "systemd/user/dispatch-deploy@.service.d/failure-alert.conf".text = "";
      };

    systemd.user = {
      tmpfiles.rules = ["d %t/dispatcher 0700"];
      services = {
        dispatcher = {
          Unit = {
            Description = "Gives released Beads tasks to workers";
            After = ["beads.service"];
            StartLimitIntervalSec = 0; # never give up
          };
          Service = {
            Type = "notify";
            NotifyAccess = "all"; # the loop reports, from omp's Python kernel
            ExecStart = lib.getExe session;
            Environment = [path "DISPATCHER_STRONG_MODEL=${omp.settings.modelRoles.slow}"];
            Restart = "always";
            RestartSec = 1;
            RestartSteps = 8;
            RestartMaxDelaySec = "5min";
            TimeoutStartSec = "5min"; # until the loop runs; the watchdog counts from then on
            WatchdogSec = 60;
            WatchdogSignal = "SIGKILL"; # a stopped or hung omp does not act on others
            TimeoutStopSec = 20;
            SuccessExitStatus = 143; # omp's answer to SIGTERM; a planned restart is no failure
            OOMPolicy = "continue"; # a killed test must not take the other workers along
          };
          Install.WantedBy = ["default.target"];
        };

        dispatcher-ring = {
          Unit = {
            Description = "Ring the dispatcher until it answers";
            StartLimitIntervalSec = 0; # a burst of changes would otherwise stop the path unit for good
          };
          Service = {
            Type = "exec";
            ExecStart = "/etc/profiles/per-user/${username}/bin/dispatch ring-until-answered";
            Environment = [path];
          };
        };

        # Started by the dispatcher for `finish = deploy`; %I is the feature's worktree. A unit of its own, because
        # the deploy restarts the dispatcher.
        "dispatch-deploy@" = {
          Unit = {
            Description = "Deploy main from %I";
            X-SwitchMethod = "keep-old";
          };
          Service = {
            Type = "oneshot";
            RemainAfterExit = true;
            WorkingDirectory = "/%I";
            ExecStart = "${pkgs.bash}/bin/bash scripts/deploy.sh";
            Environment = [path];
          };
        };
      };

      paths.dispatcher-ring = {
        Unit.Description = "Changes in Beads the dispatcher has not heard of";
        Path.PathExists = "%t/dispatcher/pending";
        Install.WantedBy = ["default.target"];
      };
    };
  };
}
