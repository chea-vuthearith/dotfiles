# vi mode explicitly, not inferred from EDITOR (unset in shells that skip hm-session-vars)
bindkey -v
bindkey -M viins '^n' fzf-history-widget
bindkey -M viins '^p' atuin-up-search
