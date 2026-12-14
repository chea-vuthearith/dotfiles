{
  # Tailscale exit node with a Cambodian IP, for geo-restricted sites (school portal) while
  # abroad. On the laptop: `tailscale set --exit-node=server`, off with `--exit-node=`.
  # The exit node must be approved once in the admin console (Machines › server › routes).
  flake.modules.nixos.host-server = {lib, ...}: {
    services.tailscale = {
      useRoutingFeatures = lib.mkForce "both"; # base: "client"; IP forwarding for exit traffic
      extraSetFlags = ["--advertise-exit-node"];
    };
  };
}
