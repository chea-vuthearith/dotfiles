# tern-omp-revive: resume omp in Tern blocks whose omp crashed back to the shell prompt.
# Types `omp --restore <newest transcript for the block's cwd>` (else `omp --continue`) into
# each BLOCK with `tern run`. Which blocks crashed is the caller's call: crash detection is
# still open (a crash leaves the block live at its prompt, not "exited").
# Usage: tern-omp-revive [--dry-run] BLOCK...
dry=
if [[ ${1-} == --dry-run ]]; then
  dry=1
  shift
fi
(($#)) || {
  echo "usage: tern-omp-revive [--dry-run] BLOCK..." >&2
  exit 2
}

blocks=$(tern ls --json | jq -c '[.sessions[].tabs[].blocks[]]')
for id in "$@"; do
  cwd=$(jq -r --arg id "$id" '.[] | select((.id | tostring) == $id) | .cwd' <<<"$blocks")
  if [[ -z $cwd ]]; then
    echo "no block $id" >&2
    continue
  fi
  rel=${cwd#"$HOME"}
  dir="$HOME/.omp/agent/sessions/${rel//\//-}"
  # newest transcript (names start with an ISO timestamp)
  newest=$(find "$dir" -maxdepth 1 -name '*.jsonl' 2>/dev/null | sort | tail -n 1 || true)
  if [[ -n $newest ]]; then cmd=(omp --restore "$newest"); else cmd=(omp --continue); fi
  if [[ -n $dry ]]; then
    echo "would run in block $id ($cwd): ${cmd[*]}"
  else
    # the block's shell is already in $cwd; run types the command line there
    tern run "$id" "$(printf '%q ' "${cmd[@]}")"
  fi
done
