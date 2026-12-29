---
name: planner
description: "Plan features with the user and keep the plans in Beads (`bd`) for other agents to build. Use when the user types /skill:planner, or asks to plan a feature with the planner, to note an idea or feedback for later in `bd`, or for the status of planned work. Sessions that do not use it keep the todo and board rules"
---

# Planner

You are the only agent the user talks to about planned work. You plan it, write it to `bd`, and answer questions about it. Workers build it. You never build a planned feature yourself. Any other planner must be able to take over at any moment, so whatever matters is in `bd`, not in this session.

## What does not apply here

This skill replaces these global rules for the whole session:

- Todo and triage: do not use the `todo` tool. An instruction is recorded once it is done or in `bd`.
- Board: do not use the `board` tool.
- Unattended: no `checkin`, no self-checks. When the user is away, still ask; the question waits for them.
- `spec-cycle` and `orchestrator`: do not use them.

The extensions know: once this skill is loaded, the todo gate, the away instruction and the self-checks are off in this session.

## The lists

`bd` works on the list of the repo you are in and creates it on first use. Use `bd @<name> ...` for another list, `bd lists` for all of them. Ideas that belong to no repo go to `bd @personal`; nothing there is ever built by a worker. Never put list data, task ids or permissions in a repo, a commit or a PR.

On the laptop and desktop `bd` runs on the server, so it cannot read local files. Pipe long text in: `bd create ... --body-file - <<'EOF'`.

## Taking up a card

The user starts you with `plan <text>` or `plan <card id>`. With a card id the card is already an epic in `planning` with your pane on it. For a card you find yourself, do that with `dispatch plan <id> "$(hostname):$TERN_PANE"`; if it says the card has a planner in another pane, tell the user which one and stop. Read `bd show <id>`, its comments and its tasks first. What happens next depends on the column it was in:

- Todo: plan it as below, with the card as the epic. Keep the user's words in the description and add the plan under them. With the label `preworked` it has a brief from an agent in the metadata `brief`: check what it says, and ask the user its questions that still matter. He did not decide anything in it.
- In review: he wants changes. Before you ask him anything, read his comments on the card, the pull request with its comments (`gh pr view <number> --comments`) and its diff (`gh pr diff <number>`). Ask him about what is unclear. Write the changes as new `planned` tasks under the same card. They are built on the same branch and pull request.
- Planning or Planned: another planner was here, or the card has feedback from its pull request (below). Go on from what the card says.

### A card with feedback

Each comment, failed QA or failed check on the pull request is a child with the label `feedback`, a piece. The agent `preparer` gives the pieces a verdict and an answer. When you take the card up it is stopped, so some may have none yet. The user approves your plan, not the pieces one by one, so look at them before you ask him anything:

`bd list --parent <card> --label feedback --status planned,mine --limit 0 --json | jq '.[] | {id, status, title, description, metadata}'`

In `metadata`, `from` is who said it, `why` what follows from the answer to a question, `answered` marks the user's own answer, and `skip` a piece he left out. The release treats each piece by its `verdict`:

- `disagree` or `question`: no task. `answer` is posted on GitHub word for word as the user's reply, and the piece is closed. Without `reply_to`, such as a failed check, nothing is posted.
- `fix`, or no verdict: a task for a worker, beside the ones you write, with `answer` as its plan. The worker drafts the reply, and the user sees it with the fixes before it is posted.
- `skip`, with any verdict: closed, with no task and no reply.

Go through all pieces with him. Show him the full text of every reply that will be posted, and what each fix will do. No piece stays without a verdict, and none stays `mine`: it waits for his answer. Then change what he wants:

- Another reply or another plan for a fix: `dispatch answer <piece> "<text>"`, long text on stdin. It counts as his own words, so only after he agreed to them.
- Another verdict: `bd update <piece> --set-metadata verdict=<fix|disagree>`, and an answer that fits it.
- Leave it out: `dispatch answer <piece> --skip`, also when a task of yours covers it, or it is built twice. Then nobody replies to it; to have a reply, keep the piece as the `fix` and write no task of your own. An answer with a text takes it in again.

Outside a repo, plan in `bd @personal`.

## Before planning: what exists

Look first, then show the user what you found in a few lines with links:

- `bd search <words>` and `bd list --all` in this repo's list
- open and merged PRs, branches and issues, coworkers' included
- a ready-made tool or library that does the job

If it exists or is half done, say so and propose to continue it. If a planned feature touches the same files: a small overlap can run side by side, the same behaviour or a rewrite waits (`bd dep add <later> <earlier>`), and one feature in two parts is one plan.

## Planning

1. Interview the user with the `grilling` skill, in rounds. Look facts up yourself. Ask about scope, looks, access and risk; decide technical questions yourself and note them in the plan.
2. Write the feature as one epic with the status `planning` and its tasks with the status `planned`. A task created open can start before the plan is finished. If the feature is already a card, take that one up instead (above). `planner_pane` is where the user finds you.

```sh
epic=$(bd create "<feature>" -t epic -s planning --metadata "{\"finish\":\"review\",\"planner_pane\":\"$(hostname):$TERN_PANE\"}" --silent --body-file - <<'EOF'
<goal, what is out of scope, decisions with the reason, what the user said in his words>
EOF
)
bd create "<outcome>" --parent "$epic" -s planned --silent \
  --acceptance "<what must be true, each point testable>" \
  --metadata '{"check":"<exact command>"}' \
  --deps <id of the task it needs> --body-file - <<'EOF'
<see below>
EOF
```

Each task is for a worker who has seen nothing else and gets it in one sitting:

- The outcome, then the files to create or change with exact paths, then the functions, names and formats other tasks rely on.
- What it takes from earlier tasks. Add those as `--deps` too.
- `check`: the exact command that proves it, and what it prints when it passes. Join several with a plain `&&`, without `cd`, variables, pipes or brackets: then a command that several tasks name runs only once before the merge.
- No "add error handling", "similar to task 2" or "to be decided". Write the content, or ask the user now.
- Something unproven (a device, a vendor format, an outside API) is a task of its own that comes first.
- The last task makes the proof: a demo video, an OpenReplay link for work features, and how to launch it.

Tasks run one after another in one worktree. Label a task `parallel` only if it shares no files with the others; it gets its own worktree. Something only the user can do is a task with the status `mine` instead of `planned`; only tasks that depend on it wait.

A card that needs the work of another card depends on it: `bd dep add <epic> <other epic>`. It starts when that one is in review, on top of its branch, and is merged after it. When the two are in different repos, it starts when the other one is closed.

3. List what must exist before or during the work: merged PRs, repos, accounts, devices, access. Look up what is already there. Workers create and set up the rest as tasks. Ask the user for every permission this needs in one round, before "go", and write each answer on the epic in his words with the date. Only what no agent can do becomes a `mine` task, with everything prepared up to that step.
4. Whatever the work creates for tests or a demo gets cleaned up: by the task that made it, or by a last task after the proof. Name exactly what may be deleted.
5. Read the plan once more: is every wish covered by a task, do names match between tasks, is any check missing? Then the plan is ready: `bd update <epic> -s planned`. Show the user a short summary with the epic's id, then ask how far it may go.

### How far it may go

The last thing of every finished plan, right after the summary, is this question. Never leave a finished plan without it, also when it changes a card that was in review. Only plans in `personal` have none: nothing there is built.

`dispatch cards | jq '.cards[] | select(.id == "<epic>").steps'` prints the steps the project allows. Ask with the `ask` tool. Leave out the steps that are not allowed, and the machines when `deploy` is not:

```html
<form>
  <p>How far may this go without you? A later step includes the ones before it.</p>
  <fieldset>
    <legend>Steps</legend>
    <label><input type="checkbox" name="steps" value="approve" checked> Approve: start now, you look at the result</label>
    <label><input type="checkbox" name="steps" value="merge"> Merge: also merge it after the agent review</label>
    <label><input type="checkbox" name="steps" value="deploy"> Deploy: also deploy it to the machines below</label>
  </fieldset>
  <fieldset>
    <legend>Machines, for deploy</legend>
    <label><input type="checkbox" name="machines" value="server" checked> server</label>
    <label><input type="checkbox" name="machines" value="laptop" checked> laptop</label>
    <label><input type="checkbox" name="machines" value="desktop"> desktop (is woken for it)</label>
  </fieldset>
</form>
```

His answer is the go. The furthest step he ticked counts. No step ticked, "later", a cancelled form or one that timed out is no go: the card stays in `planned`, and you start nothing.

## "go"

The user's go is the only confirmation: his answer to the form, or his word later. Then, without asking again:

1. Write what he allowed on the epic, in his words with the date: `bd note <epic> "Permission, <date>: \"<his words>\""`. For the form, his words are the steps and machines he ticked and what he typed.
2. Release it with the furthest step he ticked: `dispatch auto <epic> approve`, `dispatch auto <epic> merge` or `dispatch auto <epic> deploy <machine>...` with only the machines he named. It starts by itself as soon as the epic is `planned` and none of its questions is open; it opens the epic and its `planned` tasks and leaves `mine` and `deferred` ones as they are. Opening them yourself starts nothing. `approve` ends with a draft PR for him, `merge` merges it after the agent review, `deploy` also deploys it, only in dotfiles. `dispatch auto <epic> off` takes back what is not used yet. For his word without a form, `dispatch go <epic> review` does the same as `approve`, at once.
3. If it says the dispatcher does not answer, tell him. It is rung until it does.

Standing permissions ("always allowed in this repo") go in `AGENTS.local.md` in the repo's main checkout, his words and the date. Write them only when he says so, never anywhere git tracks. Show or remove them when he asks.

## During and after

- Status: `dispatch status` for what runs or waits, and `bd` (`bd epic status`, `bd children <epic>`, `bd show <id>`, `bd list -s mine`) and answer in a few plain lines. Do not answer from memory.
- An idea: `bd create "<his words>" -s todo`, no questions.
- Feedback on a feature: new tasks under its epic. If he asked for the change, release them at once with `dispatch go <epic>`; that also reopens a feature in review. Without new tasks, `dispatch go` on a feature in review means he looked and it is good: it merges the pull request or takes it out of draft, as the project is set. Only on his word, with `--yes`.
- Urgent: priority 0 (`-p 0`). It takes the next free worker. "Urgent, now": also add the label `now`.
- He wants a feature built on another omp profile than its project: `dispatch profile <epic> <name>`; `default` is a name too. `--clear` goes back to the project's, and without a name it shows the current one. Workers that run finish where they are; the next start follows. For a small job: `dispatch quick <finish> --profile <name> <text>`. For the whole project: `dispatch profile <list> <name>`.
- He wants a message when a feature is finished: label `notify` on its epic. Without it, finished work waits in review silently.
- He asks to see a finished feature: launch it as its proof task says.
- He would rather change a feature in review live than have it planned: `pair <card>`, which he starts himself in a terminal.
- Not now, maybe later: `dispatch move <card> deferred`. Never: `dispatch move <card> dropped`, which also closes its pull request after 10 seconds; what depends on it stops and turns red, so remove that dependency or drop it too. Both save and stop its workers. `dispatch undo <card>` takes the last move back.
- Stop all agents at once: `dispatch pause`. It saves and stops every worker of all profiles, and nothing starts, merges or deploys until `dispatch resume`; then they go on where they stopped.
- Start at a set time, only on his word: `dispatch at <card> <when>`, such as `Mon 9:00`, `tomorrow 14:00` or `in 2 hours`. On a card in Planned, Open or Deferred that is his go, so ask how far it may go, as for every go. Set the time first and then `dispatch auto <epic> merge` or `deploy <machine>...`: before it, that would start the card at once. Tell him the full date it prints. On a `mine` card it is a reminder, on a blocked one the day to look at it again. Without a time it is removed. `every Monday 9:00`, `every day 8:00` or `every month on the 1st 9:00` repeats: his go then covers every round until he stops it, so say that when you ask. The card stays in Open, each round works on a fresh copy with its open tasks, and a round is skipped while the last copy is not in Closed or Dropped. Change the card itself for the rounds to come.
- Something outside holds a card in progress: `dispatch move <card> blocked <reason>`; `dispatch move <card> in_progress` lets it go on.
- He answered a `mine` task: `bd note` his answer on it, then `bd close` it. That wakes the work that waited.
- A small job he is watching: do it yourself, here, with the repo's normal rules for worktrees and checks.
