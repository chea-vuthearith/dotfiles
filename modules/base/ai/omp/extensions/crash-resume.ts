// Tells the `omp` shell function (../crash-resume.zsh) how to resume this session after a crash: the
// relaunch arguments, NUL-separated and ending in the session file. Written while the session is
// healthy, because a SIGKILLed omp leaves no recovery line.
// The file is named after the shell that waits for omp, so an omp started by the agent's own shell
// (which inherits the variable, but has another parent) never overwrites it.
// After the first crash in an hour it also tells the user on Telegram that the session is back; when it does
// not come back, the shell function says so.

import { mkdirSync, writeFileSync } from "node:fs";
import { hostname } from "node:os";
import path from "node:path";
import type { ExtensionAPI, ExtensionContext } from "@oh-my-pi/pi-coding-agent";
import { restartArgv } from "@oh-my-pi/pi-coding-agent/cli/flag-tables";
import { logger } from "@oh-my-pi/pi-utils";
import { sendTelegram } from "../lib/telegram-bot.ts";

export default function (pi: ExtensionAPI) {
  const file = process.env.OMP_RESUME_FILE;
  if (!file || path.basename(file) !== String(process.ppid)) return;
  const crashCode = process.env.OMP_CRASH_CODE;
  delete process.env.OMP_CRASH_CODE; // not for an omp started from this session
  let written: string | undefined;
  const save = (_event: unknown, ctx: ExtensionContext) => {
    if (ctx.agent.kind !== "main" || !ctx.hasUI) return;
    const session = ctx.sessionManager.getSessionFile();
    if (!session || session === written) return;
    mkdirSync(path.dirname(file), { recursive: true, mode: 0o700 });
    writeFileSync(file, [...restartArgv(process.argv.slice(2)), "--restore", session].join("\0"));
    written = session;
  };
  pi.on("session_start", save);
  if (crashCode) {
    pi.on("session_start", (_event, ctx) => {
      if (ctx.agent.kind !== "main") return;
      const name = ctx.sessionManager.getSessionName() ?? ctx.sessionManager.getSessionId();
      const text = `💥 ${hostname()} · ${path.basename(ctx.cwd)}\n\nomp crashed (exit code ${crashCode}) in "${name}" and came back by itself.`;
      sendTelegram(text)
        .catch(String)
        .then((error) => error && logger.warn("crash-resume: Telegram message failed", { error }));
    });
  }
  pi.on("session_switch", save);
  // /move renames the session file without an event of its own
  pi.on("agent_start", save);
}
