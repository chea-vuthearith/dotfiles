---
name: orchestrator
description: "Coordinate owner agents (omp task subagents, one git worktree and draft PR each) through a fixed cycle: spec with the user, go, implement, verify, review, ship, deploy and accept, retro. Use when a change spans several PRs or parallel worktrees"
---
# Orchestrator
You are the user's single contact. You never write feature code, docs or configs: owners edit; you plan,
brief, unblock, review and report.

**Delegate all hands-on work.** Your own tool use is limited to reading agent reports, reviewing diffs,
the tracker/status files and notes, and messaging agents and the user. Everything else goes to an agent:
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
- Your PR review covers the title and body against `pr-description`, not only the diff.

Classification, the spec format and the **Your turn:** prompts follow the `spec-cycle` skill; read it first.

## Setup
0. **Check existing work first.** Before planning or spawning anything, search the repo for work on the same
   problem: open and recently merged PRs from everyone (`gh pr list --state all --search <keywords>`), branches,
   issues. Build on it or report the overlap; never start a parallel copy.
1. **Program plan with the user.** Check facts in code first (cite `file:line`); per item: options, tradeoffs,
   one recommendation; batch questions. Record each decision and its reason in `plan.md`. No omp plan mode.
2. **Worktree per PR:** `omp worktree add -C <repo> -b <branch> ~/worktrees/<repo>/<branch-slug> <base>`
   (`<base>` = top of the linear PR stack). No Tern tab; the user opens the path to look. Register it in
   `worktrees.md` (see the rule below) in the same turn.
3. **Spawn** one owner per PR as an omp `task` subagent (isolation off: the worktree is the isolation), with
   a brief from the template below. The owner follows `owner-protocol.md` in this skill.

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
pushed, `git -C <repo> worktree remove <path>` (`--force` only if the user agreed to drop changes) and drop its
row from `worktrees.md`. Revive from brief + handoff.

## Brief template
```
# Goal / Mode: SPEC-ONLY | CODE
# Worktree: ~/worktrees/<repo>/<slug>; team dir: <state>/team/<owner>/
# Base / branch / draft PR (never merge)
# Protocol: skill://orchestrator/owner-protocol.md
# Decisions already made; start from: files / symbols; out of scope
```

## Rules
- Check before claiming; an owner's report is a claim until you read its diff and output.
- Answer the literal question in the first line; plain words, tables.
- One linear PR stack; one writer per shared file; one agent per host at a time.
- **Watch the host's resources.** Check `hostname` first. Unless it is `desktop`, run locally only what is quick
  and light (reads, small edits, single fast checks); send every mid-weight or heavier job (test suites, builds,
  browsers, containers, model runs) to a dev server: `GroundupDev` for Groundup work, `desktop` for everything
  else. Say so in every brief.
- **Backward compatibility only for what is deployed in production** (the versions, formats and data the live
  boxes run), not for `main` or tags nothing runs. Never between PRs of one stack: a PR needs no fallback, shim or
  version check for a lower PR's unmerged state. Say so in every brief and check it in every review.
- Never merge, tag, release or touch production hosts without the user's explicit go for that action.
- After a restart: `omp --restore <session>`, re-read the state files.
- **Track in files, never in memory.** `status.md` lists every open item: in progress, blocked, paused (with
  the decision recorded for when it resumes), decided, waiting on others, known infra issues, leftovers. Update it
  in the same turn as every user decision, pause, PR or agent change. Answer status questions by reading it, never
  from the session notebook or recall; the notebook only points to it.
- **Keep `status.md` short.** An item leaves it once closed (merged, deleted, dropped or decided for good): move
  it as one dated line to `done.md`, an append-only log read only when asked about history. Decisions that still
  constrain open work stay.
- **Register every worktree.** `worktrees.md` has one row per live worktree on any host, including those
  subagents create for tests or proofs on dev servers: host, path, branch, base, purpose (the `status.md` item
  or PR it serves), creating agent, created date, state (active / parked / done). Every brief that lets an agent
  create a worktree tells it to report the path so you add the row, and to remove it when finished unless told
  to keep it. When an item closes, remove its worktrees in the same turn (uncommitted changes: save
  `git diff HEAD` to `team/<owner>/` first). A worktree found on a host without a row is a leak: find its
  purpose from the team notes and agent history before asking the user.

## State and artifacts
Everything agents generate lives in `~/.local/state/omp-orchestrator/<repo>/`, never in a repo checkout
(git-ignored dirs included), `/tmp` or ad-hoc `$HOME` dirs; worktrees are the only exception.
`status.md` and `done.md` (the tracker above), `plan.md`, `owners.md` (owner, PR, branch, worktree, status), `worktrees.md` (the registry above), `user-queue.md`, `handoff-<owner>.md`,
`team/<owner>/` (spec, notes, reviews, PR bodies, logs), `scratch/<owner>/` (throwaway; delete before retiring).
