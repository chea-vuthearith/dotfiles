// omp drops every AGENTS.md from a subagent's prompt (`excludeAgentsMd: true` in its
// task/executor.ts, no setting for it). This puts back the ones omp's own loader finds for the
// subagent's cwd, as the main session gets them.
// @ts-nocheck

import path from "node:path";

export default function (pi) {
  // read once per session: a changed system prompt would drop the prompt cache
  let files;

  pi.on("before_agent_start", async (event, ctx) => {
    if (ctx.agent.kind !== "sub") return;
    files ??= (await pi.pi.discoverContextFiles(ctx.cwd)).filter((f) => path.basename(f.path).toLowerCase() === "agents.md");
    // a /tan clone starts from the main session's prompt, which already has them
    const missing = files.filter((f) => !event.systemPrompt.some((part) => part.includes(f.content)));
    if (!missing.length) return;
    const body = missing.map((f) => `<file path="${f.path}">\n${f.content}\n</file>`).join("\n");
    return {
      systemPrompt: [...event.systemPrompt, `<repo-rules>\nMUST follow these context files for all tasks:\n${body}\n</repo-rules>`],
    };
  });
}
