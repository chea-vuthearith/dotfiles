{...}: {
  # wg0 (base/networking.nix) starts at boot only on the server; laptop and desktop keep `wgu`/`wgd`.
  flake.modules.nixos.host-server = {...}: {
    networking.wg-quick.interfaces.wg0.autostart = true;
  };
}
