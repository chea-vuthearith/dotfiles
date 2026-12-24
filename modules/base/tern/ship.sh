# tern-ship: move omp sessions out of local Tern panes onto another machine's Tern daemon, so
# they keep running while this machine is off. Per pane:
#   1. stop omp here: /exit when it is idle, SIGKILL when it is mid-turn or blocked
#   2. mirror its files to the same paths on the target with rsync: the git repo of the session's
#      cwd (main checkout plus worktree) and every --path. Gitignored files are included;
#      dependency/cache dirs like node_modules and .venv are skipped and left as they are there;
#      anything overwritten or deleted there is kept under ~/.local/state/tern-ship/backup
#   3. hand the session file over (omp session pack / unpack) and mark the local copy moved
#   4. start `omp --restore` in a new tab of the target's Tern session with the same name;
#      --restore also finishes a turn that step 1 cut off
# --ask ships nothing itself: it asks each agent to work out the files it needs and ship itself.
# An agent can ship itself: the script detaches, waits for its turn to end, ships it, and
# sends "continue" to it on the target.
usage="usage: tern-ship [--to MACHINE] [--path PATH]... [--ask] [--all | PANE...]
  MACHINE  a host from ~/.config/tern/hosts, default server
  PATH     extra file or dir the work needs, mirrored to the same path (the cwd's git repo is automatic)
  --ask    prompt the agents to pick their paths and ship themselves instead of shipping them now
  --all    every pane running omp
  PANE     a Tern block id, default the calling pane (\$TERN_PANE)"

machine=server
all=0
ask=0
panes=()
paths=()
while (($#)); do
  case $1 in
  --to) machine=${2:?$usage} && shift ;;
  --path) paths+=("$(realpath -m "${2:?$usage}")") && shift ;;
  --ask) ask=1 ;;
  --all) all=1 ;;
  -h | --help) echo "$usage" && exit 0 ;;
  -*) echo "$usage" >&2 && exit 2 ;;
  *) panes+=("$1") ;;
  esac
  shift
done

say() { printf '%s\n' "$*" >&2; }
die() {
  say "tern-ship: $*"
  exit 1
}
: "${XDG_RUNTIME_DIR:=/run/user/$(id -u)}"
export XDG_RUNTIME_DIR

[[ $machine != "$(hostname)" ]] || die "already on $machine; pass --to <machine>"
grep -qxF "$machine" "$HOME/.config/tern/hosts" 2>/dev/null ||
  die "$machine is not in ~/.config/tern/hosts"
me=${TERN_PANE:-}

panes_json() { tern inspect --json | jq -c '.panes[]'; }
pane_info() { tern inspect --json | jq -c --arg p "$1" 'first(.panes[] | select((.pane | tostring) == $p)) // empty'; }

if ((all)); then
  mapfile -t panes < <(panes_json | jq -r 'select(.omp_session_file != null) | .pane')
elif ((${#panes[@]} == 0)); then
  [[ -n $me ]] || die "no pane given and not inside a Tern pane; $usage"
  panes=("$me")
fi
((${#panes[@]})) || die "no omp panes to ship"
for p in "${paths[@]}"; do
  [[ -e $p ]] || die "--path $p does not exist"
  # --delete on a parent of home would wipe the target's home
  [[ $HOME/ != "${p%/}"/* ]] || die "--path $p contains your home dir; name the folders inside it"
done

if ((ask)); then
  for p in "${panes[@]}"; do
    msg="[tern-ship] The user wants this session moved to $machine so it keeps running there. "
    msg+="Work out which files and folders the remaining work needs on $machine: the git repo of your "
    msg+="working directory is mirrored automatically, so list anything else (other repos, data, notes, "
    msg+="files outside a repo). Then, as the LAST action of your turn, run "
    msg+="\`tern-ship --to $machine --path <path> ...\` (no --path if the repo is enough) and end the turn; "
    msg+="a \"continue\" prompt arrives on $machine."
    if tern-msg --raw "$p" "$msg" >/dev/null; then say "$p: asked"; else say "$p: not asked"; fi
  done
  exit 0
fi

ssh_() { ssh -o BatchMode=yes "$machine" "$@"; }
q() { printf '%q' "$1"; }
# tern on the target; Tailscale SSH sessions have no XDG_RUNTIME_DIR, where its daemon socket is
rtern() {
  local a cmd="XDG_RUNTIME_DIR=\${XDG_RUNTIME_DIR:-/run/user/\$(id -u)} tern"
  for a in "$@"; do cmd+=" $(q "$a")"; done
  ssh_ "$cmd"
}

# An agent shipping its own pane: detach first, since stopping omp kills its tool processes.
if [[ -n $me && " ${panes[*]} " == *" $me "* && -z ${TERN_SHIP_DETACHED:-} ]]; then
  mkdir -p "$HOME/.local/state/tern-ship"
  log=$HOME/.local/state/tern-ship/$(date +%Y%m%d-%H%M%S).log
  args=(--to "$machine")
  for p in "${paths[@]}"; do args+=(--path "$p"); done
  TERN_SHIP_DETACHED=1 setsid -f "$0" "${args[@]}" "${panes[@]}" >"$log" 2>&1 </dev/null
  say "shipping ${panes[*]} to $machine once this turn ends (log: $log)"
  exit 0
fi

say "checking $machine…"
# shellcheck disable=SC2016 # $HOME expands on the target
rhome=$(ssh_ 'command -v omp >/dev/null && command -v rsync >/dev/null && command -v tern-msg >/dev/null && echo "$HOME"') ||
  die "$machine is unreachable or lacks omp, rsync or tern-msg on PATH"
rtern ls --json >/dev/null || die "no Tern daemon on $machine"
stamp=$(date +%Y%m%d-%H%M%S)

working() { pane_info "$1" | jq -r .working; }
# Two idle reads in a row: `working` drops briefly between a tool run and the next model call.
wait_idle() {
  local i=0
  while ((i < 2)); do
    if [[ $("$@") == false ]]; then i=$((i + 1)); else i=0; fi
    sleep 1
  done
}

# Pids of a process and all its descendants, collected before anything is killed (orphans get reparented).
descendants() {
  local pid
  echo "$1"
  for pid in $(ps -o pid= --ppid "$1"); do descendants "$pid"; done
}

stop_omp() {
  local pane=$1 pid=$2 i
  if [[ $(working "$pane") == false ]]; then
    tern send "$pane" keys ctrl+c >/dev/null # clear a draft so /exit is the whole input
    sleep 0.5
    tern run "$pane" /exit >/dev/null || true
    for i in {1..30}; do
      kill -0 "$pid" 2>/dev/null || return 0
      sleep 0.5
    done
    say "  omp did not exit; killing it"
  fi
  # shellcheck disable=SC2046 # word splitting of the pid list is intended
  kill -KILL $(descendants "$pid") 2>/dev/null || true
  while kill -0 "$pid" 2>/dev/null; do sleep 0.2; done
}

# The repo a session works in. A linked worktree's .git file points into the main checkout's .git,
# and that .git (HEAD, index, refs) has to match the main checkout's files, so a worktree session
# mirrors the main checkout and the worktree; other worktrees of the repo stay as they are.
repo_dirs() {
  local top common
  top=$(git -C "$1" rev-parse --show-toplevel 2>/dev/null) || return 0
  common=$(git -C "$1" rev-parse --path-format=absolute --git-common-dir)
  dirname "$common"
  [[ $top == "$(dirname "$common")" ]] || echo "$top"
}

# Regenerable dirs: not worth the transfer, and often machine-specific (venvs, nix store links).
# Excluded dirs are also protected from --delete, so the target keeps its own copies.
skip=(
  node_modules .venv venv __pycache__ .direnv .devenv
  .pytest_cache .mypy_cache .ruff_cache .tox .next .nuxt .turbo .parcel-cache .gradle .terraform
  /target /result # cargo, nix build output: only at the repo root
)

declare -A synced=()
# A dir is mirrored (--delete); a file is copied over. Backups keep their absolute path.
mirror() {
  local path=$1 s root opts
  [[ -z ${synced[$path]:-} ]] || return 0
  say "  mirroring $path"
  if [[ -d $path ]]; then
    root=$path
    opts=(--delete "$path/" "$machine:$path/")
    for s in "${skip[@]}"; do opts+=(--exclude="$s/"); done
  else
    root=$(dirname "$path")
    opts=("$path" "$machine:$path")
  fi
  ssh_ "mkdir -p $(q "$root")"
  rsync -a --info=progress2 --backup --backup-dir="$rhome/.local/state/tern-ship/backup/$stamp$root" "${opts[@]}"
  synced[$path]=1
}

ship() {
  local pane=$1 info sess profile proc pid session tab cwd dir dirs tar rtar out rsess rp i
  info=$(pane_info "$pane")
  [[ -n $info ]] || die "$pane: no such Tern pane"
  sess=$(jq -r '.omp_session_file // empty' <<<"$info")
  [[ -f $sess ]] || die "$pane: no omp session running there"
  profile=$(omp-profile "$sess") # image blobs lie beside the session, so it stays in its profile
  proc=$(tern process "$pane" --json)
  pid=$(jq -r 'select(.foreground.name == "omp") | .foreground.pid' <<<"$proc")
  [[ -n $pid ]] || die "$pane: omp process not found"
  # The pane's Tern session and tab names, carried over to the target. A parked pane is in no tab:
  # Tern 1.0.2+ lists it under its session; older ones do not say whose it is, so the shown one.
  IFS=$'\t' read -r session tab < <(tern ls --json | jq -r --argjson p "$pane" '
    first(
      (.sessions[] | . as $s | .tabs[] | select(any(.blocks[]; .id == $p)) | [$s.name, .name // ""]),
      (.sessions[] | select(any(.parked[]?; .id == $p)) | [.name, ""]),
      (.sessions | first(.[] | select(.shown)) // .[0] | [.name, ""])
    ) | @tsv')
  say "$pane: $(jq -r .title <<<"$info")"

  if [[ $pane == "$me" ]]; then
    say "  waiting for this agent's turn to end"
    wait_idle working "$pane"
  fi
  say "  stopping omp"
  stop_omp "$pane" "$pid"
  # From here the session runs nowhere until it starts on the target.
  trap 'say "tern-ship: failed; the session still lives here: omp --restore=$(q "$sess")"' EXIT

  cwd=$(grep -m1 '"type":"session"' "$sess" | jq -r .cwd)
  [[ -d $cwd ]] || die "session cwd $cwd is missing"
  mapfile -t dirs < <(repo_dirs "$cwd")
  ((${#dirs[@]})) || say "  $cwd is not in a git repo"
  ((${#dirs[@]} + ${#paths[@]})) || say "  no files mirrored: no git repo and no --path"
  for dir in "${dirs[@]}" "${paths[@]}"; do mirror "$dir"; done
  ssh_ "mkdir -p $(q "$cwd")"

  say "  handing over the session"
  tar=$(mktemp --suffix=.tar)
  OMP_PROFILE=$profile omp session pack "$sess" "$tar" >/dev/null
  rtar=/tmp/tern-ship-$stamp-$RANDOM.tar
  rsync -q "$tar" "$machine:$rtar"
  rm -f "$tar"
  out=$(ssh_ "OMP_PROFILE=$(q "$profile") omp session unpack $(q "$rtar") --cwd $(q "$cwd"); rm -f $(q "$rtar")")
  rsess=$(grep -m1 '\.jsonl$' <<<"$out") || die "omp session unpack failed on $machine: $out"

  # A login shell in the new tab runs omp, so it gets the user's PATH, and stays when omp exits.
  if rtern ls --json | jq -e --arg s "$session" 'any(.sessions[]; .name == $s)' >/dev/null; then
    rp=$(rtern new tab "$session" --cwd "$cwd")
  else
    rp=$(rtern new session "$session" --cwd "$cwd")
  fi
  [[ $rp =~ ^[0-9]+$ ]] || die "could not open a tab on $machine: $rp"
  [[ -z $tab ]] || rtern rename "$rp" "$tab" >/dev/null
  rtern run "$rp" "omp --restore=$(q "$rsess")" >/dev/null
  for i in {1..120}; do
    [[ $(rtern process "$rp" --json | jq -r .foreground.name) == omp ]] && break
    ((i < 120)) || die "omp did not start in $machine pane $rp"
    sleep 0.5
  done

  OMP_PROFILE=$profile omp session moved "$sess" --to "$machine" >/dev/null
  trap - EXIT
  say "  running on $machine: pane $rp (session $session)"

  # A self-ship ended its turn on purpose; prompt the resumed agent so it goes on with the rest.
  if [[ $pane == "$me" ]]; then
    rworking() { rtern inspect --json | jq -r --argjson p "$rp" 'first(.panes[] | select(.pane == $p)) | .working'; }
    sleep 2 # let --restore start its turn first, if the cut-off one needs finishing
    wait_idle rworking
    tern-msg --raw "$machine:$rp" "continue: this session now runs on $machine (moved by tern-ship); resume the remaining work here" >/dev/null
    say "  continue sent"
  fi
}

for pane in "${panes[@]}"; do ship "$pane"; done
