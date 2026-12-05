{...}: {
  flake.modules.homeManager.host-desktop = {
    # Software cursors only. The hardware cursor on this AMD card drops to software for a
    # frame now and then (gamma updates from DMS night mode, tearing games), and the
    # software copy drawn meanwhile is never erased: Hyprland repaints a leftover only when
    # the cursor leaves the monitor, and hypr-dynamic-cursors' software renderer doesn't
    # record it at all. Each blip leaves a phantom cursor; a run of them leaves a trail.
    wayland.windowManager.hyprland.settings.config.cursor.no_hardware_cursors = 1;
  };
}
