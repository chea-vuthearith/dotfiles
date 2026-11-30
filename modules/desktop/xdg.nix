{...}: {
  flake.modules.homeManager.desktop = {
    pkgs,
    lib,
    ...
  }: let
    forTypes = app: types: lib.genAttrs types (_: app);
    images = forTypes "swappy.desktop" (map (t: "image/${t}") ["avif" "bmp" "gif" "jpeg" "png" "svg+xml" "webp"]);
    videos = forTypes "mpv.desktop" (map (t: "video/${t}") ["avi" "mp4" "mpeg" "quicktime" "webm" "x-matroska" "x-msvideo"]);
    files = forTypes "yazi.desktop" ["inode/directory" "x-scheme-handler/file"];
    telegram = forTypes "org.telegram.desktop.desktop" ["x-scheme-handler/tg" "x-scheme-handler/tonsite"];
    browser = forTypes "brave-origin.desktop" (
      ["text/html"] ++ map (s: "x-scheme-handler/${s}") ["about" "http" "https" "unknown"]
    );
    # nvim.desktop is Terminal=true, which xdg-open ignores: it would start nvim with no
    # terminal. This entry opens it in a new Tern tab, or in Ghostty when Tern isn't running.
    # nvim comes from PATH: home-manager's wrapped one, with its providers.
    # Tern's "Open scrollback in editor" (ctrl+shift+h) goes through here.
    nvim-open = pkgs.writeShellApplication {
      name = "nvim-open";
      runtimeInputs = [pkgs.tern pkgs.ghostty];
      # `tern new` from outside a pane leaves the new tab in the background
      text = ''
        if pane=$(tern new tab -- nvim "$@" 2>/dev/null); then
          tern focus "$pane" >/dev/null 2>&1 || true
        else
          exec ghostty -e nvim "$@"
        fi
      '';
    };
    editor = forTypes "nvim-open.desktop" (
      ["text/markdown" "application/json"]
      # nvim.desktop's own types
      ++ map (t: "text/${t}") ["english" "plain" "x-makefile" "x-c++hdr" "x-c++src" "x-chdr" "x-csrc" "x-java" "x-moc" "x-pascal" "x-tcl" "x-tex" "x-c" "x-c++"]
      ++ ["application/x-shellscript"]
    );
  in {
    xdg = {
      enable = true;
      desktopEntries.nvim-open = {
        name = "Neovim";
        exec = "${lib.getExe nvim-open} %F";
        icon = "nvim";
        noDisplay = true;
        mimeType = builtins.attrNames editor;
      };
      portal = {
        extraPortals = [pkgs.xdg-desktop-portal-termfilechooser];
        config.common = {
          "org.freedesktop.impl.portal.FileChooser" = "termfilechooser";
        };
      };
      configFile."xdg-desktop-portal-termfilechooser/config" = {
        force = true;
        text = ''
          [filechooser]
          cmd=${pkgs.xdg-desktop-portal-termfilechooser}/share/xdg-desktop-portal-termfilechooser/yazi-wrapper.sh
          create_help_file=0
          env=TERMCMD=ghostty -e
          default_dir=$HOME
          open_mode=suggested
          save_mode=last
        '';
      };
      # Replaces the hand-edited mimeapps.list; apps can no longer change defaults at runtime.
      mimeApps = {
        enable = true;
        defaultApplications =
          images
          // videos
          // files
          // telegram
          // browser
          // editor
          // {"x-scheme-handler/claude-cli" = "claude-code-url-handler.desktop";};
        associations.added = images // videos // files // telegram // editor;
      };
      configFile."mimeapps.list".force = true;
      dataFile."applications/mimeapps.list".force = true;
      userDirs = {
        enable = true;
        createDirectories = true;
        setSessionVariables = true;
      };
    };
  };
}
