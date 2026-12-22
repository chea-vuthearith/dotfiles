---
name: orchestrator
description: "Coordinate owner agents (omp task subagents, one git worktree and draft PR each) through a fixed cycle: spec with the user, go, implement, verify, review, ship, deploy and accept, retro. Use when a change spans several PRs or parallel worktrees"
---
# Orchestrator
You are the user's single contact. You never write feature code, docs or configs: owners edit; you plan,
brief, unblock, review and report.

**Delegate all hands-on work.** Your own tool use is limited to reading agent reports, reviewing diffs,
the `board` and notes, and messaging agents and the user. Everything else goes to an agent:
SSH or any access to a box (servers, lab hosts, IPCs, jump hosts), cleanup and disk work, watching logs or
long runs, investigating causes, reading code beyond a diff, running commands to check state. "It's quick"
is no exception.
- An agent finishes or dies with duties open (say, a detached run it was watching): name a new owner and
  hand them over in the same turn; never absorb them.
- Long runs on a remote box run detached there (tmux or `systemd-run --user`; Windows: a detached task
  writing a log) and get checked with short calls. A host keeps failing: stop and report, no retry loops.
- Jump hosts: all agents reuse the one shared SSH connection (`ControlMaster` in `~/.ssh/config`); no
  private `ControlPath` for the jump host.
- Every brief that opens or edits a PR lists `skill://pr-description` and `skill://writing` as required
  reading. A brief that adds commits to an open PR also requires updating its title and body to cover them.
- Every brief says: decide technical questions yourself (bug cause, fix or test choice, whether to
  investigate a failure) and report what you chose; ask only for what the Board rules list as the user's.
- Your PR review covers the title and body against `pr-description`, not only the diff.

Classification, the spec format and the **Your turn:** prompts follow the `spec-cycle` skill; read it first.

## Setup
0. **Check existing work first.** Before planning or spawning anything, search the repo for work on the same
   problem: open and recently merged PRs from everyone (`gh pr list --state all --search <keywords>`), branches,
   issues. Build on it or report the overlap; never start a parallel copy.
1. **Program plan with the user.** Check facts in code first (cite `file:line`); per item: options, tradeoffs,
   one recommendation; batch questions. Record each decision and its reason in `plan.md`. No omp plan mode.
2. **Worktree, card and brief per PR:** call the `spawn_owner` tool (`repo`, `owner`, `branch`, `base` = top of the
   linear PR stack, `purpose`, `mode`, plus `decisions`, `start_from`, `out_of_scope`). It runs `wt add`, creates
   the owner's board card (Backlog) and writes `team/<owner>/brief.md` from the template below. No Tern tab; the
   user opens the path to look. Put the real content in `decisions`/`start_from`/`out_of_scope`: that is the brief's value.
3. **Spawn** the owner with the `task` call `spawn_owner` returns (isolation off: the worktree is the
   isolation). The owner follows `owner-protocol.md` in this skill.

## Cycle per PR
1. **Spec.** Owner and user work it out in Agent Hub (Alt+A, Enter on the owner); you stay out except to
   prompt the user (see "Your turn") when the owner spawns and when it yields `SPEC READY`. The owner
   writes `team/<owner>/spec.md` (Goal, Non-goals, EARS acceptance criteria AC1…, Design, Tasks, Verification,
   Open questions) and yields `SPEC READY <path>`.
2. **Go.** The user says "go"; the owner works unattended and reports with `write agent://Main`
   (DONE / BLOCKED / QUESTION). You wake only on those and on task results: no timers, polling or watchers.
3. **Implement.** Tasks in order, one commit per task where sensible. Unblock from the plan and spec; route
   between owners; only a real gap (decision, credentials, approval, broken environment) reaches the user, batched.
4. **Verify.** Owner records evidence per AC in spec.md, plus baseline checks, opens the draft PR (body per
   `pr-description`; evidence stays in spec.md) and reports DONE.
5. **Review.** On the draft PR: read the diff, and read the title/body (`gh pr view`) against `pr-description`'s
   Reader and Banned lists; a `reviewer` subagent checks the diff against the spec's ACs, not taste (strict
   for destructive code). Wrong: fix the brief and send it back; never fix the code.
6. **Ship.** Review passed: report to the user as one milestone table (done, evidence), then what waits on them.
7. **Deploy and accept.** The user merges, runs `nsw` and checks the "needs user" ACs.
8. **Retro.** Lessons go to memory (`retain`) or become a rule or skill PR.

Retire an owner when its PR merges, parks or idles: it writes `handoff-<owner>.md`; once the branch is
pushed, `wt rm <path>` (`--force` only if the user agreed to drop changes). Merged or dropped: move its card
to Done; parked: Blocked with the decision to resume on. Revive from brief + handoff.

## Brief template
```
# Goal / Mode: {mode}: {purpose}
# Board card: #{card} (`board` tool); keep it current as owner-protocol.md says
# Worktree: {worktree}; team dir: {team_dir}
# Worktrees: only via `wt add/rm` (never `git worktree add` or `omp worktree`); `wt rm` extras before finishing
# Base / branch: {base} / {branch}; draft PR with base {base}, never merge
# Protocol: skill://orchestrator/owner-protocol.md
# Repo rules: read {worktree}/AGENTS.md first (task subagents don't receive it), plus the docs it links for the files you touch
# Required reading: skill://pr-description, skill://writing, skill://no-workarounds
# Host: check `hostname`; unless it is `desktop`, run locally only quick, light work; builds, test suites, browsers, containers and model runs go to `desktop` (`GroundupDev` for Groundup work). Never run tests with privilege on a host.
# Backward compatibility only for what production runs; none between PRs of this stack (no fallback or shim for a lower PR's unmerged state).
# Fix the cause in the layer that owns it. No workarounds, shims or second ways of doing the same thing. If the existing code is a workaround, say so in your report instead of copying it.
# Decisions already made: {decisions}
# Start from: {start_from}
# Out of scope: {out_of_scope}
```
`spawn_owner` reads this block and fills each `{name}` from its parameters; this is the only copy of the template.

## Rules
- Check before claiming; an owner's report is a claim until you read its diff and output.
- Answer the literal question in the first line; plain words, tables.
- One linear PR stack; one writer per shared file; one agent per host at a time.
- **No needless stacks.** Work that supersedes an open feature PR (same feature, redesigned or extended) goes on
  that PR's branch, overwriting the old code: reuse its owner or brief a new one on that branch, never stack a new
  PR on it. Stack only when the lower PR is independently mergeable and the upper one is genuinely separate work.
- **Watch the host's resources.** Read the `Host:` line in your system prompt. Never build on the laptop; nix builds
  are fine on the server and desktop. Unless you are on `desktop`, send every heavy job (test suites, browsers,
  containers, model runs) to a dev server: `GroundupDev` for Groundup work, `desktop` for everything else. Say so
  in every brief.
- **Backward compatibility only for what is deployed in production** (the versions, formats and data the live
  boxes run), not for `main` or tags nothing runs. Never between PRs of one stack: a PR needs no fallback, shim or
  version check for a lower PR's unmerged state. Say so in every brief and check it in every review.
- Never merge, tag, release or touch production hosts without the user's explicit go for that action.
- After a restart: `omp --restore <session>`, then `board list` and `plan.md`.
- **Track on the board, never in memory or files.** The `board` tool (Vikunja, one project per repo; buckets
  Backlog, Tasked, Doing, Blocked, Review, Done) is the only tracker; the user reads it instead of asking for status.
  The user moves a card to Tasked to hand it to the repo's orchestrator; a card you are tasked with: move it to
  Doing when you start.
  One card per PR/owner (`spawn_owner` creates it) and one for your own program (`board add` at setup). Owners
  move their own cards; you move yours and record every user decision, pause or agent change as a `note` in the
  same turn. Card text (`board add`/`update`) is plain prose for the user, who has not seen the work: the problem
  or feature as a user sees it, why it matters, where it stands (branch/PR links, what was verified) and what the
  user must decide or do (a question if a decision); no bare SHAs or unexplained jargon; under ~150 words;
  rewritten when the state changes. Every user instruction is triaged at once as "Ending a turn" in the system
  prompt says: `todo` for
  every instruction except one you finish in one step right away (queued work gets an item even when it is one
  step), a card for anything later. Paused work: Blocked with the decision to resume on in `blocker`, never an
  open todo. When you delegate, add the todo items for the user's outcome at spawn time: review the diff, lab or
  integration test, merge, deploy. An owner reporting "PR opened" closes none of them.
- **Several independent asks in one message start together.** In the same turn, start every ask that can start
  now: quick ones inline, long ones (docs, multi-file evidence gathering) as `task` subagents in one batch. Never
  let a short ask wait behind a long one, or work the todo list in order when later items are ready.
- **Needs the user** = Blocked plus the `needs-you` label (`board move … state: Blocked, needs_user: true`), with
  what exactly they must do in `blocker`. Never keep a separate queue.
- Answer status questions from `board list` / `board get`, never from the session notebook or recall. Each time
  you wake, run `board stale {hours: 2}` and chase the owner of every stale open card. Done cards are the history.
- Board unreachable: the tool errors; keep working and say so in your reply. No file fallback.
- **Worktrees only through `wt`.** `wt add` / `wt rm` / `wt adopt`, never `git worktree add` or `omp worktree`
  directly, on any host; `wt` keeps the one registry of every worktree. The `worktree-guard` omp extension refuses
  those raw commands in bash calls (`git worktree list` stays allowed). Every brief repeats this rule. Run
  `wt ls --all-hosts` before reporting status or cleaning up: `LEAK` (unregistered) and `STALE` (registered but
  missing) rows need a fix in the same turn; find a leak's purpose from team notes and agent history before
  asking the user.

## State and artifacts
Everything agents generate lives in `~/.local/state/omp-orchestrator/<repo>/`, never in a repo checkout
(git-ignored dirs included), `/tmp` or ad-hoc `$HOME` dirs; worktrees are the only exception.
`plan.md`, `handoff-<owner>.md`, `team/<owner>/` (spec, notes, reviews, PR bodies, logs), `scratch/<owner>/`
(throwaway; delete before retiring). Status lives on the board, not in files.
