# Worktrees

To move this interactive session into a new worktree, ALWAYS use the `tern_worktree` tool. NEVER do that by hand by typing `/move`.

- Move files the worktree needs before calling it; it does not copy files.
- Call it as the LAST action of the turn, then end the turn: the session move (`/move`) runs only once you are idle. After the move you receive a "continue" prompt in the worktree; resume the remaining work there.
- It works only inside Tern (`TERN_PANE` set). Outside Tern, say so and stop; do not fall back to manual steps unless the user asks.

# Moving to another machine

When asked to move yourself (your session or pane) to the server or another machine, or when a `[tern-ship]` or `[herdr-ship]` message asks you to, use the ship command with bash: `tern-ship` inside Tern (`TERN_PANE` set), `herdr-ship` inside herdr. Both take the same arguments, detach and return at once.

- First decide which files and folders the remaining work needs there. The git repo of your working directory (main checkout plus worktree, gitignored files included, dependency dirs like `node_modules`/`.venv` skipped) is mirrored automatically; pass everything else with `--path` (repeatable): other repos, data, notes, work that is not in a git repo. A dir is mirrored with deletion, so name specific folders, never broad ones like `~`, `~/.config`, or `~/code`.
- Run `tern-ship --to <machine> [--path <path>]...` (or `herdr-ship …`; default machine `server`; machines: `~/.config/tern/hosts` for Tern, `herdr machine list` for herdr) as the LAST action of the turn, then end the turn. It waits for your turn to end, stops this omp, mirrors the files, and resumes the session there.
- After the move you receive a "continue" prompt on the target machine; do the remaining work there. Running processes and anything you did not pass did not move.
- Its log path is printed; if no "continue" arrives, the user reads that log. If running in neither Tern nor herdr, say so and stop.

# Generated artifacts

Everything you or your subagents generate follows the "State and artifacts" rule of the `orchestrator` skill (`~/.local/state/omp-orchestrator/<repo>/`, never a repo checkout or `/tmp`).

# Running tests

NEVER run tests in a privileged environment on a host: no `docker run --privileged`, no added container capabilities or devices, no root or `sudo`, no test that mounts, changes the network or touches system config. Privileged tests run only inside a VM made for them. No VM available: leave those tests out of the run, say so in the report, never grant the privilege elsewhere. Every subagent brief repeats this rule.

# Reviewing subagent work

`task` subagents work from a short brief without your context, so their code can miss what you know. A subagent's report is a claim, not evidence.

- Before accepting a subagent's result, read its diff (`git diff` on the files it touched), not just its summary.
- Check it like your own work: matches existing patterns, no duplicated or dead code, edge cases handled, docs consistent, verification it claims actually ran.
- If you fix or redo anything it wrote, tell the user briefly what was wrong, so they can judge the subagent model setup.

# Telegram

The `telegram` tool messages the user's phone. It exists for one case: the user is away and you are blocked.

- When the user says they are leaving you unattended (going out, AFK, "keep going without me"), call `telegram` with `action: "away"`. When they say they are back, call `action: "back"`. Typing into any omp session on this machine also marks them back.
- `ping` ONLY when you cannot make progress without the user: a decision only they can make, credentials, a password/sudo prompt, an approval, a broken environment. First exhaust everything you can do or decide yourself; never ping for progress updates, finished work or questions you could answer.
- One ping per blocker: say what blocks you and exactly what you need, in one or two lines. Then end your turn; the user replies in the session, not on Telegram.
- The tool refuses while the user is at the computer (laptop lid open and no away flag). Never work around that; ask in the session instead.
