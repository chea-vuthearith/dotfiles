// Saves the conversation to Hindsight in place of omp's own auto-retain (`hindsight.autoRetain` is off, see
// ../../hindsight-saves.nix). Same text and settings, with two differences:
// - The turns since the last save are also saved when the session ends or is left. omp only saves every
//   `hindsight.retainEveryNTurns` turns, so it lost a session's last 1-2.
// - A save is dated by its last message. omp dates every save with the session's start, so in a session open for
//   weeks a new decision looked older than the one it replaces.
// Drop this once omp does both: session end since 19.4.2, the date not as of 19.8.11.

import type { ExtensionAPI, ExtensionContext } from "@oh-my-pi/pi-coding-agent";
import { computeBankScope, ensureBankExists } from "@oh-my-pi/pi-coding-agent/hindsight/bank";
import { createHindsightClient } from "@oh-my-pi/pi-coding-agent/hindsight/client";
import { isHindsightConfigured, loadHindsightConfig } from "@oh-my-pi/pi-coding-agent/hindsight/config";
import { prepareRetentionTranscript, sliceLastTurnsByUserBoundary } from "@oh-my-pi/pi-coding-agent/hindsight/content";
import { extractMessages } from "@oh-my-pi/pi-coding-agent/hindsight/transcript";
import { settings } from "@oh-my-pi/pi-coding-agent/config/settings";
import { logger } from "@oh-my-pi/pi-utils";

// Kept in the session file, so a session resumed after a crash knows which turns are not saved yet.
const MARKER = "hindsight-saved";
// omp allows shutdown handlers 2 s. A save cut off here is sent again, under the same id, if the session is resumed.
const EXIT_TIMEOUT_MS = 1_800;

const userTurns = (messages: { role: string }[]) => messages.filter((m) => m.role === "user").length;

export default function (pi: ExtensionAPI) {
  if (process.env.HINDSIGHT_AUTO_RETAIN === "false") return;
  const banks = new Set<string>();
  let saved: number | undefined; // user turns of this session already saved
  let queue: Promise<void> = Promise.resolve(); // one save at a time

  const save = async (ctx: ExtensionContext, atEnd: boolean) => {
    const config = loadHindsightConfig(settings);
    if (!isHindsightConfigured(config)) return;
    const messages = extractMessages(ctx.sessionManager.getEntries());
    const turns = userTurns(messages);
    if (saved === undefined) {
      const marker = ctx.sessionManager
        .getEntries()
        .filter((e) => e.type === "custom")
        .findLast((e) => e.customType === MARKER)?.data;
      // Without a marker, omp's own auto-retain saved all but the newest turns.
      saved =
        typeof marker === "object" && marker !== null && "turns" in marker && typeof marker.turns === "number"
          ? marker.turns
          : Math.max(0, turns - config.retainEveryNTurns);
    }
    const from = saved; // a session switch can clear `saved` during the awaits below
    if (turns - from < (atEnd ? 1 : config.retainEveryNTurns)) return;

    const window = sliceLastTurnsByUserBoundary(messages, turns - from + config.retainOverlapTurns);
    const { transcript } = prepareRetentionTranscript(window, true, { includeTimestamps: true });
    if (!transcript) return;
    const sessionId = ctx.sessionManager.getSessionId();
    const { bankId, retainTags } = computeBankScope(config, ctx.cwd);
    const client = createHindsightClient(config);
    await ensureBankExists(client, bankId, config, banks);
    await client.retain(bankId, transcript, {
      documentId: `${sessionId}-${from + 1}-${turns}`,
      context: config.retainContext,
      metadata: { session_id: sessionId },
      tags: retainTags,
      timestamp: new Date(messages.at(-1)?.timestamp ?? Date.now()),
      async: true,
      signal: atEnd ? AbortSignal.timeout(EXIT_TIMEOUT_MS) : undefined,
    });
    saved = turns;
    pi.appendEntry(MARKER, { turns });
  };
  const enqueue = (ctx: ExtensionContext, atEnd = false) => {
    // Subagents are not saved, like in omp; their results reach the main session's transcript.
    if (ctx.agent.kind !== "main") return;
    queue = queue
      .then(() => save(ctx, atEnd))
      .catch((error) => logger.warn("hindsight-saves: save failed", { error: String(error) }));
    return queue;
  };
  const forget = () => {
    saved = undefined;
  };

  pi.on("agent_end", (_event, ctx) => void enqueue(ctx));
  // `omp -p` runs are mostly one-turn scripts, not conversations: like before, only their 3rd turn saves.
  pi.on("session_shutdown", (_event, ctx) => (ctx.mode === "print" ? queue : enqueue(ctx, true)));
  pi.on("session_before_switch", async (_event, ctx) => void (await enqueue(ctx, true)));
  pi.on("session_switch", forget);
  pi.on("session_branch", forget);
  pi.on("session_tree", forget);
}
