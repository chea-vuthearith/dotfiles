// Every message the user types (interjections mid-turn included) arms a gate: until the agent
// records it with a `todo` call or a board card, tools that change anything are refused.
// Read-only tools stay open, so a plain question is answered without ceremony; a message
// asking only for one step done right away ("explain X"), or with no new work, is cleared
// with `todo view` and gets no item; queued work always gets one. Upstream declined a harness-level
// fix (can1357/oh-my-pi#12023), and the prose rule in APPEND_SYSTEM.md alone was skipped.
// Only interactive input arms it: subagents, tern-msg and extension messages never do.
// Pure acknowledgements ("thanks", "cool") never arm it; "ok", "yes" and "no" still do,
// since they often approve a proposal. An empty todo list does not lift it: a request that
// arrives after everything was reported done is exactly the one that gets dropped.
// A planner or pair session (skills/planner, skills/pair) is exempt: it records work in `bd`.

import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";
import { isBeadsSession } from "../lib/beads.ts";

const REASON =
  "Blocked: the user sent a message you have not recorded. Before any other action, call `todo`: " +
  "`append` (or `init`) one item per instruction, including any single step queued for a later turn, " +
  "`done`/`start`/`rm`/`drop` to reconcile a correction, or put deferred work on a board card. If the message " +
  "asks only for something you do in one step right now (such as \"explain X\"), or holds no new work (an " +
  "answer, thanks), call `todo` with `op: view` and add no item. Then retry this call.";

// tools that cannot change state; read as `TABLE[name] === true` so inherited keys never match
const READ_ONLY: Record<string, boolean> = {
  read: true,
  grep: true,
  glob: true,
  web_search: true,
  ask: true,
  wait: true,
  context_notes: true,
  lsp: true,
  recall: true,
  reflect: true,
  report_issue: true,
};
// omp runs these tools as `bash` commands and reports each one again under its own name, which decides then.
// `board` lifts the gate, so anything may follow it; the read-only ones must be the whole command line.
const TOOL_COMMAND = /^\s*(?:board\s|(?:lsp|recall|reflect|report_issue)\s(?:[^;&|<>`$()\n"'\\]|"[^"`$\\]*"|'[^']*')*$)/;

// whole-message acknowledgements that never carry work
const ACK = /^(thanks?( you)?|thx|ty|cool|nice|great|perfect|got it|👍)[\s.!]*$/i;

export default function (pi: ExtensionAPI) {
  let armed = false;

  pi.on("input", (event) => {
    if (event.source !== "interactive") return;
    const text = (event.text ?? "").trim();
    // slash commands and `!` shell lines are handled by omp, not sent as instructions
    if (!text || text.startsWith("/") || text.startsWith("!")) return;
    if (ACK.test(text)) return;
    armed = true;
  });

  pi.on("tool_call", (event, ctx) => {
    if (!armed) return;
    const name = event.toolName;
    if (name === "todo" || name === "board") {
      armed = false;
      return;
    }
    if (READ_ONLY[name] === true) return;
    if (name === "bash" && typeof event.input.command === "string" && TOOL_COMMAND.test(event.input.command)) return;
    if (isBeadsSession(ctx)) return;
    return { block: true, reason: REASON };
  });
}
