// omp custom tool: pr_review_draft
// Posts PR review findings as ONE pending (draft) review that only the user can see and submit.
// It never submits: the create call has no `event`, and no events endpoint is ever called.
// Guide: ~/dotfiles/modules/base/ai/omp/tools/README.md
import type { CustomToolFactory } from "@oh-my-pi/pi-coding-agent";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import type * as Zod from "@oh-my-pi/omptype/zod";

type Side = "RIGHT" | "LEFT";
interface Finding { path: string; line: number; side?: Side; start_line?: number; body: string }

// Hunk index per side: line number -> hunk number. RIGHT = added + context lines (new file),
// LEFT = removed + context lines (old file). GitHub accepts comments only on these lines.
function hunkLines(patch: string): Record<Side, Map<number, number>> {
  const out = { RIGHT: new Map<number, number>(), LEFT: new Map<number, number>() };
  let oldN = 0, newN = 0, hunk = -1;
  for (const l of patch.split("\n")) {
    const m = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(l);
    if (m) { oldN = +m[1]; newN = +m[2]; hunk++; continue; }
    if (hunk < 0 || l.startsWith("\\")) continue;
    if (l.startsWith("+")) out.RIGHT.set(newN++, hunk);
    else if (l.startsWith("-")) out.LEFT.set(oldN++, hunk);
    else { out.RIGHT.set(newN++, hunk); out.LEFT.set(oldN++, hunk); }
  }
  return out;
}

const factory: CustomToolFactory = (pi) => {
  const z = pi.zod;
  // gh output is external input: every response is parsed with a schema.
  const PrFile = z.object({ filename: z.string(), patch: z.string().optional() });
  type PrFile = { filename: string; patch?: string };
  const Review = z.object({ id: z.number(), state: z.string(), html_url: z.string(), user: z.object({ login: z.string() }).nullable() });
  const Pages = <T extends Zod.ZodType>(item: T) => z.array(z.array(item)).transform((p) => p.flat());
  async function gh<T extends Zod.ZodType>(schema: T, args: string[], signal?: AbortSignal): Promise<Zod.infer<T>> {
    const r = await pi.exec("gh", args, { signal });
    if (r.killed) throw new Error("cancelled");
    if (r.code !== 0) throw new Error(`gh ${args.join(" ")} failed (exit ${r.code}): ${(r.stderr || r.stdout).trim()}`);
    const s = r.stdout.trim();
    return schema.parse(s ? JSON.parse(s) : null);
  }

  return {
    name: "pr_review_draft",
    label: "PR Review Draft",
    description:
      "Post PR review findings as one PENDING (unsubmitted) GitHub review that only the user sees and submits. " +
      "Validates every inline anchor against the PR diff first and posts nothing if any is outside it. " +
      "Refuses if you already have a pending review on the PR unless delete_existing is true. Never submits.",
    parameters: z.object({
      pr: z.number().int().positive().describe("PR number"),
      repo: z.string().optional().describe("owner/name (default: the repo of the current directory)"),
      summary: z.string().describe("Review body: verdict, main risks, and findings that have no diff line"),
      findings: z.array(z.object({
        path: z.string().describe("File path in the repo"),
        line: z.number().int().positive().describe("Line number in the file (last line for a range); must be inside a diff hunk"),
        side: z.enum(["RIGHT", "LEFT"]).optional().describe("RIGHT = new file (default), LEFT = removed lines"),
        start_line: z.number().int().positive().optional().describe("First line of a multi-line comment, same hunk and side"),
        body: z.string().describe("The finding: problem, why it matters, fix"),
      })).describe("Inline comments"),
      delete_existing: z.boolean().optional().describe("Delete your existing pending review on this PR first (ask the user before setting it)"),
    }),

    async execute(_id, params, onUpdate, _ctx, signal) {
      const step = (text: string) => onUpdate?.({ content: [{ type: "text", text }], details: {} });
      const repo: string = params.repo ?? (await gh(z.object({ nameWithOwner: z.string() }), ["repo", "view", "--json", "nameWithOwner"], signal)).nameWithOwner;
      const base = `repos/${repo}/pulls/${params.pr}`;

      step("Reading PR, diff and existing reviews…");
      const [pr, files, reviews, me] = await Promise.all([
        gh(z.object({ head: z.object({ sha: z.string() }) }), ["api", base], signal),
        gh(Pages(PrFile), ["api", "--paginate", "--slurp", `${base}/files?per_page=100`], signal),
        gh(Pages(Review), ["api", "--paginate", "--slurp", `${base}/reviews?per_page=100`], signal),
        gh(z.object({ login: z.string() }), ["api", "user"], signal),
      ]);

      const byPath = new Map<string, PrFile>(files.map((f): [string, PrFile] => [f.filename, f]));
      const bad: string[] = [];
      for (const f of params.findings as Finding[]) {
        const side = f.side ?? "RIGHT";
        const at = `${f.path}:${f.start_line ? `${f.start_line}-` : ""}${f.line} ${side}`;
        const file = byPath.get(f.path);
        if (!file) { bad.push(`${at}: file not changed in this PR`); continue; }
        if (!file.patch) { bad.push(`${at}: GitHub has no patch for this file (binary or too large)`); continue; }
        const lines = hunkLines(file.patch)[side];
        const h = lines.get(f.line);
        if (h === undefined) { bad.push(`${at}: line ${f.line} is not in a diff hunk on ${side}`); continue; }
        if (f.start_line !== undefined) {
          if (f.start_line >= f.line) bad.push(`${at}: start_line must be below line`);
          else if (lines.get(f.start_line) !== h) bad.push(`${at}: start_line ${f.start_line} is not in the same hunk as line ${f.line}`);
        }
      }
      if (bad.length) throw new Error(`Nothing posted. Anchors outside the diff (move them to a diff line or into summary):\n- ${bad.join("\n- ")}`);

      const pending = reviews.filter((r) => r.state === "PENDING" && r.user?.login === me.login);
      if (pending.length && !params.delete_existing)
        throw new Error(`Nothing posted. You already have a pending review on ${repo}#${params.pr} (id ${pending.map((r) => r.id).join(", ")}, ${pending[0].html_url}). ` +
          "Ask the user whether to replace it, then call again with delete_existing: true.");
      for (const r of pending) {
        step(`Deleting pending review ${r.id}…`);
        await gh(z.unknown(), ["api", "-X", "DELETE", `${base}/reviews/${r.id}`], signal);
      }

      step("Creating pending review…");
      // No `event` field: the review stays PENDING.
      const payload = JSON.stringify({
        commit_id: pr.head.sha,
        body: params.summary,
        comments: (params.findings as Finding[]).map((f) => ({
          path: f.path, line: f.line, side: f.side ?? "RIGHT", body: f.body,
          ...(f.start_line !== undefined ? { start_line: f.start_line, start_side: f.side ?? "RIGHT" } : {}),
        })),
      });
      const dir = await mkdtemp(join(tmpdir(), "pr-review-draft-"));
      const file = join(dir, "review.json");
      let created: Zod.infer<typeof Review>;
      try {
        await writeFile(file, payload);
        created = await gh(Review, ["api", "-X", "POST", `${base}/reviews`, "--input", file], signal);
      } finally {
        await rm(dir, { recursive: true, force: true });
      }

      const [check, comments] = await Promise.all([
        gh(Review, ["api", `${base}/reviews/${created.id}`], signal),
        gh(Pages(z.unknown()), ["api", "--paginate", "--slurp", `${base}/reviews/${created.id}/comments?per_page=100`], signal),
      ]);
      if (check.state !== "PENDING") throw new Error(`Review ${created.id} is ${check.state}, expected PENDING: ${check.html_url}`);
      if (comments.length !== params.findings.length)
        throw new Error(`Review ${created.id} has ${comments.length} comments, expected ${params.findings.length}: ${check.html_url}`);

      const text = `Pending review ${check.html_url} on ${repo}#${params.pr} at ${pr.head.sha.slice(0, 7)}: ` +
        `${comments.length} inline comment(s), unsubmitted. Only the user can see and submit it.` +
        (pending.length ? ` Replaced pending review ${pending.map((r) => r.id).join(", ")}.` : "");
      return { content: [{ type: "text", text }], details: { url: check.html_url, id: created.id, comments: comments.length, replaced: pending.map((r) => r.id) } };
    },
  };
};

export default factory;
