---
name: pr-description
description: "How to write or rewrite a PR description, and how to add before/after proof screenshots and screen recordings. Use before drafting any PR body, editing an existing one, or capturing proof images or videos for one."
---

# PR descriptions

A PR body says what changed, why, and shows proof when the change is visible. Keep it simple.
Follow the `writing` skill for prose.

## Reader

Write for a reviewer outside the team that planned the work: another developer, QA, a later
maintainer. They have the repo and the PR, nothing else.

- No internal planning labels: audit item numbers (item 1b, H4, M-o), spec AC ids (AC1.2),
  open-question ids (Q1), agent or owner names, tracker or spec file paths.
- Say the problem and the decision in plain words instead ("VAs with no allowed companies saw
  every company's locations", "owner analytics now refuses VAs").
- Cite only what the reader can open: files, tests, other PRs and issues.

## Sections, in this order

1. `## What`: 1–3 sentences on what the PR changes.
2. `## Why`: 1–3 sentences on the problem it solves.
3. `## Proof`: only when the change is visible.
   - Before/after image tables: `| Before | After |`, with a row label column when there are several pages.
   - Outline the changed element in red. Light theme, 1440 px; add 390 px for phone changes.
   - One-line caption naming what actually differs.
   - At most about 6 pairs. Drop pairs that look the same. Never put the same image in both cells.
   - Before is the base build, After is the PR head, on the same page and state.
   - Interactions (hover, drag, animation) get a short screen recording instead of a still.
   - Non-visual PRs have no Proof section; name the covering test in Notes instead.
4. `## Changes` (optional): short bullets with concrete names (files, components, flags). Only what a reviewer needs.
5. `## Behaviour changes` or `## Notes for the reviewer` (optional): intended behaviour changes, known limits, what's left to another PR (#N), and the test file that covers it.

## Publishing

Open the PR with `gh pr create --draft --body "Draft; body follows."`, write the real body to a
Markdown file, then publish it with the `pr_publish` tool. Never run `gh attach` or
`gh pr edit --body` by hand for a PR body.

1. Put the line `<!-- pr_publish:images -->` where the proof goes, and pass each image or video as
   `images: [{path, label: "before"|"after", caption}]`. Images form a table: same caption = same
   row, the caption is the row label. Videos go below the table as bare URLs, the only form GitHub plays.
2. Call it with the default `dry_run: true`. It reports banned phrases and vale findings with line
   numbers and shows the rendered body. `block` findings refuse publishing; fix them. `warn`
   findings are yours to judge: fix the line unless it is not what the rule means.
3. Call it with `dry_run: false`. It uploads the files with `gh attach`, edits the title and body,
   re-fetches the PR, checks every upload downloads and returns any difference from what you sent.
   It refuses non-draft PRs and other people's PRs unless the user asked and you pass `confirm: true`.

Proof files: images png, jpeg, gif, webp, svg, up to 10 MiB; videos mp4, mov, webm, up to 100 MiB.
Never commit them to the repo or put them in a gist.

## Banned in the body

The list, with the patterns `pr_publish` checks, is [banned.tsv](banned.tsv): SHA tables and
commit maps, review-fix and changelog sections, check result tables, capture-method lines, gist
links and skipped-shot notes, stack-order prose (GitHub shows the base), agent wording, and the
internal planning labels from Reader. Each pattern is `block` (precise, publishing is refused) or
`warn` (shown to you). The patterns catch the common forms; the rule covers all of them.

## Tone

Fragments are fine. Tables only for before/after images; this overrides the `writing` skill's
comparison-table rule for PR bodies.

## Body vs comments

The body holds what, why, proof and notes only. Test runs, logs, e2e comparisons and rerun
evidence go in PR comments, and only when the user approves posting them.

## Before publishing

- `pr_publish` reports every image and video URL as downloaded; fix any it reports as failed.
- Open each before/after pair and check it shows the change.
- Re-read the body against the live diff (`gh pr diff`) so every claim matches the code.

## Example

```markdown
## What
FilterBar keeps the selected filters when you switch tabs.

## Why
Switching tabs reset every filter, so users had to set them again.

## Proof
Selected chips survive the tab switch.

| | Before | After |
|---|---|---|
| Assets, 1440 px | ![](before.png) | ![](after.png) |

## Notes for the reviewer
- Date range still resets; that's #881.
- Covered by `e2e/filter-bar.spec.ts`.
```
