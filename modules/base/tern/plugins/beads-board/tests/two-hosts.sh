#!/usr/bin/env bash
# Tests ../link.luau and its half in ../host.luau between two throwaway Tern hosts on this machine, a (the "server") and
# b (the one that is looked at), with the stub `dispatch`. It takes two minutes, never touches the user's Tern and
# removes all it made: bash modules/base/tern/plugins/beads-board/tests/two-hosts.sh
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
root=$HOME/.local/state/board-test
log=$root/said
declare -A port=([a]=18376 [b]=18377)
ip=$(tailscale ip -4)
access=$(systemctl --user cat tern-remote | grep -oP -- '--access \K\S+')
unset "${!TERN_@}"

fail() {
  echo "two hosts: $*" >&2
  [[ ! -f $log ]] || tail -n 20 "$log" >&2
  exit 1
}

# in HOST COMMAND...: with everything Tern writes kept in the folder of that host
in_host() {
  local dir=$root/$1
  shift
  env TERN_CONFIG_DIR="$dir" TERN_DAEMON_SOCKET="$dir/d.sock" XDG_STATE_HOME="$dir/xdg" XDG_CACHE_HOME="$dir/xdg" \
    XDG_DATA_HOME="$dir/xdg" PATH="$root/bin:$PATH" BOARD_TEST_LOG="$log" BOARD_TEST_A="$ip:${port[a]}" \
    BOARD_TEST_B="$ip:${port[b]}" "$@"
}

# pids [HOST]: of all that was started in the test folder
pids() {
  local environ
  for environ in /proc/[0-9]*/environ; do
    if grep -qzE "^TERN_CONFIG_DIR=$root/${1:-.*}$" "$environ" 2>/dev/null; then basename "$(dirname "$environ")"; fi
  done
}

stop() {
  local signal found
  for signal in TERM KILL; do
    for _ in {1..25}; do
      mapfile -t found < <(pids "$@")
      ((${#found[@]})) || return 0
      kill -s "$signal" "${found[@]}" 2>/dev/null || true
      sleep 0.2
    done
  done
  return 1
}

clean_up() {
  if [[ -S $root/ctl.sock ]]; then timeout 10 tern ctl --control "$root/ctl.sock" quit >/dev/null 2>&1 || true; fi
  stop || { echo "two hosts: still running: $(pids | xargs)" >&2; return 1; }
  rm -rf "$root"
  [[ ! -e $root ]] || { echo "two hosts: $root is still there" >&2; return 1; }
  [[ -z $(ss -Huln "sport = :${port[a]} or sport = :${port[b]}") ]] || { echo "two hosts: a port is still taken" >&2; return 1; }
  [[ $(systemctl --user is-active tern-remote) == active ]] || { echo "two hosts: tern-remote is not active" >&2; return 1; }
}
trap 'clean_up || exit 1' EXIT
trap 'exit 130' INT TERM

serve() {
  in_host "$1" setsid tern remote serve --user --listen "[::]:${port[$1]}" --state-dir "$root/$1/state" --relay none \
    --no-stun --no-portmap --access "$access" >>"$root/$1/log" 2>&1 </dev/null &
}

press() { tern ctl --control "$root/ctl.sock" plugins run "plugin.beads-board.$1" >/dev/null; }

# said SECONDS TEXT: waits for a line that is new since the last call and has TEXT
from=0
said() {
  local until=$((SECONDS + $1)) line
  while ((SECONDS <= until)); do
    if line=$(tail -n "+$((from + 1))" "$log" 2>/dev/null | grep -nF -m 1 -- "$2"); then
      from=$((from + ${line%%:*}))
      return 0
    fi
    sleep 0.1
  done
  fail "nothing said '$2' within $1 seconds"
}

children() { pids a | xargs -rI{} sh -c 'tr "\0" " " </proc/{}/cmdline 2>/dev/null; echo' | grep -c "/dispatch $1" || true; }

clean_up
mkdir -p "$root/bin" "$root/window"
cat >"$root/bin/ssh" <<END
#!/bin/sh
echo "\$*" >>"$root/ssh.log"
exit 255
END
chmod +x "$root/bin/ssh"
for dir in "$root/a/plugins/beads-board" "$root/b/plugins/beads-board" "$root/plugin"; do
  mkdir -p "$dir"
  cp "$here"/../{*.luau,*.css,plugin.toml} "$here/stub/beads-board/dispatch" "$dir"
  cat >"$dir/dispatch.luau" <<END
return { host = "$ip:${port[a]}", dispatch = tern.plugin.dir .. "/dispatch", plan = {}, pair = {}, answer_ms = 3000 }
END
done
cp "$here/two-hosts.luau" "$root/plugin/window.luau"
for dir in a b window; do echo '{"auto_update":false}' >"$root/$dir/settings.json"; done

serve a
serve b
in_host window setsid tern serve --control "$root/ctl.sock" --out "$root/out" >"$root/window/log" 2>&1 </dev/null &
for _ in {1..100}; do [[ ! -S $root/ctl.sock ]] || break; sleep 0.1; done
tern ctl --control "$root/ctl.sock" plugins load "$root/plugin" >/dev/null

press add-b
sleep 2
press trust-b
said 15 "b added"

press watch
said 15 "lost Open Switch host and trust the server first"
press trust-a
said 15 "board "
press shown
said 5 "shown $ip:${port[b]}"

press bad
said 5 'run bad [1,"","the stub does not know'
press good
said 5 'run good [0,"at most 7 workers\n",""]'
from=0
said 5 "limit 7"

press follow
said 10 "follow head new=true"
said 5 "follow worker: "
press comment
said 5 "follow worker: I read it: hello from b"
press watch
said 5 "limit 7"
[[ $(children watch) == 1 ]] || fail "$(children watch) times dispatch watch for two watchers"

stop a || fail "a did not stop"
said 15 "lost "
serve a
said 40 "board "

press stop
said 5 "stopped"
sleep 65
[[ $(children watch) == 0 && $(children follow) == 0 ]] || fail "dispatch still runs a minute after nobody asked"
[[ ! -e $root/ssh.log ]] || fail "ssh was started: $(cat "$root/ssh.log")"

cp "$log" "${TWO_HOSTS_LOG:-/dev/null}"
trap - EXIT
clean_up
echo "two hosts: ok"
