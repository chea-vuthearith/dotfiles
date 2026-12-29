{inputs, ...}: {
  flake.modules.homeManager.base = {
    config,
    lib,
    pkgs,
    ...
  }: {
    home.packages = with pkgs; [
      openssl
    ];
    services.ssh-agent = {
      enable = true;
    };
    # The module sets no Restart, so any exit would leave every shell with a dead socket.
    systemd.user.services.ssh-agent = lib.mkIf config.services.ssh-agent.enable {
      Unit.StartLimitIntervalSec = 0;
      Service = {
        # After a SIGKILL the socket file stays, and ssh-agent does not start while it exists.
        ExecStartPre = "${pkgs.coreutils}/bin/rm -f %t/${config.services.ssh-agent.socket}";
        Restart = "always";
        RestartSec = "10s";
      };
    };
    programs = {
      keychain = {
        enable = true;
        enableZshIntegration = true;
        extraFlags = [
          "--quiet"
          "--immediate"
        ];
        keys = [
          "id_ed25519"
        ];
      };

      ssh = {
        enable = true;
        enableDefaultConfig = false;
        settings."*".ForwardAgent = true;
        # Work hosts (Groundup, gina-*); Desktop/Laptop/server go through Tailscale SSH.
        extraConfig = inputs.secrets.sshConfig;
      };
    };
  };
}
