# omp custom tools

Deployed by `modules/base/ai/default.nix` to `tools/` in the agent folder of every omp profile. omp loads
them at startup; restart omp (or start a new session) after `nixos-rebuild switch`.

## `tern_worktree`

Moves the calling omp agent into a new git worktree, in one call. Tern only.

1. `wt -C <repo root> switch --create <branch> --base <base> --no-cd` creates `~/worktrees/<repo>/<branch-slug>`
   (`base` defaults to `HEAD`; `<repo>` is the main checkout's folder name, also when called from a linked
   worktree), and `wt config state vars set` records the purpose.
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
wt -C <repo> switch --create <branch> --base HEAD --no-cd
wt -C <repo> config state vars set purpose="<purpose>" --branch <branch>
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
parameters and the confirm gate; the work is in `omp-stack` (`stack.sh`, on PATH), which the dispatcher uses too, with
commands that this tool does not offer (`stacked`, `keep`, `unlink`, `merge-only`).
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

1. Refuses if the owner's `brief.md` already exists, or if the board is not configured.
2. `wt -C <repo> switch --create <branch> --base <base> --no-cd` creates `~/worktrees/<repo>/<branch-slug>`; it
   fails, creating nothing, if the branch or that folder exists. `wt config state vars set` then stores
   `purpose` and `owner`.
3. Adds the owner's card to the board (Backlog; title = purpose; `owner`, `branch`, `worktree` = `<host>:<path>`).
   The board unreachable here fails the call with the worktree already created.
4. Writes `~/.local/state/omp-orchestrator/<repo>/team/<owner>/brief.md` from the "Brief template"
   block in `skills/orchestrator/SKILL.md` (the only copy), filling `{card}`, `{mode}`, `{purpose}`, `{worktree}`,
   `{team_dir}`, `{base}`, `{branch}`, `{decisions}`, `{start_from}`, `{out_of_scope}`.
5. Returns the worktree, brief, card and the `task` call that spawns the owner.

Parameters: `repo`, `owner`, `branch`, `base`, `purpose`, `mode` (`SPEC-ONLY` | `CODE`), optional
`decisions`, `start_from`, `out_of_scope`.

## `board`

The agents' kanban board: one Vikunja project per repo (named after the main checkout's folder), created on
first use with the buckets Backlog, Tasked, Doing, Blocked, Review, Done (Done is Vikunja's done bucket; missing
buckets are inserted in order into existing projects). The user moves a card to Tasked to hand it to the repo's
orchestrator; a card you are tasked with: move it to Doing when you start. The user
reads it in Vikunja's web UI; agents only go through this tool, so the backend can change.

| Action | Parameters | Effect |
|---|---|---|
| `list` | `project?`, `state?` | open cards (all but Done) with state, labels and fields; `state: Done` for the history |
| `get` | `task` | one card, its text, notes and URL |
| `add` | `project?`, `title`, `fields?`, `text?`, `labels?` | new card in Backlog; `session` defaults to the caller's |
| `move` | `task`, `state`, `blocker?`, `needs_user?`, `pr?` | Blocked needs `blocker`; `needs_user` adds the `needs-you` label; leaving Blocked clears both; Doing records the caller's session; Tasked is refused (only the user assigns cards, and Vikunja does not record who moved one) |
| `update` | `task`, `fields?`, `title?`, `text?` | set fields (empty string clears one) |
| `note` | `task`, `text` | comment on the card |
| `stale` | `project?`, `hours` | Doing cards, and Blocked ones without `needs-you`, with no check-in for `hours` |

Card fields (`owner`, `session`, `branch`, `worktree`, `pr`, `blocker`, `checkin`) are `key: value` lines at the
top of the Vikunja description, above a rule; the free text sits below it. Every write stamps `checkin`.
Free text and notes take light Markdown (blank-line paragraphs, `- ` bullets, `### ` headings, `**bold**`,
`` `code` ``, bare URLs), stored as the rich text Vikunja's editor shows; `get` turns it back into Markdown.
Filter for work waiting on the user with the `needs-you` label.

Config: `~/.config/board/config.json` `{"url": "http://server:3456", "tokenFile": "/run/secrets/vikunja-token"}`
(written by the Vikunja module); `BOARD_URL` and `BOARD_TOKEN` override it.

The client is `../lib/board.ts`, shared with `spawn_owner` and the away `checkin` (`extensions/telegram.ts`).
All three are linked from one derivation, `omp` in `ai/default.nix`: a copy of `modules/base/ai/omp` with
telegram's placeholders filled in. Bun resolves a module's imports from its real path, so a file linked as its
own store path could not import `../lib/`. Find-or-create of a project, its buckets or a label runs under
`~/.local/state/omp/board.lock`, so concurrent agents on one machine do not create duplicates.
