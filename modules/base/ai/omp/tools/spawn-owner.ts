// omp custom tool: spawn_owner
// Orchestrator setup for one owner: worktree via `wt add`, team dir, brief.md from the orchestrator
// skill's "Brief template", a row in owners.md, and the `task` call to spawn the owner.
// It does not spawn the agent.
// Guide: ~/dotfiles/modules/base/ai/omp/tools/README.md
import type { CustomToolFactory } from "@oh-my-pi/pi-coding-agent";
import { appendFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { basename, dirname, join } from "node:path";

// The deployed orchestrator skill (profile aware: getAgentDir follows --profile).
function briefTemplate(agentDir: string): { path: string; text: string } {
  const path = join(agentDir, "skills", "orchestrator", "SKILL.md");
  const m = readFileSync(path, "utf8").match(/^## Brief template\n+```\n([\s\S]*?)```/m);
  if (!m) throw new Error(`no "## Brief template" code block in ${path}`);
  return { path, text: m[1] };
}

const factory: CustomToolFactory = (pi) => {
  const z = pi.zod;
  async function run(cmd: string, args: string[], signal?: AbortSignal) {
    const r = await pi.exec(cmd, args, { signal });
    if (r.killed) throw new Error("cancelled");
    return r;
  }
  async function must(cmd: string, args: string[], signal?: AbortSignal): Promise<string> {
    const r = await run(cmd, args, signal);
    if (r.code !== 0) throw new Error(`${cmd} ${args.join(" ")} failed (exit ${r.code}): ${(r.stderr || r.stdout).trim()}`);
    return r.stdout.trim();
  }

  return {
    name: "spawn_owner",
    label: "Spawn Owner",
    description:
      "Orchestrator setup for one owner (one PR): creates the worktree with `wt add`, the team dir, " +
      "team/<owner>/brief.md from the orchestrator skill's Brief template, and an owners.md row; returns the " +
      "`task` call to spawn the owner. Does not spawn the agent. Refuses if the branch, worktree or brief exists.",
    parameters: z.object({
      repo: z.string().describe("Path inside the repo"),
      owner: z.string().regex(/^[A-Za-z][A-Za-z0-9]*$/).describe("Owner agent name (CamelCase), also the team dir name"),
      branch: z.string().describe("New branch, e.g. feat/foo"),
      base: z.string().describe("Base ref: top of the linear PR stack"),
      purpose: z.string().describe("What the PR does (goal line, wt --for)"),
      mode: z.enum(["SPEC-ONLY", "CODE"]),
      decisions: z.string().optional().describe("Decisions already made"),
      start_from: z.string().optional().describe("Files / symbols to start from"),
      out_of_scope: z.string().optional(),
    }),

    async execute(_id, p, _onUpdate, _ctx, signal) {
      const common = await must("git", ["-C", p.repo, "rev-parse", "--path-format=absolute", "--git-common-dir"], signal);
      const root = dirname(common); // main checkout, also when `repo` is a linked worktree
      const name = basename(root);
      const slug = p.branch.replaceAll("/", "-");
      const worktree = join(homedir(), "worktrees", name, slug);
      const state = join(homedir(), ".local/state/omp-orchestrator", name);
      const teamDir = join(state, "team", p.owner);
      const brief = join(teamDir, "brief.md");

      if ((await run("git", ["-C", root, "rev-parse", "--verify", "--quiet", `refs/heads/${p.branch}`], signal)).code === 0)
        throw new Error(`branch ${p.branch} already exists in ${root}; nothing created`);
      if (existsSync(worktree)) throw new Error(`${worktree} already exists; nothing created`);
      if (existsSync(brief)) throw new Error(`${brief} already exists (owner ${p.owner} taken); nothing created`);

      const values: Record<string, string> = {
        mode: p.mode,
        purpose: p.purpose,
        worktree,
        team_dir: teamDir,
        base: p.base,
        branch: p.branch,
        decisions: p.decisions ?? "none",
        start_from: p.start_from ?? "-",
        out_of_scope: p.out_of_scope ?? "-",
      };
      const tpl = briefTemplate(pi.pi.getAgentDir());
      const text = tpl.text.replace(/\{(\w+)\}/g, (all, k) => {
        if (!(k in values)) throw new Error(`unknown placeholder ${all} in ${tpl.path} Brief template`);
        return values[k];
      });

      await must("wt", ["add", "-C", root, "-b", p.branch, worktree, p.base, "--for", p.purpose, "--agent", p.owner], signal);
      mkdirSync(teamDir, { recursive: true });
      writeFileSync(brief, text);
      const owners = join(state, "owners.md");
      if (!existsSync(owners))
        writeFileSync(owners, "| Owner | PR | Branch | Worktree | Status |\n|---|---|---|---|---|\n");
      appendFileSync(owners, `| ${p.owner} | - | ${p.branch} | ${worktree} | spawned (${p.mode}) |\n`);

      const call = JSON.stringify(
        {
          context: `Owner brief: ${brief}`,
          tasks: [
            {
              name: p.owner,
              task: `Read your brief ${brief} first and follow it. Work only in ${worktree}.`,
              solutionSpace: p.purpose,
            },
          ],
        },
        null,
        2,
      );
      return {
        content: [
          {
            type: "text",
            text:
              `Worktree: ${worktree} (branch ${p.branch} from ${p.base})\nBrief: ${brief}\nowners.md: ${owners}\n` +
              `Spawn the owner (isolation off) with this task call:\n${call}`,
          },
        ],
        details: { worktree, brief, owners, teamDir, branch: p.branch },
      };
    },
  };
};

export default factory;
