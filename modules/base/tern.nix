# Tern: Stencil's terminal. Closed source; every build.stencil.so download (the updater's too)
# needs a Stencil login, so the tarball comes from requireFile. Every host pins it (below), so
# garbage collection never drops it and rebuilds never need the network; the server's harmonia
# cache serves it to the LAN. To bump: download the Linux x86_64 build from
# https://build.stencil.so/tern, update version + sha256 below, run
# `nix-store --add-fixed sha256 tern.tar.gz` on the server and `nsw` there first; the desktop
# and laptop then fetch it from server.local on their `nsw`.
# Tern's self-updater cannot write to the store; updates come through this file.
#
# Every host runs `tern remote serve` (UDP 8376, tailnet only: tailscale0 is the trusted
# interface), so a Tern window on one host can attach to the sessions of the others. Logins are
# by Tailscale identity; each host's key is pinned on the first connect (Trust in the window).
# Tern mobile cannot read Tailscale's LocalAPI on Android, so it offers only its device SSH key:
# those keys are listed in `mobileKeys` and allowed by fingerprint.
{config, ...}: let
  inherit (config) username;
  hostNames = builtins.attrNames config.hosts;
  # Who may log in through `tern remote serve`: this tailnet's owner, as the local user.
  tailscaleLogin = "cheavuthearith0@gmail.com";
  # Tern mobile device keys (the app's Add host › This device › Copy), with their fingerprints
  # (`ssh-keygen -lf`)
  mobileKeys = {
    "SHA256:iKefY3iY9E1xh9cQ3vlpLbQKcHCkd6g8oWiAlcxyAoM" = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIA86xqlC03W1twcnwPVRgAkx9fFZSLbmiwGQgRZmD+CN poco-x8-pro-max";
  };
  # herdr's prefix (base/herdr/config.toml), so its key table carries over
  prefix = "alt+w";
in {
  flake.modules.nixos.base = {pkgs, ...}: {
    # PAM service of `tern remote serve` logins (`tern remote install` writes /etc/pam.d/tern);
    # without it PAM falls back to NixOS's `other`, which denies everything
    security.pam.services.tern = {};
    # the user manager from boot, so tern-daemon (below) runs before any login
    users.users.${username}.linger = true;
    # keep the tarball in every host's system closure: never garbage-collected; the server serves it
    system.extraDependencies = [pkgs.tern.src];
    nixpkgs.overlays = [
      (final: _prev: {
        # ABKit: Stencil's WPE WebKit engine for Tern's browser blocks (and omp's webkit browser).
        # Its helpers (ABWebProcess, ABNetworkProcess) ask for /lib64/ld-linux-x86-64.so.2, NixOS's
        # stub loader, so pages failed to start; patched here. Tern runs it without WebKit's
        # bubblewrap sandbox (the release has none); the directory keeps its layout, as the
        # engine finds its helpers and lib/ beside libWPEWebKit-2.0.so.1. To bump: take the URL
        # https://build.stencil.so/d/abkit/latest/linux-x86_64 redirects to.
        abkit = final.stdenv.mkDerivation (finalAttrs: {
          pname = "abkit";
          version = "0.2.6";
          src = final.fetchurl {
            url = "https://dl.stencil.so/builds/abkit/20261129-075008-f8f650a/abkit-${finalAttrs.version}-linux-x64.tar.gz";
            hash = "sha256-9gykYJd0WWe0Tx0p3ukci+Pzp+VcF3W7y2MCgSb1Hkg=";
          };
          sourceRoot = "abkit";
          nativeBuildInputs = [final.autoPatchelfHook];
          buildInputs = [final.stdenv.cc.cc.lib];
          dontStrip = true;
          installPhase = ''
            runHook preInstall
            cp -r . $out
            # the release version, as its installer writes it (omp keeps an engine it finds current)
            echo ${finalAttrs.version} > $out/VERSION
            runHook postInstall
          '';
          meta = {
            description = "Stencil's WPE WebKit engine";
            license = final.lib.licenses.unfree;
            sourceProvenance = [final.lib.sourceTypes.binaryNativeCode];
            platforms = ["x86_64-linux"];
          };
        });

        tern = final.stdenv.mkDerivation (finalAttrs: {
          pname = "tern";
          version = "0.9.41";
          src = final.requireFile {
            name = "tern.tar.gz";
            sha256 = "1i354j708wjj3wjqvdp1l3nwja97qvsa6br40291m9a38cp4bm2l";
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
            # STENCIL_WEBKIT_DIR: the ABKit above, in place of one Tern would install into ~/.o2
            wrapProgram $out/bin/tern --set-default STENCIL_GPU_API vulkan \
              --set-default STENCIL_WEBKIT_DIR ${final.abkit}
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

  flake.modules.homeManager.base = {
    pkgs,
    lib,
    osConfig,
    ...
  }: {
    home.packages = let
      # agent-to-agent messages between Tern panes, on this machine or another (tern/msg.sh)
      tern-msg = pkgs.writeShellApplication {
        name = "tern-msg";
        runtimeInputs = [pkgs.tern pkgs.jq pkgs.socat pkgs.openssh pkgs.inetutils];
        text = builtins.readFile ./tern/msg.sh;
      };
    in [
      pkgs.tern
      tern-msg
      # move omp sessions to another machine's Tern (tern/ship.sh); omp comes from PATH
      # (programs.omp); the target runs omp, rsync and tern-msg from its login PATH
      (pkgs.writeShellApplication {
        name = "tern-ship";
        runtimeInputs = [pkgs.tern tern-msg pkgs.jq pkgs.git pkgs.rsync pkgs.openssh pkgs.procps pkgs.util-linux pkgs.inetutils];
        text = builtins.readFile ./tern/ship.sh;
      })
      # tern-ship's receiving end runs rsync from the login PATH
      pkgs.rsync
    ];

    # `tern remote hosts` and the window's Hosts list: every other host (MagicDNS names)
    xdg.configFile."tern/hosts".text =
      lib.concatLines (lib.remove osConfig.networking.hostName hostNames);

    systemd.user.services.tern-remote = {
      Unit.Description = "Tern remote sessions";
      Install.WantedBy = ["default.target"];
      Service = {
        # --relay none: clients come over the tailnet, never through Stencil's relay
        ExecStart = lib.concatStringsSep " " [
          (lib.getExe pkgs.tern)
          "remote serve --user --relay none"
          "--authorized-keys"
          (pkgs.writeText "tern-authorized-keys" (lib.concatLines (builtins.attrValues mobileKeys)))
          "--access"
          (pkgs.writeText "tern-access.toml" (''
              tailscale = true

              [[allow]]
              method = "tailscale"
              identity = "${tailscaleLogin}"
              users = ["${username}"]
            ''
            + lib.concatMapStrings (fp: ''

              [[allow]]
              method = "ssh-key"
              identity = "${fp}"
              users = ["${username}"]
            '') (builtins.attrNames mobileKeys)))
        ];
        Restart = "on-failure";
        RestartSec = 2;
        # the session daemon it started keeps its panes when the service stops
        KillMode = "process";
      };
    };

    # the session daemon from boot, before any login or window: `tern-ship`, `tern-msg` and
    # `tern ls` need its socket, and a woken desktop sits at the greeter. Like a daemon
    # `tern-remote` starts, its panes see the systemd user environment of the moment it starts.
    systemd.user.services.tern-daemon = {
      Unit.Description = "Tern session daemon";
      Install.WantedBy = ["default.target"];
      Service = {
        # --login backgrounds it unless one already runs
        Type = "oneshot";
        RemainAfterExit = true;
        ExecStart = "${lib.getExe pkgs.tern} daemon --login";
        # its main process exits at once: stopping or restarting the unit leaves the daemon
        KillMode = "process";
      };
    };
  };

  flake.modules.homeManager.desktop = {
    pkgs,
    lib,
    config,
    ...
  }: let
    italic = "VictorMono Nerd Font"; # as Ghostty (desktop/ghostty)
    settings = {
      theme = "Dark";
      theme_dark = "dark-tokyo-night";
      theme_light = "light-tokyo-night";
      # fonts as Ghostty: stylix's monospace face, Victor Mono for italics
      font_family = config.stylix.fonts.monospace.name;
      font_family_italic = italic;
      font_family_bold_italic = italic;
      # Tern draws the prompt (in place of starship, which other terminals still show); the
      # default, `imported` (a p10k config), adds its bar above starship's prompt
      prompt_style = "tokyonight";
      # programs may set the cursor shape (vim modes, the shell's bar at the prompt)
      cursor.programs = true;
      # the bottom bar: the Agents widget lists every agent (agent blocks, omp or Claude run in
      # a shell) with what it does or waits on; a click opens its card
      widgets = [{id = "agents";}];
      # the binary lives in the read-only store; new builds come through this file
      auto_update = false;
      # no prompt before pasting control codes or multi-line text into a shell
      paste.confirm = false;
      # web links open in the system's default browser, not a browser block;
      # alt+click still opens one in Tern (Settings › General › Links › Open web links in)
      link_target = "browser";
      keybinds =
        {
          # Ghostty's (desktop/ghostty): keys it leaves to the programs in it
          "ctrl+tab" = "unbind";
          "ctrl+shift+tab" = "unbind";
          "ctrl+page_up" = "unbind";
          "ctrl+page_down" = "unbind";
          "ctrl+shift+t" = "unbind";
          "ctrl+shift+left" = "unbind";
          "ctrl+shift+right" = "unbind";
          "ctrl+alt+up" = "unbind";
          "ctrl+alt+down" = "unbind";
          "ctrl+alt+left" = "unbind";
          "ctrl+alt+right" = "unbind";
          # herdr's: panes on ctrl+h/j/k/l (editor blocks keep Tern's ctrl+j/ctrl+l)
          "ctrl+h" = "focus_pane:left";
          "ctrl+j" = ["editor.join_lines" "focus_pane:down"];
          "ctrl+k" = "focus_pane:up";
          "ctrl+l" = ["editor.select_line" "focus_pane:right"];
          # herdr's: tabs on alt+h/l (alt+1..9 are Tern's defaults too)
          "alt+h" = "previous_tab";
          "alt+l" = "next_tab";
          "alt+shift+h" = "move_tab_left";
          "alt+shift+l" = "move_tab_right";
          # scrollback: about half a page (base/tern/plugins/half-page)
          "ctrl+alt+u" = "plugin.half-page.up";
          "ctrl+alt+d" = "plugin.half-page.down";
          # vim's jumplist over focused panes, across sessions (base/tern/plugins/last)
          "ctrl+alt+o" = "plugin.last.back";
          "ctrl+alt+i" = "plugin.last.forward";
        }
        // lib.mapAttrs' (keys: lib.nameValuePair "${prefix}>${keys}") {
          i = "preferences";
          e = "toggle_sidebar";
          z = "zoom";
          "|" = "split_right";
          "-" = "split_down";
          # last focused pane, across sessions (base/tern/plugins/last)
          "shift+l" = "plugin.last.last";
          s = "switch_session";
          "/" = "find";
          "shift+s" = "palette";
          # in place of herdr's copy mode: the scrollback in the text editor (nvim, desktop/xdg)
          v = "open_scrollback";
          g = "new_git_block";
          h = "switch_host";
          # agents in a filterable picker; enter jumps, esc closes (base/tern/plugins/agent-list)
          a = "plugin.agent-list.open";
          "shift+a" = "inbox";
          # herdr's chord popups: tab (tabs), w (panes); new/close/rename session via the palette
          "tab>tab" = "new_tab";
          "tab>d" = "close_tab";
          "tab>r" = "rename_tab";
          "w>w" = "split_right";
          "w>d" = "close_pane";
        };
    };
  in {
    xdg.configFile."tern/plugins/last".source = ./tern/plugins/last;
    xdg.configFile."tern/plugins/agent-list".source = ./tern/plugins/agent-list;
    xdg.configFile."tern/plugins/half-page".source = ./tern/plugins/half-page;
    # Tern saves its Settings page to this file, so it is a writable copy, reset on every switch
    home.activation.ternSettings = lib.hm.dag.entryAfter ["writeBoundary"] ''
      run mkdir -p "${config.xdg.configHome}/tern"
      run install -m 644 ${(pkgs.formats.json {}).generate "tern-settings.json" settings} \
        "${config.xdg.configHome}/tern/settings.json"
    '';
  };
}
