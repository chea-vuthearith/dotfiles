// Goal mode repeats the objective in every continuation turn, twice (goal_context and the
// continuation steer), and an objective written as "do the todo list" embeds a snapshot of
// that list which goes stale while the live list arrives beside it in todo_context. Before
// each model request this drops the snapshot ("Todo list now:" to the end of the objective)
// and the steer's second copy. Deterministic, so the rewritten history stays prompt-cached.

import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";

const SNAPSHOT = /(<objective>[\s\S]*?)\n+Todo list now:[\s\S]*?(\n<\/objective>)/g;

function trim(text: string) {
  if (!text.includes("<objective>")) return text;
  let out = text.replace(SNAPSHOT, "$1$2");
  // the continuation steer restates the objective right after goal_context already gave it
  if (out.includes("Continue active goal.")) {
    out = out.replace(/(Continue active goal\.)\s*<objective>[\s\S]*?<\/objective>/, "$1 (objective as in goal_context)");
  }
  return out;
}

export default function (pi: ExtensionAPI) {
  pi.on("context", (event) => {
    let changed = false;
    const messages = event.messages.map((m) => {
      if (m.role !== "custom") return m; // omp sends both goal texts as custom messages
      if (typeof m.content === "string") {
        const t = trim(m.content);
        if (t === m.content) return m;
        changed = true;
        return { ...m, content: t };
      }
      let hit = false;
      const content = m.content.map((c) => {
        if (c.type !== "text") return c;
        const t = trim(c.text);
        if (t === c.text) return c;
        hit = true;
        return { ...c, text: t };
      });
      if (!hit) return m;
      changed = true;
      return { ...m, content };
    });
    return changed ? { messages } : undefined;
  });
}
