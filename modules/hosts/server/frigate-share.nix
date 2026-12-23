{config, ...}: let
  inherit (config) piLink;
  storage = "/srv/storage";
in {
  # Lets the Pi's Frigate save its recordings on this disk (storage.nix) over NFS, through the
  # WireGuard link between the two (piLink). Nothing here exists until the link has the Pi's key.
  flake.modules.nixos.host-server = {
    config,
    lib,
    ...
  }: {
    config = lib.mkIf (piLink.piPublicKey != null) {
      services.nfs.server = {
        enable = true;
        exports."${storage}/frigate".${piLink.pi} = [
          "rw"
          "sync"
          # With the disk missing, export nothing rather than the system SSD.
          "mountpoint=${storage}"
          # Refuses file handles outside the folder; without it a client can forge one for any
          # file on the disk, such as the database dumps in backups/.
          "subtree_check"
          # NFS trusts the uid a client claims, so every request acts as frigate, root's too.
          # The ids are pinned with the Pi's Frigate (hosts/pi/frigate.nix).
          "all_squash"
          "anonuid=${toString config.users.users.frigate.uid}"
          "anongid=${toString config.users.groups.frigate.gid}"
        ];
      };
      services.nfs.settings.nfsd = {
        # v4 only; with either old version left on, mountd listens on every interface.
        vers2 = false;
        vers3 = false;
        # After a restart, clients wait out the grace period (default 90 s) before opening files.
        lease-time = 15;
        grace-time = 15;
      };
      # Only NFSv3 needs these, and they would listen on every interface.
      services.rpcbind.enable = lib.mkForce false;
      systemd.services.rpc-statd.enable = false;
      systemd.services.rpc-statd-notify.enable = false;

      # Opens NFS to the Pi's address on the link. The refusal matters for tailscale0, a trusted
      # interface where every port is open otherwise. Inserted at the top, so the last line wins.
      networking.firewall.extraCommands = ''
        ip46tables -I nixos-fw -p tcp --dport 2049 -j nixos-fw-refuse
        iptables -I nixos-fw -i ${piLink.interface} -s ${piLink.pi} -p tcp --dport 2049 -j nixos-fw-accept
      '';

      systemd.services.nfs-server = {
        requires = ["wireguard-${piLink.interface}.service"];
        after = ["wireguard-${piLink.interface}.service"];
        unitConfig = {
          RequiresMountsFor = [storage];
          # Without the server's private key there is no link; skip instead of failing.
          ConditionPathExists = "/etc/wireguard/${piLink.interface}/server.key";
        };
      };
    };
  };
}
