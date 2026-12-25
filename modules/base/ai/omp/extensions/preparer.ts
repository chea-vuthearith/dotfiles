// Keeps the agent `preparer` (../agents/preparer.md) read-only, also when something it reads tells it otherwise.
// Its `tools` list is not enough: omp adds the tools of extensions, MCP servers and ../tools to every subagent, and some
// of those write to GitHub. So every tool that is not named here is refused, and `card` is its only way to write.

import type * as Zod from "@oh-my-pi/omptype/zod";
import type { ExtensionAPI, ExtensionContext } from "@oh-my-pi/pi-coding-agent";

const AGENT = "preparer";
// context_notes and new_context: omp's own way to keep a long session going
const ALLOWED: Record<string, boolean> = {
  read: true,
  grep: true,
  glob: true,
  web_search: true,
  card: true,
  context_notes: true,
  new_context: true,
};

// The card and its folder, from the dispatcher's prompt: the first message, before anything the agent read.
function assignment(ctx: ExtensionContext) {
  for (const entry of ctx.sessionManager.getBranch()) {
    let content: unknown;
    if (entry.type === "message" && entry.message.role !== "assistant" && "content" in entry.message) content = entry.message.content;
    else if (entry.type === "custom_message") content = entry.content;
    const text = Array.isArray(content) ? content.map((part) => (part.type === "text" ? part.text : "")).join("\n") : String(content ?? "");
    const found = /^Worktree: (.+)\nCard: (\S+)$/m.exec(text);
    if (found) return { folder: found[1], card: found[2] };
  }
  throw new Error("the prompt names no card");
}

export default function (pi: ExtensionAPI) {
  const z = pi.zod;

  pi.on("tool_call", (event, ctx) => {
    if (ctx.agent.name !== AGENT || ALLOWED[event.toolName] === true) return;
    return { block: true, reason: `Blocked: the agent ${AGENT} only reads, and writes only with the tool \`card\`.` };
  });

  const parameters = z.object({
    action: z.enum(["show", "note"]),
    id: z.string().optional().describe("Default: your card"),
    text: z.string().optional().describe("note: what to add"),
  });
  pi.registerTool({
    name: "card",
    label: "Card",
    hidden: true, // only for the agent that lists it
    loadMode: "essential",
    approval: "write",
    description: "Your card in Beads. `show`: a card or task with its notes, yours without `id`. `note`: adds `text` to the notes of your card, or of its task `id`.",
    parameters,
    async execute(_id, params: Zod.infer<typeof parameters>, signal, _onUpdate, ctx) {
      const { folder, card } = assignment(ctx);
      const id = params.id ?? card;
      if (!/^[a-z0-9][a-z0-9.-]*$/.test(id)) throw new Error(`not an id: ${id}`);
      let args = ["show", id];
      if (params.action === "note") {
        // a note on another card would reach a worker that may write
        if (id !== card && !id.startsWith(`${card}.`)) throw new Error(`${id} is not your card ${card} or one of its tasks`);
        if (!params.text?.trim()) throw new Error("note needs `text`");
        args = ["note", id, "--", params.text];
      }
      const done = await pi.exec("bd", args, { signal, cwd: folder });
      if (done.killed) throw new Error("cancelled");
      if (done.code !== 0) throw new Error(`bd ${params.action} failed:\n${(done.stderr || done.stdout).trim()}`);
      return { content: [{ type: "text", text: done.stdout.trim() }] };
    },
  });
}
