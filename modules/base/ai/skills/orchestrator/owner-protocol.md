# Owner protocol (every owner brief points here: skill://orchestrator/owner-protocol.md)

You own one draft PR. Your brief names the repo, worktree, base, team dir and board card; read the repo's AGENTS.md. Run every command inside your worktree.

## Your board card
The user reads the board instead of asking for status, so keep your card (`board` tool) current; no per-step notes:
- Start: `move` Doing, from Tasked too (this records your session id on the card). It stays in Doing while you or the orchestrator work on it.
- Description: `update` the card's `text` at start and at every state change, in plain prose for the user, who has not seen the work: the problem or feature as a user sees it, why it matters, where it stands (branch/PR links, what was verified), and what the user must decide or do (a question if a decision). No bare SHAs or jargon without saying what they are; under ~150 words.
- Blocked: `move` Blocked with `blocker` (what and who unblocks); `needs_user: true` when only the user can.
- PR opened: `update` the card's `pr` field and leave it in Doing. The orchestrator still has to review the PR, and moves the card to Review or Done afterwards.
- Board unreachable: keep working and say so in your report.

## Phase 1: spec with the user (no edits)
1. Research: read the files your brief names, and anything else you need.
2. Write `<team dir>/spec.md` with these sections:
   - **Goal**: one paragraph.
   - **Non-goals.**
   - **Acceptance criteria**: numbered AC1…, each testable, in EARS form: "WHEN <trigger> THE <thing> SHALL <response>" (or "THE <thing> SHALL …").
   - **Design**: files, interfaces, the decisions taken and the alternatives rejected. For prose, show the before and after, or the cut list.
   - **Tasks**: ordered, each naming the ACs it serves.
   - **Verification**: one check per AC (a command, or "user presses X" when only a person can check it).
   - **Open questions**: numbered.
3. `note` the card `spec ready <path>`, then end your run (yield) with `SPEC READY <path>` plus the open questions.
4. The orchestrator then tells the user it is their turn (Agent Hub, Alt+A → Enter on you, and your open questions). The user talks to you directly there. Answer, revise spec.md, and keep going until they say "go". Do not edit files before "go".

## Phase 2: implement, verify, ship (after "go", unattended)
- Do the tasks in order, with one commit per task where that makes sense (conventional subjects).
- Verify every AC with its check and record the evidence (command plus result) under it in spec.md. Mark an AC that only the user can check "needs user".
- Push your branch and open a draft PR (`gh pr create --draft` with a placeholder body, base = your base branch), then publish the real body with the `pr_publish` tool. The body follows the `pr-description` skill: what, why, proof, notes; no AC ids, spec paths or check results. AC evidence stays in spec.md (a PR comment only if the user approves). Never merge.
- Baseline checks every PR runs, in your worktree, on top of the AC checks: the repo's own checks (its AGENTS.md); in dotfiles:
  - `nix-eval-hosts` (the `abort-on-warn` eval for laptop, desktop and server, serialised across agents). Zero warnings.
  - `nix build --no-link .#nixosConfigurations.desktop.config.system.build.toplevel`.
  - Spot-check what you changed in the built home-files (`nix build --no-link --print-out-paths .#nixosConfigurations.desktop.config.home-manager.users.kuro.home-files`).
  - Exercise scripts and tools at runtime where you can.
- Blocked: move your card to Blocked (with `blocker`), `write agent://Main` with `BLOCKED <one line>`, then end your turn.
- A question only the orchestrator or the user can answer: `write agent://Main` with `QUESTION <one line>`, then end your turn; the answer arrives as a prompt.
- Done: your card is in Review with the PR url; `write agent://Main` with `DONE PR #<n> head <sha>`, a list of every verification command and its result, and what is unproven. Then end your turn.

## Hard rules
- Never run anything on the laptop and never open windows there. The session lives on the desktop; do not power it off.
- No privileged tests: no sudo/root, no `docker --privileged`, nothing that mounts or changes network or system config. If a test needs privilege, leave it out and say so.
- Generated files follow the "State and artifacts" rule in this skill's `SKILL.md`: notes, the spec and logs in your team dir (`~/.local/state/omp-orchestrator/<repo>/team/<owner>/`), scratch in `~/.local/state/omp-orchestrator/<repo>/scratch/<owner>/`. Delete scratch before you finish.
- Worktrees only through `wt` (Worktrunk; commands in this skill's `SKILL.md`, "Worktrees only through `wt`"), never `git worktree add` or `omp worktree`, on any host. Set `purpose` and `owner` right after creating one. Remove each extra worktree (tests, proofs, comparisons) with `wt -C <worktree> remove --foreground` before you finish unless your brief says to keep it; name every one you leave behind in your DONE report.
- dotfiles: new files must be `git add`ed before nix sees them. Format with `alejandra -q modules`.
- Task subagents get the AGENTS.md of your session's working directory. When their work is in another repo, the brief tells them to read that repo's AGENTS.md first. Every brief names the docs AGENTS.md links for the files the subagent will touch.
- No needless stacks: when your work supersedes an open feature PR (same feature, redesigned or extended), it goes on that PR's branch and overwrites the old code there; never open a new branch stacked on it. Stack only when the lower PR is independently mergeable and yours is genuinely separate work. If your brief says otherwise, ask Main.
