// Kanban board client over the Vikunja REST API, shared by the `board` tool (tools/board.ts) and
// the away `checkin` tool (extensions/telegram.ts). Nothing else talks to Vikunja, so the backend
// can be swapped by rewriting this file.
// Both importers are linked from one store dir holding all of modules/base/ai/omp (see ai/default.nix): Bun
// resolves imports from a module's real path, so a relative import across separate store files fails.
import { closeSync, openSync, readFileSync, statSync, unlinkSync } from "node:fs";
import { mkdir } from "node:fs/promises";
import { homedir } from "node:os";
import { basename, dirname, join } from "node:path";
import { spawnSync } from "node:child_process";

export const STATES = ["Backlog", "Tasked", "Doing", "Blocked", "Review", "Done"] as const;
export type State = (typeof STATES)[number];
/** Label on cards that wait for the user; always paired with state Blocked. */
export const NEEDS_USER = "needs-you";
export const FIELDS = ["owner", "session", "branch", "worktree", "pr", "blocker", "checkin"] as const;
export type Field = (typeof FIELDS)[number];
export type Fields = Partial<Record<Field, string>>;
/** Cards with no repo go to the user's Vikunja default project (id 1, titled "Inbox"); never looked up by title or created. */
export const INBOX = "Inbox";
const INBOX_ID = 1;

export interface Card {
  id: number;
  title: string;
  state: State | string;
  done: boolean;
  fields: Fields;
  text: string;
  labels: string[];
  updated: string;
  url: string;
}

export class BoardError extends Error {}

interface Config {
  url: string;
  token: string;
}

const CONFIG_FILE = join(homedir(), ".config/board/config.json");
const LOCK_FILE = join(homedir(), ".local/state/omp/board.lock");
const LOCK_STALE_MS = 60_000;

// ~/.config/board/config.json: {"url": "http://server:3456", "tokenFile": "/run/secrets/vikunja-token"}
// (written by the vikunja module); BOARD_URL / BOARD_TOKEN override it.
function loadConfig(): Config {
  let file: { url?: string; tokenFile?: string } = {};
  try {
    file = JSON.parse(readFileSync(CONFIG_FILE, "utf8"));
  } catch (e) {
    if (!process.env.BOARD_URL || !process.env.BOARD_TOKEN) throw new BoardError(`board not configured: cannot read ${CONFIG_FILE} (${e})`);
  }
  const url = process.env.BOARD_URL ?? file.url;
  let token = process.env.BOARD_TOKEN;
  if (!token && file.tokenFile) {
    try {
      token = readFileSync(file.tokenFile, "utf8").trim();
    } catch (e) {
      throw new BoardError(`board token unreadable: ${file.tokenFile} (${e})`);
    }
  }
  if (!url || !token) throw new BoardError(`board not configured: url or token missing (${CONFIG_FILE}, BOARD_URL, BOARD_TOKEN)`);
  return { url: url.replace(/\/+$/, ""), token };
}

function parseProjectInfo(html: string): { repo?: string; path?: string } {
  const out: { repo?: string; path?: string } = {};
  for (const line of htmlToText(html).split("\n")) {
    const m = /^(repo|path): (\S+)$/.exec(line.trim());
    if (m) out[m[1] as "repo" | "path"] = m[2];
  }
  return out;
}

/** owner/name of origin and the main checkout (not a linked worktree) of the repo at `cwd`. */
function gitRepo(cwd: string): { repo: string; path: string } | undefined {
  const git = (...args: string[]) => {
    const r = spawnSync("git", ["-C", cwd, ...args], { encoding: "utf8" });
    return r.status === 0 ? r.stdout.trim() : undefined;
  };
  const common = git("rev-parse", "--path-format=absolute", "--git-common-dir");
  const url = git("remote", "get-url", "origin");
  const repo = url && /[:/]([^/:]+\/[^/]+?)(?:\.git)?\/?$/.exec(url)?.[1];
  return common && repo ? { repo, path: dirname(common) } : undefined;
}

interface Project {
  id: number;
  view: number;
  buckets: Map<State, number>;
}

interface VTask {
  id: number;
  title: string;
  description: string;
  done: boolean;
  updated: string;
  labels: { id: number; title: string }[] | null;
  project_id: number;
}

// Card fields live in the description as "key: value" paragraphs above an <hr>, free text below;
// Vikunja has no custom fields, and this stays readable (and editable) in its web UI.
function parseDescription(html: string): { fields: Fields; text: string } {
  const cut = html.indexOf("<hr>");
  const head = cut < 0 ? html : html.slice(0, cut);
  const fields: Fields = {};
  let rest = "";
  for (const line of htmlToText(head).split("\n")) {
    const m = /^(\w+): (.*)$/.exec(line.trim());
    if (m && (FIELDS as readonly string[]).includes(m[1])) fields[m[1] as Field] = m[2];
    else if (line.trim()) rest += `${line.trim()}\n`;
  }
  const text = (rest + (cut < 0 ? "" : htmlToText(html.slice(cut + 4)))).trim();
  return { fields, text };
}

function renderDescription(fields: Fields, text: string): string {
  const head = FIELDS.filter((k) => fields[k]).map((k) => `<p>${k}: ${linkify(escapeHtml(fields[k]!))}</p>`).join("");
  return `${head}<hr>${markdown(text)}`;
}

/** Light Markdown to the HTML Vikunja's editor shows: blank-line paragraphs (lines inside one join with <br>),
 * `- ` bullets, `### ` headings, **bold**, `code`, bare URLs as links; everything else is escaped. */
function markdown(text: string): string {
  const out: string[] = [];
  let para: string[] = [];
  let list: string[] = [];
  const flush = () => {
    if (para.length) out.push(`<p>${para.join("<br>")}</p>`);
    if (list.length) out.push(`<ul>${list.map((l) => `<li><p>${l}</p></li>`).join("")}</ul>`);
    para = [];
    list = [];
  };
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    const h = /^#{1,6} (.*)$/.exec(line);
    const li = /^[-*] (.*)$/.exec(line);
    if (!line) flush();
    else if (h) {
      flush();
      out.push(`<h3>${inline(h[1])}</h3>`);
    } else if (li) {
      if (para.length) flush();
      list.push(inline(li[1]));
    } else {
      if (list.length) flush();
      para.push(inline(line));
    }
  }
  flush();
  return out.join("");
}

function inline(s: string): string {
  return linkify(escapeHtml(s))
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
}

/** URLs in already-escaped text become clickable in the web UI; htmlToText drops the tags again. */
function linkify(escaped: string): string {
  return escaped.replace(/https?:\/\/[^\s<`*]+/g, (u) => `<a href="${u.replaceAll('"', "&quot;")}">${u}</a>`);
}

/** Back to the Markdown `markdown` takes, so `board get` reads like what was written. */
function htmlToText(html: string): string {
  return html
    .replace(/<h\d[^>]*>/g, "### ")
    .replace(/<li[^>]*>/g, "- ")
    .replace(/<\/?strong>|<\/?b>/g, "**")
    .replace(/<\/?code>/g, "`")
    .replace(/<br\s*\/?>|<\/li>/g, "\n")
    .replace(/<\/p>|<\/h\d>|<\/ul>|<\/ol>/g, "\n\n")
    .replace(/<[^>]+>/g, "")
    .replace(/\n\s*\n(?=- )/g, "\n")
    .replace(/\n{3,}/g, "\n\n")
    .replaceAll("&lt;", "<")
    .replaceAll("&gt;", ">")
    .replaceAll("&quot;", '"')
    .replaceAll("&amp;", "&");
}

export class Board {
  #cfg: Config;
  #projects = new Map<string, Project>();

  constructor(private signal?: AbortSignal) {
    this.#cfg = loadConfig();
  }

  async #api<T>(method: string, path: string, body?: unknown): Promise<T> {
    let res: Response;
    try {
      res = await fetch(`${this.#cfg.url}/api/v1${path}`, {
        method,
        headers: { authorization: `Bearer ${this.#cfg.token}`, "content-type": "application/json" },
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: this.signal ? AbortSignal.any([this.signal, AbortSignal.timeout(15_000)]) : AbortSignal.timeout(15_000),
      });
    } catch (e) {
      throw new BoardError(`board unreachable (${this.#cfg.url}): ${e instanceof Error ? e.message : e}`);
    }
    const raw = await res.text();
    if (!res.ok) {
      let msg = raw;
      try {
        msg = JSON.parse(raw).message ?? raw;
      } catch {}
      throw new BoardError(`board: ${method} ${path} failed (${res.status}): ${msg}`);
    }
    return (raw ? JSON.parse(raw) : undefined) as T;
  }

  async #all<T>(path: string): Promise<T[]> {
    const out: T[] = [];
    const sep = path.includes("?") ? "&" : "?";
    for (let page = 1; ; page++) {
      const batch = await this.#api<T[]>("GET", `${path}${sep}page=${page}&per_page=50`);
      out.push(...(batch ?? []));
      if (!batch || batch.length < 50) return out;
    }
  }

  // Find-or-create (project, buckets, label) runs under an exclusive lockfile, so concurrent agents on this
  // machine do not create duplicates. A lock older than LOCK_STALE_MS is left by a dead process and is taken over.
  async #locked<T>(fn: () => Promise<T>): Promise<T> {
    await mkdir(dirname(LOCK_FILE), { recursive: true });
    const deadline = Date.now() + 30_000;
    for (;;) {
      try {
        closeSync(openSync(LOCK_FILE, "wx"));
        break;
      } catch (e) {
        if ((e as NodeJS.ErrnoException).code !== "EEXIST") throw e;
        try {
          if (Date.now() - statSync(LOCK_FILE).mtimeMs > LOCK_STALE_MS) unlinkSync(LOCK_FILE);
        } catch {} // released meanwhile
        if (Date.now() > deadline) throw new BoardError(`board: ${LOCK_FILE} held for 30 s`);
        await Bun.sleep(100);
      }
    }
    try {
      return await fn();
    } finally {
      unlinkSync(LOCK_FILE);
    }
  }

  /** The project named `name` (one per repo), created with the standard buckets on first use. */
  async project(name: string): Promise<Project> {
    const cached = this.#projects.get(name);
    if (cached) return cached;
    const p = await this.#locked(() => this.#findOrCreateProject(name));
    this.#projects.set(name, p);
    return p;
  }

  async #findOrCreateProject(name: string): Promise<Project> {
    let id: number;
    if (name === INBOX) {
      id = INBOX_ID;
    } else {
      const all = await this.#all<{ id: number; title: string; description: string }>(`/projects?s=${encodeURIComponent(name)}`);
      const found = all.find((p) => p.title === name);
      id = found?.id ?? (await this.#api<{ id: number }>("PUT", "/projects", { title: name })).id;
      await this.#recordRepo(id, name, found?.description ?? "");
    }
    const views = await this.#api<{ id: number; view_kind: string; done_bucket_id: number }[]>("GET", `/projects/${id}/views`);
    const view = views.find((v) => v.view_kind === "kanban");
    if (!view) throw new BoardError(`board: project ${name} has no kanban view`);
    const base = `/projects/${id}/views/${view.id}/buckets`;
    let buckets = await this.#api<{ id: number; title: string }[]>("GET", base);
    // A new project comes with To-Do / Doing / Done; To-Do becomes Backlog, the rest are added.
    const todo = buckets.find((b) => b.title === "To-Do");
    if (todo && !buckets.some((b) => b.title === "Backlog")) {
      await this.#api("POST", `${base}/${todo.id}`, { title: "Backlog", project_view_id: view.id });
    }
    const missing = STATES.filter((s) => s !== "Backlog" && !buckets.some((b) => b.title === s));
    for (const s of missing) await this.#api("PUT", base, { title: s });
    if (todo || missing.length) {
      buckets = await this.#api("GET", base);
      // Order: Backlog, Tasked, Doing, Blocked, Review, Done (existing projects get new states inserted in place)
      for (const [i, s] of STATES.entries()) {
        const b = buckets.find((x) => x.title === s);
        if (b) await this.#api("POST", `${base}/${b.id}`, { title: s, position: (i + 1) * 100, project_view_id: view.id });
      }
      const done = buckets.find((b) => b.title === "Done");
      if (done && view.done_bucket_id !== done.id) {
        await this.#api("POST", `/projects/${id}/views/${view.id}`, { ...view, done_bucket_id: done.id });
      }
    }
    const map = new Map<State, number>();
    for (const b of buckets) if ((STATES as readonly string[]).includes(b.title)) map.set(b.title as State, b.id);
    return { id, view: view.id, buckets: map };
  }

  // Projects carry "repo: <owner/name>" and "path: <main checkout>" lines in their description, so
  // dispatch knows where the repo lives. Written when the caller runs inside that repo (main
  // checkout folder named after the project) and the description lacks them.
  async #recordRepo(id: number, name: string, description: string): Promise<void> {
    const have = parseProjectInfo(description);
    if (have.repo && have.path) return;
    const here = gitRepo(process.cwd());
    if (!here || basename(here.path) !== name) return;
    const text = htmlToText(description).trim();
    const lines = [`repo: ${here.repo}`, `path: ${here.path}`, ...(text ? [text] : [])];
    const project = await this.#api<Record<string, unknown>>("GET", `/projects/${id}`);
    await this.#api("POST", `/projects/${id}`, { ...project, description: lines.map((l) => `<p>${escapeHtml(l)}</p>`).join("") });
  }

  /** `repo` (owner/name) and `path` (main checkout) recorded on a project, if any. */
  async projectInfo(name: string): Promise<{ repo?: string; path?: string }> {
    const p = await this.project(name);
    return parseProjectInfo((await this.#api<{ description: string }>("GET", `/projects/${p.id}`)).description ?? "");
  }

  #card(t: VTask, state: string): Card {
    const { fields, text } = parseDescription(t.description ?? "");
    return {
      id: t.id,
      title: t.title,
      state,
      done: t.done,
      fields,
      text,
      labels: (t.labels ?? []).map((l) => l.title),
      updated: t.updated,
      url: `${this.#cfg.url}/tasks/${t.id}`,
    };
  }

  /** Cards of `project`, by kanban bucket: open ones (all but Done) unless `state` names a bucket or is "all". */
  async list(project: string, state?: State | "all"): Promise<Card[]> {
    const p = await this.project(project);
    // The kanban view lists every bucket; `page` pages each bucket's tasks at once.
    const byBucket = new Map<number, VTask[]>();
    for (let page = 1; ; page++) {
      const buckets = await this.#api<{ id: number; tasks: VTask[] | null }[]>(
        "GET",
        `/projects/${p.id}/views/${p.view}/tasks?page=${page}&per_page=50`,
      );
      for (const b of buckets) byBucket.set(b.id, [...(byBucket.get(b.id) ?? []), ...(b.tasks ?? [])]);
      if (!buckets.some((b) => (b.tasks?.length ?? 0) === 50)) break;
    }
    const cards: Card[] = [];
    for (const [s, bucket] of p.buckets) {
      if (state ? state !== "all" && s !== state : s === "Done") continue;
      for (const t of byBucket.get(bucket) ?? []) cards.push(this.#card(t, s));
    }
    return cards;
  }

  async #task(id: number): Promise<VTask> {
    return this.#api<VTask>("GET", `/tasks/${id}`);
  }

  async #projectName(projectId: number): Promise<string> {
    return (await this.#api<{ title: string }>("GET", `/projects/${projectId}`)).title;
  }

  async #state(t: VTask): Promise<string> {
    const cards = await this.list(await this.#projectName(t.project_id), "all");
    return cards.find((c) => c.id === t.id)?.state ?? "?";
  }

  async get(id: number): Promise<Card & { notes: { time: string; text: string }[] }> {
    const t = await this.#task(id);
    const comments = await this.#all<{ comment: string; created: string }>(`/tasks/${id}/comments`);
    const notes = comments.map((c) => ({ time: c.created, text: htmlToText(c.comment).trim() }));
    return { ...this.#card(t, await this.#state(t)), notes };
  }

  /** New card in Backlog; `due` is an ISO date-time (Vikunja due_date). */
  async add(project: string, title: string, fields: Fields, text = "", labels: string[] = [], due?: string): Promise<Card> {
    const p = await this.project(project);
    const f = { ...fields, checkin: now() };
    const t = await this.#api<VTask>("PUT", `/projects/${p.id}/tasks`, {
      title,
      description: renderDescription(f, text),
      ...(due ? { due_date: new Date(due).toISOString() } : {}),
    });
    await this.#moveBucket(p, t.id, "Backlog");
    for (const l of labels) await this.#label(t.id, l, true);
    return this.#card(await this.#task(t.id), "Backlog");
  }

  /** Names of all existing projects (none is created). */
  async projects(): Promise<string[]> {
    return [...new Set((await this.#all<{ title: string }>("/projects")).map((p) => p.title))];
  }

  async #moveBucket(p: Project, id: number, state: State): Promise<void> {
    const bucket = p.buckets.get(state);
    if (!bucket) throw new BoardError(`board: no ${state} bucket`);
    await this.#api("POST", `/projects/${p.id}/views/${p.view}/buckets/${bucket}/tasks`, { task_id: id });
  }

  async #label(id: number, title: string, on: boolean): Promise<void> {
    const t = await this.#task(id);
    const has = (t.labels ?? []).find((l) => l.title === title);
    if (on === !!has) return;
    if (!on) {
      await this.#api("DELETE", `/tasks/${id}/labels/${has!.id}`);
      return;
    }
    const label = await this.#locked(async () => {
      const found = (await this.#all<{ id: number; title: string }>(`/labels?s=${encodeURIComponent(title)}`)).find((l) => l.title === title);
      return found ?? (await this.#api<{ id: number }>("PUT", "/labels", { title }));
    });
    await this.#api("PUT", `/tasks/${id}/labels`, { label_id: label.id });
  }

  /** Set fields (empty string clears one), title or free text; always stamps `checkin`. */
  async update(id: number, change: { fields?: Fields; title?: string; text?: string; labels?: Record<string, boolean> }): Promise<Card> {
    const t = await this.#task(id);
    const cur = parseDescription(t.description ?? "");
    const fields: Fields = { ...cur.fields, ...change.fields, checkin: now() };
    for (const k of FIELDS) if (fields[k] === "") delete fields[k];
    await this.#api("POST", `/tasks/${id}`, {
      ...t,
      title: change.title ?? t.title,
      description: renderDescription(fields, change.text ?? cur.text),
    });
    for (const [l, on] of Object.entries(change.labels ?? {})) await this.#label(id, l, on);
    const after = await this.#task(id);
    return this.#card(after, await this.#state(after));
  }

  /** Move to `state`. Blocked needs a blocker (kept in the `blocker` field); leaving Blocked clears it and NEEDS_USER. */
  async move(id: number, state: State, opts: { blocker?: string; needsUser?: boolean; pr?: string; fields?: Fields } = {}): Promise<Card> {
    if (state === "Blocked" && !opts.blocker) throw new BoardError("board: moving to Blocked needs a blocker");
    const t = await this.#task(id);
    const p = await this.project(await this.#projectName(t.project_id));
    await this.#moveBucket(p, id, state);
    const blocked = state === "Blocked";
    return this.update(id, {
      fields: { ...opts.fields, blocker: blocked ? opts.blocker : "", ...(opts.pr ? { pr: opts.pr } : {}) },
      labels: { [NEEDS_USER]: blocked && !!opts.needsUser },
    });
  }

  async note(id: number, text: string): Promise<void> {
    await this.#api("PUT", `/tasks/${id}/comments`, { comment: markdown(text) });
    await this.update(id, {});
  }

  /** Cards that should be moving but have had no check-in for `hours`: Doing, and Blocked not waiting on the user. */
  async stale(project: string, hours: number): Promise<Card[]> {
    const limit = Date.now() - hours * 3_600_000;
    const cards = await this.list(project);
    return cards.filter(
      (c) =>
        (c.state === "Doing" || (c.state === "Blocked" && !c.labels.includes(NEEDS_USER))) &&
        Date.parse(c.fields.checkin ?? c.updated) < limit,
    );
  }

  /** The open card whose `session` field is this omp session id, if any (newest first). */
  async bySession(project: string, session: string): Promise<Card | undefined> {
    const cards = await this.list(project);
    return cards.filter((c) => c.fields.session === session).sort((a, b) => b.id - a.id)[0];
  }
}

function now(): string {
  return new Date().toISOString().replace(/\.\d+Z$/, "Z");
}

function escapeHtml(s: string): string {
  return s.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
}

export function formatCard(c: Card): string {
  const f = FIELDS.filter((k) => c.fields[k]).map((k) => `${k}=${c.fields[k]}`);
  const l = c.labels.length ? ` [${c.labels.join(", ")}]` : "";
  return `#${c.id} ${c.state}: ${c.title}${l}${f.length ? `\n  ${f.join(" · ")}` : ""}`;
}

// CLI for non-TS callers (the server's commitments service): `bun board.ts <action> '<json args>'` prints the
// result as JSON. Actions: projects {}, list {project, state?}, get {task}, add {project, title, fields?, text?,
// labels?, due?}, note {task, text}, move {task, state, blocker?, needs_user?}, project {name} (its repo and path;
// run inside the repo's checkout to record them on a project that lacks them).
if (import.meta.main) {
  const [action, raw = "{}"] = process.argv.slice(2);
  const a = JSON.parse(raw);
  const board = new Board();
  const run: Record<string, () => Promise<unknown>> = {
    projects: () => board.projects(),
    list: () => board.list(a.project, a.state),
    get: () => board.get(a.task),
    add: () => board.add(a.project, a.title, a.fields ?? {}, a.text ?? "", a.labels ?? [], a.due),
    note: () => board.note(a.task, a.text),
    project: () => board.projectInfo(a.name),
    move: () => board.move(a.task, a.state, { blocker: a.blocker, needsUser: a.needs_user }),
  };
  if (!run[action]) {
    console.error(`usage: bun board.ts <${Object.keys(run).join("|")}> '<json>'`);
    process.exit(2);
  }
  try {
    console.log(JSON.stringify((await run[action]()) ?? null));
  } catch (e) {
    console.error(e instanceof Error ? e.message : e);
    process.exit(1);
  }
}
