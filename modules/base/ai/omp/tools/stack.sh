# omp-stack: the shell side of omp's `stack` tool (tools/stack.ts); wraps `gh stack`.
# Usage: omp-stack <dir> <command> [args]
#   view [pr]              stack containing pr (default: the PR of dir's branch) as JSON
#   link pr...             gh stack link, then check the stack's order matches (bottom to top)
#   plan                   rebase/sync plan for dir's branch's stack: which branches get force-pushed
#   rebase | sync          gh stack rebase + push / gh stack sync, for dir's branch's stack
#   merge-plan pr          open PRs that `merge pr` would merge
#   merge pr               gh stack merge pr --yes (pr and every open PR below it)
# The tool asks for confirm=true before rebase, sync and merge; this script does not.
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

# Stack containing PR $1, normalised: {number, base, open, prs: [{number, branch, head, state, draft, merged}]}
stack_json() {
  local s
  s=$(gh api "repos/{owner}/{repo}/stacks?pull_request=$1")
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
    jq -s --argjson stack "$(jq .number <<<"$s")" --arg trunk "$base" '{stack: $stack, trunk: $trunk, branches: .}'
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
  want=$(printf '%s\n' "$@" | jq -sc .)
  # The requested PRs in the order a stack holds them.
  order() { jq -c --argjson want "$want" '[.[0].pull_requests[]?.number | select(. as $n | $want | index($n))]'; }
  # Checked first: on a wrong order gh stack link retargets PR bases before it fails.
  for pr in "$@"; do
    got=$(gh api "repos/{owner}/{repo}/stacks?pull_request=$pr" | order)
    exp=$(jq -c --argjson got "$got" '[.[] | select(. as $n | $got | index($n))]' <<<"$want")
    [[ $got == "$exp" ]] || die "PR #$pr's stack holds these PRs in the order $got, the request says $exp; nothing linked"
  done
  gh stack link "$@" >&2
  got=$(gh api "repos/{owner}/{repo}/stacks?pull_request=$1" | order)
  [[ $got == "$want" ]] || die "after linking, the stack order is $got, wanted $want (bottom to top)"
  stack_json "$1"
  ;;
plan)
  plan
  ;;
rebase | sync)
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
