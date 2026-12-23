# ovnfs (https://github.com/stencil-hq/ovnfs): copy-on-write checkouts of any folder under ~/checkouts, opened
# in under a second without copying it. One FUSE daemon per user serves them all; its state (what the
# checkouts wrote) is in ~/.local/state/ovnfs. `ovnfs help` for the commands.
#
# `ovnfs` is a zsh alias, not a package on PATH: omp turns its ovnfs support on for every agent as soon as
# it finds the binary there (a prompt section that says to use it instead of git worktrees, and ovnfs-backed
# isolated subagents). ovnfs-gc has no such effect and is on PATH.
#
# To bump: version + hash (ovnfs_<version>_checksums.txt on the GitHub release). omp speaks one admin protocol
# generation (`ovnfs --json status`: "version"); check it against omp's src/ovnfs/client.ts. ovnfs-gc reads
# state.json and uppers/, which are not a public interface: rerun ovnfs-gc-test.sh after a bump. A switch does
# not restart the running daemon, as that cuts off every process inside a checkout: do it yourself
# (`ovnfs restart`) when none is in use.
{...}: {
  flake.modules.nixos.base = {
    # the setuid fusermount3 the daemon mounts with
    programs.fuse.enable = true;
    nixpkgs.overlays = [
      (final: _prev: {
        ovnfs-unwrapped = final.stdenvNoCC.mkDerivation (finalAttrs: {
          pname = "ovnfs";
          version = "0.13.2";
          src = final.fetchurl {
            url = "https://github.com/stencil-hq/ovnfs/releases/download/v${finalAttrs.version}/ovnfs_${finalAttrs.version}_linux_amd64.tar.gz";
            hash = "sha256-y9ltk3gipbLFe72jo9NIy8DEl0LOppU3WnoKH6KyzGM=";
          };
          sourceRoot = ".";
          dontStrip = true; # static Go binary
          installPhase = ''
            runHook preInstall
            install -Dm755 ovnfs $out/bin/ovnfs
            runHook postInstall
          '';
          meta = {
            description = "Isolated copy-on-write checkouts of any folder";
            homepage = "https://github.com/stencil-hq/ovnfs";
            license = final.lib.licenses.mit;
            sourceProvenance = [final.lib.sourceTypes.binaryNativeCode];
            platforms = ["x86_64-linux"];
            mainProgram = "ovnfs";
          };
        });

        # The CLI to use. It refuses to open a checkout on a nearly full disk (ovnfs has no quota) and goes
        # through the systemd unit, as a daemon the CLI starts itself would run outside the unit's limits.
        ovnfs = final.writeShellApplication {
          name = "ovnfs";
          runtimeInputs = [final.coreutils];
          text = builtins.replaceStrings ["@ovnfs@"] [(final.lib.getExe final.ovnfs-unwrapped)] (builtins.readFile ./ovnfs.sh);
        };
      })
    ];
  };

  flake.modules.homeManager.base = {
    pkgs,
    lib,
    config,
    ...
  }: let
    ovnfs = lib.getExe pkgs.ovnfs-unwrapped;
    ovnfs-gc = pkgs.writers.writePython3Bin "ovnfs-gc" {
      flakeIgnore = ["E501" "W503"];
      makeWrapperArgs = ["--prefix" "PATH" ":" (lib.makeBinPath [pkgs.ovnfs-unwrapped pkgs.git])];
    } (builtins.readFile ./ovnfs-gc.py);
    ovnfs-ready = pkgs.writeShellScript "ovnfs-ready" ''
      for _ in {1..200}; do
        ${lib.getExe pkgs.netcat} -zU "$1" 2>/dev/null && exit
        ${pkgs.coreutils}/bin/sleep 0.1
      done
      exit 1
    '';
    # Last line of defence, as ovnfs has no quota: below 3 GiB free, with over 1 GiB of ovnfs state, stop the
    # daemon. What the checkouts hold is on disk already; processes inside them get errors. The next
    # `ovnfs` command (or login) starts it again.
    disk-guard = pkgs.writeShellApplication {
      name = "ovnfs-disk-guard";
      runtimeInputs = [pkgs.coreutils];
      text = ''
        state=${config.xdg.stateHome}/ovnfs
        [[ -d $state ]] || exit 0
        free=$(($(stat -f -c '%a * %S / 1048576' "$state")))
        ((free < ''${OVNFS_GUARD_FREE_MIB:-3072})) || exit 0
        used=$(du -sm "$state" | cut -f1)
        ((used > 1024)) || exit 0
        echo "<3>$free MiB free on the disk and ovnfs holds $used MiB: stopping it. Run ovnfs-gc, then remove what you do not need."
        systemctl --user stop ovnfs.service
      '';
    };
  in {
    home.packages = [ovnfs-gc];
    programs.zsh.shellAliases.ovnfs = lib.getExe pkgs.ovnfs;

    home.file.".o2/ovnfs.yml".text = ''
      # Written files go straight to disk. With the default 64M, a daemon that dies (earlyoom, a crash) loses
      # the writes, renames and deletions of its last seconds.
      memory: 0
      fsync: true
      # ovnfs-gc removes finished checkouts instead: the daemon's own purge trusts a mark that stays when the
      # applied changes are reverted in the folder, and does not look for processes inside
      stale_purge: 0
      # no `ovnfs/<name>` remotes in the .git/config of repositories other agents share
      git_remotes: false
      # commits in a checkout run the repository's hooks, as in a worktree
      git_hooks: true
    '';

    systemd.user.services = {
      ovnfs = {
        Unit = {
          Description = "ovnfs checkouts at ~/checkouts";
          # see the bump note above
          X-SwitchMethod = "keep-old";
          # keep retrying: checkouts are unusable while it is down
          StartLimitIntervalSec = 0;
        };
        Service = {
          ExecStart = "${ovnfs} serve --idle-exit 0";
          # Started means it answers: an `ovnfs` command that comes earlier starts a second daemon, which fails.
          ExecStartPost = "${ovnfs-ready} %S/ovnfs/admin.sock";
          # the first stop refuses while a process is inside a checkout, the second forces the unmount
          ExecStop = "${pkgs.runtimeShell} -c '${ovnfs} stop || ${ovnfs} stop'";
          Restart = "always";
          RestartSec = 1;
          # fusermount3 (setuid wrapper), git for fetches
          Environment = ["PATH=/run/wrappers/bin:${lib.makeBinPath [pkgs.git pkgs.coreutils]}" "GOMEMLIMIT=384MiB"];
          # measured: 152 MB at most with 10 checkouts of GinaV2; a kill loses nothing written (memory: 0)
          MemoryHigh = "512M";
          MemoryMax = "1G";
          LimitNOFILE = 524288;
        };
        Install.WantedBy = ["default.target"];
      };
      ovnfs-gc = {
        Unit.Description = "Remove finished, unused ovnfs checkouts and report the rest";
        Service = {
          Type = "oneshot";
          ExecStart = "${lib.getExe ovnfs-gc} --apply";
          Nice = 10;
          IOSchedulingClass = "idle";
        };
      };
      ovnfs-disk-guard = {
        Unit.Description = "Stop ovnfs before it fills the disk";
        Service = {
          Type = "oneshot";
          ExecStart = lib.getExe disk-guard;
        };
      };
    };
    systemd.user.timers = {
      ovnfs-gc = {
        Unit.Description = "Clean up ovnfs checkouts every 6 hours";
        Timer = {
          OnCalendar = "0/6:20";
          Persistent = true;
        };
        Install.WantedBy = ["timers.target"];
      };
      ovnfs-disk-guard = {
        Unit.Description = "Check the disk ovnfs writes to every minute";
        Timer.OnCalendar = "*:*";
        Install.WantedBy = ["timers.target"];
      };
    };
  };
}
