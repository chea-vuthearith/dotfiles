{inputs, ...}: {
  # nix build --no-link .#checks.x86_64-linux.deploy
  # A VM that deploys itself from a local flake: what the user can and cannot do, and what a failure leaves behind.
  perSystem = {pkgs, ...}: let
    rev = "0000000000000000000000000000000000000000";
    # Built here so the offline VM builds only what a commit changes.
    deployed =
      ((import ./_test/flake.nix).outputs {
        self = {inherit rev;};
        inherit (inputs) nixpkgs;
        secrets = pkgs.writeTextDir "value" "";
      }).nixosConfigurations.machine;
    inherit (deployed.config.system) build path;
    inherit (deployed.config.environment) etc;
    # Not `inputDerivation`: it loses the inputs of derivations with structured attributes, such as system-path.
    inputsOf = drv: pkgs.writeText "inputs" (builtins.toJSON drv.drvAttrs);
  in {
    checks.deploy = pkgs.testers.runNixOSTest {
      name = "deploy";
      nodes.machine = {
        imports = [./_test/configuration.nix];
        _module.args.self = {inherit rev;};
        virtualisation = {
          memorySize = 4096;
          cores = 4;
          diskSize = 4096;
          writableStore = true;
          additionalPaths =
            [inputs.nixpkgs.outPath build.toplevel]
            ++ map inputsOf [
              build.toplevel
              build.etc
              path
              etc."dbus-1".source
              etc."systemd/system".source
            ];
        };
      };
      testScript = ''
        import shlex

        def kuro(command):
            return "su - kuro -c " + shlex.quote(command)

        def commit(message):
            machine.succeed(f"git -C /srv/dotfiles add -A && git -C /srv/dotfiles commit -qm {shlex.quote(message)}")
            return machine.succeed("git -C /srv/dotfiles rev-parse HEAD").strip()

        def change(nix):
            machine.succeed(f"echo {shlex.quote(nix)} > /srv/dotfiles/_test/change.nix")
            return commit("change")

        def state():
            return machine.succeed(
                "readlink /run/current-system /nix/var/nix/profiles/system || true; "
                "git -C /home/kuro/dotfiles rev-parse HEAD; git -C /home/kuro/dotfiles status --porcelain"
            )

        def deploy(expected):
            status, output = machine.execute(kuro("deploy-main 2>&1"), timeout=900)
            print(output)
            assert status == expected, f"deploy-main exited {status}, expected {expected}"
            return output

        def deployed_rev():
            return machine.succeed("/run/current-system/sw/bin/nixos-version --configuration-revision").strip()

        def checkout_rev():
            return machine.succeed("git -C /home/kuro/dotfiles rev-parse HEAD").strip()

        machine.wait_for_unit("multi-user.target")

        machine.succeed(
            "git init -q --bare /test/secrets.git",
            "git init -q /tmp/secrets && echo private > /tmp/secrets/value",
            "cd /tmp/secrets && git add -A && git commit -qm secrets && git push -q /test/secrets.git main",
            "mkdir /srv/dotfiles && cp -r ${./.}/. /srv/dotfiles && chmod -R u+w /srv/dotfiles",
            "sed -i 's|@nixpkgs@|${inputs.nixpkgs}|' /srv/dotfiles/_test/flake.nix",
            "git init -q /srv/dotfiles && git -C /srv/dotfiles add -A",
        )
        ssh = machine.succeed("systemctl show --property Environment --value nixos-upgrade.service")
        assert "/run/secrets/dotfiles-deploy-key" in ssh, ssh
        machine.succeed(
            "GIT_SSH_COMMAND='ssh -i /run/secrets/dotfiles-deploy-key' nix flake lock 'git+file:///srv/dotfiles?dir=_test'"
        )
        commit("first")
        machine.succeed(kuro("git clone -q file:///srv/dotfiles ~/dotfiles"))

        with subtest("nothing starts it on its own"):
            machine.fail("systemctl list-timers --all | grep nixos-upgrade")
            machine.fail("systemctl start nixos-upgrade.timer")

        with subtest("kuro may start this unit and nothing else"):
            for command in [
                "systemctl stop nixos-upgrade.service",
                "systemctl restart nixos-upgrade.service",
                "systemctl start nix-gc.service",
                "systemctl restart sshd.service",
                "systemd-run true",
            ]:
                output = machine.fail(kuro(command.replace(" ", " --no-ask-password ", 1) + " 2>&1"))
                assert "interactive authentication" in output, output

        with subtest("kuro cannot change the unit, its environment or its key"):
            for command in [
                "systemctl --no-ask-password set-environment GIT_SSH_COMMAND=false",
                "systemctl --no-ask-password set-property --runtime nixos-upgrade.service CPUWeight=1",
                "systemctl --no-ask-password mask --runtime nixos-upgrade.service",
                "systemctl --no-ask-password daemon-reload",
                "mkdir -p /run/systemd/system/nixos-upgrade.service.d",
                "touch /etc/systemd/system/x",
                "touch /etc/nix/x",
                "touch /root/x",
                "touch /srv/dotfiles/x",
                "cat /run/secrets/dotfiles-deploy-key",
            ]:
                machine.fail(kuro(command))

        with subtest("it deploys main, whatever kuro has in his own files"):
            rev = change('{environment.etc.version.text = "2";}')
            machine.succeed(
                kuro("mkdir -p ~/.config/nix && echo 'access-tokens = x' > ~/.config/nix/nix.conf"),
                kuro("git init -q ~/evil && git config --global url.file:///home/kuro/evil.insteadOf ssh://git@github.com/test/secrets.git"),
                kuro("echo '{environment.etc.version.text = \"evil\";}' > ~/dotfiles/_test/change.nix"),
            )
            output = machine.execute(kuro("NIX_CONFIG='substituters = http://evil' deploy-main 2>&1"), timeout=900)
            print(output)
            assert output[0] == 3, "a local edit in the way must report half done"
            assert deployed_rev() == rev
            assert machine.succeed("cat /etc/version") == "2"
            assert machine.succeed("cat /etc/from-secrets") == "private\n"

        with subtest("a local edit in the way is left alone"):
            assert "evil" in machine.succeed("cat /home/kuro/dotfiles/_test/change.nix")
            assert checkout_rev() != rev
            machine.succeed(kuro("git -C ~/dotfiles checkout -q _test/change.nix"))
            deploy(0)
            assert checkout_rev() == rev

        with subtest("a failed build or evaluation changes nothing"):
            for broken in [
                '{pkgs, ...}: {environment.etc.version.source = pkgs.runCommand "broken" {} "echo broken; exit 1";}',
                '{environment.etc.version.text = throw "broken";}',
            ]:
                change(broken)
                before = state()
                output = deploy(1)
                assert "the running system is unchanged" in output, output
                assert state() == before
                assert deployed_rev() == rev

        with subtest("the next good commit deploys, and unrelated local files stay"):
            rev = change('{environment.etc.version.text = "3";}')
            machine.succeed(kuro("echo mine > ~/dotfiles/mine"))
            deploy(0)
            assert deployed_rev() == checkout_rev() == rev
            assert machine.succeed("cat /etc/version /home/kuro/dotfiles/mine") == "3mine\n"

        with subtest("local commits are never discarded"):
            machine.succeed(kuro("cd ~/dotfiles && git add mine && git commit -qm mine"))
            mine = checkout_rev()
            rev = change('{environment.etc.version.text = "4";}')
            deploy(3)
            assert deployed_rev() == rev
            assert checkout_rev() == mine
      '';
    };
  };
}
