# Gives the tasks the user released in Beads (./beads.nix) to workers: ./dispatcher/dispatcher.py. `dispatch`, `plan`,
# `pair`, `t`, `tm` and `tmd` work on every host. The services run on the server, one per omp profile (./ai/profiles.nix).
{config, ...}: let
  inherit (config) username ompProfiles;
  profiles = toString ompProfiles.names;
in {
  flake.modules.homeManager.base = {pkgs, ...}: {
    home.packages = [
      (pkgs.writeShellScriptBin "dispatch" ''
        export DISPATCHER_PROFILES="${profiles}"
        exec ${pkgs.python3}/bin/python3 ${./dispatcher}/dispatcher.py "$@"
      '')
      (pkgs.writeShellApplication {
        name = "plan";
        # dispatch, omp and ssh come from the system
        runtimeInputs = [pkgs.git pkgs.jq pkgs.coreutils];
        text = builtins.readFile ./beads/project.sh + builtins.readFile ./beads/plan.sh;
      })
      (pkgs.writeShellApplication {
        name = "pair";
        runtimeInputs = [pkgs.coreutils];
        text = builtins.readFile ./beads/pair.sh;
      })
    ];
    # noglob: the text may hold ? and *
    programs.zsh.shellAliases = {
      plan = "noglob plan";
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
      eval.envPassthrough.names = ["NOTIFY_SOCKET" "DISPATCHER_STRONG_MODEL" "DISPATCHER_PROFILE" "DISPATCHER_PROFILES"];
      # omp stops a subagent after 300 requests by default, in the middle of a long task; 0 is no limit
      task.agentSoftRequestBudget = {
        worker = 0;
        feature-reviewer = 0;
        preparer = 0;
      };
    };
    session = pkgs.writeShellApplication {
      name = "dispatcher-session";
      runtimeInputs = [omp.package];
      text =
        builtins.replaceStrings ["@config@" "@dir@"] ["${overlay}" "${./dispatcher}"]
        (builtins.readFile ./dispatcher/session.sh);
    };
    path = "PATH=/run/wrappers/bin:/etc/profiles/per-user/${username}/bin:/run/current-system/sw/bin";
    changed = pkgs.writeShellScript "beads-changed" (builtins.replaceStrings ["@profiles@"] [profiles] (builtins.readFile ./dispatcher/changed.sh));
    perProfile = unit: lib.listToAttrs (map unit ompProfiles.names);
  in {
    xdg.configFile =
      lib.genAttrs ["beads/hooks/on_create" "beads/hooks/on_update" "beads/hooks/on_close"] (_: {source = changed;})
      // {
        # The dispatcher reports a failed deploy itself: this empty file replaces the drop-in of failure-alerts.nix.
        "systemd/user/dispatch-deploy@.service.d/failure-alert.conf".text = "";
      };

    systemd.user = {
      tmpfiles.rules = ["d %t/dispatcher 0700"] ++ map (profile: "d %t/dispatcher/${profile} 0700") ompProfiles.names;
      services =
        perProfile (profile:
          lib.nameValuePair "dispatcher-${profile}" {
            Unit = {
              Description = "Gives released Beads tasks to workers of the omp profile ${profile}";
              After = ["beads.service"];
              StartLimitIntervalSec = 0; # never give up
            };
            Service = {
              Type = "notify";
              NotifyAccess = "all"; # the loop reports, from omp's Python kernel
              ExecStart = lib.getExe session;
              Environment = [
                path
                "DISPATCHER_STRONG_MODEL=${omp.settings.modelRoles.slow}"
                "DISPATCHER_PROFILE=${profile}"
                "'DISPATCHER_PROFILES=${profiles}'"
              ];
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
          })
        // perProfile (profile:
          lib.nameValuePair "ring-dispatcher-${profile}" {
            Unit = {
              Description = "Ring the dispatcher of the omp profile ${profile} until it answers";
              StartLimitIntervalSec = 0; # a burst of changes would otherwise stop the path unit for good
            };
            Service = {
              Type = "exec";
              ExecStart = "/etc/profiles/per-user/${username}/bin/dispatch ring-until-answered ${profile}";
              Environment = [path];
            };
          })
        // {
          # Started by the dispatcher after a merge; %i is the card, and its .env names the machines. A unit of its own,
          # because the deploy restarts the dispatcher.
          "dispatch-deploy@" = {
            Unit = {
              Description = "Deploy main for %i";
              X-SwitchMethod = "keep-old";
            };
            Service = {
              Type = "oneshot";
              EnvironmentFile = "%S/dispatcher/deploy/%i.env";
              ExecStart = "${pkgs.bash}/bin/bash ${../../scripts/deploy.sh} --report %S/dispatcher/deploy/%i.report $HOSTS";
              Environment = [path];
            };
          };
          dispatch-cleanup = {
            Unit = {
              Description = "Remove the worktrees of dropped cards";
              After = ["beads.service"];
            };
            Service = {
              Type = "oneshot";
              ExecStart = "/etc/profiles/per-user/${username}/bin/dispatch cleanup";
              Environment = [path];
              StandardOutput = "null"; # it writes the same lines to the journal itself
              StandardError = "journal";
            };
          };
        };

      timers.dispatch-cleanup = {
        Unit.Description = "Remove the worktrees of dropped cards every week";
        Timer = {
          OnCalendar = "Sun 05:00";
          Persistent = true;
        };
        Install.WantedBy = ["timers.target"];
      };

      paths = perProfile (profile:
        lib.nameValuePair "ring-dispatcher-${profile}" {
          Unit.Description = "Changes in Beads the dispatcher of the omp profile ${profile} has not heard of";
          Path.PathExists = "%t/dispatcher/${profile}/pending";
          Install.WantedBy = ["default.target"];
        });
    };
  };
}
