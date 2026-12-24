import type { ExtensionContext } from "@oh-my-pi/pi-coding-agent";

/**
 * Whether this session uses the planner or pair skill, typed as /skill:NAME or read by the agent. These keep their
 * state in `bd`, so the todo gate, the away instruction and the self-checks leave them alone. Read from the
 * transcript: it still holds after a restart.
 */
export function isBeadsSession(ctx: ExtensionContext): boolean {
  return ctx.sessionManager.getBranch().some((entry) => {
    if (entry.type === "custom_message") {
      const name = (entry.details as { name?: string } | undefined)?.name;
      return entry.customType === "skill-prompt" && (name === "planner" || name === "pair");
    }
    if (entry.type !== "message" || entry.message.role !== "assistant") return false;
    return entry.message.content.some(
      (part) => part.type === "toolCall" && part.name === "read" && /^skill:\/\/(?:planner|pair)(?:$|[/:])/.test(String(part.arguments.path)),
    );
  });
}
