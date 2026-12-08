# tern-omp-revive: restart omp blocks that crashed. A block whose program exits 0 closes by
# itself, so an exited block still listed is a crash. Each one is replaced by a block beside it
# (same tab, same cwd) running `omp --restore <newest transcript>`, else `omp --continue`.
# Usage: tern-omp-revive [--dry-run]
dry=
[[ ${1-} == --dry-run ]] && dry=1

tern ls --json | jq -c '.sessions[].tabs[].blocks[]
  | select(.exited != null and .exited != 0)
  | select(((.command // "") + " " + ((.args // []) | join(" "))) | test("(^|[ /])omp( |$)"))
  | {id, cwd}' |
  while read -r block; do
    id=$(jq -r .id <<<"$block")
    cwd=$(jq -r .cwd <<<"$block")
    rel=${cwd#"$HOME"}
    dir="$HOME/.omp/agent/sessions/${rel//\//-}"
    # newest transcript (names start with an ISO timestamp)
    newest=$(find "$dir" -maxdepth 1 -name '*.jsonl' 2>/dev/null | sort | tail -n 1 || true)
    if [[ -n $newest ]]; then cmd=(omp --restore "$newest"); else cmd=(omp --continue); fi
    if [[ -n $dry ]]; then
      echo "would restart block $id in $cwd: ${cmd[*]}"
      continue
    fi
    # the daemon resolves omp on its own PATH; the new block's command stays `omp ...`, so a
    # second crash is caught too
    tern split "$id" right --cwd "$cwd" -- "${cmd[@]}" &&
      tern close "$id"
  done
