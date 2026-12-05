# vi mode explicitly, not inferred from EDITOR (unset in shells that skip hm-session-vars)
bindkey -v
bindkey -M viins '^n' fzf-history-widget
bindkey -M viins '^p' atuin-up-search

# cursor follows the vi mode: block in normal, bar in insert (zle hooks, so starship's
# zle-keymap-select wrapper stays)
_vi_cursor() {
  case $KEYMAP in
    vicmd) printf '\e[2 q' ;;
    *) printf '\e[6 q' ;;
  esac
}
autoload -Uz add-zle-hook-widget
add-zle-hook-widget keymap-select _vi_cursor
add-zle-hook-widget line-init _vi_cursor
