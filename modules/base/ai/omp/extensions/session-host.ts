// Tells every session which machine it runs on, so agents stop guessing (e.g. building on the laptop).
// Appends one `Host:` line to the system prompt before each agent run; subagents load it too.
// Installed by modules/base/ai/session-host.nix, which substitutes the @…@ placeholders per host.

import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";

const line = "Host: @hostName@ (@role@).";

export default function (pi: ExtensionAPI) {
  pi.on("before_agent_start", (event) => ({ systemPrompt: [...event.systemPrompt, line] }));
}
