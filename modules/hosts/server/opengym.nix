{
  # openGym workout tracker, public at https://server.orfe-mizar.ts.net/gym/ (Tailscale Funnel; the last slash is needed).
  # A path on Frigate's hostname: Funnel only has ports 443, 8443 and 10000, and all three are in use.
  # Sign-up needs an invite code. The first one makes the admin:
  #   sudo jq -r '.invites[0].code' /var/lib/opengym/db.json
  # Claude connects as a custom connector to https://server.orfe-mizar.ts.net/gym/mcp.
  flake.modules.nixos.host-server = {
    config,
    lib,
    pkgs,
    ...
  }: let
    version = "1.4.7";
    host = "server.orfe-mizar.ts.net";
    basePath = "/gym";
    port = 8090;
    dataDir = "/var/lib/opengym";
    network = "opengym";
    gateway = "10.89.0.1";

    docker = lib.getExe config.virtualisation.docker.package;
    tailscale = lib.getExe config.services.tailscale.package;
    networkUnit = "docker-network-opengym.service";
    container = {
      requires = [networkUnit];
      after = [networkUnit];
      unitConfig.StartLimitIntervalSec = lib.mkForce 0;
      # After a SIGTERM from earlyoom these containers end cleanly, which on-failure (the oci-containers default) does not restart.
      serviceConfig = {
        Restart = lib.mkForce "always";
        RestartSec = "10s";
      };
    };
  in {
    virtualisation.oci-containers = {
      backend = "docker";
      containers = {
        opengym-api = {
          image = "ghcr.io/duartesantos8/opengym-api:${version}";
          volumes = ["${dataDir}:/data"];
          networks = [network];
          environment = {
            DATA_DIR = "/data";
            ORIGIN = "https://${host}";
            RP_ID = host;
            BASE_PATH = basePath;
            # Only the web container reaches the API, and it overwrites the forwarded address.
            TRUST_PROXY = "1";
            FIRST_USER_ADMIN = "1";
            INVITE_ONLY = "1";
            ALLOW_GUEST = "0";
            MCP = "on";
          };
        };
        opengym-mcp = {
          image = "ghcr.io/duartesantos8/opengym-mcp:${version}";
          networks = [network];
          dependsOn = ["opengym-api"];
          # Its node process ignores SIGTERM as PID 1 and would be killed after 10 s on every stop.
          extraOptions = ["--init"];
          environment = {
            OPENGYM_API_URL = "http://opengym-api:3000";
            ORIGIN = "https://${host}";
            BASE_PATH = basePath;
          };
        };
        opengym-web = {
          image = "ghcr.io/duartesantos8/opengym-web:${version}";
          ports = ["127.0.0.1:${toString port}:80"];
          networks = [network];
          dependsOn = ["opengym-api"];
          environment = {
            BACKEND = "opengym-api";
            MCP_BACKEND = "opengym-mcp";
            BASE_PATH = basePath;
            # Funnel's requests arrive from the bridge's gateway; without this all visitors share one rate limit.
            REAL_IP_FROM = gateway;
          };
        };
      };
    };

    systemd.tmpfiles.rules = ["d ${dataDir} 0700 root root -"];

    systemd.services = {
      docker-network-opengym = {
        after = ["docker.service"];
        requires = ["docker.service"];
        serviceConfig = {
          Type = "oneshot";
          RemainAfterExit = true;
        };
        script = ''
          ${docker} network inspect ${network} >/dev/null 2>&1 ||
            ${docker} network create --subnet 10.89.0.0/24 --gateway ${gateway} ${network}
        '';
      };

      docker-opengym-api =
        container
        // {
          # Invites are made by an admin, and a new instance has none. Seeding the first keeps a
          # stranger from signing up first and becoming the admin.
          preStart = lib.mkAfter ''
            if [ ! -e ${dataDir}/db.json ]; then
              umask 077
              code=$(${lib.getExe pkgs.openssl} rand -hex 8 | tr a-f A-F)
              printf '{"users":[],"creds":[],"subs":[],"invites":[{"code":"%s","note":"first profile"}]}\n' "$code" >${dataDir}/db.json.new
              mv ${dataDir}/db.json.new ${dataDir}/db.json
            fi
          '';
        };
      docker-opengym-mcp = lib.mkMerge [container {serviceConfig.SuccessExitStatus = 143;}];
      docker-opengym-web = container;

      # See tailscale-funnel in frigate.nix, which owns `/` on the same port.
      tailscale-funnel-opengym = {
        after = ["tailscaled.service" "tailscaled-autoconnect.service" "tailscaled-set.service" "tailscale-funnel.service"];
        wants = ["tailscaled.service"];
        wantedBy = ["multi-user.target"];
        partOf = ["tailscaled.service"];
        serviceConfig = {
          Type = "oneshot";
          RemainAfterExit = true;
          ExecStartPre = "${tailscale} wait --timeout=2m";
          ExecStart = [
            "${tailscale} funnel --bg --yes --https=443 --set-path=${basePath} http://127.0.0.1:${toString port}${basePath}"
            # Claude looks for the sign-in's metadata at the root too, where Frigate answers every path with its own page.
            "${tailscale} funnel --bg --yes --https=443 --set-path=/.well-known http://127.0.0.1:${toString port}/.well-known"
          ];
          Restart = "on-failure";
          RestartSec = "10s";
        };
      };
    };
  };
}
