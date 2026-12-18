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

## `pr_publish`

Checks and publishes a PR body the agent wrote; the `pr-description` skill says when to use it.
The work is the `pr-publish` script (`pr-publish.sh`, packaged in `../../default.nix`); the tool
only maps parameters to flags.

| Parameter | Meaning |
|-----------|---------|
| `pr`, `repo` | PR number or URL; `owner/name` (default: repo of the current folder) |
| `body_file` | Markdown body; the line `<!-- pr_publish:images -->` marks where the image table goes |
| `title` | new title (optional) |
| `images` | `[{path, label, caption?}]`: label is the column (Before, After), caption the row |
| `dry_run` | default `true`: checks only, shows the rendered body, uploads nothing |
| `confirm` | allow a non-draft PR or one authored by someone other than the `gh` user |

Steps: PR guard (draft, author) → banned patterns from `skills/pr-description/banned.tsv` and
`vale` with `~/.config/vale/.vale.ini`, both on the body file with its line numbers → stop on
`block` patterns and vale errors (`warn` patterns and vale warnings are reported) → `gh attach`
each file → image table, videos as bare URLs below it → `gh pr edit --body-file` → re-fetch,
`gh attach download` every URL (non-empty), diff intended vs fetched. A broken pattern or a vale
that fails to run (exit > 1, no JSON) stops the run with exit 2.

## `stack`

GitHub stacked PRs through the `gh stack` extension (`github/gh-stack`). `stack.ts` checks the
parameters and the confirm gate; the work is in `omp-stack` (`stack.sh`, on PATH).
Usage and rules for agents: the `gh-stack` skill.

| Action | Without `confirm` | With `confirm: true` |
|--------|-------------------|----------------------|
| `view` | stack of `prs[0]` or of the repo's branch, from `GET repos/O/R/stacks?pull_request=N` | same |
| `link` | refuses unless each PR is based on the one below it and the bottom one on the default branch (gh would retarget bases, and on a wrong order fail halfway), runs `gh stack link`, re-reads the order | same |
| `rebase` | plan: `git fetch`, then per open branch bottom to top: force-push if the parent's tip is not an ancestor or a branch below is rewritten | `gh stack rebase` + `gh stack push`; before/after heads |
| `sync` | same plan | `gh stack sync`; before/after heads |
| `merge` | open PRs up to `prs[0]` | `gh stack merge <pr> --yes`; refuses drafts |

rebase/sync first import the remote stack into gh-stack's local tracking (`gh stack checkout <branch>`, the
branch stays checked out) when it is not tracked yet.

`gh stack rebase`/`sync` fast-forward the local trunk branch inside the worktree that has it checked out
(`resolveTrunkTarget` in gh-stack's `cmd/utils.go`, v0.3.0); only `--no-trunk` avoids it, and that skips
rebasing onto trunk. In dotfiles that checkout is `~/dotfiles`, which moves only by `nsw`, so the tool refuses
rebase/sync (and the plan says `refused`) while the trunk checkout is behind `origin/<trunk>`.

## `spawn_owner`

Orchestrator setup for one owner (one PR), in one call. It does not spawn the agent.

1. Refuses if the branch, `~/worktrees/<repo>/<branch-slug>` or the owner's `brief.md` already exists.
2. `wt add -C <repo> -b <branch> ~/worktrees/<repo>/<branch-slug> <base> --for <purpose> --agent <owner>`.
3. Writes `~/.local/state/omp-orchestrator/<repo>/team/<owner>/brief.md` from the "Brief template"
   block in `skills/orchestrator/SKILL.md` (the only copy), filling `{mode}`, `{purpose}`, `{worktree}`,
   `{team_dir}`, `{base}`, `{branch}`, `{decisions}`, `{start_from}`, `{out_of_scope}`.
4. Appends a row to `owners.md` (created with a header if missing).
5. Returns the worktree, brief and the `task` call that spawns the owner.

Parameters: `repo`, `owner`, `branch`, `base`, `purpose`, `mode` (`SPEC-ONLY` | `CODE`), optional
`decisions`, `start_from`, `out_of_scope`.
