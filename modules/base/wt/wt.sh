#!/usr/bin/env bash
# wt: create and remove git worktrees through one registry of every worktree on every host.
# The registry is a JSONL file on $WT_REGISTRY_HOST (default: server); other hosts reach it over ssh.
# A host that cannot reach it (e.g. GroundupDev) queues changes in its outbox; `wt ls --all-hosts`
# run from a host that reaches both drains the outbox into the registry.
# Remote work runs this same script, shipped as an argument, so remote hosts need only bash, git and jq.
set -euo pipefail

STATE=${WT_STATE:-$HOME/.local/state/wt}
REGISTRY=$STATE/registry.jsonl
OUTBOX=$STATE/outbox.jsonl
REG_HOST=${WT_REGISTRY_HOST:-server}
HOST=${WT_HOST:-$(cat "$HOME/.config/wt/host" 2>/dev/null || hostname -s)}
# hosts scanned by `ls --all-hosts` besides those already in the registry
SCAN_HOSTS=${WT_HOSTS:-server desktop GroundupDev}
# empty when running as a shipped remote copy (bash -c), which never ships itself further
SELF=$(readlink -f "${BASH_SOURCE[0]:-}" 2>/dev/null || true)
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=5)

die() {
  echo "wt: $*" >&2
  exit 1
}

usage() {
  cat <<'EOF'
usage:
  wt add [-C <repo>] -b <branch> <path> [<base>] --for "<purpose>" [--agent <name>]
  wt adopt <path> --for "<purpose>" [--base <base>] [--agent <name>]
  wt rm <path> [--force]       --force saves head, diff and untracked files to ~/.local/state/wt/archive/ first
  wt ls [--all-hosts] [--json] --all-hosts checks every host, flags LEAK (unregistered) and STALE (missing)
  wt install-remote <ssh-host> install this script as ~/.local/bin/wt on a host without Nix
EOF
  exit "${1:-0}"
}

b64() { base64 -w0; }

# on <host> <subcommand> [args...]: run a subcommand of this script on <host>, locally if it is this host.
on() {
  local host=$1
  shift
  if [[ $host == "$HOST" ]]; then
    (main "$@")
  else
    local script args a
    script=$(b64 <"$SELF")
    args=""
    for a in "$@"; do args+=" $(printf %s "$a" | b64)"; done
    "${SSH[@]}" "$host" "WT_HOST=$host bash -c \"\$(printf %s $script | base64 -d)\" wt _remote$args" </dev/null
  fi
}

agent_name() {
  if [[ -n ${WT_AGENT:-} ]]; then
    echo "$WT_AGENT"
  elif [[ -n ${PI_SESSION_FILE:-} ]]; then
    echo "omp:$(basename "$PI_SESSION_FILE" .jsonl)"
  else
    id -un
  fi
}

# Registry ops are JSONL: {"op":"put","row":{...}} or {"op":"del","host":..,"path":..}; rows key on host+path.
apply_local() {
  mkdir -p "$STATE"
  touch "$REGISTRY"
  exec 9>"$STATE/registry.lock"
  flock 9
  local tmp
  tmp=$(mktemp "$STATE/.registry.XXXXXX")
  jq -cn --slurpfile r "$REGISTRY" --slurpfile o <(printf '%s\n' "$1") '
    reduce $o[] as $x ($r;
      if $x.op == "put" then map(select(.host != $x.row.host or .path != $x.row.path)) + [$x.row]
      else map(select(.host != $x.host or .path != $x.path)) end) | .[]' >"$tmp"
  mv "$tmp" "$REGISTRY"
  exec 9>&-
}

# Send ops to the registry; queue them in the outbox when it is unreachable (returns 1 then).
send() {
  local ops=$1 queued=""
  if [[ -s $OUTBOX ]]; then
    queued=$(cat "$OUTBOX")
    ops=$(printf '%s\n%s' "$queued" "$ops")
  fi
  if on "$REG_HOST" _apply "$ops" 2>/dev/null; then
    [[ -z $queued ]] || : >"$OUTBOX"
  else
    mkdir -p "$STATE"
    printf '%s\n' "$1" >>"$OUTBOX"
    echo "wt: registry host $REG_HOST unreachable; queued in $HOST:$OUTBOX until 'wt ls --all-hosts' drains it" >&2
    return 1
  fi
}

put_row() {
  local path=$1 repo=$2 branch=$3 base=$4 purpose=$5 agent=$6
  send "$(jq -cn --arg host "$HOST" --arg path "$path" --arg repo "$repo" --arg branch "$branch" \
    --arg base "$base" --arg purpose "$purpose" --arg agent "$agent" \
    --arg created "$(date -Iseconds)" \
    '{op: "put", row: {host: $host, path: $path, repo: $repo, branch: $branch, base: $base,
      purpose: $purpose, agent: $agent, created: $created, state: "active"}}')"
}

del_row() {
  send "$(jq -cn --arg host "$HOST" --arg path "$1" '{op: "del", host: $host, path: $path}')" || true
}

# main checkout of the repo that <dir> belongs to; for a bare repo, the bare git dir itself
main_repo() {
  local common
  common=$(git -C "$1" rev-parse --path-format=absolute --git-common-dir)
  if [[ $(git --git-dir="$common" rev-parse --is-bare-repository) == true ]]; then
    echo "$common"
  else
    dirname "$common"
  fi
}

path_status() {
  if [[ ! -e $1 ]]; then
    echo missing
  elif ! git -C "$1" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    echo notgit
  elif [[ -n $(git -C "$1" status --porcelain 2>/dev/null) ]]; then
    echo dirty
  else
    echo clean
  fi
}

cmd_add() {
  local repo=. branch="" purpose="" agent="" pos=()
  while (($#)); do
    case $1 in
      -C) repo=$2; shift 2 ;;
      -b) branch=$2; shift 2 ;;
      --for) purpose=$2; shift 2 ;;
      --agent) agent=$2; shift 2 ;;
      -h | --help) usage ;;
      -*) die "add: unknown option $1" ;;
      *) pos+=("$1"); shift ;;
    esac
  done
  [[ -n $purpose ]] || die 'add: --for "<purpose>" is required'
  [[ -n $branch ]] || die "add: -b <branch> is required"
  ((${#pos[@]} >= 1 && ${#pos[@]} <= 2)) || usage 1
  local path base=${pos[1]:-}
  path=$(realpath -m "${pos[0]}")
  repo=$(main_repo "$repo")
  [[ -n $base ]] || base=$(git -C "$repo" rev-parse --abbrev-ref HEAD)
  git -C "$repo" worktree add -b "$branch" "$path" "$base"
  if put_row "$path" "$repo" "$branch" "$base" "$purpose" "${agent:-$(agent_name)}"; then
    echo "wt: registered $HOST:$path"
  fi
}

cmd_adopt() {
  local purpose="" agent="" base="" pos=()
  while (($#)); do
    case $1 in
      --for) purpose=$2; shift 2 ;;
      --base) base=$2; shift 2 ;;
      --agent) agent=$2; shift 2 ;;
      -*) die "adopt: unknown option $1" ;;
      *) pos+=("$1"); shift ;;
    esac
  done
  [[ -n $purpose ]] || die 'adopt: --for "<purpose>" is required'
  ((${#pos[@]} == 1)) || usage 1
  local path top repo branch
  path=$(realpath -m "${pos[0]}")
  top=$(git -C "$path" rev-parse --show-toplevel 2>/dev/null) || die "adopt: $path is not a git worktree"
  [[ $top == "$path" ]] || die "adopt: $path is inside worktree $top; adopt that path"
  repo=$(main_repo "$path")
  [[ $repo != "$path" ]] || die "adopt: $path is a main checkout, not a linked worktree"
  branch=$(git -C "$path" rev-parse --abbrev-ref HEAD)
  if put_row "$path" "$repo" "$branch" "$base" "$purpose" "${agent:-$(agent_name)}"; then
    echo "wt: registered $HOST:$path"
  fi
}

cmd_rm() {
  local force=0 pos=()
  while (($#)); do
    case $1 in
      --force | -f) force=1; shift ;;
      -*) die "rm: unknown option $1" ;;
      *) pos+=("$1"); shift ;;
    esac
  done
  ((${#pos[@]} == 1)) || usage 1
  local path
  path=$(realpath -m "${pos[0]}")
  if [[ ! -e $path ]]; then
    del_row "$path"
    echo "wt: $path does not exist; dropped its row (run 'git worktree prune' in its repo)"
    return
  fi
  local repo status
  repo=$(main_repo "$path")
  [[ $repo != "$path" ]] || die "rm: $path is a main checkout"
  status=$(path_status "$path")
  if [[ $status == dirty ]]; then
    ((force)) || die "rm: $path has uncommitted changes; commit them or pass --force to archive and remove"
    local archive
    archive=$STATE/archive/$HOST-$(basename "$path")-$(date +%Y%m%d-%H%M%S)
    mkdir -p "$archive"
    {
      git -C "$path" rev-parse --abbrev-ref HEAD
      git -C "$path" rev-parse HEAD
    } >"$archive/head"
    git -C "$path" diff HEAD --binary >"$archive/diff.patch"
    git -C "$path" ls-files -z --others --exclude-standard |
      tar -C "$path" --null -T - -czf "$archive/untracked.tar.gz"
    echo "wt: archived changes to $archive"
  fi
  git -C "$repo" worktree remove --force "$path"
  del_row "$path"
  echo "wt: removed $HOST:$path"
}

# Registry rows as JSONL; empty when unreachable is an error.
registry() { on "$REG_HOST" _dump; }

# _scan <json {paths, repos}>: on the scanned host, print JSONL facts:
# status of each registered path, every linked worktree of each repo (or an error for a repo
# git cannot list), and queued outbox ops.
remote_scan() {
  local req=$1 p r
  while IFS= read -r p; do
    jq -cn --arg path "$p" --arg status "$(path_status "$p")" '{type: "status", path: $path, status: $status}'
  done < <(jq -r '.paths[]' <<<"$req")
  while IFS= read -r r; do
    [[ -d $r ]] || continue
    local list
    if ! list=$(git -C "$r" worktree list --porcelain 2>/dev/null); then
      jq -cn --arg repo "$r" '{type: "error", repo: $repo}'
      continue
    fi
    awk -v repo="$r" '
      /^worktree / { path = substr($0, 10); branch = ""; n++ }
      /^branch / { branch = substr($0, 8); sub("^refs/heads/", "", branch) }
      /^$/ { if (n > 1) print path "\t" branch }
      END { if (n > 1 && path != "") print path "\t" branch }' <<<"$list" | sort -u |
      while IFS=$'\t' read -r p b; do
        jq -cn --arg repo "$r" --arg path "$p" --arg branch "$b" '{type: "wt", repo: $repo, path: $path, branch: $branch}'
      done
  done < <(jq -r '.repos[]' <<<"$req")
  if [[ -s $OUTBOX ]]; then
    cat "$OUTBOX" >>"$OUTBOX.draining"
    : >"$OUTBOX"
  fi
  if [[ -s $OUTBOX.draining ]]; then
    jq -c '{type: "outbox", op: .}' "$OUTBOX.draining"
  fi
}

cmd_ls() {
  local all=0 json=0
  while (($#)); do
    case $1 in
      --all-hosts) all=1; shift ;;
      --json) json=1; shift ;;
      *) die "ls: unknown option $1" ;;
    esac
  done
  local rows facts="" host
  rows=$(registry) || die "ls: registry host $REG_HOST unreachable"
  if ((all)); then
    local hosts
    hosts=$( (
      jq -r '.host' <<<"$rows"
      tr ' ' '\n' <<<"$SCAN_HOSTS"
    ) | awk 'NF && !seen[$0]++')
    for host in $hosts; do
      local req out ops
      req=$(jq -cs --arg h "$host" '[.[] | select(.host == $h)] | {paths: map(.path), repos: (map(.repo) | unique)}' <<<"$rows")
      if ! out=$(on "$host" _scan "$req" 2>/dev/null); then
        facts+=$(jq -cn --arg h "$host" '{type: "unreachable", host: $h}')$'\n'
        continue
      fi
      ops=$(jq -c 'select(.type == "outbox") | .op' <<<"$out")
      if [[ -n $ops ]]; then
        on "$REG_HOST" _apply "$ops" && on "$host" _ack
        rows=$(registry)
        # rescan: the drained rows may name new repos and paths
        req=$(jq -cs --arg h "$host" '[.[] | select(.host == $h)] | {paths: map(.path), repos: (map(.repo) | unique)}' <<<"$rows")
        out=$(on "$host" _scan "$req")
      fi
      facts+=$(jq -c --arg h "$host" 'select(.type != "outbox") | . + {host: $h}' <<<"$out")$'\n'
    done
  else
    while IFS= read -r p; do
      facts+=$(jq -cn --arg h "$HOST" --arg path "$p" --arg status "$(path_status "$p")" \
        '{type: "status", host: $h, path: $path, status: $status}')$'\n'
    done < <(jq -r --arg h "$HOST" 'select(.host == $h) | .path' <<<"$rows")
  fi
  local report
  report=$(jq -cn --slurpfile r <(printf '%s\n' "$rows") --slurpfile f <(printf '%s' "$facts") '
    ($f | map(select(.type == "status")) | map({key: "\(.host)\t\(.path)", value: .status}) | from_entries) as $st
    | ($f | map(select(.type == "unreachable")) | map(.host)) as $down
    | ($r | map(. + {status: ($st["\(.host)\t\(.path)"] //
        (.host as $h | if any($down[]; . == $h) then "unreachable" else "unchecked" end))})
        | map(.status |= if . == "missing" then "STALE" else . end)) as $rows
    | ($r | map("\(.host)\t\(.path)")) as $known
    | ($f | map(select(.type == "wt" and ("\(.host)\t\(.path)" as $k | any($known[]; . == $k) | not)))
        | map({host, path, repo, branch, status: "LEAK"})) as $leaks
    | $rows + $leaks
    + ($f | map(select(.type == "error")) | map({host, repo, path: "(repo \(.repo))", status: "REPO-ERROR"}))
    + ($down | map({host: ., status: "UNREACHABLE"}))')
  if ((json)); then
    jq . <<<"$report"
  else
    jq -r '["STATUS", "HOST", "PATH", "BRANCH", "PURPOSE", "AGENT", "CREATED"],
      (.[] | [.status, .host, (.path // "-"), (.branch // "-"), (.purpose // "-"), (.agent // "-"),
        ((.created // "-") | .[0:10])]) | @tsv' <<<"$report" | column -t -s $'\t'
  fi
}

cmd_install_remote() {
  (($# == 1)) || usage 1
  local host=$1
  # shellcheck disable=SC2016 # expands on the remote host
  "${SSH[@]}" "$host" 'for c in bash git jq flock tar base64 ssh; do command -v $c >/dev/null || echo "missing $c"; done
    mkdir -p ~/.local/bin ~/.config/wt' </dev/null
  # Nix wraps the script with a store shebang and PATH; the remote copy uses its own bash and PATH.
  sed '1s|.*|#!/usr/bin/env bash|; /^export PATH=.*\/nix\/store/d' "$SELF" |
    "${SSH[@]}" "$host" "cat >~/.local/bin/wt.new && chmod +x ~/.local/bin/wt.new && mv ~/.local/bin/wt.new ~/.local/bin/wt && printf '%s\n' $host >~/.config/wt/host"
  echo "wt: installed ~/.local/bin/wt on $host (host name $host)"
}

# Entry point for `on`: arguments arrive base64-encoded.
remote() {
  local args=() a
  for a in "$@"; do args+=("$(printf %s "$a" | base64 -d)"); done
  main "${args[@]}"
}

main() {
  (($#)) || usage 1
  local cmd=$1
  shift
  case $cmd in
    add) cmd_add "$@" ;;
    adopt) cmd_adopt "$@" ;;
    rm) cmd_rm "$@" ;;
    ls) cmd_ls "$@" ;;
    install-remote) cmd_install_remote "$@" ;;
    _remote) remote "$@" ;;
    _apply) apply_local "$1" ;;
    _dump) mkdir -p "$STATE" && touch "$REGISTRY" && cat "$REGISTRY" ;;
    _scan) remote_scan "$1" ;;
    _ack) rm -f "$OUTBOX.draining" ;;
    -h | --help | help) usage ;;
    *) usage 1 ;;
  esac
}

main "$@"
