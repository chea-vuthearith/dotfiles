// Refuses bash calls that create, move or remove git worktrees behind `wt`'s back
// (`git worktree add|move|remove|prune`, `omp worktree ...`): those leave worktrees the
// wt registry does not know. Matches anywhere in the command, so `git -C repo worktree add`,
// `cd x && git worktree add` and `ssh host 'git worktree add ...'` are caught too.
// `git worktree list` stays allowed. `wt` itself runs git inside its own process, which
// never passes through this tool_call hook.
// @ts-nocheck

const GIT_WORKTREE_WRITE =
  /\bgit(?:\s+(?:-[Cc]\s+\S+|--[\w-]+(?:=\S+)?|-\w+))*\s+worktree\s+(?:add|move|mv|remove|rm|prune)\b/;
const OMP_WORKTREE = /\bomp\s+worktree\b/;

const REASON =
  "Blocked: create and remove worktrees only through `wt`, which keeps the one registry of every worktree. " +
  'Use `wt add -C <repo> -b <branch> <path> <base> --for "<PR or item>"` to create, `wt rm <path>` to remove, ' +
  "`wt adopt` for an existing one, `wt ls` to list. Read-only `git worktree list` is allowed.";

export default function (pi) {
  pi.on("tool_call", (event) => {
    if (event.toolName !== "bash") return;
    const command = event.input?.command ?? "";
    if (GIT_WORKTREE_WRITE.test(command) || OMP_WORKTREE.test(command)) {
      return { block: true, reason: REASON };
    }
  });
}
