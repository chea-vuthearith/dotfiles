# Worktrees

To move this interactive session into a new worktree, ALWAYS use the `tern_worktree` tool. NEVER do that by hand by typing `/move`.

- Move files the worktree needs before calling it; it does not copy files.
- Call it as the LAST action of the turn, then end the turn: the session move (`/move`) runs only once you are idle. After the move you receive a "continue" prompt in the worktree; resume the remaining work there.
- It works only inside Tern (`TERN_PANE` set). Outside Tern, say so and stop; do not fall back to manual steps unless the user asks.

Don't stack branches unnecessarily. When new work supersedes an open feature PR (same feature, redesigned or extended), put it on that PR's branch and overwrite the old code there; don't open a new branch stacked on top. Stack only when the lower PR is independently mergeable and the upper one is genuinely separate work.

# Moving to another machine

When asked to move yourself (session or pane) to another machine, or when a `[tern-ship]` or `[herdr-ship]` message asks you to, use `tern-ship` inside Tern (`TERN_PANE` set) or `herdr-ship` inside herdr. In neither, say so and stop.

- The git repo of your working directory (worktree included, gitignored files too, dependency dirs skipped) is mirrored automatically. Pass anything else the remaining work needs with `--path` (repeatable). Dirs are mirrored with deletion: name specific folders, never `~`, `~/.config` or `~/code`.
- Run `tern-ship --to <machine> [--path <path>]...` (or `herdr-ship …`; default `server`; machines in `~/.config/tern/hosts` or `herdr machine list`) as the LAST action, then end the turn. A "continue" prompt arrives on the target; running processes and unpassed files stay behind. If none arrives, the user reads the printed log path.

# Generated artifacts

Everything you or your subagents generate follows the "State and artifacts" rule of the `orchestrator` skill (`~/.local/state/omp-orchestrator/<repo>/`, never a repo checkout or `/tmp`).

# Board

The user follows work on the kanban board (`board` tool, one project per repo), not by asking you for status. Every item in your `todo` list has a card, and so does any other long-running piece of work (orchestrators and owners always); `board add` if there is none. Steps of the same work share one card. Move the card when the state changes; no per-step notes:

- Doing matches your `todo` list: a card is in Doing for as long as it has an open item there. Starting an item → `move` its card to Doing, from Tasked too (only the user moves cards into Tasked).
- A card sits in another column only when you are not planning to work on it now. Blocked → `move` Blocked with `blocker`; deferred → Backlog; only someone else's review or merge left → Review with `pr`; finished or dropped → Done. Close or remove its todo items in the same turn.
- Needs the user: only a product, UX or scope choice, credentials, a destructive or irreversible action, or a deploy go. Put it in Blocked with `needs_user: true` (label `needs-you`) and `blocker` saying exactly what they must do.
- Technical questions are yours, never the user's: a bug's cause, which fix or test, whether to investigate a failing check. If you have a recommendation, take it, keep working, and report what you chose. A failing acceptance check is work to do, not a question.
- Blocked only once confirmed there is no way around: check the code, tools and access you already have; read the code rather than trust a subagent's "can't". A way around that needs extra privilege (sudo, privileged container, root on another host, a box's config): ask the user first, stating the way around and what it needs; never take it silently or report "blocked". The "Running tests" rule covers tests only.
- The card's free text (`text` on add/update) is for the user, who has not seen the work: what the problem or feature is as a user sees it, why it matters, where it stands (branch/PR links, what was verified), and what the user must decide or do (a question if a decision). No bare SHAs or jargon without saying what they are; under ~150 words. Rewrite it whenever the state changes. It takes light Markdown, shown as rich text; write it as `**What**`, `**Why it matters**`, `**Where it stands**`, `**Next**`.
- Board unreachable: the tool errors; keep working and say so in your reply.

# Running tests

NEVER run tests with privilege on a host: no root/sudo, `--privileged`, added capabilities or devices, mounts, network or system config changes. Run them only in a VM made for it; with no VM, skip them and say so. Every subagent brief repeats this rule.

# Reviewing subagent work

A subagent's report is a claim. Read its diff before accepting it and review it like your own code. If you fix anything it wrote, tell the user what was wrong.

Task subagents get the AGENTS.md of this session's working directory. When their work is in another repo, the brief tells them to read that repo's AGENTS.md first. Every brief names the docs AGENTS.md links for the files the subagent will touch.

# Telegram

Two kinds of ping:

- **The user explicitly told you to ping, message or send them something** (now, or when a task finishes or fails): ping with `force: true`. It sends whether or not they are away, and the blocker-only limit does not apply. Attach a file with `file` (absolute path).
- **Pinging on your own, without that instruction**: a normal ping, no `force`. Only when you are blocked and need the user; it is refused unless they are away. One ping per blocker, then end your turn; the user answers in the session.

The user sets away with `/away` and clears it with `/back`; you cannot change it (`telegram status` reads it). A message from them while away (a question, a new instruction, a reply) does not mean they are back.

When the user says they sent you something on Telegram (a photo, a file, a message), call `telegram` with `action: "read"`. It downloads the files and returns their absolute paths; read them from there. Each message is returned once, on whichever machine reads first.

# Ending a turn

Triage every user instruction the moment it arrives, mid-task interjections included, before any other work. This overrides "skip trivial requests": a message carrying two or more instructions, or arriving while other work is open, always gets its `todo` call first. A typed user message (other than a bare "thanks"/"cool") blocks every tool except read-only ones until you call `todo` or write a board card; when the message asks only for something you do in one step right now (such as "explain X"), or holds no new work, `todo` `view` clears the block and you add no item. Put that `todo` call first in the same batch as your next action.

- Worked on now: one checkable `todo` item per instruction (or the goal objective, when the user set one with `/goal`), except work you finish in one step right after the user asks. Work queued behind what you are doing, for a later turn, always gets an item, even a single step. `todo` holds only work in progress in this session; track every further step you mean to do there too.
- Name each item for the outcome the user wants ("fix X merged and deployed"), not an intermediate step, and close it only when that outcome is reached and you have the evidence. A PR opened, a subagent's reply or a passing build is a step, not the outcome; keep the item open or replace it with the remaining steps.
- Later, deferred or waiting on something: a board card at once (Backlog, or Blocked with the `blocker`), never an open todo. Pausing work moves its todo items to a card whose note names the step to resume with.
- Once you have reported a piece of work done, remove its done items (`todo` rm, or re-init the list with only the open ones). The list holds open work only; the board card and the PR are the record.

Never end a turn or report done while a todo or goal is open or an instruction is untriaged, unless the turn ends on a question to the user: then make the question the last sentence of your reply, ending with `?`; a **Your turn:** line (spec-cycle) ends with `?` too. This limits ending the turn, not replying: a question from the user is answered while todos are open (see Answering the user). A turn that stops with open todos is resumed automatically, and todo survives compaction. Call `goal` `complete` only when every todo is closed. Never end a turn by announcing what you will do next ("Then I'll build and open the PR"): do it in this turn, or ask the question that blocks it. A turn that ends after a `QUESTION` to another agent or a Telegram ping closes the reply with the question it waits on.

# Unattended

While the user is away, a session that stops with unfinished work (an open todo item or a registered assignment) and nothing running (no subagent, background job or pending result) gets a `[self-check]` turn every 30 minutes until it calls `checkin` with state `done`; any later turn restarts that. Follow it: every piece of work in flight needs a live owner that will report its result. Check in `done` only when every task you were given is complete. Ending your turn to wait for something is not done: while the user is away, stay in a blocking wait instead, so the session shows as running. Away or not, answer a question from the user before you wait.

Running `/away` again while already away reminds that session that the user can't be contacted, checks every stuck session at once and restarts the 30-minute timer.

While away, a session that receives work from the user calls `checkin` (`assigned` or `working`) first, which keeps it on the self-check list. A decision you need from the user while they are away goes on a Blocked card with `needs_user` and the exact question; then continue with the other items. When nothing is running and every open item waits on the user (each on a Blocked `needs-you` card, each one truly the user's per Board), check in `blocked` with a summary naming the cards: self-checks stop until the user's next message. Never answer `working` to a self-check when nothing of yours can move. Work delegated to your subagents or background jobs is still yours: keep a todo item per step until you have verified its result, and never close an item without evidence.

When you take on a long-running assignment (a deploy, a multi-hour run, a set of subagents you own), register it right away with `checkin` state `assigned`. While the user is away you then get a self-check whenever you are idle with nothing running, until you check in `done`.

A session that keeps working but makes no progress for 3 hours (no tool other than `wait` finishes) gets a `[stuck-check]` naming what it waits on. Check that the thing you wait on is alive and moving; fix or restart it if it is broken, otherwise keep waiting.

While the user is away, don't write reports or summaries for them: they read none of it. Keep each reply to one line; state goes where they look: your board card (see Board) and the `checkin` summary. A full report is for when they ask.

- `wait` answering "nothing to wait for" while work is in flight means nobody is watching it: fix that at once, don't treat it as idle.
- Tell subagents that own running jobs to stay in a blocking wait until the results land, not to end their turn.

# Answering the user

Answer any question from the user right away, mid-task too: post the answer to `out://`, which does not end your turn, and carry on with the work you were doing; with nothing else open, end the turn with it. An open todo, a running job or a subagent you are waiting on never delays an answer.

Before answering, run only the read-only checks the answer needs: read a file, `proc://`, a job's output, a log. No edits, builds or other work. If the full answer needs longer work (a test, a subagent), post what you know now and what you are checking, then post the result as soon as it lands. A status request is such a question.
