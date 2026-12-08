# tern-omp-revive: resume omp in Tern blocks where it crashed. A crashed omp leaves the block at
# its shell prompt, having printed
#   [Recovery]
#     Main: omp --resume <session>
# so each live block's screen is checked for that line, and `omp --restore <session>` (resume,
# then go on with what the crashed process was doing) is typed into the same block. Each session
# is revived once (recorded in $XDG_STATE_HOME/tern-omp-revive), as the line stays on screen.
# Usage: tern-omp-revive [--dry-run] [BLOCK...]   (no BLOCK: every block)
dry=
if [[ ${1-} == --dry-run ]]; then
  dry=1
  shift
fi
state="${XDG_STATE_HOME:-$HOME/.local/state}/tern-omp-revive"
mkdir -p "$(dirname "$state")"
touch "$state"

if (($#)); then
  ids=("$@")
else
  mapfile -t ids < <(tern ls --json | jq -r '.sessions[].tabs[].blocks[] | select(.live and .exited == null) | .id')
fi

for id in "${ids[@]}"; do
  # only a block whose shell is back in the foreground: omp running again (resumed by hand, say)
  # can still show an old recovery line, and typing into it would send a prompt
  proc=$(tern process "$id" --json 2>/dev/null) || continue
  jq -e '.foreground == null or .foreground.pid == .child.pid' <<<"$proc" >/dev/null || continue
  # the last recovery line on screen
  screen=$(tern capture "$id" 2>/dev/null) || continue
  session=$(grep -oE 'Main: omp --resume [^[:space:]]+' <<<"$screen" | tail -n 1 | awk '{print $4}' || true)
  [[ -n $session ]] || continue
  grep -qxF "$id $session" "$state" && continue
  if [[ -n $dry ]]; then
    echo "would run in block $id: omp --restore $session"
    continue
  fi
  echo "$id $session" >>"$state"
  tern run "$id" "omp --restore $(printf '%q' "$session")"
done
