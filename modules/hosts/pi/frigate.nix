{config, ...}: let
  inherit (config) piLink;
  # The ids that own the existing recordings on the server's disk. NFS maps by number, so both
  # hosts pin them.
  ids = {
    users.users.frigate = {
      uid = 993;
      isSystemUser = true;
      group = "frigate";
    };
    users.groups.frigate.gid = 990;
  };
in {
  flake.modules.nixos.host-server = ids;

  # Frigate NVR for the Hikvision DS-IPC-B12HV2-IA (PoE, 1080p H.265 + G.711 audio), recording
  # only: motion but no object detection. go2rtc holds the only camera connection and restreams it on
  # 127.0.0.1:8554; Frigate copies the main stream to disk without decoding it.
  # Recordings go to the server's HDD over NFS (hosts/server/frigate-share.nix); the database, which must
  # not live on NFS, stays on the Pi's own disk. UI: http://pi/ over the tailnet, Frigate login required.
  flake.modules.nixos.host-pi = {
    config,
    lib,
    pkgs,
    ...
  }: let
    # DHCP lease; reserve it for 08:a1:89:ec:ea:50 on the router.
    camera = "192.168.0.160";
    # sops `cctv-pw`: the camera's `admin` password (set at activation).
    rtsp = channel: "rtsp://admin:\${CCTV_PASSWORD}@${camera}:554/Streaming/Channels/${channel}";
    recordings = "/srv/storage/frigate";

    # Succeeds only on the NFS mount itself: never on the Pi's own disk below it, never on a dead server.
    storageUp = pkgs.writeShellScript "frigate-storage-up" ''
      [[ $(${pkgs.coreutils}/bin/stat -f -c %T ${recordings}/.) == nfs ]]
    '';
  in {
    imports = [
      ids
      # The NVR must never stay down: restart Frigate, its camera feed (go2rtc) and UI (nginx) on
      # any exit and never hit the start rate limit. A nested module: systemd.services.* is set below.
      {
        systemd.services = lib.genAttrs ["frigate" "go2rtc" "nginx"] (_: {
          unitConfig.StartLimitIntervalSec = lib.mkForce 0;
          serviceConfig = {
            Restart = lib.mkForce "always";
            RestartSec = lib.mkForce "10s";
          };
        });
      }
    ];

    sops.secrets.cctv-pw = {};
    sops.templates.go2rtc-env = {
      content = "CCTV_PASSWORD=${config.sops.placeholder.cctv-pw}\n";
      restartUnits = ["go2rtc.service"];
    };

    services.go2rtc = {
      enable = true;
      settings = {
        api.listen = "127.0.0.1:1984";
        rtsp.listen = "127.0.0.1:8554";
        # go2rtc expands ${CCTV_PASSWORD} from the environment.
        streams = {
          # The extra ffmpeg source adds an AAC track: G.711 fits neither MP4 nor MSE.
          cctv = [(rtsp "101") "ffmpeg:cctv#audio=aac"];
          cctv_sub = rtsp "102";
        };
      };
    };

    services.frigate = {
      enable = true;
      hostname = "pi";
      settings = {
        detect.enabled = false; # objects only; motion detection keeps running
        birdseye.enabled = false;
        # Frigate always starts one detector and defaults to a local model. `deepstack` only
        # sends HTTP requests, so with detection off it loads no model and does nothing.
        detectors.none = {
          type = "deepstack";
          api_url = "http://127.0.0.1:9/";
        };
        # go2rtc runs as its own service; Frigate only checks these names to offer the
        # live stream picker ("Restreaming is not enabled" while this is empty).
        go2rtc.streams = config.services.go2rtc.settings.streams;
        # Same retention as on the server. Without object detection there are no new alerts or
        # detections; their 90 days keep the ones recorded on the server.
        record = {
          enabled = true;
          continuous.days = 7;
          motion.days = 30;
          alerts.retain.days = 90;
          detections.retain.days = 90;
        };
        snapshots = {
          enabled = false;
          retain.default = 90;
        };
        cameras.cctv = {
          ffmpeg = {
            inputs = [
              {
                path = "rtsp://127.0.0.1:8554/cctv?video&audio=aac";
                input_args = "preset-rtsp-restream";
                roles = ["record"];
              }
              # Frigate requires a detect input even with detection off; it feeds motion
              # detection and the timeline previews. Software decode of 640x360: the Pi's H.264 decoder needs the vendor kernel.
              {
                path = "rtsp://127.0.0.1:8554/cctv_sub";
                input_args = "preset-rtsp-restream";
                roles = ["detect"];
              }
            ];
            output_args.record = "preset-record-generic-audio-copy";
          };
          detect = {
            width = 640;
            height = 360;
            fps = 5;
          };
          live.streams = {
            Main = "cctv";
            Sub = "cctv_sub";
          };
        };
      };
    };

    # Only this folder of the server's disk is exported, only over the link (link.nix).
    fileSystems.${recordings} = {
      device = "${piLink.server}:${recordings}";
      fsType = "nfs";
      options = [
        "nfsvers=4.2"
        "nosuid"
        "nodev"
        "noexec"
        "noatime"
        # Mounted on first access, so an absent server never delays boot.
        "nofail"
        "noauto"
        "x-systemd.automount"
        "x-systemd.mount-timeout=10s"
        # A lost connection gives an I/O error within about 30 s instead of a hang. A slow
        # disk does not: NFSv4 keeps waiting while the connection is up.
        "soft"
        "timeo=30"
        "retrans=1"
        # Stopped in reverse: unmount while the link is still up.
        "x-systemd.after=wireguard-${piLink.interface}.service"
      ];
    };

    # Open segments are written here every second and moved to the share when complete.
    fileSystems."/var/cache/frigate" = {
      device = "tmpfs";
      fsType = "tmpfs";
      options = [
        "size=512m"
        "mode=0750"
        "uid=${toString ids.users.users.frigate.uid}"
        "gid=${toString ids.users.groups.frigate.gid}"
      ];
    };
    services.nginx.commonHttpConfig = "access_log off;";

    systemd.tmpfiles.rules = [
      "d /var/lib/frigate 0750 frigate frigate -"
      "L /var/lib/frigate/recordings - - - - ${recordings}"
    ];

    # Frigate's cleanup threads die for good on the first I/O error, and it would record onto
    # the Pi's own disk if the share were missing at start. So it runs only while this unit is up:
    # BindsTo stops it when the share stops answering, Upholds starts it again afterwards.
    systemd.services.frigate-storage = {
      description = "Run Frigate only while the recordings share answers";
      wantedBy = ["multi-user.target"];
      # The Pi has no clock battery, and segments are named by time.
      wants = ["time-sync.target"];
      after = ["time-sync.target" "wireguard-${piLink.interface}.service"];
      upholds = ["frigate.service"];
      unitConfig.StartLimitIntervalSec = 0;
      serviceConfig = {
        ExecStartPre = storageUp;
        ExecStart = pkgs.writeShellScript "frigate-storage-watch" ''
          while ${storageUp}; do ${pkgs.coreutils}/bin/sleep 10; done
          echo "${recordings} stopped answering" >&2
          exit 1
        '';
        Restart = "always";
        RestartSec = "10s";
      };
    };
    systemd.additionalUpstreamSystemUnits = ["systemd-time-wait-sync.service"];
    systemd.services.systemd-time-wait-sync.wantedBy = ["time-sync.target"];

    systemd.services.frigate = {
      bindsTo = ["frigate-storage.service"];
      after = ["frigate-storage.service"];
      wantedBy = lib.mkForce []; # started by frigate-storage
      serviceConfig.ReadWritePaths = [recordings];
    };
    systemd.services.go2rtc = {
      serviceConfig.EnvironmentFile = config.sops.templates.go2rtc-env.path;
      # Skip (instead of crash-looping) until the host can decrypt the password.
      unitConfig.ConditionPathExists = config.sops.templates.go2rtc-env.path;
    };

    environment.systemPackages = [pkgs.sqlite]; # history import at the move from the server
  };
}
