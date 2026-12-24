---
name: cook
description: "Grill a plan, idea or card without asking round after round: take your own recommended answers and show the finished decisions at the end. Only the user starts it, by typing /cook"
disable-model-invocation: true
---

# Cook

Read `skill://grilling` and work the same design tree in the same rounds, with the changes below. Look facts up as it says.

The subject is the text the user gave: a plan, an idea or a card id. Read a card with `bd show <id>`. Without text, it is the plan or topic of this conversation.

## Rounds

Do not wait after a round. Take your own recommended answer to every question, except the ones under "Never answer for him", and go to the next round until nothing is open. Recommend what is best for the user, not what is easiest to build.

## Never answer for him

Collect these questions for the end. Go on with what does not depend on them:

- deleting data or repos
- spending money
- new accounts or access
- writing to other people
- merging or deploying
- a choice that is only a matter of his taste and costly to undo when wrong

## The end

Send one message, with one numbering through both parts so that he can change any answer by its number:

1. A table: number, question, chosen answer, short reason. Put the answers he is most likely to see differently first and mark them with **?**.
2. The collected questions, each with your recommendation. Say what waits for the answer.

When he changes or gives an answer, redo everything that depended on it and show what changed.

Decide, do not build: start nothing until he says go. In a `planner` session the result is the plan's decisions; continue with the planner's own steps, which end with its own "go".
