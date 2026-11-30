# Tern: Stencil's terminal. Closed source; every build.stencil.so download (the updater's too)
# needs a Stencil login, so the tarball comes from requireFile. Every host pins it (below), so
# garbage collection never drops it and rebuilds never need the network; the server's harmonia
# cache serves it to the LAN. To bump: download the Linux x86_64 build from
# https://build.stencil.so/tern, update version + sha256 below, run
# `nix-store --add-fixed sha256 tern.tar.gz` on the server and `nsw` there first; the desktop
# and laptop then fetch it from server.local on their `nsw`.
# Tern's self-updater cannot write to the store; updates come through this file.
{...}: {
  flake.modules.nixos.base = {pkgs, ...}: {
    # keep the tarball in every host's system closure: never garbage-collected; the server serves it
    system.extraDependencies = [pkgs.tern.src];
    nixpkgs.overlays = [
      (final: _prev: {
        tern = final.stdenv.mkDerivation (finalAttrs: {
          pname = "tern";
          version = "0.9.28";
          src = final.requireFile {
            name = "tern.tar.gz";
            sha256 = "1m4dsdiz1r62yk0p6ixxpzyyi3ik68jnzal0fad847fapyms68l3";
            message = ''
              Tern ${finalAttrs.version} is behind a Stencil login. Download the Linux x86_64
              build from https://build.stencil.so/tern, then on the server run:
                nix-store --add-fixed sha256 tern.tar.gz
              and `nsw` it (the desktop and laptop substitute it from server.local).
            '';
          };
          sourceRoot = "tern";
          nativeBuildInputs = [final.autoPatchelfHook final.copyDesktopItems final.makeBinaryWrapper];
          buildInputs = [final.stdenv.cc.cc.lib];
          # dlopen'd at runtime; put on RUNPATH, not LD_LIBRARY_PATH (which would leak into shells)
          runtimeDependencies = with final; [
            vulkan-loader
            libGL
            pam
            libpulseaudio
            wayland
            libxcb
            libxkbcommon
            webkitgtk_4_1
          ];

          dontStrip = true;
          # Tern picks OpenGL on Intel iGPUs, and on Hyprland its GL window stays fully transparent;
          # Vulkan draws. --set-default keeps STENCIL_GPU_API=gl|vulkan overridable per launch.
          installPhase = ''
            runHook preInstall
            install -Dm755 tern $out/bin/tern
            wrapProgram $out/bin/tern --set-default STENCIL_GPU_API vulkan
            runHook postInstall
          '';

          desktopItems = [
            (final.makeDesktopItem {
              name = "tern";
              desktopName = "Tern";
              comment = "A multiplexing terminal";
              exec = "tern %F";
              icon = "utilities-terminal";
              categories = ["System" "TerminalEmulator"];
            })
          ];
          meta = {
            description = "Stencil's multiplexing terminal";
            homepage = "https://build.stencil.so/tern";
            license = final.lib.licenses.unfree;
            sourceProvenance = [final.lib.sourceTypes.binaryNativeCode];
            platforms = ["x86_64-linux"];
            mainProgram = "tern";
          };
        });
      })
    ];
  };

  flake.modules.nixos.desktop = {...}: {
    # WebKitGTK in browser blocks needs glib-networking for TLS ("TLS support is not available").
    services.gnome.glib-networking.enable = true;
  };

  flake.modules.homeManager.desktop = {pkgs, ...}: {
    home.packages = [pkgs.tern];
  };
}
