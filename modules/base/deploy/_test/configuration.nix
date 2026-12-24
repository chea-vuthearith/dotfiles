# The test VM: the real deploy module, plus a local stand-in for GitHub.
{
  self,
  lib,
  modulesPath,
  pkgs,
  ...
}: let
  keys = import "${modulesPath}/../tests/ssh-keys.nix" pkgs;
in {
  imports = [
    (import ../default.nix {
      config = {
        username = "kuro";
        repoDir = "/home/kuro/dotfiles";
      };
      inputs = {inherit self;};
    }).flake.modules.nixos.base
  ];

  # Stands in for sops-nix: same path, owner and mode.
  options.sops.secrets = lib.mkOption {
    type = lib.types.attrsOf (lib.types.submodule ({name, ...}: {
      options.path = lib.mkOption {default = "/run/secrets/${name}";};
    }));
  };

  config = {
    networking.hostName = "machine";
    system.stateVersion = lib.trivial.release;
    # Otherwise it depends on how nixpkgs was fetched, and the VM would have more to rebuild.
    system.nixos.versionSuffix = ".test";
    documentation.enable = false;
    boot.loader.grub.enable = false; # the VM boots without one

    system.autoUpgrade.flake = lib.mkForce "git+file:///srv/dotfiles?dir=_test";
    nix.enable = true;
    nix.settings = {
      experimental-features = ["nix-command" "flakes"];
      substituters = lib.mkForce [];
      flake-registry = "";
    };

    users.users.kuro = {
      isNormalUser = true;
      extraGroups = ["wheel"];
    };
    programs.git = {
      enable = true;
      config = {
        safe.directory = "*";
        init.defaultBranch = "main";
        user = {
          name = "test";
          email = "test@example.com";
        };
      };
    };

    networking.hosts."127.0.0.1" = ["github.com"];
    programs.ssh.knownHosts."github.com".publicKey = lib.mkForce keys.snakeOilEd25519PublicKey;
    systemd.tmpfiles.rules = [
      "d /run/secrets 0755 root root"
      "C /run/secrets/dotfiles-deploy-key 0400 root root - ${keys.snakeOilPrivateKey}"
      "C /run/github-host-key 0400 root root - ${keys.snakeOilEd25519PrivateKey}"
    ];
    services.openssh = {
      enable = true;
      hostKeys = [
        {
          type = "ed25519";
          path = "/run/github-host-key";
        }
      ];
    };
    users.users.git = {
      isNormalUser = true;
      openssh.authorizedKeys.keys = [keys.snakeOilPublicKey];
    };
  };
}
