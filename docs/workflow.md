# How to step through every workflow

You write down what you want. A planner plans it with you, workers build it, and you look at the result. Every piece of work is a card on the board.

A card with a red title needs you now. Other cards need you too, but are not red:

- those in Todo, Mine, Planned and Blocked
- those in In review with the tag "changes asked" or "ready to merge"
- some in Planning and In progress

[The board](#cards-that-need-you-but-are-not-red) says what to do with each.

`<card>` in a command is the id of the card, such as `dotfiles-abc`. `<project>` is a name from `bd lists`.

```text
        o                Space o            plan ready         Space g
      Todo ───────────▶ Planning ─────────▶ Planned ─────────▶ Open
                           ▲                                    │ a worker is free
                           │                                    ▼
                           │ Space o: changes            In progress ◀──▶ Blocked
                           │                                    │ built and checked
                           │                                    ▼
                           └─────────────────────────────── In review ─────────▶ Closed
                                                                       Space g

      Mine       only you can do it              Space m c closes it
      Deferred   not now                         Space m f, and back with Space m
      Dropped    not wanted any more             Space d, and back with Space m
```

A quick task (`t`) skips Todo, Planning and Planned.

## I want to ...

| I want to ... | Section |
| --- | --- |
| open the board and move around | [The board](#the-board) |
| write an idea down | [1](#1-note-an-idea) |
| plan a feature | [2](#2-plan-a-feature-with-a-planner) |
| have my plan questioned, or let omp answer the questions itself | [3](#3-grilling-and-cook) |
| get something small done without a plan | [4](#4-small-task-without-a-plan) |
| start a planned card, or let it go on without me | [5](#5-approve-a-plan-and-auto) |
| see what a worker does, write to it, answer a red card | [6](#6-watch-comment-answer) |
| look at finished work, merge it, deploy it | [7](#7-look-at-a-finished-card) |
| have something changed in finished work | [8](#8-ask-for-changes) |
| follow a pull request that coworkers or QA look at | [9](#9-reviews-by-coworkers-and-qa) |
| let one card wait for another | [10](#10-cards-that-wait-for-other-cards) |
| put a card away, or take a move back | [11](#11-mine-blocked-deferred-dropped-and-undo) |
| add a project, or change how its cards end | [12](#12-projects) |
| choose the omp profile | [13](#13-omp-profiles) |
| label a card, or find one | [14](#14-labels-search-and-projects-on-the-board) |
| stop everything, or repair something | [15](#15-stop-everything-and-repair) |
| know what a Telegram message asks of me | [16](#16-telegram-messages) |

## The board

1. Press `alt+w`, then `b`. The board opens over what you have on the screen, on any machine.
2. Move with `j` and `k`. The right side shows the selected card.
3. Press `Space`. A menu lists what this card can do now. A key that is not in the menu does nothing for this card.
4. Press `?` for all keys, and `?` again to close them.
5. Press `Esc` to close the board. `alt+w b` closes it too.

The first time on a new machine, open Switch host with `alt+w h`, choose `server` and trust its key. Until then the board tells you to.

A red title needs you, and the card says why. A yellow title waits, and the card says for what. The top right corner counts the red cards; `]r` and `[r` jump between them.

In the menus `h` goes back. When a question asks for a yes, `Enter` is yes and `h` is no.

The mouse works too: click a card, a menu line or a question, or drag a card to another column.

### Cards that need you but are not red

The number in the corner does not count these cards, and `]r` does not stop at them. Look for them yourself, for example once a day: `Tab` to All projects, then `}` from column to column.

| Column | Which cards | What to do |
| --- | --- | --- |
| Todo | all: nothing starts by itself | plan it: [2](#2-plan-a-feature-with-a-planner) |
| Mine | all: only you can do them | do it, then `Space m c`: [11](#11-mine-blocked-deferred-dropped-and-undo) |
| Planning | the planner is closed, or runs on another machine than the server | `Space o`, or answer it on that machine: [2](#2-plan-a-feature-with-a-planner) |
| Planned | those you did not approve yet | `Space g`: [5](#5-approve-a-plan-and-auto) |
| In progress | "you were working on this": you closed a live session before its end | `Space w`: [8](#8-ask-for-changes) |
| Blocked | something outside holds it, and nothing tells the board when that ends | `Space m i` when it ends: [11](#11-mine-blocked-deferred-dropped-and-undo) |
| In review | the tag "changes asked" or "ready to merge" | [9](#9-reviews-by-coworkers-and-qa) |

Telegram is silent about them, with three exceptions. See [16](#16-telegram-messages).

- A card comes to Blocked by itself.
- A deploy fails, which makes a card in Mine.
- A planner on any machine has a question form open for 5 minutes. A planner that is closed, or that asks in normal text, sends nothing.

## 1. Note an idea

Use it when you think of something and do not want to plan it now.

On the board:

1. Press `o`.
2. Write the idea. The first line becomes the title. `Shift+Enter` makes a new line.
3. Look at the project in the field. `Tab` changes it.
4. Press `Enter`. The card is in Todo and is selected.

In a terminal: `dispatch todo <project> "the idea"`, or inside a repo `bd create "the idea" -s todo`. An idea without a project goes to the project `personal`; no worker ever builds anything there.

With a planner: say "note this for later". It writes the card without questions.

How it ends: the card stays in Todo until you plan it. Nothing starts by itself.

Undo: `Space d` drops it. If you close the field without sending, the text is kept; `o` brings it back.

## 2. Plan a feature with a planner

Use it for anything with choices to make.

1. Start the planner:
   - From the board: select a card in Todo and press `Space o`. A tab on the server opens, with the card list on the left and the planner on the right.
   - From a terminal, in the repo: `plan what you want`, or `plan <card>` for a card that exists. `plan <card>` also takes a card in Planned.
2. The card moves to Planning. The planner first tells you what already exists.
3. Answer its questions. They come in rounds, each with a suggested answer. Say "yes" to take it.
4. You may leave. When the planner waits for you, the card turns red with "Answer the planner". Open the card with `Enter` and press `Enter` again, or press `Space o`, to go to it. The board sees this only for planners on the server. The red card sends no Telegram message, and neither do questions in normal text. A question form does, on any machine, when it is open for 5 minutes: "⏳ ... waiting on your answer". The question in step 5 is such a form.
5. The planner shows a summary and the card moves to Planned. Then it asks how far the card may go without you:

   | You tick | What happens |
   | --- | --- |
   | Approve | It starts now. You look at the result. |
   | Merge | It also merges after the agent review. |
   | Deploy | It also deploys to the machines you tick. Only in dotfiles. |
   | nothing | It stays in Planned. See [5](#5-approve-a-plan-and-auto). |

   Steps your project does not allow are not in the question.

When to close the planner: after that answer. The plan is on the card, so any other planner can go on with it. If you close it earlier, the card stays in Planning, and `Space o` opens a new one.

Stop it: `Space m f` defers the card, `Space d` drops it.

To change only the text of a card, press `Space i`. nvim opens; save and quit. A card that has started cannot be edited. The board then offers a comment.

## 3. Grilling and /cook

Use grilling to test a plan with hard questions. Use `/cook` when you trust the suggested answers and only want to correct the result. A planner grills you by itself, so you need these for other talks.

Grilling, in any omp session:

1. Type `/skill:grill-me` and what it is about, or say "grill me".
2. Answer each round. "Yes" takes the suggested answer.
3. It stops when no question is open. It builds nothing until you say go.

`/cook`:

1. Type `/cook` and a plan, an idea or a card id. Without text it takes what you were talking about.
2. omp answers its own questions and shows one table of decisions. Those you are most likely to change come first, marked with `?`.
3. Below the table are the questions it never answers for you: deleting data, spending money, new accounts or access, writing to people, merging or deploying, and costly matters of taste.
4. Change an answer by its number, such as "4: no, use the old one". It shows what else changed.

How it ends: with your go. In a planner session its question about how far the card may go comes next.

## 4. Small task without a plan

Use it for work you can say in one or two sentences.

| End | Board | Terminal |
| --- | --- | --- |
| You look at it in In review | `tt` | `t fix the typo in the readme` |
| It is merged after the agent review | `tm` | `tm fix the typo in the readme` |
| It is merged and deployed | `td` | `tmd fix the typo in the readme` |

1. On the board press the two keys, write the task, check the project (`Tab` changes it) and press `Enter`. In a terminal type the command inside the repo, or name the project in the text.
2. The card is in Open and starts when a worker is free. The answer names the card and how it ends.
3. The worker asks you nothing. It takes the simplest choice and notes it on the card.

The end you get can be less than you asked for: in a repo of somebody else it is always In review, and only dotfiles is deployed. The answer says so. A deploy goes to the server and the laptop. The desktop is left out, because it is off on purpose.

If the worker cannot do it, the card comes to In review in red and says why.

Stop it: `Space m f` or `Space d`. To take only the merge back while it runs: `Space A`, `m`, `Enter`, or `dispatch auto <card> off`.

In a terminal, put text with an apostrophe in double quotes: `t "don't show the old menu"`.

## 5. Approve a plan, and auto

Approve a card in Planned:

1. Open it with `Enter` and read the plan.
2. If it has questions, answer them first. See [6](#6-watch-comment-answer).
3. Press `Space g`. In a terminal: `dispatch move <card> open`.
4. The card is in Open. It moves to In progress when a worker starts.

Undo: `u`, or `dispatch undo <card>`. The card goes back to Planned and its worker stops.

Auto lets a card go on without you. Set it before or during the work:

1. Press `Space A`.
2. Press `a` for approve, `m` for merge or `d` for deploy. A later step ticks the ones before it.
3. Press `Enter`.
4. For deploy, choose the machines: `s` server, `l` laptop, `d` desktop, `a` all. The question comes a moment after the last letter. Press `Enter` for yes.

| Step | What it does | When you can set it |
| --- | --- | --- |
| Approve | Starts the card once, as soon as its plan is ready and no question is open | Planning, Planned |
| Merge | Merges after the agent review | Planning to In progress, in projects that merge |
| Deploy | Merges, then deploys to the machines you chose | the same, only dotfiles |

In a terminal: `dispatch auto <card> approve`, `dispatch auto <card> merge`, `dispatch auto <card> deploy server laptop`. Without a step it shows what is set.

Take it back: untick the step in `Space A` and press `Enter`. If the menu offers only Off, press `o` and `Enter`. In a terminal: `dispatch auto <card> off`.

## 6. Watch, comment, answer

Watch a worker:

1. Select the card. The right side shows what its worker does, live.
2. `K` scrolls up in it, `J` down.
3. In a terminal, `dispatch status` lists what runs and what waits for you.

Write to it:

1. Press `Space c` and write. `Shift+Enter` makes a new line.
2. Press `Enter`. The worker reads it while it works. The board tells you when the worker did not get it.
3. `Esc` leaves the field, and the text stays in it.

In a terminal: `dispatch comment <card> "text"`. A comment stays on the card and never goes to GitHub. A card with its planner on the server has no field; write in the planner.

Answer a red card that has questions:

1. Open the card with `Enter`. `j` and `k` go from question to question.
2. Press `Space a`, write the answer and press `Enter`. The answer is kept, not sent yet.
3. To leave a question without an answer, press `Space x`. Press it again to change your mind.
4. Press `Space g` to send all answers. The card goes on. On a card in Planned or In review, the same key also approves it.

In a terminal: `dispatch answer <question> "text"` or `dispatch answer <question> --skip`. `dispatch status` shows the ids of the questions.

A sent answer cannot be taken back. Write a comment to correct it.

## 7. Look at a finished card

A finished card is in In review with the text "Look at the result". An agent has reviewed it already. If that review was not finished, the card says so.

1. Open the card with `Enter` and read what was done. `Space b` opens the pull request, `Space Y` copies its link.
2. Choose:

| Result | Key | Terminal |
| --- | --- | --- |
| Good, in a project that merges | `Space g` merges and closes the card | `dispatch go <card>` |
| Good, deploy it too (dotfiles) | `Space G`, then the machines | `dispatch ship <card> server laptop` |
| Good, in a project that ends in review | `Space g` takes the pull request out of draft. It is not merged | `dispatch go <card>` |
| Not good yet | See [8](#8-ask-for-changes) | |
| Not wanted | `Space d` | `dispatch move <card> dropped` |

3. A question says exactly what will happen. Press `Enter` for yes. In a terminal, type `y`.

After a merge the card is in Closed. `.` shows that column. After a deploy, the result of each machine is a comment on the card. `all` in place of the machine names takes all three; the desktop is woken when it is named.

If the branch conflicts with the main branch during the merge, or a check fails, a worker repairs it, an agent reviews it again and it is merged. After three such repairs the next one becomes a question to you.

A merge cannot be undone from the board. Make a new card that takes the change back.

## 8. Ask for changes

A comment on a card in In review only keeps the text. Nothing starts from it. To get a change, use one of these:

| | With a planner | Live with a worker |
| --- | --- | --- |
| Use it for | several changes, or later | one you want to watch and try |
| Key | `Space o` | `Space w` |
| Terminal | `plan <card>` | `pair <card>` |

With a planner:

1. Write your points as comments if you like (`Space c`), then press `Space o`.
2. The card moves to Planning. The planner reads your comments and the pull request, and asks what is unclear.
3. It writes the changes as new tasks on the same card. Answer how far they may go, as in [2](#2-plan-a-feature-with-a-planner).
4. Workers build them on the same branch and pull request. The card comes back to In review.

If you press `Space g` on a card in In review that has new tasks, it starts these tasks. The question says so.

Live with a worker:

1. Press `Space w`. A tab opens with a worker in the worktree of the card. The card is in In progress as "you + worker", and nothing else starts on it.
2. Say what to change, look, and say what is next.
3. Say "done". The worker pushes the branch and closes the session. A reviewer checks the changes, and the card comes back to In review.

If you close the tab before that, the card stays in In progress. `Space w` or `pair <card>` goes on with the same talk. Working live turns auto off, so you always look at the result.

Merge conflicts: a conflict on a card that sits in In review is not repaired by itself. Ask for it in one of these two ways, or press `Space g` in a project that merges; then a worker repairs it during the merge.

## 9. Reviews by coworkers and QA

Use it in projects that end in review. The board asks GitHub every 5 minutes.

1. Press `Space g` on the finished card. Its pull request is out of draft.
2. Read the tag on the card:

   | Tag | What it means | What you do |
   | --- | --- | --- |
   | coworker review | Nobody has approved it yet | wait |
   | changes asked | A coworker or QA wants changes | step 3 |
   | QA | Approved; the QA label is missing | wait |
   | ready to merge | Everything is there | merge it on GitHub, or wait for who merges there |

   None of these tags turns the card red or sends a message, not even "changes asked" and "ready to merge". `]r` does not find them. Look at the tags in In review yourself, on All projects.

3. For changes, press `Space b` to read them, then `Space o` or `Space w` as in [8](#8-ask-for-changes). `Space w` works only on cards that our workers built. Answer your coworkers on GitHub yourself.

   When QA fails after the pull request is merged, the tag is "changes asked" too, but `Space w` is refused with "is merged already". Use `Space o`: the changes then get a new pull request.
4. When the changes are done, the card turns red. Look, and press `Space g`.

In a project that merges, a card gets the tag "changes asked" too when somebody asks for changes. It is then no longer red.

How it ends: when the pull request is merged on GitHub, the card closes. If the project uses QA labels, it closes when QA passed. If somebody closes the pull request without a merge, the card turns red and asks whether to drop it.

Open pull requests that have no card:

1. `dispatch adopt <project>` prints the cards it would make. It changes nothing.
2. `dispatch adopt <project> --yes` makes them. From then on every new pull request of yours there gets a card by itself. Drafts go to Deferred.

## 10. Cards that wait for other cards

Use it when one card needs the work of another.

1. Tell the planner, or run `bd @<project> dep add <later card> <earlier card>`. `<project>` is the project of the later card, also when the earlier card is in another one.
2. The later card says "waits for" and the name of the other card. `gd` jumps to that card, `ctrl+o` comes back.
3. In the same repo, the later card starts when the earlier one is in In review. It is built on top of that branch and is merged after it. In another repo it starts when the earlier one is closed.

If you approve the later card first, its question says it is merged as soon as the earlier one is.

If you drop the earlier card, the later one turns red. Drop it too, or remove the link: `bd @<project> dep remove <later card> <earlier card>`, again with the project of the later card.

## 11. Mine, Blocked, Deferred, Dropped, and undo

| Column | Use it for | Put it there | Get it out |
| --- | --- | --- | --- |
| Mine | what only you can do | `o`, write, `Alt+Enter` | `Space m c` when it is done |
| Blocked | something outside holds a card in In progress | `Space m b`, write what holds it, `Enter` | `Space m i` |
| Deferred | not now | `Space m f` | `Space m`, then the key in the next table |
| Dropped | never | `Space d` | `Space m`, then the key in the next table |

A card in Deferred or Dropped goes back only to where it came from:

| It came from | Key | Terminal | Where it is then |
| --- | --- | --- | --- |
| Todo | `Space m t` | `dispatch move <card> todo` | Todo |
| Mine | `Space m m` | `dispatch move <card> mine` | Mine |
| Planning | `Space m l` | `dispatch move <card> planning` | Planning |
| Planned | `Space m e` | `dispatch move <card> planned` | Planned |
| Open, In progress or Blocked | `Space m o` | `dispatch move <card> open` | Open, or In progress if work on it had started |
| In review | `Space m v` | `dispatch move <card> in_review` | In review |
| Deferred, and then dropped | `Space m f` | `dispatch move <card> deferred` | Deferred; bring it back from there |

`Space m` shows the key that works for the card. A card that you had moved to Blocked is not held any more when it comes back. If something still holds it, press `Space m b` again. A card that came to Blocked by itself goes there again while all that is left still waits.

The other moves in a terminal:

- `dispatch mine <project> "text"` makes a card in Mine, and `dispatch move <card> closed` closes it.
- `dispatch move <card> blocked "what holds it"` puts a card in Blocked, and `dispatch move <card> in_progress` gets it out.
- `dispatch move <card> deferred` and `dispatch move <card> dropped` put a card away.

What else to know:

- Deferred and Dropped save the work and stop the workers. The card goes on where it stopped.
- A card also comes to Blocked by itself when all that is left needs you or something outside. A question in it is red. After your answer it goes on.
- Dropping a card closes its pull request after 10 seconds. If you undo it later, the pull request is still closed. `Space g` opens it again.
- Closed and Dropped are hidden. `.` shows and hides them.

Undo: `u` takes your last move on the board back. In a terminal: `dispatch undo <card>`. An approved merge is not a move and cannot be undone.

## 12. Projects

Add a project:

1. Press `P`, then `a`. On All projects, `P` first asks for the project; choose "Add a project" there.
2. Paste the link to GitHub, or `OWNER/REPO`, and press `Enter`.
3. Choose the omp profile and press `Enter`.
4. The repo is cloned on the server and the board shows the new project. A large repo takes minutes. You can close the board meanwhile.

In a terminal: `dispatch project add <link> --profile default`. If it fails, nothing is left behind. The board keeps the link; `P a` opens it.

Choose how the cards of a project end:

1. Show the project with `Tab` and press `P`, then `e`.
2. Press `m`: approving merges the pull request. Press `d`: approving only takes it out of draft. New projects start with `d`.

In a terminal: `dispatch project ending <project> merge` or `review`. Undo: choose the other one.

## 13. omp profiles

A profile has its own logins and usage limit. Workers and planners of a card use the profile of the card, else that of its project.

| For | Board | Terminal |
| --- | --- | --- |
| a project | `P`, `p`, choose | `dispatch profile <project> <name>` |
| one card | `Space p`, choose | `dispatch profile <card> <name>` |
| back to that of the project | `Space p`, "As the project" | `dispatch profile <card> --clear` |
| see all projects | | `dispatch profile` |

A worker that runs finishes on its old profile. The next start uses the new one.

`omp` in a repo uses the profile of the project by itself. `omp --profile <name>` uses another one.

Make a new profile:

1. Add its name to `ompProfiles.names` in `modules/base/ai/profiles.nix`. `tm` with that sentence does it.
2. Deploy to every machine.
3. On the server run `omp --profile <name>` and log in with `/login`. Do the same on each machine where you use it.
4. Give it to a project as above.

## 14. Labels, search, and projects on the board

- One project or all: `Tab` goes to the next project, `Shift+Tab` to the previous one. All projects is one of them.
- Search: press `/`, type a part of the title, id, project or label, and press `Enter`. It finds cards in every project and also in Closed and Dropped. `ctrl+o` goes back to where you were, `ctrl+i` forward again.
- Labels: press `Space l`. `Enter` sets or removes the chosen label, and "New label" makes one. `Esc` leaves. In a terminal: `dispatch tag <card> +name` and `dispatch tag <card> -name`. Labels change nothing for the workers.

Two labels and the priority do steer the work. They are set only in a terminal, and the board does not show the labels.

A Telegram message when the card is finished: `bd @<project> label add <card> notify`.

To make a card urgent, change its tasks. The same commands on the card itself do not reach them.

1. `bd @<project> children <card>` shows the card on the first line and its tasks below it. Do the next steps for each task that has not started. Its sign is `◇` in a card in Planned and `○` in a released card.
2. Only if it cannot wait for a free place: `bd @<project> label add <task> now`. It then takes a place at once and pauses another worker for it.
3. `bd @<project> update <task> -p 0`. Without the label it takes the next free place.

## 15. Stop everything, and repair

Stop all workers:

1. Press `!` on the board, or run `dispatch pause`. It asks nothing. Every worker stops and its work is saved. A merge or deploy that runs is finished first.
2. To go on, press `!` again and `Enter`, or run `dispatch resume`. The workers go on where they stopped.

Planners and live sessions are not stopped.

More or fewer workers: `+` and `-`, or `dispatch workers 4`. From 1 to 10. With fewer, the running ones finish first.

| What you see | What to do |
| --- | --- |
| "waits for a free place" | Wait, or press `+` |
| "waits for free memory" | Wait, or close programs on the server |
| A profile is at its usage limit | Wait. It goes on at the time shown. After a new login or a reset: `dispatch resume <profile>` |
| "The dispatcher ... is stopped" | On the server: `systemctl --user restart dispatcher-<profile>`. Log: `journalctl --user -u dispatcher-<profile> -e` |
| "Not connected" | The board tries again by itself. Check that the server is on |
| "Agents are stuck" | Three workers gave up. Read the card, then answer the question with what they should do |
| "Could not finish" | The merge failed three times. Read the reason, repair it, then `Space x` and `Space g` to try again |
| "Nothing moves" | No task of the card runs, can start or waits for you. See below |
| "Could not follow ..." | The card is built on the card it names, and bringing the two together failed three times. Open the card, read the error and repair it, then `Space x` and `Space g` to try again. In In review `Space g` also approves the card. To only try again there: `dispatch answer <question> --skip`, with the id from `dispatch status` |
| A card "Deploy main to ..." in Mine | See below |

Nothing moves. No agent reads your answer to this question, so change what holds the card first:

1. Open the card with `Enter`. The question lists every task that is left, with its status and what it depends on.
2. Repair what holds it:
   - A task of this card is needed but has the status `todo`: `bd @<project> update <task> -s open`.
   - It waits for another card that is not planned or approved yet: plan and approve that card first, as in [2](#2-plan-a-feature-with-a-planner).
   - It waits for something that will not be done: `bd @<project> dep remove <task or card> <what it waits for>`.
   - The question says "does not start": repair the error behind it.
   - You do not want the card any more: `Space d`. Skip step 3.
3. Press `Space x`, then `Space g`. This closes the question, and the card goes on. If still nothing moves, the question comes back after about a minute.

A deploy failed. The merge is done, and the deploy is not tried again by itself:

1. Open the card "Deploy main to ..." in Mine. It says which machine and names the log.
2. Read the log on the server and repair the cause. A cause in the code is a new card.
3. On the server or the desktop run `~/dotfiles/scripts/deploy.sh server`, with the names of the machines that are missing. With `--dry-run` before the names it only prints the steps.
4. When it says `done`, close the card with `Space m c`.

`skipped` means the desktop failed first, so the others were not tried. `unreachable` means the machine was off.

## 16. Telegram messages

| Message | What it means | What to do |
| --- | --- | --- |
| 🔴 project, title, reason | A card turned red. Several can be in one message, about a minute after it happened | Open the board, press `]r`, and do what the reason says: [6](#6-watch-comment-answer) or [7](#7-look-at-a-finished-card) |
| 🟠 ... is blocked | All that is left waits for something outside | When it is there, `Space m i` |
| 🟢 ... is finished | A card with the label `notify` is closed | Nothing |
| 🔴 ... is merged, but not deployed everywhere | A deploy failed | [15](#15-stop-everything-and-repair) |
| 🔴 The dispatcher of the omp profile ... has not answered for 10 minutes | Its projects get no new work | Restart it: [15](#15-stop-everything-and-repair) |
| 🔴 server: ... failed | A service on the server failed | Read the log it names |
| ⏳ machine · folder: waiting on your answer (5 min), and the question | A question form in an omp session, for example of a planner, is open for 5 minutes. It comes whether you are away or not | Answer the form in that session. Then type `/back` in any omp session on that machine, see below |
| 🚨 machine · folder, and a text or a file | An agent in an omp session writes to you: you asked it to, or it is blocked while you are away | Read it. If it needs something, answer in that session; the agent does not see a reply on Telegram |
| 💥 machine · folder, omp crashed (exit code ...) in "..." and came back by itself | omp crashed and opened the session again. Only the first crash within an hour sends this | Nothing |
| 💥 machine · folder, omp crashed (exit code ...) in "..." and did not come back. To resume it: omp ... | omp crashed too often, or could not open the session again | Run the command it names on that machine, in that folder |

The ⏳ message also marks you as away on that machine, as `/away` does. Until you type `/back` there, agents on it may write to you when they are blocked, and sessions that stopped with unfinished work are told to go on. An answer to the form does not end this.

When a planner waits for you, only an open question form sends a message, the ⏳ one. The red card "Answer the planner" and questions in normal text send nothing. For the other cards without a message, see [cards that need you but are not red](#cards-that-need-you-but-are-not-red).

While everything is paused with `!` or `dispatch pause`:

| Message | During the pause |
| --- | --- |
| 🔴 project, title, reason | Held back. It comes about a minute after you go on, if the card is still red |
| 🟠 ... is blocked | Held back until you go on |
| 🟢 ... is finished | Comes only for a merge or deploy that ran when you paused and is finished first. Others come after you go on |
| 🔴 ... is merged, but not deployed everywhere | Comes: a deploy that ran when you paused is finished |
| 🔴 The dispatcher ... has not answered for 10 minutes | Comes |
| 🔴 server: ... failed | Comes |
| ⏳ ... waiting on your answer | Comes: omp sends it, not the dispatcher |
| 🚨 machine · folder | Comes: omp sends it, not the dispatcher |
| 💥 ... came back by itself | Comes: omp sends it, not the dispatcher |
| 💥 ... did not come back | Comes: the shell sends it, not the dispatcher |

## Keys and commands

Keys of the board:

| Key | What it does |
| --- | --- |
| `alt+w b` | open or close the board |
| `Esc` | close the board |
| `?` | all keys |
| `j` `k` | next, previous card; in an open card the next, previous question |
| `{` `}` | previous, next column |
| `gg` `G` | first, last card |
| `ctrl+d` `ctrl+u` | half a page down, up |
| `Enter` or `l` | open the card; `Enter` again goes to its planner |
| `h` | out of the card, back in a menu |
| `J` `K` | down, up in what the worker does |
| `]r` `[r` | next, previous red card |
| `gd` | the card it waits for |
| `ctrl+o` `ctrl+i` | back, forward through your jumps |
| `Tab` `Shift+Tab` | next, previous project |
| `/` | find a card |
| `.` | show or hide Closed and Dropped |
| `o` | new idea; `Alt+Enter` puts it in Mine |
| `tt` `tm` `td` | quick task: review, merge, deploy |
| `u` | undo the last move |
| `P` | the project: `p` profile, `e` ending, `a` add one |
| `!` | stop every worker, or let them go on |
| `+` `-` | more, fewer workers |

Keys after `Space`:

| Key | What it does |
| --- | --- |
| `g` | send the answers, approve the plan or the result |
| `G` | merge and deploy to the machines you choose |
| `m` | move it: `c` Closed, `o` Open, `b` Blocked, `i` In progress, `f` Deferred, `d` Dropped, `t` Todo, `m` Mine, `l` Planning, `e` Planned, `v` In review |
| `c` | comment |
| `i` | edit the description |
| `a` `x` | answer, skip the question |
| `A` | auto |
| `b` `Y` | open the pull request, copy its link |
| `d` | drop it |
| `p` | omp profile |
| `l` | labels |
| `o` | plan it, or go to its planner |
| `w` | work on it live with a worker |

Commands:

| Command | What it does |
| --- | --- |
| `plan <text or card>` | open a planner |
| `pair <card>` | work live on a card in In review |
| `t` `tm` `tmd <text>` | quick task: review, merge, deploy |
| `dispatch todo <project> <text>` | new idea |
| `dispatch mine <project> <text>` | new card in Mine |
| `dispatch move <card> <column>` | move it |
| `dispatch undo <card>` | take its last move back |
| `dispatch auto <card> [step]` | how far it goes without you |
| `dispatch go <card>` | approve the result |
| `dispatch ship <card> <machine>...` | merge and deploy |
| `dispatch comment <card> <text>` | comment |
| `dispatch answer <question> <text>` | answer; `--skip` closes it without one |
| `dispatch edit <card>` | edit the description |
| `dispatch tag <card> +name` | set a label; `-name` removes it |
| `dispatch profile [project or card] [name]` | omp profile |
| `dispatch project add <link>` | new project |
| `dispatch project ending <project> [merge or review]` | how its cards end |
| `dispatch adopt <project> [--yes]` | cards for your open pull requests |
| `dispatch status` | what runs and what waits for you |
| `dispatch workers [number]` | how many workers may run |
| `dispatch pause`, `dispatch resume` | stop all workers, go on |
| `bd lists` | the projects |
| `bd search <words>` | find a card in this repo |
| `bd @<project> show <card>` | everything about a card |
| `bd @<project> dep add <later card> <earlier card>` | let a card wait for another; the project is that of the later card |
| `bd @<project> dep remove <later card> <earlier card>` | remove that link |

## Not there yet

- Feedback from coworkers and QA that comes to you with a plan and drafted replies.
- Changes planned on a card that `dispatch adopt` made do not go into its pull request yet.
- Start times, repeating cards and reminders.
- Prework: a short brief on your ideas when nothing else is to do.
- Putting a project away, and the short commands `trpa` and `trrm`.
- Setting the QA labels of a project from the board.
- Cards that build on each other as a stack on GitHub.

Work projects today: their cards are mostly still on the old board. The sections above hold for a work project once its cards are here.
