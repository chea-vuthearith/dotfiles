---
name: gh-stack
description: "Inspect, link, rebase, sync or merge GitHub stacked pull requests with the omp `stack` tool (wraps the gh stack extension) instead of gh pr merge or the REST merge, which refuse stacked PRs"
---

# GitHub stacked PRs: use the `stack` tool

## When
A PR belongs to a GitHub stack (chain of PRs, each based on the one below). Signs:
- `gh pr merge N` fails: "This pull request is part of a stack and must be merged using the asynchronous merge REST API".
- REST `PUT /repos/O/R/pulls/N/merge` returns 403 "Merging stacked PRs via this endpoint is not supported".

Before creating a stack: work that supersedes an open feature PR belongs on that PR's branch, not stacked on it; stack only independently mergeable, genuinely separate PRs.

## The tool
`stack {action, repo?, prs?, confirm?}`; `prs` are PR numbers, bottom to top. `repo` is a path in the repo
(a worktree, never a checkout the user forbids touching); rebase and sync act on the stack of its checked-out branch.

| Need | Call |
|---|---|
| the stack as JSON (PR order, state, draft, heads) | `view` (optional `prs: [any PR in it]`) |
| link PRs into a stack | `link`, `prs` bottom to top. Refuses an order that contradicts an existing stack before touching anything, and checks the order after linking |
| cascade rebase and force-push | `rebase`: returns the plan (which branches get force-pushed, current vs new base); `confirm: true` runs it and reports before/after heads |
| fetch, rebase, push, sync PR state | `sync`, same plan/confirm gate |
| merge up to and including PR N, all or nothing | `merge`, `prs: [N]`: returns the PRs that would merge; `confirm: true` merges |

## Rules (merging is irreversible)
1. `confirm: true` only after the user said go for that exact action; show them the plan the tool returned first.
2. `merge` merges the chosen PR AND every open PR below it, atomically. Pick the PR deliberately.
3. rebase/sync force-push (with lease): only when no other agent is pushing to those branches.
4. Branch protection is checked only when the merge runs (a failure merges nothing) and cannot be bypassed for stacks.
5. rebase/sync are refused while the trunk branch's checkout (`~/dotfiles` for `main`) is behind the remote: `gh stack` would
   fast-forward it, and `~/dotfiles` moves only by `nsw`. Ask the user to run `nsw` there, then retry.

## Compatibility inside a stack
Keep backward compatibility only for what production runs, not for `main` or tags nothing runs. A PR in the stack
needs none for another stack PR's unmerged state (old format, flag, path): production never runs it. Delete such code.

## After a merge
GitHub retargets the next PR in the stack onto the base branch; PRs above it are unchanged.
