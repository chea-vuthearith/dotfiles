// omp extension: `telegram` tool. Agents ping the user on Telegram (@cheaserverbot) only while they are away
// from this machine, or with `force` whenever they explicitly told the agent to ping them; a ping can carry a file (sendDocument).
// Installed by modules/base/ai/telegram.nix, which writes the bot's config; default.nix fills in @checkLid@.
//
// Away = laptop lid closed (only where Nix sets checkLid, i.e. the laptop; the server is a laptop that stays shut),
// or the away flag, which the user sets with /away and clears with /back in any omp session. The flag is per machine
// (shared by all omp sessions); agents cannot set or clear it, and typing into a session does not clear it.
// While it is set, a top-level session that stopped with unfinished work and has nothing running gets a [self-check]
// turn every SELF_CHECK_MINUTES until it calls the `checkin` tool with state "done" or "blocked" (only the user can
// move it). Any other session gets no message.
// Every check-in is appended to CHECKINS_FILE (per machine) as an audit trail.
//
// Separately, an `ask` form left unanswered for ASK_PING_MINUTES pings the user (away or not) and sets the
// away flag. The form stays open: omp's `ask.timeout` (auto-submit) stays off.
//
// `telegram read` fetches what the user sent the bot (text, photos, documents) via getUpdates, downloads the
// files into INBOX_DIR/<date>/ on this machine and then acknowledges the updates. The bot is shared by
// every host and Telegram keeps one update queue per bot, so a read on any host consumes the messages for
// all of them: the files land only on the host that read first. Bot API getFile stops at 20 MB.
import type * as Zod from "@oh-my-pi/omptype/zod";
import type { ExtensionAPI, ExtensionContext } from "@oh-my-pi/pi-coding-agent";
import { AgentRegistry } from "@oh-my-pi/pi-coding-agent/registry/agent-registry";
import { getLatestTodoPhasesFromEntries } from "@oh-my-pi/pi-coding-agent/tools/todo";
import { execFileSync } from "node:child_process";
import { appendFileSync, existsSync, mkdirSync, readdirSync, readFileSync, rmSync, statSync, watch, writeFileSync } from "node:fs";
import { hostname } from "node:os";
import path from "node:path";
import { Board } from "../lib/board.ts";
import { isBeadsSession } from "../lib/beads.ts";
import { readBot, sendTelegram } from "../lib/telegram-bot.ts";

const CHECK_LID_VALUE: string = "@checkLid@"; // typed string: it differs once Nix has filled it in
const CHECK_LID = CHECK_LID_VALUE === "true";
const LID_DIR = "/proc/acpi/button/lid";
const AWAY_FILE = path.join(process.env.XDG_STATE_HOME ?? path.join(process.env.HOME ?? "", ".local/state"), "omp/away");
const RECHECK_FILE = `${AWAY_FILE}-recheck`; // touched by /away while already away: check every stuck session now
const ASK_PING_MINUTES = 5;
const INBOX_DIR = path.join(path.dirname(AWAY_FILE), "telegram/inbox");
const MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024; // Bot API getFile limit
const CHECKINS_FILE = path.join(path.dirname(AWAY_FILE), "checkins.jsonl");
const CHECKS_FILE = path.join(path.dirname(AWAY_FILE), "checks.jsonl"); // every self- and stuck-check, with its outcome
const AWAY_PROMPT =
  "The user is away now and can't be contacted. Don't use `ask` and don't end a turn on a question: decide yourself " +
  "and keep working. Send a `telegram` ping only when you are truly blocked without them. When a message gives you " +
  "work, call `checkin` (`assigned`) before anything else.";
const SELF_CHECK_MINUTES = 30;
const SELF_CHECK_PROMPT =
  "[self-check] The user is away. You stopped with the unfinished work below, and nothing is running that would " +
  "wake you: no subagent, background job or pending result. Carry on with it: act on finished results, and revive or " +
  "restart any owner that is gone (a parked agent's watcher and waits are gone; check runs on other hosts too). " +
  "This is not the user: they stay away. Then call the `checkin` tool once and end your turn: state \"done\" only " +
  "if every task you were given is complete (results delivered, nothing left to run or wait for); \"blocked\" if " +
  "nothing is running and every open item waits on a user decision already on a Blocked needs-you card (decide " +
  "technical questions yourself first); otherwise \"working\". Waiting is not done: if you still wait on something, " +
  "stay in a blocking wait (the session then shows as running) instead of ending your turn. Until you check in " +
  "\"done\" or \"blocked\" you are asked again every 30 minutes. " +
  "No report: nobody reads it. Your whole reply is at most one line; the checkin summary is the record.";
const STUCK_HOURS = 3;
const STUCK_PROMPT =
  `[stuck-check] The user is away. This session has made no progress for over ${STUCK_HOURS} hours: it has been ` +
  "waiting on the same thing. Check that what you wait on is still alive and moving (its process, job, agent, " +
  "remote run, logs); if it is broken or hung, fix or restart it, otherwise keep waiting. This is not the user: " +
  "they stay away. No report: reply in at most one line.\n\nWaiting on: ";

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
  const { token, chatId } = readBot();
  const updates = await botCall<TgUpdate[]>(token, "getUpdates", { timeout: 0, allowed_updates: ["message"] }, signal);
  if (updates.length === 0) return "No new Telegram messages.";
  const lines: string[] = [];
  for (const { message: msg } of updates) {
    if (!msg || String(msg.chat.id) !== chatId) continue; // other chats: dropped, acknowledged below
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
      if (entry.state === "done" || entry.state === "blocked") found = undefined;
    } catch {
      // a torn line from a crash: skip it
    }
  }
  return found;
}

export default function (pi: ExtensionAPI) {
  const { z } = pi.zod;

  // The user's /away and /back (any session) set and clear the machine-wide flag. Every top-level session polls it.
  // While it is set, a session that finishes a turn and goes idle joins the checklist. Every SELF_CHECK_MINUTES a
  // session on the checklist gets a [self-check] turn, but only if it is stuck: it has open todo items or a registered
  // assignment, and nothing is due to wake it (`unfinished`, `willWake`). A turn that ends after a `checkin` with "done"
  // takes it off the checklist; any other turn end puts it back. Sessions idle since /away get no message.
  // A session can also register a long-running assignment (`checkin` state "assigned"): it then stays on the
  // checklist, even across /away and /back, until it checks in "done". The assignment is restored from CHECKINS_FILE
  // when the session is resumed in a new omp process.
  // A working session gets no message, except when it has made no progress for STUCK_HOURS: no tool other than
  // `wait` finished, so it has been waiting on the same thing (a wait, a long bash, a background resume) that long.
  // Then it gets a [stuck-check] naming what it waits on. A session in an omp retry saga (a 429, a usage limit
  // under retry.waitForUsageReset, any auto-retry wait: `auto_retry_start` until `auto_retry_end`) is not stuck:
  // it gets no stuck-check, and its no-progress timer restarts when the saga ends.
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
  let retrying = false; // between omp's auto_retry_start and auto_retry_end
  let rateLimited = false; // the last turn ended on a 429: a check would only hit the limit again
  let sessionCtx: ExtensionContext | undefined; // latest context, for the timers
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
  pi.on("auto_retry_start", () => {
    retrying = true;
  });
  pi.on("auto_retry_end", () => {
    retrying = false;
    progressAt = Date.now();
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
    const last = event.messages.findLast((m) => m.role === "assistant");
    rateLimited = last?.stopReason === "error" && last.errorStatus === 429;
    logCheck();
    onChecklist = !checkedInDone;
  });
  // The model can't see the away flag: while it is set, every turn of an interactive main session is told what away
  // means. Print and RPC runs are not, and have no `checkin`. Planner and pair sessions are not either, and get no checks.
  pi.on("before_agent_start", (event, ctx) => {
    if (!ctx.hasUI || ctx.agent.kind !== "main" || !existsSync(AWAY_FILE) || isBeadsSession(ctx)) return;
    return {
      systemPrompt: [
        ...event.systemPrompt,
        AWAY_PROMPT,
      ],
    };
  });
  // Every [self-check] and [stuck-check] goes to CHECKS_FILE with the outcome of the turn it caused. `effective` is
  // the heuristic: a working/assigned check-in plus at least one tool call. It agreed with the former Ollama judge
  // (qwen3.5:4b) on all 25 checks that judge scored. The judge model would evict Hindsight's from the 4 GB GPU, and
  // qwen2.5:3b judged 6 of 37 checks differently.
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
  const logCheck = () => {
    if (!check) return;
    const c = check;
    check = undefined;
    const heuristic = (c.checkin?.state === "working" || c.checkin?.state === "assigned") && c.tools > 0;
    const base = { ...c, host: hostname(), session: sessionCtx?.sessionManager.getSessionId(), cost: Math.round(c.cost * 10_000) / 10_000 };
    try {
      appendFileSync(CHECKS_FILE, `${JSON.stringify({ ...base, effective: heuristic, judge: "heuristic" })}\n`);
    } catch (e) {
      console.error(`telegram: check not logged: ${e}`);
    }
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
  const unfinished = (ctx: ExtensionContext) => [
    ...(assignment ? [`assignment: ${assignment}`] : []),
    ...getLatestTodoPhasesFromEntries(ctx.sessionManager.getBranch())
      .flatMap((phase) => phase.tasks)
      .filter((task) => task.status === "pending" || task.status === "in_progress")
      .map((task) => task.content),
  ];
  // A running job or subagent, or a result or message not delivered yet, starts the session's next turn by itself.
  const willWake = (ctx: ExtensionContext) => {
    const jobs = ctx.getAsyncJobSnapshot();
    return (
      ctx.hasPendingMessages() ||
      (jobs !== null && (jobs.running.length > 0 || jobs.delivery.pendingJobIds.length > 0)) ||
      AgentRegistry.global().list().some((agent) => agent.kind === "sub" && agent.status === "running")
    );
  };
  const tick = () => {
    if (!main) return;
    if (!existsSync(AWAY_FILE)) {
      nextCheck = undefined;
      return;
    }
    if (sessionCtx && isBeadsSession(sessionCtx)) return;
    if (busy && !retrying && Date.now() - progressAt >= STUCK_HOURS * 3_600_000) {
      const why = waitingFor();
      progressAt = Date.now(); // next stuck-check after another STUCK_HOURS without progress
      sendCheck("stuck", why, STUCK_PROMPT + why);
    }
    const recheck = recheckStamp();
    if (recheck && recheck !== seenRecheck) {
      seenRecheck = recheck; // /away again: check now, idle sessions included
      nextCheck = Date.now();
      if (!busy) onChecklist = true;
    } else if (nextCheck === undefined) {
      nextCheck = Date.now() + SELF_CHECK_MINUTES * 60_000;
      onChecklist = false; // only turns that end while away count
      return;
    }
    if (Date.now() < nextCheck) return;
    nextCheck = Date.now() + SELF_CHECK_MINUTES * 60_000;
    if (busy || !sessionCtx || !(onChecklist || assignment)) return;
    const work = unfinished(sessionCtx);
    if (!work.length || rateLimited || willWake(sessionCtx)) return;
    sendCheck("self", `stuck with ${work.length} unfinished: ${work[0].slice(0, 160)}`, `${SELF_CHECK_PROMPT}\n\nUnfinished:\n- ${work.join("\n- ")}`);
  };
  // Status bar: "away" while the flag is set or the lid is closed, in every session on this machine.
  let ui: { setStatus(key: string, text: string | undefined): void } | undefined;
  const showAway = () => ui?.setStatus("away", awayReason() ? "away" : undefined);
  pi.on("session_start", async (_event, ctx) => {
    ui = ctx.ui;
    showAway();
    // print and RPC runs end with their prompt and never get a self-check, so a check-in there is a wasted turn
    if (!ctx.hasUI) await pi.setActiveTools(pi.getActiveTools().filter((name) => name !== "checkin"));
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
    description: "You are leaving: Telegram pings allowed; omp sessions stopped with unfinished work and nothing running self-check every 30 min until they check in done. Again while away: remind this session you can't be contacted and check every stuck session now",
    handler: async (args, ctx) => {
      const again = existsSync(AWAY_FILE);
      setAway(args.trim() || "left unattended");
      if (again) {
        // Before the recheck, so this session's own self-check already has it. Idle: added to the context without
        // starting a turn. Mid-run: an aside, which doesn't skip the remaining tool calls as a steer would.
        pi.sendMessage(
          { customType: "away-reminder", content: AWAY_PROMPT, display: true, attribution: "agent" },
          ctx.isIdle() ? {} : { deliverAs: "aside" },
        );
        writeFileSync(RECHECK_FILE, `${new Date().toISOString()}\n`);
      }
      ctx.ui.notify(
        again
          ? "Away again: this session is reminded, every stuck session self-checks now; the 30-min timer restarts."
          : `Away set. Sessions that stop with unfinished work and nothing running self-check every ${SELF_CHECK_MINUTES} min until they check in done, until /back.`,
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

  const checkinParameters = z.object({
    state: z.enum(["assigned", "working", "blocked", "done"]),
    summary: z
      .string()
      .describe("One line: the assignment (assigned), what is finished (done), the needs-you cards waited on (blocked), or what is still open and who owns it (working)"),
  });
  pi.registerTool({
    name: "checkin",
    label: "Check in",
    loadMode: "essential",
    description:
      "Away-mode check-ins (the user is away and self-checks run). `assigned`: register a long-running assignment " +
      "you own (a deploy, a multi-hour run, a set of subagents) right when you take it on; while the user is away " +
      "you then get a [self-check] every 30 minutes whenever you are idle with nothing running, until you check in `done` or `blocked`. " +
      "At the end of every [self-check], call it once, then end your turn: `done` only when all assigned work is " +
      "finished and its results delivered, with nothing left to run or wait for (this also clears a registered " +
      "assignment); `blocked` when nothing is running and every open item waits on a user decision already on a " +
      "Blocked needs-you card (technical questions are yours to decide, never a blocker); this also stops " +
      "self-checks until the user's next message; waiting on anything else is `working`, and you are asked again " +
      "in 30 minutes. While the user is away, call it (`assigned` or `working`) first whenever they give you work: " +
      "it then keeps this session on the self-check list.",
    parameters: checkinParameters,
    async execute(_id, { state, summary }: Zod.infer<typeof checkinParameters>, _signal, _onUpdate, ctx) {
      if (state === "assigned") assignment = summary.trim();
      if (state === "done" || state === "blocked") assignment = undefined;
      checkedInDone = state === "done" || state === "blocked";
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
        blocked: "Checked in blocked on the user: no more self-checks until their next message. End your turn.",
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
      return result(`${reply[state]} ${boardLine}`);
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

  const telegramParameters = z.object({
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
    parameters: telegramParameters,
    async execute(_id, { action, message, force, file }: Zod.infer<typeof telegramParameters>, signal, _onUpdate, ctx) {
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
