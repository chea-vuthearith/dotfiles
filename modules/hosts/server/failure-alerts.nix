{
  # One Telegram message when a service on the server fails, system and user services alike. `service.d` is a
  # drop-in for every service, so new ones are covered without listing them.
  flake.modules.nixos.host-server = {
    lib,
    pkgs,
    ...
  }: let
    alert = pkgs.writeShellApplication {
      name = "service-failure-alert";
      runtimeInputs = [pkgs.coreutils pkgs.inetutils pkgs.systemd pkgs.telegram-send];
      # $1 = system or user, $2 = the failed unit, $RUNTIME_DIRECTORY = one timestamp file per unit
      text = ''
        prop() { systemctl "--$1" show "$2" -P "$3"; }

        # systemd-run jobs: agents' tests, not services
        [[ $(prop "$1" "$2" Transient) == no ]] || exit 0

        # systemd reports every failed try of a restarting service and every failed run of a timer's. Send the
        # first, then stay quiet until the unit has gone two hours without failing.
        stamp=$RUNTIME_DIRECTORY/$2
        if [[ -e $stamp ]] && (($(date +%s) - $(stat -c %Y "$stamp") < 7200)); then
          touch "$stamp"
          exit 0
        fi

        case $(prop "$1" "$2" Restart) in
          no) next="It stays down until its next start." ;;
          *) next="systemd restarts it unless it fails too often." ;;
        esac
        telegram-send <<EOF
        🔴 $(hostname): $2 failed ($(prop "$1" "$2" Result)). $next

        Log: journalctl --$1 -u $2 -e
        EOF
        touch "$stamp"
      '';
    };

    unit = scope: {
      description = "Telegram message: %i failed";
      serviceConfig = {
        Type = "oneshot";
        ExecStart = "${lib.getExe alert} ${scope} %i";
        RuntimeDirectory = "service-failure-alert";
        RuntimeDirectoryPreserve = true;
        # The network may be what failed: keep trying until the message is out.
        Restart = "on-failure";
        RestartSec = "1min";
      };
      unitConfig.StartLimitIntervalSec = 0;
    };

    dropIns = pkgs.runCommand "service-failure-alert-drop-ins" {} ''
      for scope in system user; do
        dir=$out/etc/systemd/$scope
        mkdir -p "$dir/service.d" "$dir/service-failure-alert@.service.d"
        printf '[Unit]\nOnFailure=service-failure-alert@%%n.service\n' > "$dir/service.d/failure-alert.conf"
        # Same file name, more specific directory: the alert itself is exempt, or its failure would start another.
        touch "$dir/service-failure-alert@.service.d/failure-alert.conf"
      done
    '';
  in {
    systemd.packages = [dropIns];
    systemd.services."service-failure-alert@" = unit "system";
    systemd.user.services."service-failure-alert@" = unit "user";
  };
}
