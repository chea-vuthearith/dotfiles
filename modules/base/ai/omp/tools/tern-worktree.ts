// omp custom tool: tern_worktree
// Creates a git worktree with `wt switch --create`, moves this omp session there with /move once
// the current turn ends, then delivers "continue" so the agent resumes without user input.
// Tern only: /move has to be typed into this agent's pane.
// Guide: ~/dotfiles/modules/base/ai/omp/tools/README.md
import type * as Zod from "@oh-my-pi/omptype/zod";
import type { CustomToolFactory } from "@oh-my-pi/pi-coding-agent";
import { spawn } from "node:child_process";
import { closeSync, mkdirSync, openSync } from "node:fs";
import { homedir } from "node:os";
import { basename, dirname, join } from "node:path";

// Runs detached after the tool returns: /move is refused while a turn is running, and it is a
// slash command, so it is typed (the inbox socket behind tern-msg skips command handling).
// "continue" goes through tern-msg --raw: the inbox never touches a draft in the prompt.
const MOVE_SCRIPT = `
p=$1; d=$2
field() { tern inspect --json | jq -r --argjson p "$p" --arg f "$1" 'first(.panes[] | select(.pane == $p)) | .[$f]'; }
working() { field working; }
# Two idle reads in a row: \`working\` drops briefly between a tool run and the next model call.
# omp keeps \`working\` true while an approval or ask dialog is open (tern inspect has no separate
# blocked state), so no key is ever typed into a dialog: the job gives up instead.
wait_idle() {
  local i=0 n=0
  while ((i < 2)); do
    if [[ $(working) == false ]]; then i=$((i + 1)); else i=0; fi
    (( ++n > $1 )) && return 1
    sleep 1
  done
}
wait_idle 600 || { echo "still working after 10 minutes (busy, or waiting on a dialog); nothing typed, /move not sent"; exit 1; }
before=$(field omp_session_file)
tern send "$p" keys ctrl+c >/dev/null # clear any draft in the prompt (Up recalls it)
# The leading ':' makes omp's path completion find nothing, so no popup swallows the Enter;
# /move strips it and resolves the plain path.
tern send "$p" paste "/move :$d" >/dev/null
tern send "$p" keys enter >/dev/null
# Confirmed by tern's omp_session_file moving to another session folder, not by reading the screen
# (a pane no window shows captures empty). A dialog the turn settled on swallows the keys: the
# file stays put and nothing more is sent.
for _ in {1..30}; do
  sleep 1
  now=$(field omp_session_file)
  if [[ -n $now && $now != "$before" ]]; then moved=1; break; fi
done
[[ -n \${moved:-} ]] || { echo "session file did not move; /move not confirmed, check pane $p; continue not sent"; exit 1; }
echo "moved OK: $d (session $now)"
wait_idle 60 || { echo "agent not settled after /move; continue not sent"; exit 1; }
tern-msg --raw "$p" "continue: this session now runs in $d (moved by tern_worktree); resume the remaining work here" || exit 1
echo "continue sent"
`;

const factory: CustomToolFactory = (pi) => {
  async function run(cmd: string, args: string[], signal?: AbortSignal): Promise<string> {
    const r = await pi.exec(cmd, args, { signal });
    if (r.killed) throw new Error("cancelled");
    if (r.code !== 0) throw new Error(`${cmd} ${args.join(" ")} failed (exit ${r.code}): ${(r.stderr || r.stdout).trim()}`);
    return r.stdout.trim();
  }
  const parameters = pi.zod.object({
    branch: pi.zod.string().describe("New branch name, e.g. docs/milkrun"),
    base: pi.zod.string().optional().describe("Base ref for the branch (default: HEAD)"),
    repo: pi.zod.string().optional().describe("Path inside the repo (default: current directory)"),
  });

  return {
    name: "tern_worktree",
    label: "Tern Worktree",
    description:
      "Create a git worktree (new branch) and move this omp session into it (/move, sent automatically " +
      "after the current turn ends), then prompt the agent with \"continue\" so it resumes in the worktree. " +
      "Call it as the LAST action of a turn and end the turn: the session move runs only once the agent is idle. " +
      "Files you want in the worktree must be moved before calling. Requires running inside Tern.",
    parameters,

    async execute(_id, params: Zod.infer<typeof parameters>, onUpdate, _ctx, signal) {
      const pane = process.env.TERN_PANE;
      if (!pane) throw new Error("not running inside Tern (TERN_PANE unset); nothing created");
      const step = (text: string) => onUpdate?.({ content: [{ type: "text", text }], details: {} });

      const cwd = params.repo ?? process.cwd();
      const root = await run("git", ["-C", cwd, "rev-parse", "--show-toplevel"], signal);
      // The main checkout's folder: --show-toplevel inside a linked worktree names the worktree.
      const common = await run("git", ["-C", cwd, "rev-parse", "--path-format=absolute", "--git-common-dir"], signal);
      const name = basename(dirname(common));

      step(`Creating a worktree for ${params.branch}…`);
      const created = await run(
        "wt",
        ["-C", root, "switch", "--create", params.branch, "--base", params.base ?? "HEAD", "--no-cd", "--format", "json"],
        signal,
      );
      const dest: string = JSON.parse(created).path;
      await run(
        "wt",
        ["-C", root, "config", "state", "vars", "set", "purpose=tern_worktree session move", "--branch", params.branch],
        signal,
      );

      const logDir = join(homedir(), ".local/state/omp-orchestrator", name, "team/tern-worktree");
      mkdirSync(logDir, { recursive: true });
      const log = join(logDir, `${Date.now()}.log`);
      const fd = openSync(log, "w");
      const child = spawn("bash", ["-c", MOVE_SCRIPT, "_", pane, dest], { detached: true, stdio: ["ignore", fd, fd] });
      child.unref();
      closeSync(fd);

      const text =
        `Worktree ${dest} (branch ${params.branch}) created. When this turn ends, /move ${dest} will be sent, ` +
        `then "continue" (log: ${log}). End the turn now; resume the remaining work in the next turn.`;
      return { content: [{ type: "text", text }], details: { worktree: dest, branch: params.branch, pane, log } };
    },
  };
};

export default factory;
