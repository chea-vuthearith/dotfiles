#!/usr/bin/env bash
# Deploy `main` to the hosts with `nsw`: the desktop first, then the others, which
# substitute from the desktop's harmonia cache instead of building.
# Wakes the desktop only if it is down and powers it off afterwards only if this script
# woke it from off, i.e. it booted after the wake was sent (a desktop resumed from suspend
# is left on); holds it awake (DMS suspends after 60 min without input, SSH does not
# count) unless the user already turned keep-awake on.
# Not systemd-inhibit (polkit wants interactive auth over SSH) nor `keep-awake toggle`
# (it also mutes the speakers).
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: scripts/deploy.sh [--dry-run] [HOST...]

Runs `nsw` on each HOST in order (default: desktop laptop server).
Run it from the desktop or the server over `ssh -A`, never from the laptop:
the private secrets input needs the forwarded SSH agent.

  --dry-run   print the commands that change something instead of running them
  -h, --help  show this help
EOF
}

dry_run=0
hosts=()
for arg in "$@"; do
  case $arg in
    --dry-run) dry_run=1 ;;
    -h | --help)
      usage
      exit 0
      ;;
    -*)
      usage >&2
      exit 2
      ;;
    *) hosts+=("$arg") ;;
  esac
done
((${#hosts[@]})) || hosts=(desktop laptop server)

self=$(hostname)
if [[ $self == laptop ]]; then
  echo "deploy.sh: never deploy from the laptop; run it on the desktop or server" >&2
  exit 1
fi

# ssh-add exits 2 when no agent is reachable (1 = agent without keys).
rc=0
ssh-add -l >/dev/null 2>&1 || rc=$?
if ((rc == 2)); then
  echo "deploy.sh: no SSH agent; connect with ssh -A so the secrets input can be fetched" >&2
  exit 1
fi

# Mutating commands go through run; --dry-run prints them instead.
run() {
  if ((dry_run)); then
    printf '[dry-run] %s\n' "$*"
  else
    "$@"
  fi
}

# Command on the desktop: local when this is the desktop, else over Tailscale SSH.
desktop() {
  if [[ $self == desktop ]]; then
    bash -c "$1"
  else
    timeout 30 tailscale ssh desktop -- "$1" </dev/null
  fi
}

woke=0
held=0
cleanup() {
  if ((held)); then
    echo "releasing keep-awake on the desktop"
    run desktop 'dms ipc call inhibit disable || true; systemctl --user stop keep-awake.service' || true
  fi
  if ((woke)); then
    echo "powering off the desktop (this script woke it)"
    run desktop 'systemctl poweroff' || true
  fi
}
trap cleanup EXIT

if desktop true >/dev/null 2>&1; then
  echo "desktop is up; not waking it"
else
  echo "desktop is down; waking it"
  woke=1
  wake_at=$(date +%s)
  run wake-desktop
  # A suspended desktop answers like a powered-off one. If it booted after the wake was
  # sent, it was off; an older boot means it resumed from suspend: leave it on and let
  # DMS suspend it again. 120 s of slack covers clock skew between the hosts. An unknown
  # boot time (e.g. --dry-run) keeps woke=1.
  # shellcheck disable=SC2016 # expanded on the desktop
  booted_at=$(desktop 'read -r up _ </proc/uptime; echo $(($(date +%s) - ${up%.*}))' 2>/dev/null || true)
  if [[ $booted_at =~ ^[0-9]+$ ]] && ((booted_at < wake_at - 120)); then
    echo "desktop booted before the wake (was suspended); will leave it on"
    woke=0
  fi
fi

if [[ $(desktop 'systemctl --user is-active keep-awake.service' 2>/dev/null || true) == active ]]; then
  echo "keep-awake already active on the desktop; leaving it alone"
else
  echo "holding the desktop awake"
  held=1
  run desktop 'systemctl --user start keep-awake.service; dms ipc call inhibit enable || true'
fi

for host in "${hosts[@]}"; do
  echo "== nsw on $host"
  if [[ $host == "$self" ]]; then
    run zsh -ic nsw
  else
    run ssh -A -t "$host" zsh -ic nsw
  fi
done
