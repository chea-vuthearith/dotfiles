// Outside the server the `omp` command picks the project's profile from a copy (../../omp-profile.sh). This asks the
// server once omp runs and shows what `omp-profile --check` has to say: the copy was old, or the server is away.

import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";

export default function (pi: ExtensionAPI) {
  const profile = process.env.OMP_PROJECT_PROFILE; // set by ../../omp-launcher.sh when the project decided
  delete process.env.OMP_PROJECT_PROFILE; // not for an omp started by an agent of this one
  if (!profile) return;
  let checked = false;
  pi.on("session_start", (_event, ctx) => {
    if (checked || ctx.agent.kind !== "main") return;
    checked = true;
    const check = Bun.spawn(["omp-profile", "--check", profile], { stdin: "ignore", stdout: "pipe", stderr: "ignore" });
    new Response(check.stdout)
      .text()
      .then((text) => {
        const message = text.trim();
        if (!message) return;
        if (ctx.hasUI) ctx.ui.notify(message, "warning");
        else console.error(`omp: ${message}`);
      })
      .catch((error: unknown) => console.error(`project-profile: ${error}`));
  });
}
