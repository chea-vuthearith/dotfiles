// omp drops every AGENTS.md from a subagent's prompt (`excludeAgentsMd: true` in its
// task/executor.ts, no setting for it). This puts back the ones omp's own loader finds for the
// subagent's cwd. It uses `context`, which runs on every request: `before_agent_start` can set the
// system prompt, but omp skips it when a message or a finished job wakes a subagent.
// The text goes into the first message, not a new one: omp keeps added messages out of the prompt cache.
//
// The dispatcher's workers all start in one empty folder. Their prompt begins with `Worktree: <absolute path>`,
// and they get the rules and the project skills of that worktree instead.

import path from "node:path";
import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";

export default function (pi: ExtensionAPI) {
  // built once per session: changed text would drop the prompt cache
  let built: Promise<string> | undefined;

  const build = async (prompt: string, cwd: string, system: readonly string[]) => {
    const worktree = prompt.match(/^\s*Worktree: (\/.*\S)\s*$/m)?.[1];
    const dir = worktree ?? cwd;
    const names = worktree ? ["agents.md", "agents.local.md"] : ["agents.md"];
    const files = (await pi.pi.discoverContextFiles(dir)).filter((f) => names.includes(path.basename(f.path).toLowerCase()));
    // a /tan clone starts from the main session's prompt, which already has them
    const missing = files.filter((f) => !system.some((part) => part.includes(f.content)));
    const parts: string[] = [];
    if (missing.length) {
      const body = missing.map((f) => `<file path="${f.path}">\n${f.content}\n</file>`).join("\n");
      parts.push(`<repo-rules>\nMUST follow these context files for all tasks:\n${body}\n</repo-rules>`);
    }
    if (worktree) {
      const own = (await pi.pi.discoverSkills(dir)).skills.filter((s) => s.filePath.startsWith(`${dir}/`) && !s.hide);
      if (own.length) {
        const list = own.map((s) => `- ${s.name}: ${s.description} (${s.filePath})`).join("\n");
        parts.push(`<repo-skills>\nMatching skill: MUST read its file first.\n${list}\n</repo-skills>`);
      }
      parts.push(`<worktree>\nWork only in ${dir}. Tools start in another folder: give absolute paths, and start each bash call with cd ${dir}.\n</worktree>`);
    }
    return parts.join("\n");
  };

  pi.on("context", async (event, ctx) => {
    if (ctx.agent.kind !== "sub") return;
    for (const [at, first] of event.messages.entries()) {
      if (first.role !== "user" && first.role !== "developer" && first.role !== "custom" && first.role !== "hookMessage") continue;
      const prompt = typeof first.content === "string" ? first.content : first.content.map((b) => (b.type === "text" ? b.text : "")).join("\n");
      const text = await (built ??= build(prompt, ctx.cwd, ctx.getSystemPrompt()));
      if (!text) return;
      const withRules = <Block>(content: string | Block[]) => [
        { type: "text" as const, text },
        ...(typeof content === "string" ? [{ type: "text" as const, text: content }] : content),
      ];
      // only what a user sends can hold audio, so the two kinds of message differ in type
      if (first.role === "user" || first.role === "developer")
        return { messages: event.messages.with(at, { ...first, content: withRules(first.content) }) };
      return { messages: event.messages.with(at, { ...first, content: withRules(first.content) }) };
    }
  });
}
