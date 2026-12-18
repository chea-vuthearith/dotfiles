// Tells every session which machine it runs on, so agents stop guessing (e.g. building on the laptop).
// Appends one `Host:` line to the system prompt before each agent run; subagents load it too.
// @hostName@ and @role@ are substituted by session-host.nix from osConfig.networking.hostName.
// @ts-nocheck

const line = "Host: @hostName@ (@role@).";

export default function (pi) {
  pi.on("before_agent_start", (event) => ({ systemPrompt: [...event.systemPrompt, line] }));
}
