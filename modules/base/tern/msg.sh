# tern-msg: send another agent (or any Tern pane) a message without touching its prompt draft.
#   tern-msg [HOST:]TO KIND TEXT...   with the header "[tern from:<tab name> pane:<host>:<pane>] KIND TEXT"
#   tern-msg --raw [HOST:]TO TEXT...  the text alone (tern-ship's "continue")
# TO: a block id, a tab name (exact, then case-insensitive) or any BLOCK spec `tern` accepts.
#     A parked block has no tab, so its tab name does not find it: use the id.
# HOST: another machine from ~/.config/tern/hosts; tern-msg --raw runs there over ssh.
# An omp receiver gets it through its inbox socket (ai/omp/extensions/inbox.ts) as a user turn,
# a steer while it works; anything else gets it pasted into the pane and submitted.
usage="usage: tern-msg [HOST:]TO TASK|DONE|FAILED|QUESTION|ANSWER|INFO|STOP TEXT...
       tern-msg --raw [HOST:]TO TEXT..."

die() {
  printf 'tern-msg: %s\n' "$*" >&2
  exit 1
}
# ssh sessions (Tailscale SSH) have no XDG_RUNTIME_DIR; tern and the inbox sockets live there
: "${XDG_RUNTIME_DIR:=/run/user/$(id -u)}"
export XDG_RUNTIME_DIR

raw=0
if [[ ${1:-} == --raw ]]; then
  raw=1
  shift
fi
(($# >= 2 + !raw)) || {
  echo "$usage" >&2
  exit 2
}
to=$1
shift
host=$(hostname)
if [[ $to == *:* ]] && grep -qxF "${to%%:*}" "$HOME/.config/tern/hosts" 2>/dev/null; then
  host=${to%%:*}
  to=${to#*:}
elif [[ $to == "$host":* ]]; then
  to=${to#*:}
fi

if ((raw)); then
  text=$*
else
  kind=$1
  shift
  case $kind in TASK | DONE | FAILED | QUESTION | ANSWER | INFO | STOP) ;; *) die "unknown kind $kind; $usage" ;; esac
  from=-
  if [[ -n ${TERN_PANE:-} ]]; then
    from=$(tern ls --json | jq -r --argjson p "$TERN_PANE" \
      'first(.sessions[].tabs[] | select(any(.blocks[]; .id == $p)) | .name // empty) // "-"')
  fi
  text="[tern from:$from pane:$(hostname):${TERN_PANE:--}] $kind $*"
fi

if [[ $host != "$(hostname)" ]]; then
  ssh -o BatchMode=yes "$host" "tern-msg --raw $(printf '%q' "$to") $(printf '%q' "$text")"
  exit
fi

# The block: an id, a tab name, or whatever spec tern resolves (title, program, @focused).
ls=$(tern ls --json)
block=$(jq -r --arg t "$to" '
  [.sessions[].tabs[]] as $tabs
  | first(
      ($tabs[].blocks[] | select((.id | tostring) == $t) | .id),
      ($tabs[] | select(.name == $t) | (first(.blocks[] | select(.focused)) // .blocks[0]) | .id),
      ($tabs[] | select((.name // "" | ascii_downcase) == ($t | ascii_downcase)) | (first(.blocks[] | select(.focused)) // .blocks[0]) | .id)
    ) // empty' <<<"$ls")
proc=$(tern process "${block:-$to}" --json 2>/dev/null) || die "no pane '$to' on $(hostname) (tern ls shows the tabs and blocks)"
block=$(jq -r .pane <<<"$proc")

if [[ $(jq -r '.foreground.name' <<<"$proc") == omp ]]; then
  sock=$XDG_RUNTIME_DIR/omp-inbox/$(jq -r '.foreground.pid' <<<"$proc").sock
  if [[ -S $sock ]]; then
    # A refused connect means a stale socket (its omp died, or nothing listens): never report "sent".
    printf '%s' "$text" | socat -u - "UNIX-CONNECT:$sock" ||
      die "nothing listens on $sock (stale omp inbox); message NOT delivered to $host:$block"
    echo "sent to $host:$block (inbox)"
    exit 0
  fi
fi
tern send "$block" paste "$text" >/dev/null
tern send "$block" keys enter >/dev/null
echo "sent to $host:$block (typed)"
