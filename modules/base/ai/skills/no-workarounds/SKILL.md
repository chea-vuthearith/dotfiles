---
name: no-workarounds
description: "Use when writing a spec, planning or implementing a code change, briefing a subagent, or reviewing a diff (yours, a subagent's or a PR). Stops workarounds: code in one layer that compensates for a missing capability in another, stopgaps that become permanent, and second ways of doing something that already exists"
---
# No workarounds

A workaround is code that keeps something working without fixing the reason it was broken. Each one
looks tidy on its own; the damage comes from copies. Agents follow the code that is already there,
so one stopgap becomes the pattern every later change reuses.

Example: the server capped list pages at 1000 rows, so the client got a helper that downloaded every
page and merged them. Later lists reused it, ignored the page in the URL, and showed the wrong rows.
The fix was server-side: one request per page for lists, search for pickers, counts from the server.

## Ask before writing code
Answer these in the spec (or in one line for a small change) before editing:
1. **Which layer owns the problem?** Fix it there. If the client is doing the server's job, change the
   server. If a test needs a sleep, fix the race.
2. **Does this already exist?** Search for an existing helper, component, endpoint or pattern. Reuse it
   or replace it everywhere; never add a second way.
3. **Is the existing pattern itself a workaround?** "Matches existing code" is not a reason when the
   existing code is the hack. Say so and fix it, or flag it.
4. **What does it cost at 100× the data?** Lists, pickers and charts must hold with large companies,
   long names and deep links (`?page=N`), not only the seed data.

## Red flags
Stop and rethink when a change does any of these:
- Downloads every page or row to filter, sort, page or count on the client.
- Walks a paged or cursor API one request at a time to fill a dropdown or chart.
- Ignores or overwrites a parameter it was given (page, filter, company).
- Adds a second paging style, hook, component or endpoint beside one that does the same job.
- Adds compatibility code that the "Backwards compatibility" rule in `RULES.md` does not allow, or wraps an old API
  with one caller left. Migrate the caller and delete the wrapper.
- Catches an error and carries on, or shows a generic message for every error.
- Waits a fixed time (`sleep`, `setTimeout`, `waitForTimeout`) instead of waiting for the event.
- Grows an allowlist, a lint ignore or a type cast to get a check to pass.
- Leaves a comment that contradicts the code, or `TODO` / `for now` / `until …` / `temporary`.
- Mirrors server data into local state and syncs it with effects.
- Shows sample or hardcoded data on a page users can reach.

## When a stopgap is unavoidable
Only with the user's agreement, and only with all three:
- An issue number and the condition that removes it, in a one-line code comment.
- A guard that stops copies (a lint rule, a test, or a check script that fails on new uses).
- A task in the current plan to remove it. A stopgap with no removal task is a permanent design.

## Briefing subagents
Every brief for a change includes: "Fix the cause in the layer that owns it. No workarounds,
shims or second ways of doing the same thing. If the existing code is a workaround, say so in your
report instead of copying it." Subagents start blank and copy whatever pattern they find first.

## Reviewing
Review the design, not only correctness. For each change ask:
- Is any layer compensating for another? Name the layer that should change.
- Does it add a second way of doing something that exists?
- Does it reuse a pattern that is itself a workaround?
- Would it break with much more data, long text or a deep link?
- Does any temporary code have an issue, a removal condition and a guard?

Report a workaround as a finding even when the code is correct and the tests pass.
