# omp custom tools

Deployed by `modules/base/ai/default.nix` to `~/.omp/agent/tools/`. omp loads
them at startup; restart omp (or start a new session) after `nixos-rebuild switch`.

## `tern_worktree`

Moves the calling omp agent into a new git worktree, in one call. Tern only.

1. `wt add -C <repo root> -b <branch> ~/worktrees/<repo>/<branch-slug> <base> --for "tern_worktree session move: <branch>"`
   creates the worktree (`base` defaults to `HEAD`; `<repo>` is the main checkout's folder name,
   also when called from a linked worktree).
2. After the turn ends, `/move <worktree>` is typed into the agent's pane (`$TERN_PANE`),
   which moves the omp session (history and session folder) to the worktree.
3. Once the move is confirmed, `continue` is delivered, so the agent resumes the task in
   the worktree without user input.

Ask the agent, for example: "move yourself to a worktree on branch docs/milkrun".
Parameters: `branch` (required), `base`, `repo` (default: current folder).
Move any files the worktree needs before the call; the tool does not copy files.

### How steps 2 and 3 work

omp refuses `/move` while a turn is running, and `/move` is a slash command: the
inbox socket behind `tern-msg` delivers through `sendUserMessage`, which skips command
handling, so `/move` has to be typed. The tool starts a detached job:

| Step | Why |
|------|-----|
| wait for `tern inspect --json` `.working == false` twice in a row (10 minutes max) | the turn has ended; `working` drops briefly between a tool run and the next model call. omp stays `working` while an approval or ask dialog is open (tern exposes no separate blocked state), so the job gives up without typing anything into a dialog |
| `tern send <pane> keys ctrl+c` | clears any draft in the prompt; `Up` recalls it |
| `tern send <pane> paste "/move :<dir>"`, then `keys enter` | the leading `:` makes omp's path completion match nothing, so no popup takes the Enter (`/move` strips the `:`) |
| poll `tern inspect --json` `.omp_session_file` until it changes (30 s max) | `/move` moved the session to the worktree's session folder; not seen: the job stops without sending anything else. Not read off the screen: `tern capture` of a pane no window shows is empty |
| wait idle again (1 minute max) | omp settles after `/move` |
| `tern-msg --raw <pane> "continue: …"` | resumes the agent through its inbox, never touching a draft |

Log: `~/.local/state/omp-orchestrator/<repo>/team/tern-worktree/<time>.log`.

### Manual fallback

```bash
wt add -C <repo> -b <branch> ~/worktrees/<repo>/<branch-slug> HEAD --for "<purpose>"
```

Then type `/move <worktree>` in omp while it is idle, then `continue`.

## `pr_review_draft`

Posts PR review findings as one pending (unsubmitted) review; the `pr-review` skill calls it.

1. Reads the PR head commit, the changed files' patches and the PR's reviews with `gh api`.
2. Checks every finding's `line` (and `start_line`, same hunk) is a diff line on its `side`.
   Any bad anchor: nothing is posted, and the error lists each one.
3. If the current user has a pending review on the PR, refuses, unless `delete_existing: true`,
   which deletes it first.
4. Creates the review without `event`, so it stays pending, then re-reads it and checks state
   `PENDING` and the comment count. Returns the review URL.

Parameters: `pr`, `repo` (default: the current folder's repo), `summary`, `findings`
(`path`, `line`, `side`, `start_line`, `body`), `delete_existing`.
