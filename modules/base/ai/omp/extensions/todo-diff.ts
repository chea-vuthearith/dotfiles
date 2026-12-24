// The `todo` tool answers every update with the whole list, often 2-3k tokens, while goal
// mode already shows the agent the live list each turn. This replaces the reply to a
// successful mutation with what changed plus the next open item. `todo view` and errors
// keep the full text.

import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";
import type { TodoItem, TodoPhase, TodoStatus, TodoToolDetails } from "@oh-my-pi/pi-coding-agent/tools";

type Entry = TodoItem & { phase: string };

const MARK: Record<TodoStatus, string> = { completed: "x", in_progress: "/", abandoned: "-", pending: " " };

function flatten(phases: TodoPhase[]) {
  const items = new Map<string, Entry>();
  for (const phase of phases) {
    for (const task of phase.tasks) items.set(`${phase.name}\u0000${task.content}`, { phase: phase.name, ...task });
  }
  return items;
}

// omp types the details of its own `todo` tool as unknown here
function isTodoDetails(details: unknown): details is TodoToolDetails {
  return typeof details === "object" && details !== null && "phases" in details && Array.isArray(details.phases);
}

export default function (pi: ExtensionAPI) {
  let previous: Map<string, Entry> | null = null; // items after the last todo call; null until the first one this process

  pi.on("tool_result", (event) => {
    if (event.toolName !== "todo" || event.isError) return;
    if (!isTodoDetails(event.details)) return;
    const now = flatten(event.details.phases);
    const before = previous;
    previous = now;
    const text = event.content.map((c) => (c.type === "text" ? c.text : "")).join("\n");
    // view is an explicit request for the list; partial errors need the full text to fix
    if (event.input.op === "view" || before === null || /error/i.test(text.split("Remaining items")[0])) return;

    const lines: string[] = [];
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
