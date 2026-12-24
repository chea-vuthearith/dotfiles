// omp custom tool: board
// The agents' kanban board (one project per repo, buckets Backlog/Doing/Blocked/Review/Done).
// Backend: Vikunja, through ../lib/board.ts only.
// Guide: ~/dotfiles/modules/base/ai/omp/tools/README.md
import type * as Zod from "@oh-my-pi/omptype/zod";
import type { CustomToolFactory } from "@oh-my-pi/pi-coding-agent";
import { basename, dirname } from "node:path";
import { Board, FIELDS, formatCard, NEEDS_USER, STATES } from "../lib/board.ts";

const factory: CustomToolFactory = (pi) => {
  const z = pi.zod;
  const parameters = z.object({
    action: z.enum(["list", "get", "add", "move", "update", "note", "stale"]),
    project: z.string().optional().describe("Board project, one per repo (default: the current repo's folder name)"),
    task: z.number().int().optional().describe("Card id (the #number)"),
    state: z.enum(STATES).optional(),
    title: z.string().optional(),
    text: z
      .string()
      .optional()
      .describe(
        "note: the note; add/update: the card's free text, for the user: **What**, **Why it matters**, **Where it stands**, **Next**; under ~150 words. Light Markdown (paragraphs, - bullets, ### headings, **bold**, `code`, URLs) renders as Vikunja rich text",
      ),
    fields: z
      .record(z.enum(FIELDS), z.string())
      .optional()
      .describe("Card fields to set; an empty string clears one"),
    labels: z.array(z.string()).optional(),
    blocker: z.string().optional().describe("move Blocked: what blocks it and who can unblock it"),
    needs_user: z.boolean().optional().describe(`move Blocked: only the user can unblock (label ${NEEDS_USER})`),
    pr: z.string().optional().describe("move Review: the PR url"),
    hours: z.number().optional().describe("stale: no check-in for this many hours"),
  });

  return {
    name: "board",
    label: "Board",
    description:
      "The kanban board that tracks agent work (one project per repo; the user reads it instead of asking for status). " +
      "A card is in Doing for as long as your todo list has an open item for it: starting an item → move Doing, from Tasked too (never move to Tasked: only the user assigns cards, so that move is refused). " +
      "Any other column means you are not planning to work on it now: blocked → move Blocked with `blocker` " +
      `(add needs_user: true when only the user can unblock it; that sets the \`${NEEDS_USER}\` label); deferred → Backlog; ` +
      "only someone else's review or merge left → move Review with `pr`; finished or dropped → move Done. No per-step notes. " +
      "The card's free text (add/update `text`) is for the user, who has not seen the work: what the problem or feature is " +
      "as a user sees it, why it matters, where it stands (branch/PR links, what was verified) and what the user must " +
      "decide or do (a question if a decision); no bare SHAs or jargon without saying what they are; under ~150 words. " +
      "Rewrite it whenever the state changes. Text and notes take light Markdown (blank-line paragraphs, `- ` bullets, " +
      "`### ` headings, **bold**, `code`, bare URLs); write the card text as **What**, **Why it matters**, **Where it stands**, **Next**. " +
      "Actions: list {project?, state?} (open cards; state Done for the history), get {task}, " +
      "add {project?, title, fields?, text?, labels?}, move {task, state, blocker?, needs_user?, pr?}, update {task, fields?, " +
      `title?, text?}, note {task, text}, stale {project?, hours} (Doing, and Blocked without ${NEEDS_USER}, with no ` +
      "check-in for `hours`). `project` defaults to the current repo's name. Card fields: " +
      `${FIELDS.join(", ")} (checkin is stamped on every write; session defaults to this session on add). ` +
      "If the board is unreachable the tool errors: keep working and say so in your reply.",
    parameters,

    async execute(_id, p: Zod.infer<typeof parameters>, _onUpdate, ctx, signal) {
      const need = <T>(v: T | undefined, what: string): T => {
        if (v === undefined || v === "") throw new Error(`board ${p.action}: ${what} is required`);
        return v;
      };
      const project = async () => {
        if (p.project) return p.project;
        const r = await pi.exec("git", ["rev-parse", "--path-format=absolute", "--git-common-dir"], { signal });
        if (r.code !== 0) throw new Error("board: not in a git repo; pass `project`");
        return basename(dirname(r.stdout.trim()));
      };
      const board = new Board(signal);
      let text: string;
      switch (p.action) {
        case "list": {
          const cards = await board.list(await project(), p.state);
          text = cards.length ? cards.map(formatCard).join("\n") : "no cards";
          break;
        }
        case "get": {
          const c = await board.get(need(p.task, "task"));
          text = [formatCard(c), c.text, ...c.notes.map((n) => `- ${n.time} ${n.text}`), c.url].filter(Boolean).join("\n");
          break;
        }
        case "add": {
          const fields = { session: ctx.sessionManager.getSessionId(), ...p.fields };
          text = formatCard(await board.add(await project(), need(p.title, "title"), fields, p.text, p.labels));
          break;
        }
        case "move": {
          const state = need(p.state, "state");
          // The dispatcher treats every card in Tasked as the user's assignment, and Vikunja does not record who moved it.
          if (state === "Tasked") {
            throw new Error("board move: only the user moves cards to Tasked (it assigns the card to the repo's orchestrator); if you are starting the work, move it to Doing");
          }
          // Whoever starts the work owns the card from now on: its session is the one to wake or resume.
          const fields = state === "Doing" ? { session: ctx.sessionManager.getSessionId() } : {};
          text = formatCard(await board.move(need(p.task, "task"), state, { blocker: p.blocker, needsUser: p.needs_user, pr: p.pr, fields }));
          break;
        }
        case "update":
          text = formatCard(await board.update(need(p.task, "task"), { fields: p.fields, title: p.title, text: p.text }));
          break;
        case "note":
          await board.note(need(p.task, "task"), need(p.text, "text"));
          text = `noted on #${p.task}`;
          break;
        case "stale": {
          const cards = await board.stale(await project(), need(p.hours, "hours"));
          text = cards.length ? cards.map(formatCard).join("\n") : `no open card older than ${p.hours} h`;
          break;
        }
      }
      return { content: [{ type: "text", text }], details: {} };
    },
  };
};

export default factory;
