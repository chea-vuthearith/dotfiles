import type { AssistantTextMark } from "@oh-my-pi/pi-coding-agent";

type HoverCard = NonNullable<AssistantTextMark["hovercard"]>;
type Span = { t: string; s?: string; href?: string };

/** A card as `dispatch cards` prints it, as far as it is shown here. */
export interface Card {
  id: string;
  title: string;
  desc: string;
  column: string;
  repo: string;
  /** What the user has to do. */
  red: string | null;
  /** What it waits for. */
  wait: string | null;
  review: string | null;
  profile: { name: string };
  pr: { number: number; url: string } | null;
  tasks: { id: string; title: string; state: string }[];
}

/** A card, or one step of it. */
export interface Mention {
  card: Card;
  step?: Card["tasks"][number];
}

export interface Badges {
  text: string;
  marks: AssistantTextMark[];
  /** Everything outside code, links and paths that has the form of an id, known or not. */
  ids: Set<string>;
}

const TITLE = 40; // letters
const STEPS = 10;
const DOT: Record<string, string> = {
  mine: "warning",
  planning: "info",
  planned: "info",
  open: "info",
  in_progress: "success",
  blocked: "warning",
  in_review: "accent",
};
const STEP: Record<string, string> = { closed: "✓", in_progress: "●", blocked: "!", mine: "?" };

// Tried from left to right, so everything before ID is stepped over as a whole.
const CODE = /(?<!`)(?<ticks>`+)(?!`)(?<code>[^]*?[^`])\k<ticks>(?!`)/u;
const LINK = /!?\[(?:[^[\]]|\[[^[\]]*\])*\](?:\((?:[^()]|\([^()]*\))*\)|\[[^\]]*\]|:\s*\S+)/u;
const TAG = /<[a-zA-Z/!][^<>]*>/u;
const URL = /\b[a-zA-Z][\w+.-]*:\/\/[^\s|<>]+|\bwww\.[^\s|<>]+/u;
const PATH = /(?<![\p{L}\p{N}])(?:~|\.{1,2})?\/[^\s|]+/u;
const ID = /(?<![\p{L}\p{N}]_*|[-./\\:@#$=+~&?%`])(?<id>[a-zA-Z0-9][\w-]*-[a-z0-9]{3,}(?:\.\d+)*)(?!_*[\p{L}\p{N}]|[-/\\@=+~`]|[.:][\p{L}\p{N}/_])/u;
const ANY = new RegExp([CODE, LINK, TAG, URL, PATH, ID].map((part) => part.source).join("|"), "gu");
// A link whose target is still to come.
const OPEN_LINK = /\[(?:[^[\]]|\[[^[\]]*\])*(?:\](?:\([^)]*)?)?$/u;
const WHOLE_ID = new RegExp(`^${ID.source}$`, "u");

/** The parts of a Markdown text that are not code blocks, as ranges of whole paragraphs. */
function* prose(text: string): Generator<[from: number, to: number]> {
  let start = -1;
  let fence: string | undefined;
  let blank = true;
  let list = false;
  let indented = false;
  let at = 0;
  for (const line of text.split("\n")) {
    const from = at;
    at += line.length + 1;
    const mark = /^(?:\s|>|[-*+]\s|\d+[.)]\s)*(`{3,}(?=[^`]*$)|~{3,})\s*(.*)$/.exec(line);
    const empty = line.trim() === "";
    let code = true;
    if (fence) {
      if (mark && mark[2] === "" && mark[1]!.startsWith(fence)) fence = undefined;
    } else if (mark) {
      fence = mark[1];
    } else {
      indented = /^(?: {4}|\t)/.test(line) && !list && (blank || indented);
      code = indented;
      if (/^ {0,3}(?:[-*+]|\d+[.)])\s/.test(line)) list = true;
      else if (blank && /^\S/.test(line)) list = false;
    }
    if (code || empty) {
      if (start >= 0) yield [start, from];
      start = -1;
    } else if (start < 0) {
      start = from;
    }
    blank = empty;
  }
  if (start >= 0) yield [start, text.length];
}

const words = (text: string) => (text.toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? []).join(" ");

/** Whether the line that holds `from`–`to` has the title right before or after it. */
function besideTitle(text: string, from: number, to: number, title: string): boolean {
  const wanted = words(title);
  const end = text.indexOf("\n", to);
  const after = words(text.slice(to, end < 0 ? undefined : end));
  const before = words(text.slice(text.lastIndexOf("\n", from - 1) + 1, from));
  return `${after} `.startsWith(`${wanted} `) || ` ${before}`.endsWith(` ${wanted}`);
}

function cut(text: string, length: number): string {
  const letters = Array.from(text);
  if (letters.length <= length) return text;
  const kept = letters.slice(0, length).join("");
  const space = kept.lastIndexOf(" ");
  return `${kept.slice(0, space > length / 2 ? space : undefined).trimEnd()}…`;
}

const titleOf = ({ card, step }: Mention) => (step?.title ?? card.title).replace(/\s+/g, " ").trim();

/** Drawn as it stands: no Markdown, no links. The marks must be the same text as in the reply, so it cannot be escaped. */
function plain(title: string): string {
  return title
    .replaceAll("`", "")
    .replaceAll("|", "¦")
    .replaceAll("*", "∗")
    .replaceAll("$", "＄")
    .replaceAll("[", "(")
    .replaceAll("]", ")")
    .replace(/(?<![\p{L}\p{N}])_|_(?![\p{L}\p{N}])/gu, "ˍ")
    .replace(/[<\\&~@]|:(?=\/\/|\d)|\bwww(?=\.)/gi, "$&\u2060");
}

/** An invisible number. Tern draws a mark on every place that has its text, so each card needs a text of its own. */
const invisible = (n: number) => n.toString(3).replace(/./g, (digit) => ["\u200b", "\u200c", "\u2060"][Number(digit)]!);

/** The hover card. `rows`: the height of the pane in lines. */
export function hoverCard(mention: Mention, rows: number): HoverCard {
  const { card } = mention;
  const line = (...spans: Span[]): HoverCard => ({ k: "text", p: { spans } });
  const about = [card.column.replace("_", " "), card.repo, `profile ${card.profile.name}`, card.review];
  const steps = card.tasks.slice(0, STEPS).map((step) =>
    line(
      { t: `${STEP[step.state] ?? "○"} `, s: step.state === "closed" ? "success" : (DOT[step.state] ?? "muted") },
      { t: step.title, s: step.id === mention.step?.id ? "strong" : step.state === "closed" ? "muted" : undefined },
      { t: `  ${step.state.replace("_", " ")}`, s: "dim" },
    ),
  );
  if (card.tasks.length > STEPS) steps.push(line({ t: `${card.tasks.length - STEPS} more steps`, s: "dim" }));
  const children = [
    line({ t: card.title, s: "strong" }),
    line({ t: "● ", s: dotOf(card) }, { t: card.id, s: "mono" }, { t: `  ${about.filter(Boolean).join("  ·  ")}`, s: "muted" }),
  ];
  if (card.red) children.push(line({ t: card.red, s: "error" }));
  if (card.wait) children.push(line({ t: card.wait, s: "warning" }));
  if (card.pr) children.push(line({ t: `Pull request #${card.pr.number}`, href: card.pr.url }));
  if (steps.length > 0) children.push({ k: "col", c: steps });
  const room = Math.max(3, Math.min(16, Math.floor(rows / 2) - children.length - steps.length));
  const text = shorten(card.desc.trim(), room);
  if (text) children.push({ k: "md", p: { text: harmless(text) } });
  return { k: "col", p: { gap: "sm", max: { w: "72ch" } }, c: children };
}

const dotOf = (card: Card) => (card.red ? "error" : (DOT[card.column] ?? "dim"));

/** The first `lines` lines of about 72 letters. */
function shorten(text: string, lines: number): string {
  const kept: string[] = [];
  let left = lines;
  for (const line of text.split("\n")) {
    if (left <= 0) return `${kept.join("\n").trimEnd()}\n\n…`;
    kept.push(cut(line, left * 72));
    left -= Math.max(1, Math.ceil(line.length / 72));
  }
  return kept.join("\n");
}

/** Tern loads images, draws diagrams and offers to run shell code in Markdown: a card's text must only be text. */
function harmless(markdown: string): string {
  return markdown
    .replace(/^((?:\s|>|[-*+]\s|\d+[.)]\s)*(?:`{3,}|~{3,})).*$/gm, "$1")
    .replace(/!(?=\[)|<(?=[a-zA-Z/!])/g, "$&\u200b");
}

/**
 * Replaces the ids of cards and steps in a Markdown text by their titles, each with the marks of a badge on it.
 * `streaming`: the text may go on, so an id at its end is left alone.
 */
export function badges(text: string, find: (id: string) => Mention | undefined, streaming: boolean, rows: number): Badges {
  const ids = new Set<string>();
  const marks: AssistantTextMark[] = [];
  const shown = new Map<string, { own: string; hovercard: HoverCard }>();
  let out = "";
  let copied = 0;
  for (const [start, end] of prose(text)) {
    const part = text.slice(start, end);
    const last = end === text.length;
    const open = streaming && last ? part.search(OPEN_LINK) : -1;
    for (const match of part.matchAll(ANY)) {
      const { code, id = code && WHOLE_ID.exec(code.trim())?.groups?.id } = match.groups!;
      if (!id) continue;
      if (open >= 0 && match.index >= open) break;
      const from = start + match.index;
      const to = from + match[0].length;
      if (streaming && !code && /^[.:_]?$/.test(text.slice(to))) continue;
      ids.add(id);
      const mention = find(id);
      if (!mention) continue;
      const title = titleOf(mention);
      const label = besideTitle(text, from, to, title) ? id : plain(cut(title, TITLE));
      const { own, hovercard } = shown.get(id) ?? { own: invisible(shown.size), hovercard: hoverCard(mention, rows) };
      shown.set(id, { own, hovercard });
      out += text.slice(copied, from);
      copied = to;
      const mark = (t: string, look: Partial<AssistantTextMark>) => {
        marks.push({ t, from: out.length, to: out.length + t.length, hovercard, ...look });
        out += t;
      };
      mark(`●${own}`, { s: dotOf(mention.card) });
      out += "\u00a0";
      mark(label + own, { href: `beads-board:show/${mention.card.id}` });
    }
  }
  return { text: out + text.slice(copied), marks, ids };
}
