{
  config,
  inputs,
  ...
}: let
  inherit (config) username repoDir;
in {
  # Deploys `main` from GitHub without a password: polkit lets the user start this one root unit, and everything it
  # does is fixed here. `deploy-main` starts it, then moves the checkout to the deployed commit; scripts/deploy.sh
  # runs that on every host.
  flake.modules.nixos.base = {
    config,
    lib,
    pkgs,
    ...
  }: let
    deployMain = pkgs.writeShellApplication {
      name = "deploy-main";
      runtimeInputs = with pkgs; [coreutils git systemd];
      # Exit status, read by scripts/deploy.sh: 0 done, 3 system deployed but checkout not moved, else failed.
      text = ''
        before=$(readlink /run/current-system)
        if ! systemctl start --no-ask-password nixos-upgrade.service; then
          invocation=$(systemctl show --property InvocationID --value nixos-upgrade.service)
          journalctl --no-pager --output cat --lines 40 "_SYSTEMD_INVOCATION_ID=$invocation" >&2 || true
          if [[ $(readlink /run/current-system) == "$before" ]]; then
            echo "deploy-main: failed; the running system is unchanged" >&2
          else
            echo "deploy-main: failed; the new system is running, but switching to it reported errors" >&2
          fi
          exit 1
        fi

        rev=$(/run/current-system/sw/bin/nixos-version --configuration-revision)
        echo "deploy-main: the system is at $rev"
        cd ${lib.escapeShellArg repoDir}
        # Hot-reload links point into the checkout. The commit named by the running system, not the newest main.
        if [[ $(git branch --show-current) == main ]] \
          && git fetch --quiet origin main \
          && git merge --quiet --ff-only --no-autostash "$rev" \
          && [[ $(git rev-parse HEAD) == "$rev" ]]; then
          echo "deploy-main: ${repoDir} is at the same commit"
        else
          echo "deploy-main: half done; ${repoDir} was left as it is and is not at $rev" >&2
          exit 3
        fi
      '';
    };
  in {
    system = {
      # Null for a build from uncommitted files.
      configurationRevision = inputs.self.rev or null;
      autoUpgrade = {
        enable = true;
        flake = "github:chea-vuthearith/dotfiles";
        upgrade = false; # updates channels, which this flake does not use
      };
    };

    # Started by hand only.
    systemd.timers.nixos-upgrade.enable = false;
    systemd.services.nixos-upgrade = {
      startAt = lib.mkForce [];
      wants = ["nix-peer-probe.service"];
      after = ["nix-peer-probe.service"];
      environment = {
        # Builds go through nix-daemon, which runs them at idle priority (base/nix.nix).
        NIX_REMOTE = "daemon";
        # The private secrets input, with its read-only GitHub deploy key.
        GIT_SSH_COMMAND = lib.concatStringsSep " " [
          "ssh -i ${config.sops.secrets.dotfiles-deploy-key.path}"
          "-o IdentitiesOnly=yes -o IdentityAgent=none -o BatchMode=yes -o StrictHostKeyChecking=yes"
        ];
      };
    };
    sops.secrets.dotfiles-deploy-key = {};
    # https://api.github.com/meta
    programs.ssh.knownHosts."github.com".publicKey = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl";

    security.polkit.enable = true;
    security.polkit.extraConfig = ''
      polkit.addRule(function(action, subject) {
        if (action.id == "org.freedesktop.systemd1.manage-units" &&
            action.lookup("unit") == "nixos-upgrade.service" &&
            action.lookup("verb") == "start" &&
            subject.user == "${username}") {
          return polkit.Result.YES;
        }
      });
    '';

    environment.systemPackages = [deployMain];
  };
}
