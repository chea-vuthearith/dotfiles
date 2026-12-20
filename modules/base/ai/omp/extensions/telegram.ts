// omp extension: `telegram` tool. Agents ping kuro on Telegram (@cheaserverbot) only while he is away
// from this machine, or with `force` whenever he explicitly told the agent to ping him; a ping can carry a file (sendDocument).
// Installed by modules/base/ai/telegram.nix, which substitutes the @…@ placeholders.
//
// Away = laptop lid closed (only where Nix sets checkLid, i.e. the laptop; the server is a laptop that stays shut),
// or the away flag, which kuro sets with /away and clears with /back in any omp session. The flag is per machine
// (shared by all omp sessions); agents cannot set or clear it, and typing into a session does not clear it.
// While it is set, each top-level session that went idle is on a checklist: every SELF_CHECK_MINUTES it gets a
// [self-check] turn until it calls the `checkin` tool with state "done". Working sessions get no message.
// Every check-in is appended to CHECKINS_FILE (per machine) as an audit trail.
//
// Separately, an `ask` form left unanswered for ASK_PING_MINUTES pings kuro (away or not) and sets the
// away flag. The form stays open: omp's `ask.timeout` (auto-submit) stays off.
//
// `telegram read` fetches what kuro sent the bot (text, photos, documents) via getUpdates, downloads the
// files into INBOX_DIR/<date>/ on this machine and then acknowledges the updates. The bot is shared by
// every host and Telegram keeps one update queue per bot, so a read on any host consumes the messages for
// all of them: the files land only on the host that read first. Bot API getFile stops at 20 MB.
import type { ExtensionAPI, ExtensionContext } from "@oh-my-pi/pi-coding-agent";
import { execFileSync } from "node:child_process";
import { appendFileSync, existsSync, mkdirSync, readdirSync, readFileSync, rmSync, statSync, watch, writeFileSync } from "node:fs";
import { hostname } from "node:os";
import path from "node:path";
import { Board } from "../lib/board.ts";

const TOKEN_FILE = "@tokenFile@";
const CHAT_ID = "@chatId@";
const CHECK_LID = "@checkLid@" === "true";
const LID_DIR = "/proc/acpi/button/lid";
const AWAY_FILE = path.join(process.env.XDG_STATE_HOME ?? path.join(process.env.HOME ?? "", ".local/state"), "omp/away");
const RECHECK_FILE = `${AWAY_FILE}-recheck`; // touched by /away while already away: check every idle session now
const ASK_PING_MINUTES = 5;
const INBOX_DIR = path.join(path.dirname(AWAY_FILE), "telegram/inbox");
const MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024; // Bot API getFile limit
const CHECKINS_FILE = path.join(path.dirname(AWAY_FILE), "checkins.jsonl");
const CHECKS_FILE = path.join(path.dirname(AWAY_FILE), "checks.jsonl"); // every self- and stuck-check, with its outcome
const SELF_CHECK_MINUTES = 30;
const SELF_CHECK_PROMPT =
  "[self-check] The user is away. Check every piece of work in flight (subagents, jobs, services, runs on other " +
  "hosts): each needs a live owner that will report its result, a running agent or one of your own jobs; a parked " +
  "agent's watcher and waits are gone. Revive or restart any owner that is missing and act on finished results. " +
  "This is not the user: they stay away. Then call the `checkin` tool once and end your turn: state \"done\" only " +
  "if every task you were given is complete (results delivered, nothing left to run or wait for), otherwise " +
  "\"working\". Waiting is not done: if you still wait on something, stay in a blocking wait (the session then " +
  "shows as running) instead of ending your turn. Until you check in \"done\" you are asked again every 30 minutes. " +
  "No report: nobody reads it. Your whole reply is at most one line; the checkin summary is the record.";
const STUCK_HOURS = 3;
const STUCK_PROMPT =
  `[stuck-check] The user is away. This session has made no progress for over ${STUCK_HOURS} hours: it has been ` +
  "waiting on the same thing. Check that what you wait on is still alive and moving (its process, job, agent, " +
  "remote run, logs); if it is broken or hung, fix or restart it, otherwise keep waiting. This is not the user: " +
  "they stay away. No report: reply in at most one line.\n\nWaiting on: ";
// Away goals: /away reaches every main session on this machine through the shared flag. A working session (mid-turn,
// or with running background jobs or subagents) is told to refresh its todo list; at that turn's end, open todos put
// it in omp goal mode with this objective, so goal continuation keeps it working until the todos are done. Idle
// sessions get nothing. An active goal of its own is kept; a paused one is resumed instead (and a self-check repairs
// paused or dropped goals of sessions with open todos). /back leaves away goals running until they complete.
const AWAY_TODO_PROMPT =
  "[away] kuro is away. Update your todo list now: put back every unfinished step of what kuro assigned this " +
  "session, including work delegated to your subagents and background jobs and single steps still queued, each " +
  "item checkable. Pull it from the conversation, your notes and your board cards. Then keep working.";
const AWAY_GOAL_OBJECTIVE =
  "kuro is away. Complete every item in your todo list: everything kuro assigned this session. Complete the goal " +
  "only when each item is done with direct evidence; items blocked on kuro go to Blocked with needs_user and count " +
  "as handled.";
const AWAY_GOAL_KICK = "[away-goal] kuro is away and goal mode is on for this session's open todos. Work toward the goal.";

interface TodoPhase {
  name: string;
  tasks: { content: string; status: string }[];
}

// The latest todo list on the branch, read the way omp's tools/todo.ts does (a todo tool result or a /todo edit).
function latestTodos(entries: { type: string; customType?: string; data?: unknown; message?: unknown }[]): TodoPhase[] {
  for (let i = entries.length - 1; i >= 0; i--) {
    const e = entries[i];
    let phases: unknown;
    if (e.type === "custom" && e.customType === "user_todo_edit") phases = (e.data as { phases?: unknown } | undefined)?.phases;
    else if (e.type === "message") {
      const m = e.message as { role?: string; toolName?: string; isError?: boolean; details?: { op?: unknown; phases?: unknown } };
      if (m.role !== "toolResult" || m.toolName !== "todo" || m.isError || m.details?.op === "view") continue;
      phases = m.details?.phases;
    } else continue;
    if (Array.isArray(phases)) return phases as TodoPhase[];
  }
  return [];
}

function setAway(note: string): void {
  mkdirSync(path.dirname(AWAY_FILE), { recursive: true });
  writeFileSync(AWAY_FILE, `${note} (${new Date().toISOString()})\n`);
}

function lidClosed(): boolean {
  if (!CHECK_LID) return false;
  try {
    return readdirSync(LID_DIR).some((d) => readFileSync(path.join(LID_DIR, d, "state"), "utf8").includes("closed"));
  } catch {
    return false; // no lid
  }
}

function awayReason(): string | undefined {
  if (lidClosed()) return "laptop lid closed";
  try {
    return `away: ${readFileSync(AWAY_FILE, "utf8").trim() || "user said so"}`;
  } catch {
    return undefined;
  }
}

function readToken(): string {
  try {
    return readFileSync(TOKEN_FILE, "utf8").trim();
  } catch {
    throw new Error(`token missing at ${TOKEN_FILE}`);
  }
}

async function botCall<T>(token: string, method: string, params: Record<string, unknown>, signal?: AbortSignal): Promise<T> {
  const res = await fetch(`https://api.telegram.org/bot${token}/${method}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(params),
    signal: signal ?? AbortSignal.timeout(30_000),
  });
  const body = (await res.json()) as { ok: boolean; result: T; description?: string };
  if (!body.ok) throw new Error(`Telegram ${method} ${res.status}: ${body.description ?? "failed"}`);
  return body.result;
}

interface TgFile {
  file_id: string;
  file_unique_id: string;
  file_size?: number;
  file_name?: string;
}
interface TgMessage {
  message_id: number;
  date: number;
  chat: { id: number };
  text?: string;
  caption?: string;
  photo?: TgFile[];
  document?: TgFile;
}
interface TgUpdate {
  update_id: number;
  message?: TgMessage;
}

// Downloads every file first and acknowledges only after all succeeded, so a failure loses nothing.
async function readTelegram(signal?: AbortSignal): Promise<string> {
  const token = readToken();
  const updates = await botCall<TgUpdate[]>(token, "getUpdates", { timeout: 0, allowed_updates: ["message"] }, signal);
  if (updates.length === 0) return "No new Telegram messages.";
  const lines: string[] = [];
  for (const { message: msg } of updates) {
    if (!msg || String(msg.chat.id) !== CHAT_ID) continue; // other chats: dropped, acknowledged below
    const when = new Date(msg.date * 1000);
    const dir = path.join(INBOX_DIR, when.toISOString().slice(0, 10));
    const files: { file: TgFile; name: string }[] = [];
    if (msg.photo?.length) {
      const largest = msg.photo.reduce((a, b) => ((b.file_size ?? 0) > (a.file_size ?? 0) ? b : a));
      files.push({ file: largest, name: `photo-${msg.message_id}-${largest.file_unique_id}.jpg` });
    }
    if (msg.document) {
      const base = path.basename(msg.document.file_name ?? msg.document.file_unique_id);
      files.push({ file: msg.document, name: `${msg.message_id}-${base}` });
    }
    const out = [`- ${when.toISOString()}: ${msg.text ?? msg.caption ?? "(no text)"}`];
    for (const { file, name } of files) {
      if ((file.file_size ?? 0) > MAX_DOWNLOAD_BYTES) {
        out.push(`  skipped ${name}: ${file.file_size} bytes, over the Bot API's 20 MB download limit`);
        continue;
      }
      const info = await botCall<{ file_path?: string }>(token, "getFile", { file_id: file.file_id }, signal);
      if (!info.file_path) throw new Error(`getFile returned no path for ${name}`);
      const res = await fetch(`https://api.telegram.org/file/bot${token}/${info.file_path}`, {
        signal: signal ?? AbortSignal.timeout(120_000),
      });
      if (!res.ok) throw new Error(`downloading ${name} failed: ${res.status}`);
      mkdirSync(dir, { recursive: true });
      const dest = path.join(dir, name);
      writeFileSync(dest, Buffer.from(await res.arrayBuffer()));
      out.push(`  file: ${dest}`);
    }
    lines.push(...out);
  }
  const offset = updates[updates.length - 1].update_id + 1;
  await botCall(token, "getUpdates", { offset, limit: 1, timeout: 0 }, signal);
  return lines.length ? lines.join("\n") : "No new Telegram messages from the user.";
}

// With `file`, sends it as a document (caption = text, cut to Telegram's 1024-char caption limit).
async function sendTelegram(text: string, signal?: AbortSignal, file?: string): Promise<string | undefined> {
  let token: string;
  try {
    token = readToken();
  } catch (e) {
    return String((e as Error).message);
  }
  let init: RequestInit;
  if (file) {
    const form = new FormData();
    form.append("chat_id", CHAT_ID);
    form.append("caption", text.slice(0, 1024));
    form.append("document", new Blob([readFileSync(file)]), path.basename(file));
    init = { method: "POST", body: form };
  } else {
    init = {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ chat_id: CHAT_ID, text, disable_web_page_preview: true }),
    };
  }
  const res = await fetch(`https://api.telegram.org/bot${token}/${file ? "sendDocument" : "sendMessage"}`, {
    ...init,
    signal: signal ?? AbortSignal.timeout(file ? 60_000 : 15_000),
  });
  return res.ok ? undefined : `Telegram API ${res.status}: ${await res.text()}`;
}

const result = (text: string) => ({ content: [{ type: "text" as const, text }] });

// The assignment a session registered and has not checked in "done" since, from CHECKINS_FILE.
function lastAssignment(session: string): string | undefined {
  let text: string;
  try {
    text = readFileSync(CHECKINS_FILE, "utf8");
  } catch {
    return undefined;
  }
  let found: string | undefined;
  for (const line of text.split("\n")) {
    if (!line.includes(session)) continue;
    try {
      const entry = JSON.parse(line) as { session?: string; state?: string; summary?: string };
      if (entry.session !== session) continue;
      if (entry.state === "assigned") found = entry.summary;
      if (entry.state === "done") found = undefined;
    } catch {
      // a torn line from a crash: skip it
    }
  }
  return found;
}

export default function (pi: ExtensionAPI) {
  const { z } = pi.zod;

  // kuro's /away and /back (any session) set and clear the machine-wide flag. Every top-level session polls it.
  // While it is set, a session that finishes a turn and goes idle joins the checklist. Every SELF_CHECK_MINUTES an
  // idle session on the checklist gets a [self-check] turn, so work in flight with no live owner (a parked
  // subagent's "watcher", a detached run) is noticed. A turn that ends after a `checkin` with state "done" takes it
  // off the checklist; any other turn end puts it back. Working sessions, and sessions idle since /away, get no message.
  // A session can also register a long-running assignment (`checkin` state "assigned"): it then stays on the
  // checklist whenever it is idle, even across /away and /back, until it checks in "done". The assignment is
  // restored from CHECKINS_FILE when the session is resumed in a new omp process.
  // A working session gets no message, except when it has made no progress for STUCK_HOURS: no tool other than
  // `wait` finished, so it has been waiting on the same thing (a wait, a long bash, a background resume) that long.
  // Then it gets a [stuck-check] naming what it waits on.
  // Subagent sessions load this extension too but are skipped: their owner checks them, and a self-check sent
  // after one finished revives it.
  let main = false; // known from the first turn; a session that never ran a turn has nothing in flight
  let busy = false;
  let checkedInDone = false; // this turn called `checkin` with state "done"
  let onChecklist = false;
  let assignment: string | undefined; // registered with `checkin` state "assigned", cleared by "done"
  let restored = false;
  let progressAt = Date.now(); // last turn start or finished tool other than `wait`
  let waitingOn = "nothing yet"; // the latest tool started, or the latest wait result
  let sessionCtx: ExtensionContext | undefined; // latest context, for the timers
  let goalPending = false; // the todo refresh went out: decide on the away goal at the next turn end
  const goalActive = () => sessionCtx?.sessionModes?.getState().goal.status === "active";
  // `sessionModes` exists in interactive sessions only (undefined in RPC/print modes and subagents).
  const awayBegan = () => {
    const modes = sessionCtx?.sessionModes;
    if (goalPending || !modes || goalActive()) return;
    if (!busy && !sessionCtx?.getAsyncJobSnapshot()?.running.length) return;
    goalPending = true;
    // steers a streaming turn; starts one in a session idle on its background work
    pi.sendUserMessage(AWAY_TODO_PROMPT).catch((e: unknown) => console.error(`telegram: away todo refresh not sent: ${e}`));
  };
  // Puts a session with open todos back in goal mode while away: a paused goal is resumed, an inactive one (none,
  // dropped or completed) is entered with the away objective. Resolves true when the goal is active afterwards.
  const decideGoal = async (tries = 0): Promise<boolean> => {
    goalPending = false;
    const ctx = sessionCtx;
    const modes = ctx?.sessionModes;
    if (!ctx || !modes || !existsSync(AWAY_FILE)) return false;
    const status = modes.getState().goal.status;
    if (status === "active") return true;
    const todos = latestTodos(ctx.sessionManager.getBranch() as Parameters<typeof latestTodos>[0]);
    if (!todos.some((p) => p.tasks.some((t) => t.status === "pending" || t.status === "in_progress"))) return false;
    const marker: Record<string, string> = { completed: "x", in_progress: "/", abandoned: "-" };
    const list = todos
      .map((p) => [`# ${p.name}`, ...p.tasks.map((t) => `- [${marker[t.status] ?? " "}] ${t.content}`)].join("\n"))
      .join("\n\n");
    const res =
      status === "paused"
        ? await modes.set({ mode: "goal", action: "resume" })
        : await modes.set({ mode: "goal", action: "enter", objective: `${AWAY_GOAL_OBJECTIVE}\n\nTodo list now:\n${list}` });
    if (!res.ok) {
      if (res.code === "busy" && tries < 60) setTimeout(() => decideGoal(tries + 1), 5_000).unref();
      else console.error(`telegram: away goal not set: ${res.code}: ${res.message}`);
      return false;
    }
    // omp schedules goal continuation only when it next waits for input; kick a session that went idle meanwhile
    setTimeout(() => {
      if (!busy && goalActive())
        pi.sendUserMessage(AWAY_GOAL_KICK).catch((e: unknown) => console.error(`telegram: away-goal kick not sent: ${e}`));
    }, 3_000).unref();
    return true;
  };
  const describe = (name: string, args: unknown, intent?: string) =>
    `${name}${intent ? ` (${intent})` : ""}: ${JSON.stringify(args ?? {}).slice(0, 300)}`;
  const waitingFor = () => `${waitingOn}; no progress for ${Math.round((Date.now() - progressAt) / 60_000)} min`;
  pi.on("agent_start", (_event, ctx) => {
    sessionCtx = ctx;
    main = ctx.agent.kind === "main";
    busy = true;
    checkedInDone = false;
    progressAt = Date.now();
    if (!restored) {
      restored = true;
      assignment = lastAssignment(ctx.sessionManager.getSessionId());
    }
  });
  pi.on("tool_execution_start", (event) => {
    waitingOn = describe(event.toolName, event.args, event.intent);
  });
  pi.on("tool_execution_end", (event) => {
    if (event.toolName !== "wait") {
      progressAt = Date.now();
      if (check) {
        if (event.toolName !== "checkin") {
          check.tools++;
          if (check.actions.length < 30) check.actions.push(waitingOn.slice(0, 160));
        }
        const details = (event.result as { details?: { op?: unknown } } | undefined)?.details;
        if (event.toolName === "todo" && !event.isError && details?.op !== "view") check.todo = true;
      }
      return;
    }
    const content = (event.result as { content?: { type: string; text?: string }[] } | undefined)?.content;
    const text = content?.map((c) => c.text ?? "").join("").replace(/\s+/g, " ").trim();
    if (text) waitingOn = `wait, last result: ${text.slice(0, 400)}`;
  });
  pi.on("agent_end", (event, ctx) => {
    sessionCtx = ctx;
    if (goalPending) void decideGoal(); // the turn that got the todo refresh is over
    if (check)
      for (const m of event.messages as {
        role?: string;
        content?: string | { type: string; text?: string }[];
        usage?: { totalTokens?: number; cost?: { total?: number } };
      }[]) {
        if (m.role !== "assistant") continue;
        const text = typeof m.content === "string" ? m.content : (m.content ?? []).map((c) => (c.type === "text" ? (c.text ?? "") : "")).join("");
        if (text.trim()) check.reply = text.trim().slice(-1500);
        if (!m.usage) continue;
        check.tokens += m.usage.totalTokens ?? 0;
        check.cost += m.usage.cost?.total ?? 0;
      }
    if (event.willContinue) {
      // omp resumes it itself (continuation or awaited background work): still working, still waiting
      waitingOn = `omp background work that resumes this session (after ${waitingOn})`;
      return;
    }
    busy = false;
    logCheck();
    onChecklist = !checkedInDone;
  });
  // The model can't see the away flag: while it is set, tell a main session without an active goal that work given
  // now starts with a check-in, which puts it in goal mode (see `checkin`).
  pi.on("before_agent_start", (event, ctx) => {
    if (ctx.agent.kind !== "main" || !existsSync(AWAY_FILE) || ctx.sessionModes?.getState().goal.status === "active") return;
    return {
      systemPrompt: [
        ...event.systemPrompt,
        "The user is away now. If this message gives you work, call `checkin` (`assigned`) before anything else.",
      ],
    };
  });
  // Every [self-check] and [stuck-check] goes to CHECKS_FILE with the outcome of the turn it caused. The local Ollama
  // model (server; OLLAMA_URL elsewhere) judges whether the check was effective: it found and moved real unfinished
  // work, or only reconfirmed. Where Ollama is unreachable, `effective` falls back to the heuristic (a
  // working/assigned check-in plus at least one tool call) and `judge` says which decided.
  type Check = {
    time: string;
    kind: "self" | "stuck";
    why: string;
    tools: number;
    todo: boolean;
    tokens: number;
    cost: number;
    actions: string[];
    reply?: string;
  };
  let check: (Check & { checkin?: { state: string; summary: string } }) | undefined;
  const judgeCheck = async (c: Check & { checkin?: { state: string; summary: string } }) => {
    const prompt =
      `An AI coding agent got a periodic ${c.kind}-check (${c.why}) asking whether it still has unfinished assigned work.\n` +
      `Its check-in: ${c.checkin ? `${c.checkin.state}: ${c.checkin.summary}` : "none"}\n` +
      `Tool calls it made (${c.tools}):\n${c.actions.map((a) => `- ${a}`).join("\n") || "- none"}\n` +
      `Its reply:\n${c.reply ?? "(none)"}\n\n` +
      `First write "reason": one short sentence on what the check changed. Then "effective": true only if the agent ` +
      `found or advanced real unfinished work (resumed, fixed, shipped or unblocked something); false if it only ` +
      `re-confirmed status, repeated earlier findings or idled.`;
    const res = await fetch(`${process.env.OLLAMA_URL ?? "http://127.0.0.1:11434"}/api/chat`, {
      method: "POST",
      body: JSON.stringify({
        model: process.env.CHECK_JUDGE_MODEL ?? "qwen3.5:4b",
        messages: [{ role: "user", content: prompt }],
        // reason before verdict, and thinking on: without both, qwen3:4b called a pure status re-check effective
        format: { type: "object", properties: { reason: { type: "string" }, effective: { type: "boolean" } }, required: ["reason", "effective"] },
        stream: false,
        think: true,
        options: { temperature: 0 },
      }),
      signal: AbortSignal.timeout(600_000),
    });
    if (!res.ok) throw new Error(`ollama ${res.status}`);
    const body: unknown = await res.json();
    const content = body && typeof body === "object" && "message" in body && body.message && typeof body.message === "object" && "content" in body.message ? body.message.content : undefined;
    const v: unknown = typeof content === "string" ? JSON.parse(content) : undefined;
    if (!v || typeof v !== "object" || !("effective" in v) || typeof v.effective !== "boolean") throw new Error(`ollama: bad verdict ${String(content).slice(0, 200)}`);
    return { effective: v.effective, reason: "reason" in v && typeof v.reason === "string" ? v.reason : "" };
  };
  const logCheck = () => {
    if (!check) return;
    const c = check;
    check = undefined;
    const heuristic = (c.checkin?.state === "working" || c.checkin?.state === "assigned") && c.tools > 0;
    const base = { ...c, host: hostname(), session: sessionCtx?.sessionManager.getSessionId(), cost: Math.round(c.cost * 10_000) / 10_000 };
    void judgeCheck(c)
      .then((v) => ({ effective: v.effective, reason: v.reason, judge: "ollama" }))
      .catch((e: unknown) => ({ effective: heuristic, reason: `ollama unavailable: ${e}`, judge: "heuristic" }))
      .then((verdict) => {
        try {
          appendFileSync(CHECKS_FILE, `${JSON.stringify({ ...base, ...verdict })}\n`);
        } catch (e) {
          console.error(`telegram: check not logged: ${e}`);
        }
      });
  };
  const sendCheck = (kind: Check["kind"], why: string, prompt: string) => {
    logCheck(); // a check still in flight is logged with what it did so far
    check = { time: new Date().toISOString(), kind, why, tools: 0, todo: false, tokens: 0, cost: 0, actions: [] };
    pi.sendUserMessage(prompt).catch((e: unknown) => console.error(`telegram: ${kind}-check not sent: ${e}`));
  };
  // Running /away while already away also touches RECHECK_FILE: every session then checks at once, with every idle
  // session put on the checklist, and its 30-minute timer restarts. A request older than this session's start is
  // ignored. fs.watch makes both files take effect at once in every session; the minute poll is the fallback and
  // drives the 30-minute schedule.
  let nextCheck: number | undefined;
  // Keyed on the file's content (the request time), not its mtime: one write can fire the watcher twice with two
  // mtimes (truncate, then write), which sent two self-checks in a live test.
  const recheckStamp = () => {
    try {
      return readFileSync(RECHECK_FILE, "utf8").trim();
    } catch {
      return "";
    }
  };
  let seenRecheck = recheckStamp();
  const tick = () => {
    if (!main) return;
    if (!existsSync(AWAY_FILE)) {
      nextCheck = undefined;
      return;
    }
    if (busy && Date.now() - progressAt >= STUCK_HOURS * 3_600_000) {
      const why = waitingFor();
      progressAt = Date.now(); // next stuck-check after another STUCK_HOURS without progress
      sendCheck("stuck", why, STUCK_PROMPT + why);
    }
    const recheck = recheckStamp();
    if (recheck && recheck !== seenRecheck) {
      seenRecheck = recheck; // /away again: check now, idle sessions included
      nextCheck = Date.now();
      if (!busy) onChecklist = true;
      awayBegan(); // a working session without a goal refreshes its todo again
    } else if (nextCheck === undefined) {
      nextCheck = Date.now() + SELF_CHECK_MINUTES * 60_000;
      onChecklist = false; // only turns that end while away count
      awayBegan();
      return;
    }
    if (Date.now() < nextCheck) return;
    nextCheck = Date.now() + SELF_CHECK_MINUTES * 60_000;
    // an active goal keeps the session working through omp's goal continuation: no self-check on top of it
    if (busy || goalActive() || !(onChecklist || assignment)) return;
    // Repair goal state first: a paused or dropped goal with open todos goes back to goal mode without the model.
    // Otherwise self-check, and repair again at that turn's end (its todos may have changed).
    void decideGoal().then((on) => {
      if (on || busy) return;
      goalPending = true;
      const prompt = SELF_CHECK_PROMPT + (assignment ? `\n\nYour registered assignment: ${assignment}` : "");
      sendCheck("self", onChecklist ? "idle on checklist" : `idle with assignment: ${assignment}`, prompt);
    });
  };
  // Status bar: "away" while the flag is set or the lid is closed, in every session on this machine.
  let ui: { setStatus(key: string, text: string | undefined): void } | undefined;
  const showAway = () => ui?.setStatus("away", awayReason() ? "away" : undefined);
  pi.on("session_start", (_event, ctx) => {
    ui = ctx.ui;
    showAway();
  });
  const poll = setInterval(() => {
    tick();
    showAway(); // the lid has no file to watch
  }, 60_000);
  poll.unref();
  mkdirSync(path.dirname(AWAY_FILE), { recursive: true });
  const watcher = watch(path.dirname(AWAY_FILE), (_event, name) => {
    if (name === path.basename(AWAY_FILE) || name === path.basename(RECHECK_FILE)) {
      tick();
      showAway();
    }
  });
  watcher.unref();
  pi.on("session_shutdown", () => {
    clearInterval(poll);
    watcher.close();
  });

  pi.registerCommand("away", {
    description: "You are leaving: Telegram pings allowed; sessions with open work enter goal mode; idle omp sessions self-check every 30 min until they check in done. Again while away: check every idle session now",
    handler: async (args, ctx) => {
      const again = existsSync(AWAY_FILE);
      setAway(args.trim() || "left unattended");
      if (again) writeFileSync(RECHECK_FILE, `${new Date().toISOString()}\n`);
      ctx.ui.notify(
        again
          ? "Away again: every idle session self-checks now; the 30-min timer restarts."
          : `Away set. Sessions with open work enter goal mode; sessions that go idle self-check every ${SELF_CHECK_MINUTES} min until they check in done, until /back.`,
        "info",
      );
    },
  });
  pi.registerCommand("back", {
    description: "You are back: no Telegram pings, self-checks stop in every session",
    handler: async (_args, ctx) => {
      rmSync(AWAY_FILE, { force: true });
      rmSync(RECHECK_FILE, { force: true });
      ctx.ui.notify("Back: away cleared on this machine.", "info");
    },
  });

  pi.registerTool({
    name: "checkin",
    label: "Check in",
    loadMode: "essential",
    description:
      "Away-mode check-ins (the user is away and self-checks run). `assigned`: register a long-running assignment " +
      "you own (a deploy, a multi-hour run, a set of subagents) right when you take it on; while the user is away " +
      "you then get a [self-check] every 30 minutes whenever you are idle, until you check in `done`. At the end " +
      "of every [self-check], call it once, then end your turn: `done` only when all assigned work is finished and " +
      "its results delivered, with nothing left to run or wait for (this also clears a registered assignment); " +
      "waiting on something is `working`, and you are asked again in 30 minutes. While the user is away, call it " +
      "(`assigned` or `working`) first whenever they give you work: it then puts this session in goal mode on its todo list.",
    parameters: z.object({
      state: z.enum(["assigned", "working", "done"]),
      summary: z
        .string()
        .describe("One line: the assignment (assigned), what is finished (done), or what is still open and who owns it (working)"),
    }),
    async execute(_id, { state, summary }, _signal, _onUpdate, ctx) {
      if (state === "assigned") assignment = summary.trim();
      if (state === "done") assignment = undefined;
      checkedInDone = state === "done";
      if (check) check.checkin = { state, summary: summary.trim() };
      const entry = {
        time: new Date().toISOString(),
        host: hostname(),
        session: ctx.sessionManager.getSessionId(),
        cwd: ctx.cwd,
        state,
        summary: summary.trim(),
      };
      try {
        mkdirSync(path.dirname(CHECKINS_FILE), { recursive: true });
        appendFileSync(CHECKINS_FILE, `${JSON.stringify(entry)}\n`);
      } catch (e) {
        console.error(`telegram: check-in not logged: ${e}`);
      }
      const reply = {
        assigned: "Assignment registered: while the user is away you are checked whenever you are idle, until you check in done.",
        working: "Checked in working. End your turn or keep working.",
        done: "Checked in done. End your turn.",
      };
      // The check-in also goes on this session's board card as a note (which keeps the card off `board stale`);
      // moves stay explicit `board move` calls: done here means this turn's work, not the PR.
      let boardLine: string;
      let common: string | undefined;
      try {
        common = execFileSync("git", ["rev-parse", "--path-format=absolute", "--git-common-dir"], {
          cwd: ctx.cwd,
          encoding: "utf8",
          stdio: ["ignore", "pipe", "ignore"],
        });
      } catch {}
      if (common === undefined) boardLine = "Not in a repo: no board card.";
      else
        try {
          const board = new Board();
          const card = await board.bySession(path.basename(path.dirname(common.trim())), entry.session);
          if (card) await board.note(card.id, `checkin ${state}: ${entry.summary}`);
          boardLine = card ? `Noted on board card #${card.id}.` : "No open board card has this session.";
        } catch (e) {
          boardLine = `board not updated: ${e instanceof Error ? e.message.trim() : e}`;
        }
      // While away, a check-in that takes on work (kuro messaged an idle session) joins goal mode like a session
      // that was busy at /away: refresh the todo in this turn, then the goal is set at its end.
      let awayLine = "";
      if (state !== "done" && main && existsSync(AWAY_FILE) && sessionCtx?.sessionModes && !goalActive()) {
        goalPending = true;
        awayLine = `\n\n${AWAY_TODO_PROMPT} (Skip the update if you already did it this turn.) At the end of this turn, open todos put this session in goal mode.`;
      }
      return result(`${reply[state]} ${boardLine}${awayLine}`);
    },
  });

  // The timer starts when the ask actually runs (tool_execution_start, after earlier tools in its batch)
  // and tool_execution_end fires for every outcome (answered, cancelled, errored, aborted), so it is always cleared.
  const askTimers = new Map<string, NodeJS.Timeout>();
  pi.on("tool_execution_start", (event, ctx) => {
    if (event.toolName !== "ask") return;
    const args = event.args;
    const html = typeof args === "object" && args !== null && "html" in args ? String(args.html) : "";
    const where = `${hostname()} · ${path.basename(ctx.cwd)}`;
    askTimers.set(
      event.toolCallId,
      setTimeout(() => {
        askTimers.delete(event.toolCallId);
        const question = html.replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim().slice(0, 1500);
        try {
          if (!existsSync(AWAY_FILE)) setAway("ask unanswered"); // never re-arm an away the user already set
        } catch (e) {
          console.error(`telegram: setting away flag failed: ${e}`);
        }
        sendTelegram(`⏳ ${where}: waiting on your answer (${ASK_PING_MINUTES} min)\n\n${question}`)
          .catch((e: unknown) => String(e))
          .then((error) => error && console.error(`telegram: unanswered-ask ping failed: ${error}`));
      }, ASK_PING_MINUTES * 60_000),
    );
  });
  pi.on("tool_execution_end", (event) => {
    clearTimeout(askTimers.get(event.toolCallId));
    askTimers.delete(event.toolCallId);
  });

  pi.registerTool({
    name: "telegram",
    label: "Telegram",
    loadMode: "essential",
    approval: "write",
    description:
      "Reach the user on Telegram. " +
      "`ping` with `force: true`: whenever the user explicitly told you to ping, message or send them something; " +
      "it sends whether or not they are away, for any content they asked for. " +
      "`ping` without `force`: your own initiative, ONLY when you are blocked and cannot continue without the user " +
      "(a decision, credentials, approval, a broken environment). Never for progress, results or anything you can decide yourself. " +
      "It is refused unless the user is away (laptop lid closed, or the away flag is set); then ask in the session instead. " +
      "`file`: absolute path of a file to send with the ping (message becomes its caption, max 1024 chars). " +
      "Away is set and cleared only by the user (/away, /back); a message from them while away does not mean they are back. " +
      "`status`: check whether the user is away. " +
      "`read`: fetch messages the user sent the bot (text, photos, documents); files are downloaded and their absolute paths returned. " +
      "Use it when the user says they sent you something on Telegram. Always allowed. Each message is returned once, " +
      "on whichever machine reads first.",
    parameters: z.object({
      action: z.enum(["ping", "status", "read"]),
      message: z
        .string()
        .optional()
        .describe("ping: the message; for an unforced ping, what blocks you and exactly what you need, one or two lines"),
      force: z
        .boolean()
        .optional()
        .describe("ping: send even if the user is not away; set it whenever the user explicitly told you to ping or message them"),
      file: z.string().optional().describe("ping: absolute path of a file to send as a document"),
    }),
    async execute(_id, { action, message, force, file }, signal, _onUpdate, ctx) {
      switch (action) {
        case "status":
          return result(awayReason() ?? "User is at the computer; Telegram pings are refused.");
        case "read":
          return result(await readTelegram(signal));
        case "ping": {
          const reason = awayReason() ?? (force ? "forced: user asked for it" : undefined);
          if (!reason) return result("Not sent: the user is at the computer. Ask in this session instead.");
          if (!message?.trim()) throw new Error("ping needs a message");
          if (file) {
            if (!path.isAbsolute(file)) throw new Error(`file must be an absolute path: ${file}`);
            if (!existsSync(file) || !statSync(file).isFile()) throw new Error(`file not found: ${file}`);
          }
          const where = `${hostname()} · ${path.basename(ctx.cwd)}`;
          const error = await sendTelegram(`🚨 ${where}\n\n${message.trim()}`, signal, file);
          if (error) throw new Error(`Telegram ping failed: ${error}`);
          return result(`Sent (${reason}). Telegram is one-way: end your turn; the user answers in this session.`);
        }
      }
    },
  });
}
