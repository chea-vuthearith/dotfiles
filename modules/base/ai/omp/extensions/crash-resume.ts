// Tells the `omp` shell function (../crash-resume.zsh) how to resume this session after a crash: the
// relaunch arguments, NUL-separated and ending in the session file. Written while the session is
// healthy, because a SIGKILLed omp leaves no recovery line.
// The file is named after the shell that waits for omp, so an omp started by the agent's own shell
// (which inherits the variable, but has another parent) never overwrites it.
// @ts-nocheck

import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { restartArgv } from "@oh-my-pi/pi-coding-agent/cli/flag-tables";

export default function (pi) {
  const file = process.env.OMP_RESUME_FILE;
  if (!file || path.basename(file) !== String(process.ppid)) return;
  let written;
  const save = (_event, ctx) => {
    if (ctx.agent.kind !== "main" || !ctx.hasUI) return;
    const session = ctx.sessionManager.getSessionFile();
    if (!session || session === written) return;
    mkdirSync(path.dirname(file), { recursive: true, mode: 0o700 });
    writeFileSync(file, restartArgv(process.argv.slice(2), session).join("\0"));
    written = session;
  };
  pi.on("session_start", save);
  pi.on("session_switch", save);
  // /move renames the session file without an event of its own
  pi.on("agent_start", save);
}
