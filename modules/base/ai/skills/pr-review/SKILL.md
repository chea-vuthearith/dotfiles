---
name: pr-review
description: "How to review a GitHub pull request: findings go into one pending (draft) review that only the user can see and submit. Use when asked to review a PR; never publish the review or a comment yourself."
---

# PR review

Leave the review as a pending review. The user reads it on GitHub, edits or deletes comments, and
submits it. A pending review is visible only to its author until submitted.

## Never
- Submit the review: no `event` field on create, no `POST .../reviews/<id>/events`, no `gh pr review`.
- Post anything public: no `gh pr comment`, no `POST .../pulls/<n>/comments`, no issue comments, no
  replies to existing threads.
- Approve, request changes, merge, push, or edit the PR body.

## Steps
1. Read the PR: `gh pr view <n> --json title,body,baseRefName,headRefOid,files` and `gh pr diff <n>`.
   Read the changed files at the head commit for context, not only the hunks.
2. Review. Each finding needs a file, a line in the diff, the problem, why it matters, and a fix.
   Skip style nits a formatter would catch. Verify a claim before writing it; mark guesses as such.
3. Check for an existing pending review of yours; GitHub allows one per PR:
   ```sh
   gh api repos/{owner}/{repo}/pulls/<n>/reviews \
     --jq '.[] | select(.state=="PENDING") | .id'
   ```
   If one exists, stop and ask the user whether to delete it
   (`gh api -X DELETE repos/{owner}/{repo}/pulls/<n>/reviews/<id>`) or add comments to it by hand.
4. Create the pending review in one call. Omitting `event` keeps it pending:
   ```sh
   gh api repos/{owner}/{repo}/pulls/<n>/reviews --input - <<'EOF'
   {
     "commit_id": "<headRefOid>",
     "body": "<one-paragraph summary: verdict and the main risks>",
     "comments": [
       {"path": "src/a.ts", "line": 42, "side": "RIGHT", "body": "<finding>"},
       {"path": "src/b.ts", "start_line": 10, "line": 14, "side": "RIGHT", "body": "<finding>"}
     ]
   }
   EOF
   ```
   `line` is the line number in the file, and it must be inside a diff hunk (`RIGHT` = new
   file, `LEFT` = removed lines). Findings outside the diff go in `body`. A 422 usually means a
   line outside the hunks; fix the line and retry.
5. Confirm the state is `PENDING` from the response, then tell the user the review URL
   (`https://github.com/{owner}/{repo}/pull/<n>/files`) and the number of comments. Say it is
   unsubmitted.

## Comment style
Follow the `writing` skill. One finding per comment: the problem first, then the fix, with a
`suggestion` block when the fix is a small exact replacement.
