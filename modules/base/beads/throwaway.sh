#!/usr/bin/env bash
# Runs a test with a throwaway HOME, an own Beads server and this checkout's `bd`, and removes all of it after.
#   ./throwaway.sh COMMAND...
# `gh` and `telegram-send` are stubs that write their arguments to $THROWAWAY/<name>.log, `omp` one without any account and
# `omp-stack` one of a repo without stacks;
# a test may replace them in $THROWAWAY/bin.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
paths=$(nix build --inputs-from "$here/../../.." --no-link --print-out-paths nixpkgs#beads nixpkgs#dolt)
while read -r path; do
  tools=${tools:+$tools:}$path/bin
done <<<"$paths"

THROWAWAY=$(mktemp -d /tmp/beads-throwaway.XXXXXX)
export THROWAWAY
server=
cleanup() {
  if [[ -n $server ]]; then
    kill "$server" 2>/dev/null || true
    wait "$server" 2>/dev/null || true
  fi
  rm -rf "$THROWAWAY"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

port=$((20000 + RANDOM % 10000))
while (: <"/dev/tcp/127.0.0.1/$port") 2>/dev/null; do port=$((port + 1)); done

unset "${!BEADS_@}" "${!BD_@}" "${!DISPATCHER@}" "${!GIT_@}" NOTIFY_SOCKET
export HOME=$THROWAWAY/home BEADS_DOLT_SERVER_PORT=$port
export XDG_DATA_HOME=$HOME/.local/share XDG_CONFIG_HOME=$HOME/.config XDG_STATE_HOME=$HOME/.local/state XDG_CACHE_HOME=$HOME/.cache
export DISPATCHER_STATE=$THROWAWAY/state DISPATCHER_RUNTIME=$THROWAWAY/run DISPATCHER_UNIT=beads-throwaway.service
export DISPATCHER_HOST DISPATCHER_PROFILES="default personal"
# the dispatcher restarts its unit above this, and it measures the session the test runs in
export DISPATCHER_MAX_SESSION_MB=1000000
DISPATCHER_HOST=$(uname -n)
export GIT_AUTHOR_NAME=test GIT_AUTHOR_EMAIL=test@localhost GIT_COMMITTER_NAME=test GIT_COMMITTER_EMAIL=test@localhost
mkdir -p "$HOME" "$THROWAWAY/bin" "$DISPATCHER_STATE" "$DISPATCHER_RUNTIME"

fill() { sed "s|@server@|$DISPATCHER_HOST|g; s|@port@|$port|g" "$@"; }
{
  echo "#!$BASH"
  echo "set -euo pipefail"
  echo "PATH=$tools:\$PATH"
  fill "$here/project.sh" "$here/bd.sh"
} >"$THROWAWAY/bin/bd"
for stub in gh telegram-send; do
  printf '#!%s\necho "$*" >>"%s/%s.log"\n' "$BASH" "$THROWAWAY" "$stub" >"$THROWAWAY/bin/$stub"
done
printf '#!%s\ncase " $* " in *" usage -j "*) echo %s ;; esac\n' "$BASH" "'{\"reports\":[]}'" >"$THROWAWAY/bin/omp"
printf '#!%s\ncase $2 in keep | stacked) echo false ;; esac\n' "$BASH" >"$THROWAWAY/bin/omp-stack"
chmod +x "$THROWAWAY"/bin/*

# without it a dolt child outlives the server and writes to the removed HOME
export DOLT_DISABLE_EVENT_FLUSH=1
fill "$here/server.sh" >"$THROWAWAY/server.sh"
PATH=$tools:$PATH bash -euo pipefail "$THROWAWAY/server.sh" >"$THROWAWAY/server.log" 2>&1 &
server=$!
for ((try = 0; try < 600; try++)); do
  if (: <"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then break; fi
  if ! kill -0 "$server" 2>/dev/null || ((try == 599)); then
    echo "throwaway.sh: the Beads server did not start:" >&2
    cat "$THROWAWAY/server.log" >&2
    exit 1
  fi
  sleep 0.1
done

PATH=$THROWAWAY/bin:$PATH "$@"
