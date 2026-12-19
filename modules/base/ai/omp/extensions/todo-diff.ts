// The `todo` tool answers every update with the whole list, often 2-3k tokens, while goal
// mode already shows the agent the live list each turn. This replaces the reply to a
// successful mutation with what changed plus the next open item. `todo view` and errors
// keep the full text.
// @ts-nocheck

const MARK = { completed: "x", in_progress: "/", abandoned: "-", pending: " " };

function flatten(phases) {
  const items = new Map();
  for (const phase of phases ?? []) {
    for (const task of phase.tasks ?? []) items.set(`${phase.name}\u0000${task.content}`, { phase: phase.name, ...task });
  }
  return items;
}

export default function (pi) {
  let previous = null; // items after the last todo call; null until the first one this process

  pi.on("tool_result", (event) => {
    if (event.toolName !== "todo" || event.isError) return;
    const phases = event.details?.phases;
    if (!Array.isArray(phases)) return;
    const now = flatten(phases);
    const before = previous;
    previous = now;
    const text = (event.content ?? []).map((c) => c.text ?? "").join("\n");
    // view is an explicit request for the list; partial errors need the full text to fix
    if (event.input?.op === "view" || before === null || /error/i.test(text.split("Remaining items")[0])) return;

    const lines = [];
    for (const [key, item] of now) {
      const old = before.get(key);
      if (!old) lines.push(`+ [${MARK[item.status] ?? " "}] ${item.content} (${item.phase})`);
      else if (old.status !== item.status) lines.push(`[${MARK[item.status] ?? " "}] ${item.content}`);
    }
    for (const [key, item] of before) if (!now.has(key)) lines.push(`removed: ${item.content}`);
    const open = [...now.values()].filter((i) => i.status === "pending" || i.status === "in_progress");
    const next = open.find((i) => i.status === "in_progress") ?? open[0];
    lines.push(next ? `Next: ${next.content} (${open.length} open)` : "No open items.");
    return { content: [{ type: "text", text: lines.join("\n") }] };
  });
}
