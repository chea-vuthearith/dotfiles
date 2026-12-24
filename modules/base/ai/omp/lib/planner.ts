import type { ExtensionContext } from "@oh-my-pi/pi-coding-agent";

/**
 * Whether this session uses the planner skill, typed as /skill:planner or read by the agent. A planner keeps its
 * state in `bd`, so the todo gate, the away instruction and the self-checks leave it alone. Read from the
 * transcript: it still holds after a restart.
 */
export function isPlannerSession(ctx: ExtensionContext): boolean {
  return ctx.sessionManager.getBranch().some((entry) => {
    if (entry.type === "custom_message") {
      return entry.customType === "skill-prompt" && (entry.details as { name?: string } | undefined)?.name === "planner";
    }
    if (entry.type !== "message" || entry.message.role !== "assistant") return false;
    return entry.message.content.some(
      (part) => part.type === "toolCall" && part.name === "read" && /^skill:\/\/planner(?:$|[/:])/.test(String(part.arguments.path)),
    );
  });
}
