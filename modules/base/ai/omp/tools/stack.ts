// omp custom tool: stack
// GitHub stacked PRs through `gh stack`; the work is in omp-stack (./stack.sh), this file checks
// params and the confirm gate. Guide: ~/dotfiles/modules/base/ai/omp/tools/README.md
import type * as Zod from "@oh-my-pi/omptype/zod";
import type { CustomToolFactory } from "@oh-my-pi/pi-coding-agent";

const parameters = (z: typeof Zod) =>
  z.object({
    action: z.enum(["view", "link", "rebase", "sync", "merge"]),
    repo: z.string().optional().describe("Path inside the repo (default: current directory); rebase/sync act on its checked-out branch's stack"),
    prs: z.array(z.number().int()).optional()
      .describe("PR numbers, bottom to top. link: 2+; view: one PR in the stack (optional); merge: the top PR to merge up to"),
    confirm: z.boolean().optional().describe("Run rebase/sync/merge instead of returning the plan"),
  });
type Params = Zod.infer<ReturnType<typeof parameters>>;

const factory: CustomToolFactory = (pi) => ({
  name: "stack",
  label: "Stack",
  description:
    "GitHub stacked PRs (gh stack). view: the stack as JSON (default: the stack of the repo's current branch). " +
    "link: link prs bottom to top; refuses unless each PR is already based on the one below (bottom on the default branch), " +
    "then checks the stack's order. " +
    "rebase / sync: cascade rebase (sync also fetches and syncs) the current branch's stack and force-push; " +
    "without confirm returns the plan (branches to force-push, current vs new base); refused while the trunk's checkout is behind the remote. " +
    "merge: merges prs[0] and every open PR below it, all or nothing; without confirm returns the PRs that would merge. " +
    "Set confirm=true only after the user approved that exact rebase/sync/merge.",
  parameters: parameters(pi.zod),

  async execute(_id, params: Params, _onUpdate, _ctx, signal) {
    const prs = (params.prs ?? []).map(String);
    const want = (ok: boolean, msg: string) => {
      if (!ok) throw new Error(`stack ${params.action}: ${msg}`);
    };
    let args: string[];
    switch (params.action) {
      case "view":
        want(prs.length <= 1, "takes at most one PR");
        args = ["view", ...prs];
        break;
      case "link":
        want(prs.length >= 2, "needs at least two PRs, bottom to top");
        args = ["link", ...prs];
        break;
      case "rebase":
      case "sync":
        want(prs.length === 0, "acts on the repo's current branch's stack; pass repo, not prs");
        args = [params.confirm ? params.action : "plan"];
        break;
      case "merge":
        want(prs.length === 1, "needs exactly one PR: the top PR to merge up to");
        args = [params.confirm ? "merge" : "merge-plan", ...prs];
        break;
    }
    const r = await pi.exec("omp-stack", [params.repo ?? process.cwd(), ...args], { signal });
    if (r.killed) throw new Error("cancelled");
    if (r.code !== 0) throw new Error(`omp-stack ${args.join(" ")} failed (exit ${r.code}):\n${(r.stderr || r.stdout).trim()}`);
    const gated = !params.confirm && ["rebase", "sync", "merge"].includes(params.action);
    const text = (gated ? `PLAN ONLY, nothing changed. Run with confirm=true after the user approves:\n` : "") +
      r.stdout.trim() + (r.stderr.trim() ? `\n\ngh stack output:\n${r.stderr.trim()}` : "");
    return { content: [{ type: "text", text }], details: { action: params.action, planOnly: gated } };
  },
});

export default factory;
