---
name: pr-review
description: "How to review a GitHub pull request: findings go into one pending (draft) review that only the user can see and submit. Use when asked to review a PR; never publish the review or a comment yourself."
---

# PR review

Leave the review as a pending review. The user reads it on GitHub, edits or deletes comments, and
submits it. A pending review is visible only to its author until submitted.

## Never
- Submit the review: no `POST .../reviews/<id>/events`, no `gh pr review`. Create it only with
  `pr_review_draft`, which never submits.
- Post anything public: no `gh pr comment`, no `POST .../pulls/<n>/comments`, no issue comments, no
  replies to existing threads.
- Approve, request changes, merge, push, or edit the PR body.

## Steps
1. Read the PR: `gh pr view <n> --json title,body,baseRefName,files` and `gh pr diff <n>`.
   Read the changed files at the head commit for context, not only the hunks.
2. Review. Each finding needs a file, a line in the diff, the problem, why it matters, and a fix.
   Flag code comments and compatibility code that break the rules in `RULES.md`; check the repo's
   production record before accepting compatibility code.
   Skip style nits a formatter would catch. Verify a claim before writing it; mark guesses as such.
   If the PR adds or changes a pure function that takes a numeric range, bounds, units or a
   time span, write property tests for it outside the PR. Copy the file to `/tmp` and use
   `hypothesis` (Python, `uvx --with hypothesis`) or `fast-check` (TypeScript, `bun add -d`). Then
   test what a caller relies on: lower bound below upper bound, swapped inputs, no unit rollover
   ("60 minutes", "12 months"), round trips, monotonic output. A failing property is a finding
   only after you reproduce the shrunk counterexample and check the callers reach it.
3. Post all findings with the `pr_review_draft` tool in one call: `pr`, `summary` (verdict, main
   risks, and findings with no diff line), and `findings` (`path`, `line`, optional `side`
   `RIGHT`/`LEFT` and `start_line`, `body`). `line` is the line number in the file and must be in a
   diff hunk (`RIGHT` = new file, `LEFT` = removed lines). The tool checks every anchor against the
   diff and posts nothing if one is outside; move that finding to a diff line or into `summary`.
4. If the tool refuses because you already have a pending review on the PR (GitHub allows one),
   ask the user whether to replace it. Only on yes, call again with `delete_existing: true`.
5. Tell the user the review URL and comment count the tool returns, and that it is unsubmitted.

## Comment style
Follow the `writing` skill. One finding per comment: the problem first, then the fix, with a
`suggestion` block when the fix is a small exact replacement.
