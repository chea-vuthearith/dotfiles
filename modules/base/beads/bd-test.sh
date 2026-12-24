# Tests the statuses of a new list: bash modules/base/beads/bd-test.sh
set -euo pipefail
if [[ -z ${THROWAWAY-} ]]; then exec "$(dirname "$0")/throwaway.sh" bash "$0"; fi

fail() {
  echo "bd-test: $*" >&2
  exit 1
}

git init -q "$HOME/repo"
cd "$HOME/repo"

ready=$(bd create "ready" --silent)
for status in todo mine in_review planning planned dropped; do
  id=$(bd create "created $status" -s "$status" --silent)
  [[ $(bd show "$id" --json | jq -r '.[0].status') == "$status" ]] || fail "create -s $status gave another status"
  id=$(bd create "set to $status" --silent)
  bd update "$id" -s "$status" >/dev/null
  [[ $(bd show "$id" --json | jq -r '.[0].status') == "$status" ]] || fail "update -s $status gave another status"
  after=$(bd create "after $status" --deps "$id" --silent)
  offered=$(bd ready --json --limit 0 | jq -r '.[].id')
  [[ $offered == "$ready" ]] || fail "with a task in $status, bd ready offers: $offered"
  bd close "$id" --force --reason test >/dev/null
  bd ready --json --limit 0 | jq -e --arg id "$after" 'any(.id == $id)' >/dev/null || fail "closing a task in $status does not free what waited"
  bd close "$after" --reason test >/dev/null
done
echo ok
