{
  config,
  lib,
  ...
}: let
  link = config.piLink;
  port = 51821; # wg0 uses 51820
  keyDir = "/etc/wireguard/pi-link";

  # A host without its key file skips the link instead of failing the switch.
  skipWithoutKey = keyFile: peer: {
    "wireguard-${link.interface}".unitConfig.ConditionPathExists = keyFile;
    ${peer}.unitConfig.ConditionPathExists = keyFile;
  };
in {
  # WireGuard between server and Pi over the home network, for the recordings share and the
  # time. Not Tailscale: after a power cut without internet a restarted Pi cannot reach the
  # server through it, so nothing would be recorded. Keys: AGENTS.md, "Hand-placed".
  options.piLink = lib.mkOption {
    description = "Static WireGuard link between server and Pi.";
    default = {};
    type = lib.types.submodule {
      options = {
        interface = lib.mkOption {
          type = lib.types.str;
          default = "pi-link";
        };
        server = lib.mkOption {
          type = lib.types.str;
          default = "10.77.0.1";
          description = "Server's address on the link.";
        };
        pi = lib.mkOption {
          type = lib.types.str;
          default = "10.77.0.2";
          description = "Pi's address on the link.";
        };
        serverPublicKey = lib.mkOption {
          type = lib.types.str;
          default = "aXw2YCxFSx56M40HSoeYPYVCLrSYO+6axQyb16Tz/UY=";
        };
        piPublicKey = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          description = "Null keeps the server's side off: no link, no open port, no NFS.";
        };
      };
    };
  };

  config.flake.modules.nixos = {
    host-server = lib.mkIf (link.piPublicKey != null) {
      networking = {
        wireguard.interfaces.${link.interface} = {
          ips = ["${link.server}/32"];
          listenPort = port;
          privateKeyFile = "${keyDir}/server.key";
          peers = [
            {
              name = "pi";
              publicKey = link.piPublicKey;
              allowedIPs = ["${link.pi}/32"];
            }
          ];
        };
        firewall = {
          # The server's network card and Wi-Fi.
          interfaces.enp3s0.allowedUDPPorts = [port];
          interfaces.wlo1.allowedUDPPorts = [port];
          interfaces.${link.interface}.allowedUDPPorts = [123];
          # The Pi reaches the server only, nothing behind it (the server forwards for Tailscale).
          extraCommands = ''
            iptables -w -t raw -D PREROUTING -i ${link.interface} ! -d ${link.server} -j DROP 2>/dev/null || true
            iptables -w -t raw -A PREROUTING -i ${link.interface} ! -d ${link.server} -j DROP
          '';
          extraStopCommands = ''
            iptables -w -t raw -D PREROUTING -i ${link.interface} ! -d ${link.server} -j DROP 2>/dev/null || true
          '';
        };
      };
      systemd.services = skipWithoutKey "${keyDir}/server.key" "wireguard-${link.interface}-peer-pi";

      # Time for the Pi, which has no clock battery; also while the internet is down.
      services.chrony = {
        enable = true;
        extraConfig = ''
          allow ${link.pi}
          local stratum 10
        '';
      };
    };

    host-pi = {
      networking.wireguard = {
        # The networkd backend would need the key readable by its own user.
        useNetworkd = false;
        interfaces.${link.interface} = {
          ips = ["${link.pi}/32"];
          privateKeyFile = "${keyDir}/pi.key";
          peers = [
            {
              name = "server";
              publicKey = link.serverPublicKey;
              allowedIPs = ["${link.server}/32"];
              # mDNS, looked up again every 30 s: follows the server to a new address without internet.
              endpoint = "server.local:${toString port}";
              dynamicEndpointRefreshSeconds = 30;
              persistentKeepalive = 25;
            }
          ];
        };
      };
      systemd.services = skipWithoutKey "${keyDir}/pi.key" "wireguard-${link.interface}-peer-server-refresh";
      # chrony, not timesyncd: it asks all sources side by side, so an unreachable pool does not
      # delay the server's answer (timesyncd took 3 minutes after a restart without internet).
      services.chrony = {
        enable = true;
        enableRTCTrimming = false;
        servers = []; # not the default pool list: the lines below
        extraFlags = ["-s"]; # start from the time of the last run, there is no clock battery
        extraConfig = ''
          server ${link.server} iburst minpoll 4 prefer trust
          pool nixos.pool.ntp.org iburst
        '';
      };
    };
  };
}
