#!/usr/bin/env bash
# Tests ../link.luau, its half in ../host.luau and the programs the popup opens (Space i, o and w) between two throwaway
# Tern hosts on this machine, a (the "server") and b (the one that is looked at), with the stub `dispatch` and the real
# omp. It takes three minutes, never touches the user's Tern and removes all it made. With DIR it leaves its shots there:
# bash modules/base/tern/plugins/beads-board/tests/two-hosts.sh [DIR]
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
root=$HOME/.local/state/board-test
shots=${1:-$root/out}
log=$root/said
data=$root/a/plugin/data/board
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

# A word with spaces needs double quotes inside its own.
ctl() { tern ctl --control "$root/ctl.sock" "$@" >/dev/null || fail "tern ctl $*"; }
press() { ctl plugins run "plugin.beads-board.$1"; }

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

open_window() {
  rm -f "$log" "$root/ctl.sock"
  from=0
  in_host window setsid tern serve --control "$root/ctl.sock" --out "$shots" >>"$root/window/log" 2>&1 </dev/null &
  for _ in {1..600}; do [[ ! -S $root/ctl.sock ]] || break; sleep 0.1; done
  ctl plugins load "$root/plugin"
}

on() { press shown; said 5 "shown $ip:${port[$1]}"; }

# on_card TITLE: opens the popup and selects the card
on_card() {
  press open
  ctl expect-node '".veil.back .card.sel"'
  ctl wait 300
  ctl key /
  ctl expect-node ".tn-pk"
  ctl type "\"$1\""
  ctl key Enter
  ctl expect-node "\".veil.back .card.sel[aria-label='$1']\""
  ctl wait 300
}

action() {
  ctl key Space
  ctl expect-node ".menu-row"
  ctl key "$1"
}

# shows TEXT: also what `ctl expect` does not see, as it only reads terminals
shows() {
  for _ in {1..100}; do
    if tern ctl --control "$root/ctl.sock" boxes | grep -F -- "$1" >/dev/null; then return 0; fi
    sleep 0.1
  done
  fail "nothing shows '$1'"
}

# back_on_b TITLE TEXT: the popup is open on that card and shows TEXT, over the pane of b
back_on_b() {
  ctl expect-node "\".veil.back .card.sel[aria-label='$1']\""
  on b
  ctl expect '"I am on b"'
  shows "$2"
}

in_list() {
  press to-list
  ctl expect-node '".beside .keys:focus"'
}

# beside TITLE CLASSES: the list beside the program shows that card with these classes
beside() { ctl expect-node "\".beside .card$2[aria-label='$1']\""; }

noted() { grep -c "\"$1\"" "$data/do" || true; }

children() { pids a | xargs -rI{} sh -c 'tr "\0" " " </proc/{}/cmdline 2>/dev/null; echo' | grep -c "/dispatch $1" || true; }

clean_up
mkdir -p "$root/bin" "$root/stub" "$root/home" "$root/window" "$data"
cp "$here/stub/beads-board/dispatch" "$root/stub"
cat >"$root/bin/ssh" <<END
#!/bin/sh
echo "\$*" >>"$root/ssh.log"
exit 255
END
# a pane gets none of the variables of its host
cat >"$root/bin/dispatch" <<END
#!/bin/sh
TERN_CONFIG_DIR="$root/a" BOARD_TEST_DATA="$data" exec "$root/stub/dispatch" "\$@"
END
# the real omp for one card, without the user's settings, sessions and logins
cat >"$root/bin/plan" <<END
#!/bin/sh
if [ "\$1" != dot-1 ]; then exec "$root/bin/dispatch" plan "\$1"; fi
"$root/bin/dispatch" note "\$1" planner_pane "\$(uname -n):\$TERN_PANE" </dev/null
cd "$root/home" && exec env HOME="$root/home" OMP_PROFILE= omp --offline --no-session
END
chmod +x "$root/bin"/*
mkdir -p "$root/home/.omp/agent"
echo "setupVersion: 3" >"$root/home/.omp/agent/config.yml"
for dir in "$root/a/plugins/beads-board" "$root/b/plugins/beads-board" "$root/plugin"; do
  mkdir -p "$dir"
  cp "$here"/../{*.luau,*.css,plugin.toml} "$dir"
  cat >"$dir/dispatch.luau" <<END
local dispatch = "$root/bin/dispatch"
return { host = "$ip:${port[a]}", dispatch = dispatch, plan = { "$root/bin/plan" }, pair = { dispatch, "pair" }, answer_ms = 3000, slow_ms = 600000 }
END
done
mv "$root/plugin/window.luau" "$root/plugin/popup.luau"
cp "$here/two-hosts.luau" "$root/plugin/window.luau"
for dir in a b window; do echo '{"auto_update":false}' >"$root/$dir/settings.json"; done

serve a
serve b
open_window
press add-b
sleep 2
press trust-b
said 15 "b added"

press watch
said 15 "lost Open Switch host and trust the server first"
press trust-a
said 15 "board "

# only the panes of the first window that a host sees have small ids
ctl quit
stop window || fail "the first window did not end"
open_window
press add-b
said 15 "b added"
press watch
said 15 "board "
on b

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

card="Let users pin a dashboard"
ctl size 1500 900
ctl type '" echo I am on b"' # with a space, as the shell has the user's history
ctl key Enter
ctl expect '"I am on b"'
on_card "$card"
action i
ctl expect '"Asked twice this month."'
on a
ctl wait 500
ctl type '"ccWritten in nvim"'
ctl key Escape
ctl type '":wq"'
ctl key Enter
back_on_b "$card" "Written in nvim"

ctl wait 300
action i
ctl expect '"Written in nvim"'
on a
ctl wait 500
ctl type oSecond
ctl key Escape
ctl click 541 58 # the start of the first line
ctl type '"iClicked, "'
ctl expect '"Clicked, Written in nvim"'
ctl shot nvim
ctl key Escape
ctl type '":q!"'
ctl key Enter
back_on_b "$card" "Written in nvim"
[[ $(noted desc) == 1 ]] || fail "a text that did not change was saved"

ctl wait 300
action i
on a
ctl expect '"Written in nvim"'
ctl wait 500
ctl type '"ccThis will fail"'
ctl key Escape
ctl type '":wq"'
ctl key Enter
ctl expect '"nothing is saved; the list is locked"'
ctl expect '"Enter closes this pane."'
on a
ctl key Enter
back_on_b "$card" "Written in nvim"

ctl wait 300
action o
ctl expect '"This is the plan of shop-2"'
on a
press to-b
on b
on_card "$card"
action o
ctl expect '"This is the plan of shop-2"'
on a
[[ $(noted planner_pane) == 1 ]] || fail "a second planner was started"

other="Clean up old build results every week"
echo '"takes"' >>"$data/do"
beside "$card" .sel.here
beside "$other" .here
in_list
for _ in j j j; do ctl key "$_"; done
beside "$other" .sel.here
ctl key Enter
ctl wait 300
ctl type '"typed after Enter"'
ctl expect '"typed after Enter"'
press to-b
on b
on_card "$other"
action o
ctl expect '"typed after Enter"'
on a
[[ $(noted planner_pane) == 1 ]] || fail "a second planner was started"
ctl key Enter
back_on_b "$card" "Let users pin a dashboard"

ctl wait 300
ctl size 740 900 # about 90 columns
action i
ctl expect '"Written in nvim"'
sleep 2
ctl expect-node '"body:not(:has(.beside))"'
ctl shot narrow
ctl type '":q"'
ctl key Enter
back_on_b "$card" "Let users pin a dashboard"
ctl size 1500 900
ctl key Escape

planned="Show battery of my headphones in the bar"
on_card "$planned"
action o
beside "$planned" .sel.here
on a
sleep 5
ctl type '"jk in omp"'
shows "jk in omp"
pane=$(in_host a tern inspect --json | jq '.panes[] | select(.args | tostring | contains("bin/plan")) | .pane')
((pane > 2 ** 32)) || fail "the pane $pane has a small id"
[[ $(in_host a tern process "$pane" --json | jq -r .foreground.name) == omp ]] || fail "omp is not in the foreground of its pane"
ctl shot omp
in_list
ctl key j
beside "$planned" .here
beside "Renew the domain" .sel
ctl shot omp-list
ctl key k
beside "$planned" .sel.here
ctl key Enter
ctl wait 300
ctl type '" and more"'
shows "jk in omp and more"
for _ in {1..18}; do ctl key Backspace; done
ctl type /exit
shows "Exit the application"
ctl key Enter
back_on_b "$planned" "Saw this on"
ctl key Escape

press to-b
on b
on_card "Quiet start after a reboot"
action w
ctl expect '"This is the pair of dot-4"'
on a
press to-b
on b
on_card "Quiet start after a reboot"
action w
ctl expect '"This is the pair of dot-4"'
on a
[[ $(noted pair_pane) == 1 ]] || fail "a second session was started"
ctl key Enter
back_on_b "Quiet start after a reboot" "Quiet start after a reboot"
ctl key Escape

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
