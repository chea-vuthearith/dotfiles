{config, ...}: let
  inherit (config) username;
  # Kanban board for omp agents, used only through the omp `board` tool.
  # Served on the server; tailscale0 is trusted (base/tailscale.nix) and the port is not
  # opened otherwise, so it is reachable only over the tailnet (MagicDNS `server`).
  port = 3456;
  url = "http://server:${toString port}";
in {
  flake.modules.nixos.host-server = {
    pkgs,
    lib,
    ...
  }: let
    secretFile = "/var/lib/vikunja/secret";
  in {
    services.vikunja = {
      enable = true;
      inherit port;
      frontendScheme = "http";
      frontendHostname = "server:${toString port}";
      # Postgres over the local socket with peer auth (the dynamic user is named `vikunja`).
      # Not SQLite: agents write concurrently, and SQLite answered parallel task creates with
      # 500 "database is locked". Attachments stay in /var/lib/vikunja/files. No backup exists yet.
      database = {
        type = "postgres";
        host = "/run/postgresql";
      };
      settings.service = {
        enableregistration = false; # accounts only via `vikunja-admin user create`
        # Signing secret (replaces the deprecated jwtsecret), persistent so browser logins
        # survive restarts; generated once below. Kept in the state dir rather than sops: only
        # this service reads it, and it lives and dies with the DB.
        secret.file = secretFile;
      };
    };
    services.postgresql = {
      enable = true;
      ensureDatabases = ["vikunja"];
      # socket only: hindsight's own postgres (docker, host network) already holds 127.0.0.1:5432
      settings.listen_addresses = lib.mkForce "";
      ensureUsers = [
        {
          name = "vikunja";
          ensureDBOwnership = true;
        }
      ];
    };
    systemd.services.vikunja.requires = ["postgresql.target"];
    systemd.services.vikunja.serviceConfig = {
      MemoryMax = "512M";
      ExecStartPre = pkgs.writeShellScript "vikunja-secret" ''
        [ -s ${secretFile} ] || (umask 077; head -c 48 /dev/urandom | base64 -w0 > ${secretFile})
      '';
    };

    # The `vikunja` admin CLI must run as the service's dynamic user, the only OS user postgres
    # peer auth maps to the `vikunja` role: `sudo vikunja-admin user create -u kuro -e ...`.
    environment.systemPackages = [
      (pkgs.writeShellScriptBin "vikunja-admin" ''
        exec systemd-run --quiet --pipe --wait --collect \
          -p DynamicUser=yes -p User=vikunja -p StateDirectory=vikunja \
          ${pkgs.vikunja}/bin/vikunja "$@"
      '')
    ];
  };

  # API token for agents (sops `vikunja-token`: the raw `tk_...` token, created in the web UI
  # under Settings > API Tokens, no expiry, with every right in: labels, projects, projects_views,
  # projects_views_tasks, tasks, tasks_assignees, tasks_comments, tasks_labels, tasks_relations).
  flake.modules.nixos.base = {
    sops.secrets.vikunja-token.owner = username;
  };

  # Read by the omp `board` tool.
  flake.modules.homeManager.base = {osConfig, ...}: {
    xdg.configFile."board/config.json".text = builtins.toJSON {
      inherit url;
      tokenFile = osConfig.sops.secrets.vikunja-token.path;
    };
  };
}
