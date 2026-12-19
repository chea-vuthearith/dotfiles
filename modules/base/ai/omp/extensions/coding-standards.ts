// Enforces ../../coding-standards (hard-coded identities, repeated literal paths, duplicated constants,
// marker files, magic exit codes, type-system escapes) on every agent, main and subagents:
// - after each edit/write, the edited files' added lines are checked and the findings are
//   appended to the tool result, so the agent fixes them in the next step;
// - a commit, push or PR (bash git/gh, eval `commit`, pr_publish) is refused while the branch's
//   added lines have findings or a repo check from .coding-standards.json `checks` fails.
import { execFileSync } from "node:child_process";
import { existsSync, statSync } from "node:fs";
import { dirname, isAbsolute, resolve } from "node:path";

interface Run {
  ok: boolean;
  out: string;
}

interface ExecError {
  status?: number;
  stdout?: string;
  stderr?: string;
}

function isExecError(e: unknown): e is ExecError {
  return typeof e === "object" && e !== null && "status" in e;
}

function run(cwd: string, args: string[]): Run {
  try {
    execFileSync("coding-standards", args, { cwd, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], timeout: 120_000 });
    return { ok: true, out: "" };
  } catch (e) {
    // exit 1 = findings; anything else (not a git repo, missing tool) is not this hook's to block on
    if (isExecError(e) && e.status === 1) return { ok: false, out: `${e.stdout ?? ""}${e.stderr ?? ""}`.trim() };
    return { ok: true, out: "" };
  }
}

function str(v: unknown): string {
  return typeof v === "string" ? v : "";
}

// files an edit/write call touched, absolute
function editedPaths(toolName: string, input: Record<string, unknown>, cwd: string): string[] {
  const raw: string[] = [];
  if (toolName === "write") raw.push(str(input.path));
  if (toolName === "edit") {
    for (const m of str(input.input).matchAll(/^\[([^\]\n]+?)#[0-9A-F]{4}\]/gm)) raw.push(m[1]);
    if (str(input.path)) raw.push(str(input.path));
  }
  return raw
    .filter((p) => p && !/^[a-z]+:\/\//.test(p))
    .map((p) => (isAbsolute(p) ? p : resolve(cwd, p)))
    .filter((p) => existsSync(p) && statSync(p).isFile());
}

const GIT_GATE = /\bgit\b[^;&|\n]*\s(commit|push)\b|\bgh\s+pr\s+(create|ready|merge)\b/;

function gateCwd(toolName: string, input: Record<string, unknown>, cwd: string): string | null {
  if (toolName === "bash" && GIT_GATE.test(str(input.command))) {
    const c = str(input.cwd);
    return c ? resolve(cwd, c) : cwd;
  }
  if (toolName === "eval" && /\bcommit\s*\.\s*draft\b|\.commit\s*\(/.test(str(input.code))) return cwd;
  if (toolName === "write" && str(input.path).startsWith("xd://pr_publish")) return cwd;
  return null;
}

interface ToolEvent {
  toolName: string;
  input?: Record<string, unknown>;
  isError?: boolean;
  content?: { type: string; text?: string }[];
}

interface Ctx {
  cwd: string;
}

interface Pi {
  on(event: "tool_call", h: (e: ToolEvent, ctx: Ctx) => { block: true; reason: string } | undefined): void;
  on(event: "tool_result", h: (e: ToolEvent, ctx: Ctx) => { content: { type: "text"; text: string }[] } | undefined): void;
}

export default function (pi: Pi) {
  pi.on("tool_call", (event, ctx) => {
    const cwd = gateCwd(event.toolName, event.input ?? {}, ctx.cwd);
    if (cwd === null) return undefined;
    const r = run(cwd, ["--gate"]);
    if (r.ok) return undefined;
    return {
      block: true,
      reason:
        "coding-standards refuses this commit/push/PR: the branch adds code that breaks the standards below. " +
        "Fix the design (declare the identity/path/constant once, one validated record instead of marker files, " +
        "real types instead of escapes), then retry.\n\n" +
        r.out,
    };
  });

  pi.on("tool_result", (event, ctx) => {
    if (event.isError || (event.toolName !== "edit" && event.toolName !== "write")) return undefined;
    const paths = editedPaths(event.toolName, event.input ?? {}, ctx.cwd);
    if (!paths.length) return undefined;
    const r = run(dirname(paths[0]), paths);
    if (r.ok) return undefined;
    return {
      content: [
        ...(event.content ?? []).map((c) => ({ type: "text" as const, text: c.text ?? "" })),
        {
          type: "text",
          text:
            "\n<coding-standards>\nThe edit landed but breaks the coding standards; fix these before anything else " +
            "(commits, pushes and PRs are refused until they are gone):\n" +
            r.out +
            "\n</coding-standards>",
        },
      ],
    };
  });
}
