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

type Piece = { id: string; title: string; description?: string; metadata?: Record<string, unknown> };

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
    action: z.enum(["show", "note", "feedback", "verdict"]),
    id: z.string().optional().describe("Default: your card. verdict: the piece of feedback"),
    text: z.string().optional().describe("note: what to add. verdict: the planned fix, or the reply word for word"),
    why: z.string().optional().describe("verdict `question`: what follows from the suggested reply and from the other choices, for the user only"),
    verdict: z.enum(["fix", "disagree", "question", "nothing"]).optional(),
  });
  pi.registerTool({
    name: "card",
    label: "Card",
    hidden: true, // only for the agent that lists it
    loadMode: "essential",
    approval: "write",
    description: "Your card in Beads. `show`: a card or task with its notes, yours without `id`. `note`: adds `text` to the notes of your card, or of its task `id`. `feedback`: every piece of feedback on your card that is still open, as JSON. `verdict`: writes `verdict` and `text` on the piece `id`.",
    parameters,
    async execute(_id, params: Zod.infer<typeof parameters>, signal, _onUpdate, ctx) {
      const { folder, card } = assignment(ctx);
      const id = params.id ?? card;
      if (!/^[a-z0-9][a-z0-9.-]*$/.test(id)) throw new Error(`not an id: ${id}`);
      const bd = async (...args: string[]) => {
        const done = await pi.exec("bd", args, { signal, cwd: folder });
        if (done.killed) throw new Error("cancelled");
        if (done.code !== 0) throw new Error(`bd ${args[0]} failed:\n${(done.stderr || done.stdout).trim()}`);
        return done.stdout.trim();
      };
      const answer = (text: string) => ({ content: [{ type: "text" as const, text }] });
      if (params.action === "note") {
        // a note on another card would reach a worker that may write
        if (id !== card && !id.startsWith(`${card}.`)) throw new Error(`${id} is not your card ${card} or one of its tasks`);
        if (!params.text?.trim()) throw new Error("note needs `text`");
        return answer(await bd("note", id, "--", params.text));
      }
      if (params.action === "show") return answer(await bd("show", id));
      const pieces: Piece[] = JSON.parse(await bd("list", "--limit", "0", "--parent", card, "--label", "feedback", "--status", "planned", "--json"));
      if (params.action === "feedback") {
        const shown = pieces.map(({ id, title, description, metadata }) => ({ id, from: metadata?.from, says: `${title}\n\n${description ?? ""}`, verdict: metadata?.verdict, answer: metadata?.answer, by_user: "answered" in (metadata ?? {}), skipped: "skip" in (metadata ?? {}) }));
        return answer(JSON.stringify(shown, null, 1));
      }
      const piece = pieces.find((one) => one.id === id);
      if (!piece) throw new Error(`${id} is not an open piece of feedback on your card ${card}`);
      const known = piece.metadata ?? {};
      if ("answered" in known && "verdict" in known) throw new Error(`the user answered ${id} himself, and it has a verdict`);
      if (!params.verdict) throw new Error("verdict needs `verdict`");
      if ("answered" in known && "answer" in known) {
        if (params.verdict !== "fix" && params.verdict !== "disagree")
          throw new Error(`the user answered ${id} himself: \`disagree\` when his words are a reply to them, else \`fix\``);
        await bd("update", id, "--set-metadata", `verdict=${params.verdict}`);
        return answer(`${id} is \`${params.verdict}\`. The user's own answer stays; your \`text\` is not kept, so put what matters of it in a note.`);
      }
      if (!params.text?.trim()) throw new Error("verdict needs `text`");
      if (params.verdict === "question" && !params.why?.trim()) throw new Error("a question needs `why`");
      // JSON, because --set-metadata makes the number 1.2 of the text 1.20
      const written = { verdict: params.verdict, answer: params.text, ...(params.verdict === "question" && { why: params.why }) };
      const close = params.verdict === "nothing" ? ["--status", "closed"] : [];
      return answer(await bd("update", id, "--metadata", JSON.stringify(written), ...close));
    },
  });
}
