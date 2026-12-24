// omp custom tool: pr_publish
// Checks a PR body (pr-description banned list + vale), uploads proof images with gh attach,
// publishes title/body and verifies the result. The work is the `pr-publish` script (./pr-publish.sh).
// Guide: ~/dotfiles/modules/base/ai/omp/tools/README.md
import type * as Zod from "@oh-my-pi/omptype/zod";
import type { CustomToolFactory } from "@oh-my-pi/pi-coding-agent";

const factory: CustomToolFactory = (pi) => {
  const z = pi.zod;
  const parameters = z.object({
    pr: z.union([z.number().int(), z.string()]).describe("PR number or URL"),
    repo: z.string().optional().describe("owner/name (default: repo of the current directory)"),
    body_file: z.string().describe("Markdown file with the body you wrote"),
    title: z.string().optional().describe("New PR title"),
    images: z
      .array(
        z.object({
          path: z.string().describe("Local image or video file"),
          label: z.string().describe("Column, usually 'before' or 'after'"),
          caption: z.string().optional().describe("Row label, e.g. 'Assets, 1440 px'; same caption = same row"),
        }),
      )
      .optional(),
    dry_run: z.boolean().default(true),
    confirm: z.boolean().optional().describe("Allow publishing to a non-draft PR or someone else's PR"),
  });
  return {
    name: "pr_publish",
    label: "PR Publish",
    description:
      "Check and publish a PR body you wrote. Runs the pr-description banned/reader checks and vale on the " +
      "body (findings with line numbers), uploads proof images with gh attach and renders them as a Before/After " +
      "table in place of the line `<!-- pr_publish:images -->`. dry_run (default true) only checks and shows the " +
      "rendered body. dry_run=false edits the PR title/body, re-fetches it, verifies every image URL downloads and " +
      "returns the diff between intended and fetched body. Refuses on findings, and on non-draft PRs or PRs " +
      "authored by someone else unless confirm=true.",
    parameters,

    async execute(_id, params: Zod.infer<typeof parameters>, _onUpdate, _ctx, signal) {
      const args = ["--pr", String(params.pr), "--body-file", params.body_file];
      if (params.repo) args.push("--repo", params.repo);
      if (params.title) args.push("--title", params.title);
      for (const i of params.images ?? [])
        args.push("--image", [i.path, i.label, i.caption ?? ""].map((s) => s.replace(/[\t\n]/g, " ")).join("\t"));
      if (params.dry_run === false) args.push("--apply");
      if (params.confirm) args.push("--confirm");
      const r = await pi.exec("pr-publish", args, { signal });
      if (r.killed) throw new Error("cancelled");
      const out = `${r.stdout}${r.stderr ? `\n${r.stderr}` : ""}`.trim();
      if (r.code !== 0) throw new Error(`pr-publish exit ${r.code}:\n${out}`);
      return { content: [{ type: "text", text: out }], details: { exit: r.code } };
    },
  };
};

export default factory;
