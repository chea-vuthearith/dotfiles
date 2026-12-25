// Run by the build of omp-agent-src (../../omp-typecheck.nix), or: bun card-badges.test.ts

import assert from "node:assert/strict";
import { badges, type Card, hoverCard, type Mention } from "./card-badges";

const card: Card = {
  id: "dotfiles-i0d",
  title: "The board as a popup, drawn on the machine you sit at",
  desc: "",
  column: "in_progress",
  repo: "dotfiles",
  red: null,
  wait: null,
  review: null,
  profile: { name: "default" },
  pr: null,
  tasks: [
    { id: "dotfiles-i0d.4", title: "It opens fast", state: "open" },
    { id: "dotfiles-i0d.41", title: "It closes", state: "closed" },
  ],
};
const other: Card = { ...card, id: "ginav2-9cj", title: "Lab | *day* <b>", red: "Look at the result", tasks: [] };
const known = new Map<string, Mention>([
  [card.id, { card }],
  [other.id, { card: other }],
  ...card.tasks.map((step): [string, Mention] => [step.id, { card, step }]),
]);
const draw = (text: string, streaming = false) => badges(text, (id) => known.get(id), streaming, 40);
const CARD = "●\u00a0The board as a popup, drawn on the…";
const STEP = "●\u00a0It opens fast";
const ID = "●\u00a0dotfiles-i0d";

function shows(text: string, wanted: string, streaming = false) {
  const { text: drawn, marks } = draw(text, streaming);
  assert.equal(drawn.replace(/[\u200b\u200c\u2060]/g, ""), wanted);
  for (const { t, from, to } of marks) assert.equal(drawn.slice(from, to), t, `the mark ${t} stands beside its text`);
}
const untouched = (text: string, streaming = false) => {
  shows(text, text, streaming);
  assert.equal(draw(text, streaming).marks.length, 0);
};

// prose, inline code, two in one sentence, a table cell
shows("Look at dotfiles-i0d.", `Look at ${CARD}.`);
shows("**dotfiles-i0d:** _dotfiles-i0d_ (dotfiles-i0d), dotfiles-i0d's", `**${CARD}:** _${CARD}_ (${CARD}), ${CARD}'s`);
shows("Look at `dotfiles-i0d` now", `Look at ${CARD} now`);
shows("First dotfiles-i0d, then ginav2-9cj", `First ${CARD}, then ●\u00a0Lab ¦ ∗day∗ <b>`);
shows("| card | state |\n|---|---|\n| dotfiles-i0d | open |", `| card | state |\n|---|---|\n| ${CARD} | open |`);
shows("- one\n\n    dotfiles-i0d in the list", `- one\n\n    ${CARD} in the list`);
shows("```\ndotfiles-i0d\n```\ndotfiles-i0d", `\`\`\`\ndotfiles-i0d\n\`\`\`\n${CARD}`);

// untouched
untouched("```sh\nbd show dotfiles-i0d\n```");
untouched("- a\n  ~~~\n  dotfiles-i0d\n\n  dotfiles-i0d\n  ~~~");
untouched("```\ndotfiles-i0d", true);
untouched("Text\n\n    dotfiles-i0d\n\n    dotfiles-i0d");
untouched("Run `bd show dotfiles-i0d` or ``x ` dotfiles-i0d``");
untouched("[dotfiles-i0d](https://example.com) [see dotfiles-i0d][1] ![dotfiles-i0d](a.png)");
untouched("[1]: https://example.com/a dotfiles-i0d".replace(" dotfiles-i0d", "?b=dotfiles-i0d"));
untouched("https://example.com/dotfiles-i0d https://example.com/?a=(dotfiles-i0d) <https://a.b/dotfiles-i0d>");
untouched("/tmp/dotfiles-i0d ~/dotfiles-i0d/a ./a+dotfiles-i0d src/dotfiles-i0d dotfiles-i0d/src dotfiles-i0d.md");
untouched("dotfiles-xyz dotfiles-i0d.9 so-called");
untouched("my-dotfiles-i0d dotfiles-i0d-old dotfiles-i0dx xdotfiles-i0d a_dotfiles-i0d dotfiles-i0d_a --card=dotfiles-i0d");

// Tern draws a mark wherever its text stands: two cards never share one, nor does a title in the reply
const texts = new Map(draw("dotfiles-i0d ginav2-9cj dotfiles-i0d").marks.map((mark) => [mark.t, mark.hovercard]));
assert.equal(texts.size, 4);
assert.ok(!texts.has("●") && !texts.has("The board as a popup, drawn on the…"));

// a step has its own title, and a click opens its card
shows("dotfiles-i0d.4 is next", `${STEP} is next`);
assert.equal(draw("dotfiles-i0d.4").marks[1]?.href, "beads-board:show/dotfiles-i0d");

// the title is there already
shows("dotfiles-i0d: The board as a popup, drawn on the machine you sit at", `${ID}: ${card.title}`);
shows("**The board as a popup, drawn on the machine you sit at** (`dotfiles-i0d`)", `**${card.title}** (${ID})`);
shows(`| dotfiles-i0d | ${card.title} |`, `| ${ID} | ${card.title} |`);
shows("The board is dotfiles-i0d", `The board is ${CARD}`);

// the end of a stream
for (const text of ["See dotfiles-i0d", "See dotfiles-i0d.", "See `dotfiles-i0d", "See [dotfiles-i0d", "See [dotfiles-i0d]", "See [dotfiles-i0d](http"]) {
  untouched(text, true);
}
shows("See dotfiles-i0d now", `See ${CARD} now`, true);
shows("See `dotfiles-i0d`", `See ${CARD}`, true);
shows("See dotfiles-i0d", `See ${CARD}`);
assert.deepEqual([...draw("dotfiles-xyz and `ginav2-9cj` but not a/dotfiles-abc").ids], ["dotfiles-xyz", "ginav2-9cj"]);

// the text of a card is only text: no pictures, no diagrams, and not longer than the pane
const hover = (desc: string, rows = 40) => {
  const text = hoverCard({ card: { ...card, desc } }, rows).c?.at(-1)?.p as { text: string };
  return text.text;
};
assert.doesNotMatch(hover('![a](http://a.b/c.png) <img src="http://a.b/c.png">'), /!\[|<img/);
assert.doesNotMatch(hover("```mermaid\ngraph\n```"), /mermaid/);
assert.ok(hover("line\n".repeat(200), 24).split("\n").length < 12);
assert.ok(hover("word ".repeat(2000), 24).length < 900);

console.log("OK");
