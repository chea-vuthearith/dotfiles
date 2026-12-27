# Tests `plan` with stubs for omp, tern and ssh: bash modules/base/beads/plan-test.sh
set -euo pipefail
if [[ -z ${THROWAWAY-} ]]; then exec "$(dirname "$0")/throwaway.sh" bash "$0"; fi
here=$(cd "$(dirname "$0")" && pwd)

fail() {
  echo "plan-test: $*" >&2
  exit 1
}
is() { [[ $2 == "$3" ]] || fail "$1: expected '$3', got '$2'"; }

bin=$THROWAWAY/bin
stub() {
  { echo "#!$BASH" && cat; } >"$bin/$1"
  chmod +x "$bin/$1"
}
stub plan < <(echo "set -euo pipefail" && cat "$here/project.sh" "$here/plan.sh")
stub dispatch <<<"exec python3 -B '$here/../dispatcher/dispatcher.py' \"\$@\""
stub omp <<<"pwd >'$THROWAWAY/omp.pwd'; printf '%s\0' \"\$@\" >'$THROWAWAY/omp.args'"
# omp runs in pane 7, a shell in pane 8, and there is no other
stub tern <<'END'
case $2 in
  7) echo '{"foreground":{"name":"omp"}}' ;;
  8) echo '{"foreground":{"name":"zsh"}}' ;;
  *) exit 1 ;;
esac
END
stub ssh <<END
echo "\$*" >>"$THROWAWAY/ssh.log"
while [[ \$1 == -* ]]; do if [[ \$1 == -o ]]; then shift; fi; shift; done
shift
DISPATCHER_HOST=$DISPATCHER_HOST exec sh -c "\$*"
END

host=$(uname -n)
# started TEXT FOLDER [PROFILE]: omp got exactly this, there; without PROFILE no --profile
started() {
  [[ -e $THROWAWAY/omp.args ]] || fail "omp did not start for: $1"
  local args options="${3:+--profile $3 }--model @plan"
  mapfile -d '' args <"$THROWAWAY/omp.args"
  is "number of arguments" "${#args[@]}" $((${3:+2} + 3))
  is "options" "${args[*]:0:${#args[@]}-1}" "$options"
  is "prompt" "${args[-1]}" "/skill:planner $1"
  is "folder" "$(<"$THROWAWAY/omp.pwd")" "$2"
  rm "$THROWAWAY/omp.args" "$THROWAWAY/omp.pwd"
}
# refused WORDS ARGS...: plan says WORDS and omp does not start
refused() {
  local words=$1 said
  shift
  if said=$(plan "$@" 2>&1); then fail "plan $* was not refused"; fi
  [[ $said == *"$words"* ]] || fail "plan $* said: $said"
  [[ ! -e $THROWAWAY/omp.args ]] || fail "omp started for the refused plan $*"
}
field() { bd @repo show "$1" --json | jq -r ".[0]$2 // empty"; }

mkdir "$HOME/other"
git init -q "$HOME/repo"
git init -q "$HOME/repo2"
cd "$HOME/repo"
export TERN_PANE=9

text="don't \"stop\" at *.nix? \$(touch $HOME/bad) \`x\` \\n --model"
plan "$text"
started "$text" "$HOME/repo"
[[ ! -e $HOME/bad ]] || fail "the text was run"
plan several words 'and *' why?
started "several words and * why?" "$HOME/repo"
plan
started "Ask me what to plan." "$HOME/repo"
cd "$HOME/other"
plan some idea
started $'some idea\n\nThis is not in a repo: plan in the list personal (bd @personal).' "$HOME/other"
cd "$HOME/repo"

todo=$(bd create "his title" -d "his \"words\" *?" -s todo --silent)
plan "$todo" 2>/dev/null
started "Take up the card $todo (bd @repo show $todo). It was in Todo." "$HOME/repo" default
is "todo card" "$(field "$todo" .status) $(field "$todo" .issue_type) $(field "$todo" .metadata.planner_pane)" "planning epic $host:9"
is "his words" "$(field "$todo" .title): $(field "$todo" .description)" "his title: his \"words\" *?"

# an open planner is named, a closed one and the own pane are not in the way
bd update "$todo" --set-metadata "planner_pane=$host:7" >/dev/null
refused "$host:7" "$todo"
is "pane of the open planner" "$(field "$todo" .metadata.planner_pane)" "$host:7"
TERN_PANE=7 plan "$todo"
started "Take up the card $todo (bd @repo show $todo). It was in Planning." "$HOME/repo" default
for closed in 8 404; do
  bd update "$todo" --set-metadata "planner_pane=$host:$closed" >/dev/null
  plan "$todo"
  started "Take up the card $todo (bd @repo show $todo). It was in Planning." "$HOME/repo" default
  is "pane after $closed" "$(field "$todo" .metadata.planner_pane)" "$host:9"
done
bd update "$todo" --set-metadata "planner_pane=laptop:7" >/dev/null
refused "laptop:7" "$todo"
TERN_PANE='' refused "laptop:7" "$todo"
bd update "$todo" --unset-metadata planner_pane >/dev/null
TERN_PANE='' plan "$todo"
started "Take up the card $todo (bd @repo show $todo). It was in Planning." "$HOME/repo" default
is "pane outside Tern" "$(field "$todo" .metadata.planner_pane)" ""

# changes to a card in review, and his go after them: same branch
review=$(bd create "built" -t epic -s in_review --metadata '{"finish":"review","go":"review","branch":"feat/x","worktree":"/w","pr":"5"}' --silent)
task=$(bd create "first" --parent "$review" --silent)
bd close "$task" --reason done >/dev/null
plan "$review" 2>/dev/null
started "Take up the card $review (bd @repo show $review). It was in In review." "$HOME/repo" default
is "card from review" "$(field "$review" .status) $(field "$review" .metadata.from)" "planning in_review"
[[ $(field "$review" .notes) == "Changes planned, "* ]] || fail "no note on the card from review"
dispatch undo "$review" >/dev/null 2>&1 || true
is "after undo" "$(field "$review" .status)" in_review
plan "$review" 2>/dev/null
started "Take up the card $review (bd @repo show $review). It was in In review." "$HOME/repo" default
change=$(bd create "change" --parent "$review" -s planned --silent)
bd update "$review" -s planned >/dev/null
dispatch go "$review" review >/dev/null 2>&1 || true
is "after go" "$(field "$review" .status) $(field "$change" .status) $(field "$review" .metadata.branch) $(field "$review" .metadata.pr)" "open open feat/x 5"

refused "in Open" "$review"
refused "part of the card" "$change"
refused "there is no repo-zzz" repo-zzz
refused "no list for" nothing-abc

# the card's project counts, not the folder
cd "$HOME/repo2"
plan "$todo"
started "Take up the card $todo (bd @repo show $todo). It was in Planning." "$HOME/repo" default
own=$(bd @personal create "own idea" -s todo --silent)
plan "$own" 2>/dev/null
started "Take up the card $own (bd @personal show $own). It was in Todo." "$HOME" default

# the card's own profile, else its project's; not the environment's
cd "$HOME/repo"
profiled=$(bd create "profiled" -t epic -s todo --silent)
bd update "$profiled" --set-metadata profile=personal >/dev/null
plan "$profiled" 2>/dev/null
started "Take up the card $profiled (bd @repo show $profiled). It was in Todo." "$HOME/repo" personal
bd update "$profiled" --unset-metadata profile >/dev/null
OMP_PROFILE=personal plan "$profiled"
started "Take up the card $profiled (bd @repo show $profiled). It was in Planning." "$HOME/repo" default
PI_PROFILE=personal plan "$profiled"
started "Take up the card $profiled (bd @repo show $profiled). It was in Planning." "$HOME/repo" default
OMP_PROFILE=personal plan "$own"
started "Take up the card $own (bd @personal show $own). It was in Planning." "$HOME" default

# from another host, without and with a checkout there
far=$(bd @repo create "far" -s todo --silent)
export DISPATCHER_HOST=elsewhere
mv "$HOME/repo" "$HOME/moved"
refused "has no checkout of" "$far"
mv "$HOME/moved" "$HOME/repo"
is "card without a checkout" "$(field "$far" .status)" todo
plan "$far" 2>/dev/null
started "Take up the card $far (bd @repo show $far). It was in Todo." "$HOME/repo" default
is "card from another host" "$(field "$far" .status) $(field "$far" .metadata.planner_pane)" "planning $host:9"

# the server's profile, not the old one in this host's copy
mkdir -p "$XDG_STATE_HOME/omp-profile"
bd lists >"$XDG_STATE_HOME/omp-profile/lists"
echo '{"profile": "personal"}' >"$XDG_DATA_HOME/beads/lists/repo/settings.json"
plan "$far"
started "Take up the card $far (bd @repo show $far). It was in Planning." "$HOME/repo" personal
plan some idea
started "some idea" "$HOME/repo"
echo ok
