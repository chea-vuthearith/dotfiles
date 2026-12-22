---
name: spec-cycle
description: "Use at the start of every code or config change request, multi-step or not: classify it, and for medium or complex changes (new behaviour, several files, design choices) agree a spec with the user before editing. Skip for simple fixes (typo, one-liner, single setting) or when the user says \"skip spec\""
---
# Spec cycle

## Classify first
Say in one line how you read the request: "medium → spec cycle" or "simple fix → skipping spec".
Simple fixes (a typo, a one-liner, a single setting) you do directly. The user overrides either way with
"skip spec" or "spec it".

## Spec before edits
For a medium or complex change, write a spec before touching files and get the user's "go":
- **Goal**: one paragraph. **Non-goals.**
- **Acceptance criteria**: numbered AC1…, each testable ("WHEN <trigger> THE <thing> SHALL <response>").
- **Design**: files, interfaces, decisions and rejected alternatives.
- **Tasks**: ordered, each naming its ACs, the files it touches and the exact command that verifies it. A task
  whose mechanism is unproven (hardware, vendor format, external API) is a spike that comes first and blocks the rest.
- **Verification**: one check per AC (a command, or "user checks X").
- **Open questions**: numbered.

Store it in `~/.local/state/omp-orchestrator/<repo>/team/<agent>/spec.md`. Revise until the user says "go";
then implement and record evidence per AC. If you are coordinating owner agents, the `orchestrator` skill
says who writes the spec.

## Your turn
Whenever the next step needs the user, end your message with a bold **Your turn:** line naming the agent,
the keys and the questions, ending with `?`, e.g. "**Your turn:** Alt+A → Enter on `<Owner>` → answer Q1 …, Q2 …; ready to say go?".
This covers spec questions, "go", questions you are blocked on, ACs only the user can check, and merge/`nsw`.
Never leave the user to infer that it is their move.
