// Run by the build of omp-agent-src (../../omp-typecheck.nix), or: bun card-badges.test.ts

import assert from "node:assert/strict";
import { badges, type Card, hoverCard, type Mention } from "./card-badges";

const card: Card = {
  id: "shop-k7m",
  title: "The basket as a drawer, open on every page of the shop",
  desc: "",
  column: "in_progress",
  repo: "shop",
  red: null,
  wait: null,
  review: null,
  profile: { name: "default" },
  pr: null,
  tasks: [
    { id: "shop-k7m.4", title: "It opens fast", state: "open" },
    { id: "shop-k7m.41", title: "It closes", state: "closed" },
  ],
};
const other: Card = { ...card, id: "kiosk2-9tz", title: "Lab | *day* <b>", red: "Look at the result", tasks: [] };
const known = new Map<string, Mention>([
  [card.id, { card }],
  [other.id, { card: other }],
  ...card.tasks.map((step): [string, Mention] => [step.id, { card, step }]),
]);
const draw = (text: string, streaming = false) => badges(text, (id) => known.get(id), streaming, 40);
const CARD = "●\u00a0The basket as a drawer, open on every…";
const STEP = "●\u00a0It opens fast";
const ID = "●\u00a0shop-k7m";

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
shows("Look at shop-k7m.", `Look at ${CARD}.`);
shows("**shop-k7m:** _shop-k7m_ (shop-k7m), shop-k7m's", `**${CARD}:** _${CARD}_ (${CARD}), ${CARD}'s`);
shows("Look at `shop-k7m` now", `Look at ${CARD} now`);
shows("First shop-k7m, then kiosk2-9tz", `First ${CARD}, then ●\u00a0Lab ¦ ∗day∗ <b>`);
shows("| card | state |\n|---|---|\n| shop-k7m | open |", `| card | state |\n|---|---|\n| ${CARD} | open |`);
shows("- one\n\n    shop-k7m in the list", `- one\n\n    ${CARD} in the list`);
shows("```\nshop-k7m\n```\nshop-k7m", `\`\`\`\nshop-k7m\n\`\`\`\n${CARD}`);

// untouched
untouched("```sh\nbd show shop-k7m\n```");
untouched("- a\n  ~~~\n  shop-k7m\n\n  shop-k7m\n  ~~~");
untouched("```\nshop-k7m", true);
untouched("Text\n\n    shop-k7m\n\n    shop-k7m");
untouched("Run `bd show shop-k7m` or ``x ` shop-k7m``");
untouched("[shop-k7m](https://example.com) [see shop-k7m][1] ![shop-k7m](a.png)");
untouched("[1]: https://example.com/a shop-k7m".replace(" shop-k7m", "?b=shop-k7m"));
untouched("https://example.com/shop-k7m https://example.com/?a=(shop-k7m) <https://a.b/shop-k7m>");
untouched("/tmp/shop-k7m ~/shop-k7m/a ./a+shop-k7m src/shop-k7m shop-k7m/src shop-k7m.md");
untouched("shop-xyz shop-k7m.9 so-called");
untouched("my-shop-k7m shop-k7m-old shop-k7mx xshop-k7m a_shop-k7m shop-k7m_a --card=shop-k7m");

// Tern draws a mark wherever its text stands: two cards never share one, nor does a title in the reply
const texts = new Map(draw("shop-k7m kiosk2-9tz shop-k7m").marks.map((mark) => [mark.t, mark.hovercard]));
assert.equal(texts.size, 4);
assert.ok(!texts.has("●") && !texts.has("The basket as a drawer, open on every…"));

// a step has its own title, and a click opens its card
shows("shop-k7m.4 is next", `${STEP} is next`);
assert.equal(draw("shop-k7m.4").marks[1]?.href, "beads-board:show/shop-k7m");

// the title is there already
shows("shop-k7m: The basket as a drawer, open on every page of the shop", `${ID}: ${card.title}`);
shows("**The basket as a drawer, open on every page of the shop** (`shop-k7m`)", `**${card.title}** (${ID})`);
shows(`| shop-k7m | ${card.title} |`, `| ${ID} | ${card.title} |`);
shows("The basket is shop-k7m", `The basket is ${CARD}`);

// a link in a title would split its badge
for (const [title, link] of [
  ["Fix src/foo.ts:10 now", /\.ts:\d/],
  ["README.md:3 is old", /\.md:\d/],
  ["See http://www.example.com now", /:\/\/|www\./],
  ["See WWW.example.com now", /www\./i],
  ["mail me@example.com now", /me@example/],
  ["me@example.com", /me@example/],
] as const) {
  const { text, marks } = badges("See shop-k7m now", () => ({ card: { ...card, title } }), false, 40);
  assert.equal(text.replace(/[\u200b\u200c\u2060]/g, ""), `See ●\u00a0${title} now`);
  assert.doesNotMatch(text, link);
  assert.equal(marks.length, 2);
}

// the end of a stream
for (const text of ["See shop-k7m", "See shop-k7m.", "See `shop-k7m", "See [shop-k7m", "See [shop-k7m]", "See [shop-k7m](http"]) {
  untouched(text, true);
}
shows("See shop-k7m now", `See ${CARD} now`, true);
shows("See `shop-k7m`", `See ${CARD}`, true);
shows("See shop-k7m", `See ${CARD}`);
assert.deepEqual([...draw("shop-xyz and `kiosk2-9tz` but not a/shop-abc").ids], ["shop-xyz", "kiosk2-9tz"]);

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
