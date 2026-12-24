// omp drops every AGENTS.md from a subagent's prompt (`excludeAgentsMd: true` in its
// task/executor.ts, no setting for it). This puts back the ones omp's own loader finds for the
// subagent's cwd. It uses `context`, which runs on every request: `before_agent_start` can set the
// system prompt, but omp skips it when a message or a finished job wakes a subagent.
// The text goes into the first message, not a new one: omp keeps added messages out of the prompt cache.

import path from "node:path";
import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";

export default function (pi: ExtensionAPI) {
  // read once per session: changed text would drop the prompt cache
  let files: { path: string; content: string }[] | undefined;

  pi.on("context", async (event, ctx) => {
    if (ctx.agent.kind !== "sub") return;
    files ??= (await pi.pi.discoverContextFiles(ctx.cwd)).filter((f) => path.basename(f.path).toLowerCase() === "agents.md");
    // a /tan clone starts from the main session's prompt, which already has them
    const system = ctx.getSystemPrompt();
    const missing = files.filter((f) => !system.some((part) => part.includes(f.content)));
    if (!missing.length) return;
    const body = missing.map((f) => `<file path="${f.path}">\n${f.content}\n</file>`).join("\n");
    const text = `<repo-rules>\nMUST follow these context files for all tasks:\n${body}\n</repo-rules>`;
    const withRules = <Block>(content: string | Block[]) => [
      { type: "text" as const, text },
      ...(typeof content === "string" ? [{ type: "text" as const, text: content }] : content),
    ];
    for (const [at, first] of event.messages.entries()) {
      // only what a user sends can hold audio, so the two kinds of message differ in type
      if (first.role === "user" || first.role === "developer")
        return { messages: event.messages.with(at, { ...first, content: withRules(first.content) }) };
      if (first.role === "custom" || first.role === "hookMessage")
        return { messages: event.messages.with(at, { ...first, content: withRules(first.content) }) };
    }
  });
}
