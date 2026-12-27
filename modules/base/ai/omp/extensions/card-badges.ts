// Card ids in replies are badges with the title, and show the whole card on hover (../lib/card-badges.ts). A click goes to
// the plugin beads-board (../../../tern/plugins/beads-board/window.luau).

import type { ExtensionAPI, ExtensionContext } from "@oh-my-pi/pi-coding-agent";
import { nativeRendering } from "@oh-my-pi/pi-tui/host";
import { badges, type Card, type Mention } from "../lib/card-badges";

const OLD_MS = 60_000;
const ANSWER_MS = 30_000;

export default function (pi: ExtensionAPI) {
  let ctx: ExtensionContext | undefined;
  let known = new Map<string, Mention>();
  let lists: string[] | undefined; // none before the first answer
  let missing = new Set<string>(); // ids the last answer did not have
  let readAt = -Infinity;
  let failed = false;
  let reading = false;
  const waiting = new Map<number, Set<string>>(); // replies to draw again, with the ids they hold

  async function read() {
    reading = true;
    try {
      const child = Bun.spawn(["dispatch", "cards"], { stdin: "ignore", stdout: "pipe", stderr: "ignore", timeout: ANSWER_MS, killSignal: "SIGKILL" });
      const board = JSON.parse(await new Response(child.stdout).text()) as { cards: Card[]; lists: { name: string }[] };
      known = new Map();
      for (const card of board.cards) {
        known.set(card.id, { card });
        for (const step of card.tasks) known.set(step.id, { card, step });
      }
      lists = board.lists.map((list) => `${list.name}-`);
      missing = new Set();
      failed = false;
    } catch {
      failed = true; // the ids stay as written, or keep the card read before
    }
    readAt = Date.now();
    reading = false;
    const replies = [...waiting];
    waiting.clear();
    for (const [timestamp, ids] of replies) {
      for (const id of ids) if (!known.has(id)) missing.add(id);
      if (!failed && [...ids].some((id) => known.has(id))) ctx?.ui.rerenderMessage(timestamp);
    }
  }

  pi.on("session_start", (_event, now) => {
    ctx = now;
  });

  pi.registerAssistantTextRenderer(({ message, text, streaming }) => {
    if (!nativeRendering()) return undefined;
    const drawn = badges(text, (id) => known.get(id), streaming, process.stdout.rows || 40);
    const ids = [...drawn.ids].filter((id) => known.has(id) || !lists || lists.some((list) => id.startsWith(list)));
    const old = Date.now() - readAt > OLD_MS;
    if (ids.length > 0 && (reading || old || (!streaming && !failed && ids.some((id) => !known.has(id) && !missing.has(id))))) {
      const held = waiting.get(message.timestamp) ?? new Set();
      for (const id of ids) held.add(id);
      waiting.set(message.timestamp, held);
      if (!reading) void read();
    }
    return drawn.marks.length > 0 ? drawn : undefined;
  });
}
