# The only `bd` on PATH: runs Beads on the list of the repo you are in, never in the repo. The list is created on
# first use. From another host the command runs on the server, so file arguments must be piped in as `-`.
#   bd <command> ...          the current repo's list (worktrees and ovnfs checkouts included)
#   bd @<name> <command> ...  a list by name, from anywhere; `personal` is kuro's own list
#   bd lists                  every list: name, repo and its main checkout on the server, tab-separated
# A list is ~/.local/share/beads/lists/<name>/: `.beads/` (BEADS_DIR), `source` (owner/repo of the remote, or the main
# checkout's path without one) and `checkout` (the main checkout on the server, if it has one).

die() {
  echo "bd: $*" >&2
  exit 1
}

data=${XDG_DATA_HOME:-$HOME/.local/share}/beads
lists=$data/lists
hooks=${XDG_CONFIG_HOME:-$HOME/.config}/beads/hooks

export BD_DISABLE_METRICS=1 BEADS_DOLT_AUTO_START=0
export BEADS_DOLT_SERVER_HOST=127.0.0.1 BEADS_DOLT_SERVER_PORT=${BEADS_DOLT_SERVER_PORT:-@port@}
# bd reads its role from git config and would otherwise ask for it to be set in the repo
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=beads.role GIT_CONFIG_VALUE_0=maintainer

name=
if [[ ${1-} == @* ]]; then
  name=${1#@}
  shift
  [[ $name =~ ^[a-z0-9][a-z0-9-]*$ ]] || die "not a list name: @$name"
fi

case ${1-} in
  "" | help | -h | --help | version | --version | completion) exec bd "$@" ;;
  init | bootstrap) die "'$1' is off: a repo's list is created on first use" ;;
  hooks | setup | onboard | worktree) die "'$1' is off: it writes to the repo (worktrees: use wt)" ;;
  dolt)
    case ${2-} in
      start | stop | killall) die "'dolt $2' is off: the server is the user service beads (systemctl --user status beads)" ;;
    esac
    ;;
  prime | remember | recall | memories | forget) die "'$1' is off: notes belong on a task, lasting facts in AGENTS.md" ;;
esac

# Sets main (the main checkout) and origin (owner/repo in lower case; empty without a remote).
identify() {
  local common source url
  common=$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null) ||
    die "not in a repo; name a list: bd @<name> ... (see: bd lists)"
  if source=$(git config ovnfs.source); then
    common=$(git -C "$source" rev-parse --path-format=absolute --git-common-dir)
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

if [[ -z $name && ${1-} != lists ]]; then
  if [[ -v BEADS_REPO_MAIN ]]; then
    main=$BEADS_REPO_MAIN origin=$BEADS_REPO_ORIGIN
  else
    identify
  fi
fi

if [[ $(uname -n) != "@server@" ]]; then
  if [[ -n $name ]]; then
    remote=(bd "@$name" "$@")
  elif [[ $1 == lists ]]; then
    remote=(bd lists)
  else
    remote=(env "BEADS_REPO_MAIN=$main" "BEADS_REPO_ORIGIN=$origin" bd "$@")
  fi
  tty=-T
  [[ -t 0 && -t 1 ]] && tty=-t
  exec ssh "$tty" "@server@" "${remote[*]@Q}"
fi

if [[ -z $name && $1 == lists ]]; then
  for f in "$lists"/*/source; do
    [[ -e $f ]] || continue
    list=${f%/source}
    checkout=
    if [[ -e $list/checkout ]]; then checkout=$(<"$list/checkout"); fi
    printf '%s\t%s\t%s\n' "${list##*/}" "$(<"$f")" "$checkout"
  done
  exit
fi

if [[ ! -r $data/password ]] || ! (: <"/dev/tcp/127.0.0.1/$BEADS_DOLT_SERVER_PORT") 2>/dev/null; then
  die "the Beads server is down, nothing was done: systemctl --user status beads (never start one yourself)"
fi
BEADS_DOLT_PASSWORD=$(<"$data/password")
export BEADS_DOLT_PASSWORD

# Prints the name of the list whose source is $1.
list_of() {
  local f
  for f in "$lists"/*/source; do
    if [[ -e $f && $(<"$f") == "$1" ]]; then
      f=${f%/source}
      echo "${f##*/}"
      return
    fi
  done
  return 1
}

# Sets name to the current repo's list, if it has one.
find_list() {
  if [[ -n $origin ]] && name=$(list_of "$origin"); then return; fi
  name=$(list_of "$main") || return 1
  # the repo got a remote since the list was created
  if [[ -n $origin ]]; then echo "$origin" >"$lists/$name/source"; fi
}

# Whether main is this repo's checkout on this machine: the command may come from another host.
main_is_here() (
  want=$origin:$main
  cd "$main" 2>/dev/null && identify 2>/dev/null && [[ $origin:$main == "$want" ]]
)

# Records main as the list's checkout, unless one that still exists is recorded.
record_checkout() {
  local f=$lists/$name/checkout
  if [[ -e $f && -d $(<"$f") ]] || ! main_is_here; then return 0; fi
  echo "$main" >"$f"
}

slug() {
  local s=${1,,}
  s=${s//[^a-z0-9]/-}
  s=${s#"${s%%[^-]*}"}
  echo "${s%"${s##*[^-]}"}"
}

# Creates list $1 for source $2. It is built aside and moved into place, so a half-made list is never used.
create() {
  local new
  new=$(mktemp -d "$lists/.new.XXXXXX")
  # shellcheck disable=SC2064
  trap "rm -rf '$new'" EXIT
  (
    unset BEADS_DIR
    cd "$new"
    bd init --non-interactive --stealth --skip-agents --skip-hooks --server --external \
      --prefix "$1" --database "beads_${1//-/_}"
    bd config set dolt.local-only true
    bd config set dolt.auto-commit on
    bd config set status.custom idea:frozen,in_review:wip
  ) >"$new/init.log" 2>&1 || {
    cat "$new/init.log" >&2
    die "could not create the list $1"
  }
  ln -sfn "$hooks" "$new/.beads/hooks"
  echo "$2" >"$new/source"
  mv "$new" "$lists/$1"
  trap - EXIT
  echo "bd: created the list $1 for $2" >&2
}

if [[ -n $name ]]; then
  if [[ ! -e $lists/$name/source ]]; then
    [[ $name == personal ]] || die "no list $name (see: bd lists)"
    mkdir -p "$lists"
    exec 9>"$lists/.lock"
    flock 9
    [[ -e $lists/personal/source ]] || create personal personal
    exec 9>&-
  fi
else
  mkdir -p "$lists"
  exec 9>"$lists/.lock"
  flock 9
  if ! find_list; then
    source=${origin:-$main}
    repo=${source##*/}
    owner=${source%/*}
    name=$(slug "$repo")
    if [[ -z $name || $name == personal || -e $lists/$name ]]; then name=$(slug "${owner##*/}-$repo"); fi
    [[ ! -e $lists/$name ]] || die "the list $name already belongs to $(<"$lists/$name/source"), not $source"
    create "$name" "$source"
  fi
  record_checkout
  exec 9>&-
fi

export BEADS_DIR=$lists/$name/.beads
exec bd "$@"
