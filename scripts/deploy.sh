#!/usr/bin/env bash
# Deploy `main` to the hosts: the desktop first, then the others, which substitute from the
# desktop's harmonia cache instead of building. Each host runs `deploy-main`
# (modules/base/deploy), which needs no password and no SSH agent.
# Without the desktop among the hosts it is left alone and each host builds for itself.
# Wakes the desktop only if it is down and powers it off afterwards only if this script
# woke it from off, i.e. it booted after the wake was sent (a desktop resumed from suspend
# is left on); holds it awake (DMS suspends after 60 min without input, SSH does not
# count) unless the user already turned keep-awake on.
# Not `keep-awake toggle`: it also mutes the speakers.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: scripts/deploy.sh [--dry-run] [--report FILE] [HOST...]

Deploys GitHub's main on each HOST (default: desktop laptop server), the desktop first, and reports
each one as done, half done (system deployed, ~/dotfiles not moved), unreachable, failed or
skipped (the desktop did not deploy, so the others would have to build everything).
Run it from the desktop or the server, never from the laptop.

Exit status: 0 all done, 1 any failed or skipped, 3 otherwise.

Only the desktop is ever woken, and only when it is one of the hosts.

  --dry-run      print the commands that change something instead of running them
  --report FILE  also append "HOST: RESULT" to FILE as soon as each host has its result
  -h, --help     show this help
EOF
}

dry_run=0
report_file=/dev/null
with_desktop=0
hosts=()
while (($#)); do
  case $1 in
    --dry-run) dry_run=1 ;;
    --report)
      report_file=${2:?--report needs a file}
      shift
      ;;
    -h | --help)
      usage
      exit 0
      ;;
    -*)
      usage >&2
      exit 2
      ;;
    desktop) with_desktop=1 ;;
    *) hosts+=("$1") ;;
  esac
  shift
done
if ((!with_desktop && !${#hosts[@]})); then
  with_desktop=1
  hosts=(laptop server)
fi
if ((with_desktop)); then hosts=(desktop "${hosts[@]}"); fi

self=$(hostname)
if [[ $self == laptop ]]; then
  echo "deploy.sh: never deploy from the laptop; run it on the desktop or server" >&2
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
skip=0
output=$(mktemp)
cleanup() {
  rm -f "$output"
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

if ((!with_desktop)); then
  : # neither woken nor held awake
elif desktop true >/dev/null 2>&1; then
  echo "desktop is up; not waking it"
else
  echo "desktop is down; waking it"
  woke=1
  wake_at=$(date +%s)
  run wake-desktop || skip=1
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

if ((!with_desktop)); then
  :
elif ((skip)); then
  echo "deploy.sh: the desktop did not wake up" >&2
elif [[ $(desktop 'systemctl --user is-active keep-awake.service' 2>/dev/null || true) == active ]]; then
  echo "keep-awake already active on the desktop; leaving it alone"
else
  echo "holding the desktop awake"
  held=1
  run desktop 'systemctl --user start keep-awake.service; dms ipc call inhibit enable || true'
fi

# Keepalives: a host that falls asleep mid-deploy must not hang this script.
ssh=(ssh -a -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=15 -o ServerAliveCountMax=8)

# Sets `result` for one host.
deploy_host() {
  local host=$1 rc=0 reason
  if [[ $host == "$self" ]]; then
    run deploy-main 2>&1 | tee "$output" || rc=${PIPESTATUS[0]}
  elif run "${ssh[@]}" "$host" true </dev/null; then
    run "${ssh[@]}" "$host" deploy-main </dev/null 2>&1 | tee "$output" || rc=${PIPESTATUS[0]}
  else
    result="unreachable; deploy it later with: scripts/deploy.sh $host"
    return
  fi
  # deploy-main ends with its reason
  reason=$(tail -n 1 "$output")
  reason=${reason#deploy-main: }
  case $rc in
    0) result="done" ;;
    3) result="half done; the system is deployed, but ${reason#half done; }" ;;
    255)
      result="failed; connection lost, the deploy may still be running there"
      # Powering it off now could cut off a running switch.
      if [[ $host == desktop ]]; then woke=0; fi
      ;;
    *) result="failed; ${reason#failed; }" ;;
  esac
  ((!dry_run)) || result="dry run"
}

report=()
status=0
for host in "${hosts[@]}"; do
  if ((skip)) && [[ $host != desktop ]]; then
    result="skipped; the desktop did not deploy"
  else
    echo "== deploying $host"
    deploy_host "$host"
  fi
  report+=("$host: $result")
  echo "$host: $result" >>"$report_file"
  case $result in
    done | "dry run") ;;
    failed* | skipped*) status=1 ;;
    *) ((status)) || status=3 ;;
  esac
  if [[ $host == desktop && $result == @(failed|unreachable)* ]]; then skip=1; fi
done

echo "== result"
printf '%s\n' "${report[@]}"
exit "$status"
