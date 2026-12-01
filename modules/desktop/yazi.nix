{...}: {
  flake.modules.homeManager.desktop = {pkgs, ...}: {
    home.packages = [pkgs.dragon-drop]; # <C-n> below
    programs.yazi = {
      enable = true;
      enableZshIntegration = true;
      keymap.mgr.prepend_keymap = [
        {
          on = "i";
          run = "spot";
        }
        {
          on = ["g" "r"];
          run = ''shell -- ya emit cd "$(git rev-parse --show-toplevel)"'';
          desc = "Go to git root";
        }
        {
          on = "<C-n>";
          # yazi dropped `$@`: %s is the selection, %h the hovered file when nothing is selected
          run = ''shell -- set -- %s; [ $# -gt 0 ] || set -- %h; dragon-drop -x -i -a -T "$@"'';
        }
        {
          on = "y";
          run = [
            ''
              shell -- set -- %s; [ $# -gt 0 ] || set -- %h; for path in "$@"; do echo "file://$path"; done | wl-copy -t text/uri-list''
            "yank"
          ];
        }
        {
          on = "P";
          run = "shell -- wl-paste > pasted-image.png";
          desc = "Paste image from clipboard";
        }
        {
          on = "z";
          run = "plugin zoxide";
        }
        {
          run = "quit";
          on = ["Z" "Z"];
        }
        {
          on = "<Down>";
          run = ["seek 1"];
        }
        {
          on = "<Up>";
          run = ["seek -1"];
        }
      ];
      settings = {
        mgr.show_hidden = true;
        preview.max_width = 1600;
        preview.max_height = 1440;
      };
      shellWrapperName = "y";
    };
  };
}
