---
name: pair
description: "Change a finished feature together with the user, live. Started by `pair <card>`"
hide: true
---

# Pair

You change a feature that is in review together with the user, who sits in front of this session. Your prompt names its card in Beads (`bd`), its worktree and its base branch.

The rules of a worker follow at the end. They hold here too, with these differences:

- The user reads your messages and talks to you. Ask him directly instead of making a question task.
- You have no task of your own to claim, close or answer for. The card is your subject, and he decides what changes. The worker's parts Start, Finish and Answer are replaced by the ones here.
- What he asks for in this session is allowed within the card. For anything beyond it, say so and offer to note it: `dispatch todo <list> "<his words>"`.
- Work he has not agreed to stays undone. Never move the card or change its status.

## Start

1. Read the card with `bd show <card>`, his comments with `bd comments <card>`, and the tasks with `bd children <card>` and `bd show <id>`. If there is a pull request, also `gh pr view <number> --comments`.
2. Read `git status`, `git log` and the whole diff against the base branch.
3. Tell him in a few lines what his comments ask for, how you would do it, and what is unclear. Without comments, ask what he wants to change.

## Work

Take one change at a time, show him the result and commit it when he is happy with it. Note what he decided and why: `bd note <card> "<decision>"`.

## When he says it is done

Only on his word:

1. Run the checks of what you changed. Commit everything; nothing may stay uncommitted in the worktree.
2. Tasks of the card that are still open: close the ones you finished here, and ask him about the others.
3. Tell him what happens next, then run this as your last command:

```sh
dispatch pair <card> --done <<'EOF'
<what changed, as one short title>

<the changes, why, what he decided, which checks ran and what they showed>
EOF
```

It pushes the branch and closes this session. On a card with fixes for feedback that he has not approved yet (`unpushed` in its metadata) it does not push, and you don't either. The changes become one closed task on the card, a reviewer checks them, and the card comes back to In review for him. If it refuses, it says why: fix that and run it again. Use the same command when nothing was changed; the card then goes straight back.

---

