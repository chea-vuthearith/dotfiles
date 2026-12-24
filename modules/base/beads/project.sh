# Shared by `bd` (./bd.sh) and `omp-profile` (../ai/omp-profile.sh): the repo you are in and the lists on the server.
data=${XDG_DATA_HOME:-$HOME/.local/share}/beads
lists=$data/lists

# Sets main (the main checkout) and origin (owner/repo in lower case; empty without a remote). Fails outside a repo.
identify() {
  local common source url
  common=$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || return 1
  if source=$(git config ovnfs.source); then
    common=$(git -C "$source" rev-parse --path-format=absolute --git-common-dir) || return 1
  fi
  main=${common%/.git}
  origin=
  url=$(git remote get-url origin 2>/dev/null) || return 0
  url=${url%/}
  url=${url%.git}
  if [[ $url =~ ^[^/]+:(.*[/:])?([^/:]+/[^/:]+)$ ]]; then
    origin=${BASH_REMATCH[2],,}
  fi
}

# Every list: name, source, checkout, omp profile (empty: default), tab-separated.
list_rows() {
  local source list checkout profile
  for source in "$lists"/*/source; do
    [[ -e $source ]] || continue
    list=${source%/source}
    checkout=
    if [[ -e $list/checkout ]]; then checkout=$(<"$list/checkout"); fi
    profile=
    if [[ -e $list/settings.json ]]; then profile=$(jq -r '.profile // empty' "$list/settings.json") || profile=broken-settings.json; fi
    printf '%s\t%s\t%s\t%s\n' "${list##*/}" "$(<"$source")" "$checkout" "$profile"
  done
}
