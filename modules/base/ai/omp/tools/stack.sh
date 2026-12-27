# omp-stack: wraps `gh stack` for omp's `stack` tool (tools/stack.ts) and for the dispatcher (../../../dispatcher/dispatcher.py).
# Usage: omp-stack <dir> <command> [args]
#   view [pr]              stack containing pr (default: the PR of dir's branch) as JSON
#   link pr...             gh stack link, then check the stack's order matches (bottom to top)
#   plan                   rebase/sync plan for dir's branch's stack: which branches get force-pushed
#   rebase | sync          gh stack rebase + push / gh stack sync, for dir's branch's stack
#   merge-plan pr          open PRs that `merge pr` would merge
#   merge pr               gh stack merge pr --yes (pr and every open PR below it)
# The tool asks for confirm=true before rebase, sync and merge; this script does not.
# Only for the dispatcher:
#   stacked pr             whether pr is in a stack: true or false
#   keep pr... [-- pr...]  makes the PRs before -- the ones of one stack that are not merged, bottom to top. Dissolves stacks
#                          that say something else; does nothing when it is so already or the repo has no stacks. After --
#                          are all PRs the dispatcher built. Any other open PR is the user's: one on top of these stays there,
#                          and one on top of another of them makes it fail before it changes anything
#                          Prints whether they are a stack now: true, or false in a repo without stacks
#   unlink pr              dissolves the stack of pr, if it is in one; merged PRs stay in it
#   merge-only pr sha      squashes pr alone, and only at this commit; refuses while a PR below it is not merged
set -euo pipefail

die() {
  echo "omp-stack: $*" >&2
  exit 1
}

dir=${1:?dir}
cmd=${2:?command}
shift 2
cd "$dir"

current_pr() {
  local b
  b=$(git branch --show-current)
  [[ -n $b ]] || die "detached HEAD in $dir; pass a PR"
  gh pr view "$b" --json number --jq .number 2>/dev/null || die "branch $b has no PR"
}

# What GitHub lists as the stacks of PR $1: at most one, `null` where the repo has no stacks.
stacks_of() {
  local out
  if out=$(gh api "repos/{owner}/{repo}/stacks?pull_request=$1"); then
    echo "$out"
  elif jq -e '.status == "404"' <<<"$out" >/dev/null 2>&1; then
    echo null
  else
    die "the stack of PR #$1 could not be read"
  fi
}

# Stack containing PR $1, normalised: {number, base, open, prs: [{number, branch, head, state, draft, merged}]}
stack_json() {
  local s
  s=$(stacks_of "$1")
  [[ $(jq length <<<"$s") -gt 0 ]] || die "PR #$1 is not in a stack"
  jq '.[0] | {number, base: .base.ref, open,
    prs: [.pull_requests[] | {number, branch: .head.ref, head: .head.sha, state, draft,
      merged: (.merged_at != null)}]}' <<<"$s"
}

# The stack of dir's branch, also tracked locally so gh stack rebase/sync can act on it.
local_stack() {
  local b pr
  b=$(git branch --show-current)
  pr=$(current_pr)
  if ! gh stack view --json >/dev/null 2>&1; then
    # Adopts the remote stack into gh-stack's local tracking; b stays checked out.
    gh stack checkout "$b" >&2 || die "gh stack checkout $b failed"
  fi
  stack_json "$pr"
}

# gh stack rebase/sync fast-forward the local trunk branch when it is behind the remote, inside the
# worktree that has it checked out (resolveTrunkTarget in gh-stack's cmd/utils.go); no flag turns
# that off short of --no-trunk, which skips rebasing onto trunk. In dotfiles that checkout is
# ~/dotfiles, the hot-reload deploy checkout that moves only by nsw. Prints the checkout gh stack
# would move; needs origin/$1 fetched.
trunk_checkout_moved() {
  local trunk=$1 wt l r
  wt=$(git worktree list --porcelain |
    awk -v b="branch refs/heads/$trunk" '/^worktree /{p=substr($0, 10)} $0 == b {print p}')
  [[ -n $wt ]] || return 0
  l=$(git rev-parse "refs/heads/$trunk")
  r=$(git rev-parse "origin/$trunk")
  if [[ $l != "$r" ]] && git merge-base --is-ancestor "$l" "$r"; then echo "$wt"; fi
}

plan() {
  local s base tip parent rewritten=false pr branch head cur_base needs new_base
  local -a branches
  s=$(stack_json "$(current_pr)")
  base=$(jq -r .base <<<"$s")
  mapfile -t branches < <(jq -r '.prs[] | select(.state == "open") | .branch' <<<"$s")
  git fetch -q origin "$base" "${branches[@]}"
  tip=$(git rev-parse "origin/$base")
  parent=$base
  while read -r pr branch; do
    head=$(git rev-parse "origin/$branch")
    cur_base=$(git merge-base "$head" "$tip")
    if $rewritten || ! git merge-base --is-ancestor "$tip" "$head"; then
      needs=true
      if $rewritten; then new_base="$parent (rewritten by this rebase)"; else new_base="$parent (${tip:0:12})"; fi
      rewritten=true
    else
      needs=false
      new_base="$parent (${tip:0:12}, unchanged)"
    fi
    jq -n --argjson pr "$pr" --arg branch "$branch" --arg head "$head" --arg cur "$cur_base" \
      --arg new "$new_base" --argjson force "$needs" \
      '{pr: $pr, branch: $branch, head: $head, current_base: $cur, new_base: $new, force_push: $force}'
    tip=$head
    parent=$branch
  done < <(jq -r '.prs[] | select(.state == "open") | "\(.number) \(.branch)"' <<<"$s") |
    jq -s --argjson stack "$(jq .number <<<"$s")" --arg trunk "$base" --arg moved "$(trunk_checkout_moved "$base")" \
      '{stack: $stack, trunk: $trunk, branches: .}
      + if $moved == "" then {} else {refused: "gh stack would fast-forward \($trunk) in \($moved); update that checkout first (nsw for ~/dotfiles)"} end'
}

# Each PR must already be based on the one below it (the bottom one on the default branch): gh stack link
# retargets bases to force its order, and on a wrong order it changes bases and then fails.
check_bases() {
  local below pr base head
  below=$(gh repo view --json defaultBranchRef --jq .defaultBranchRef.name)
  for pr in "$@"; do
    read -r base head < <(gh pr view "$pr" --json baseRefName,headRefName --jq '"\(.baseRefName) \(.headRefName)"')
    [[ $base == "$below" ]] || die "PR #$pr is based on $base, not $below; in the order $* its base must be $below. Nothing linked"
    below=$head
  done
}

check_linked() {
  local want got
  want=$(printf '%s\n' "$@" | jq -sc .)
  got=$(stacks_of "$1" |
    jq -c --argjson want "$want" '[.[0].pull_requests[]?.number | select(. as $n | $want | index($n))]')
  [[ $got == "$want" ]] || die "after linking, the stack order is $got, wanted $want (bottom to top)"
}

keep() {
  local want pr s found='[]' left n own built=() line=()
  while (($#)) && [[ $1 != -- ]]; do
    line+=("$1")
    shift
  done
  (($# == 0)) || built=("${@:2}")
  set -- "${line[@]}"
  (($# >= 2)) || die "keep needs at least two PRs, bottom to top"
  want=$(jq -nc '$ARGS.positional' --jsonargs "$@")
  for pr in "$@"; do
    s=$(stacks_of "$pr")
    if [[ $s == null ]]; then
      echo false
      return
    fi
    found=$(jq -c --argjson s "$s" '. + $s | unique_by(.number)' <<<"$found")
  done
  # The user's PRs, each with the PR of $want it stands on, directly or on top of others of his.
  own=$(jq -c --argjson want "$want" '$ARGS.positional as $built
    | [.[] | foreach (.pull_requests[] | select(.merged_at == null)) as $pr (null;
        if $pr.number | IN($want[]) then $pr.number
        elif $pr.state != "open" or ($pr.number | IN($built[])) then null
        else . end;
        select(. != null and . != $pr.number) | {number: $pr.number, on: .})]' --jsonargs "${built[@]}" <<<"$found")
  s=$(jq -r --argjson want "$want" '.[] | select(.on != $want[-1]) | "#\(.number) on top of #\(.on)"' <<<"$own")
  [[ -z $s ]] || die "the user linked ${s//$'\n'/, }. Nothing changed"
  for n in $(jq '.[].number' <<<"$own"); do
    set -- "$@" "$n"
  done
  want=$(jq -nc '$ARGS.positional' --jsonargs "$@")
  left=$(jq -c 'if length == 1 then [.[0].pull_requests[] | select(.merged_at == null) | .number] else [] end' <<<"$found")
  if [[ $left == "$want" ]]; then
    echo true
    return
  fi
  check_bases "$@"
  if jq -e --argjson left "$left" '($left | length) > 0 and .[:$left | length] == $left' <<<"$want" >/dev/null; then
    gh stack link "$(jq '.[0].number' <<<"$found")" "${@:$(jq length <<<"$left") + 1}" >&2
  else
    for n in $(jq '.[].number' <<<"$found"); do
      gh stack unstack "$n" >&2
    done
    gh stack link "$@" >&2
  fi
  check_linked "$@"
  echo true
}

# `gh stack merge` cannot be told which commit to merge, so this asks the API behind it.
merge_only() {
  local pr=$1 sha=$2 open url r uuid
  open=$(stack_json "$pr" | jq -r --argjson pr "$pr" '[.prs[].number] as $all
    | .prs[:$all | index($pr)][] | select(.merged | not) | "#\(.number)"')
  [[ -z $open ]] || die "below #$pr in its stack is not merged: ${open//$'\n'/, }. Nothing merged"
  url="repos/{owner}/{repo}/pulls/$pr/merge-async"
  # The answer says what went wrong. One that a merge already runs has that one's id
  r=$(gh api --method PUT "$url" -f merge_method=squash -f sha="$sha") || true
  SECONDS=0
  while [[ $(jq -r .status <<<"$r") == pending ]] && ((SECONDS < 600)); do
    [[ $(jq -r .details.expected_head_sha <<<"$r") == "$sha" ]] || die "GitHub is already merging another commit of #$pr: $r"
    uuid=$(jq -r .details.uuid <<<"$r")
    sleep 1
    r=$(gh api "$url/$uuid")
  done
  [[ $(jq -r .status <<<"$r") == merged ]] || die "#$pr is not merged: $r"
}

heads() {
  jq -c '[.prs[] | select(.state == "open") | {pr: .number, branch, head}]'
}

case $cmd in
view)
  stack_json "${1:-$(current_pr)}"
  ;;
link)
  (($# >= 2)) || die "link needs at least two PRs, bottom to top"
  check_bases "$@"
  gh stack link "$@" >&2
  check_linked "$@"
  stack_json "$1"
  ;;
stacked)
  stacks_of "${1:?pr}" | jq 'length > 0'
  ;;
keep)
  keep "$@"
  ;;
unlink)
  n=$(stacks_of "${1:?pr}" | jq '.[0].number // empty')
  [[ -z $n ]] || gh stack unstack "$n" >&2
  ;;
merge-only)
  merge_only "${1:?pr}" "${2:?sha}"
  ;;
plan)
  plan
  ;;
rebase | sync)
  trunk=$(stack_json "$(current_pr)" | jq -r .base)
  git fetch -q origin "$trunk"
  moved=$(trunk_checkout_moved "$trunk")
  [[ -z $moved ]] || die "refused: gh stack $cmd would fast-forward $trunk in $moved (it moves the trunk checkout with no opt-out); update that checkout first (nsw for ~/dotfiles), then retry. Nothing changed"
  before=$(local_stack | heads)
  if [[ $cmd == rebase ]]; then
    gh stack rebase >&2
    gh stack push >&2
  else
    gh stack sync >&2
  fi
  after=$(local_stack | heads)
  jq -n --argjson b "$before" --argjson a "$after" \
    '[$a[] | . as $x | {pr, branch, before: ($b[] | select(.pr == $x.pr) | .head), after: .head}
      | . + {force_pushed: (.before != .after)}]'
  ;;
merge-plan | merge)
  pr=${1:?pr}
  s=$(stack_json "$pr")
  list=$(jq --argjson pr "$pr" '[.prs as $p | ($p | map(.number) | index($pr)) as $i
    | if $i == null then error("PR not in stack") else $p[0:$i + 1][] | select(.state == "open") end
    | {number, branch, draft}]' <<<"$s")
  if [[ $cmd == merge-plan ]]; then
    jq --argjson n "$(jq .number <<<"$s")" '{stack: $n, would_merge: .}' <<<"$list"
  else
    [[ $(jq 'any(.draft)' <<<"$list") == false ]] || die "a PR to merge is a draft: $list"
    # A bare number is read as a stack number first; stack and PR numbers never overlap.
    gh stack merge "$pr" --yes >&2
    stack_json "$pr"
  fi
  ;;
*) die "unknown command $cmd" ;;
esac
