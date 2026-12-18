// omp extension: `telegram` tool. Agents ping kuro on Telegram (@cheaserverbot) only while he is away
// from this machine, or with `force` whenever he explicitly told the agent to ping him; a ping can carry a file (sendDocument).
// Installed by modules/base/ai/telegram.nix, which substitutes the @…@ placeholders.
//
// Away = laptop lid closed (only where Nix sets checkLid, i.e. the laptop; the server is a laptop that stays shut),
// or the away flag, which kuro sets with /away and clears with /back in any omp session. The flag is per machine
// (shared by all omp sessions); agents cannot set or clear it, and typing into a session does not clear it.
// While it is set, each top-level session that went idle is on a checklist: every SELF_CHECK_MINUTES it gets a
// [self-check] turn until it confirms it is meant to be idle (IDLE_OK). Working sessions get no message.
//
// Separately, an `ask` form left unanswered for ASK_PING_MINUTES pings kuro (away or not) and sets the
// away flag. The form stays open: omp's `ask.timeout` (auto-submit) stays off.
//
// `telegram read` fetches what kuro sent the bot (text, photos, documents) via getUpdates, downloads the
// files into INBOX_DIR/<date>/ on this machine and then acknowledges the updates. The bot is shared by
// every host and Telegram keeps one update queue per bot, so a read on any host consumes the messages for
// all of them: the files land only on the host that read first. Bot API getFile stops at 20 MB.
import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";
import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { hostname } from "node:os";
import path from "node:path";

const TOKEN_FILE = "@tokenFile@";
const CHAT_ID = "@chatId@";
const CHECK_LID = "@checkLid@" === "true";
const LID_DIR = "/proc/acpi/button/lid";
const AWAY_FILE = path.join(process.env.XDG_STATE_HOME ?? path.join(process.env.HOME ?? "", ".local/state"), "omp/away");
const ASK_PING_MINUTES = 5;
const INBOX_DIR = path.join(path.dirname(AWAY_FILE), "telegram/inbox");
const MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024; // Bot API getFile limit
const SELF_CHECK_MINUTES = 30;
const IDLE_OK = "IDLE-OK";
const SELF_CHECK_PROMPT =
  "[self-check] The user is away. Check every piece of work in flight (subagents, jobs, services, runs on other " +
  "hosts): each needs a live owner that will report its result, a running agent or one of your own jobs; a parked " +
  "agent's watcher and waits are gone. Revive or restart any owner that is missing, act on finished results, then " +
  "end your turn. This is not the user: they stay away. Only if every task you were given is complete (results " +
  `delivered, nothing left to run or wait for), end your reply with a line reading exactly ${IDLE_OK}. Waiting is ` +
  "not idle: if you still wait on something, stay in a blocking wait (the session then shows as running) instead " +
  "of ending your turn. Without the line you are asked again in 30 minutes.";
const STUCK_HOURS = 3;
const STUCK_PROMPT =
  `[stuck-check] The user is away. This session has made no progress for over ${STUCK_HOURS} hours: it has been ` +
  "waiting on the same thing. Check that what you wait on is still alive and moving (its process, job, agent, " +
  "remote run, logs); if it is broken or hung, fix or restart it, otherwise keep waiting. This is not the user: " +
  "they stay away.\n\nWaiting on: ";
const STATUS_PROMPT =
  "[status] Report the status of everything you own, verified now (check each subagent, job, service and remote run " +
  "before reporting it, don't repeat old claims). Three groups: Working (what runs, who owns it, how far it is), " +
  "Blocked (on what, what unblocks it, whether you need the user), Pending (queued next, in order). Then " +
  "deadlines and risks. Fix any work in flight with no live owner before you report. This does not mean the " +
  "user is back.";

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

export default function (pi: ExtensionAPI) {
  const { z } = pi.zod;

  // kuro's /away and /back (any session) set and clear the machine-wide flag. Every top-level session polls it.
  // While it is set, a session that finishes a turn and goes idle joins the checklist. Every SELF_CHECK_MINUTES an
  // idle session on the checklist gets a [self-check] turn, so work in flight with no live owner (a parked
  // subagent's "watcher", a detached run) is noticed. It leaves the checklist only when a self-check reply ends
  // with IDLE_OK; any later turn puts it back. Working sessions, and sessions idle since /away, get no message.
  // A working session gets no message, except when it has made no progress for STUCK_HOURS: no tool other than
  // `wait` finished, so it has been waiting on the same thing (a wait, a long bash, a background resume) that long.
  // Then it gets a [stuck-check] naming what it waits on; /waiting shows the same to the user at any time.
  // Subagent sessions load this extension too but are skipped: their owner checks them, and a self-check sent
  // after one finished revives it.
  let main = false; // known from the first turn; a session that never ran a turn has nothing in flight
  let busy = false;
  let selfChecking = false; // the current turn is our self-check
  let onChecklist = false;
  let progressAt = Date.now(); // last turn start or finished tool other than `wait`
  let waitingOn = "nothing yet"; // the latest tool started, or the latest wait result
  const describe = (name: string, args: unknown, intent?: string) =>
    `${name}${intent ? ` (${intent})` : ""}: ${JSON.stringify(args ?? {}).slice(0, 300)}`;
  const waitingFor = () => `${waitingOn}; no progress for ${Math.round((Date.now() - progressAt) / 60_000)} min`;
  pi.on("agent_start", (_event, ctx) => {
    main = ctx.agent.kind === "main";
    busy = true;
    progressAt = Date.now();
  });
  pi.on("tool_execution_start", (event) => {
    waitingOn = describe(event.toolName, event.args, event.intent);
  });
  pi.on("tool_execution_end", (event) => {
    if (event.toolName !== "wait") {
      progressAt = Date.now();
      return;
    }
    const content = (event.result as { content?: { type: string; text?: string }[] } | undefined)?.content;
    const text = content?.map((c) => c.text ?? "").join("").replace(/\s+/g, " ").trim();
    if (text) waitingOn = `wait, last result: ${text.slice(0, 400)}`;
  });
  pi.on("agent_end", (event) => {
    if (event.willContinue) {
      // omp resumes it itself (continuation or awaited background work): still working, still waiting
      waitingOn = `omp background work that resumes this session (after ${waitingOn})`;
      return;
    }
    busy = false;
    if (selfChecking) {
      const last = event.messages.findLast((m) => m.role === "assistant");
      const text = last && Array.isArray(last.content)
        ? last.content.map((c) => (c.type === "text" ? c.text : "")).join("")
        : "";
      onChecklist = text.trimEnd().split("\n").pop()?.trim() !== IDLE_OK;
    } else {
      onChecklist = true;
    }
    selfChecking = false;
  });
  let nextCheck: number | undefined;
  const poll = setInterval(() => {
    if (!main) return;
    if (!existsSync(AWAY_FILE)) {
      nextCheck = undefined;
      return;
    }
    if (busy && Date.now() - progressAt >= STUCK_HOURS * 3_600_000) {
      const msg = STUCK_PROMPT + waitingFor();
      progressAt = Date.now(); // next stuck-check after another STUCK_HOURS without progress
      pi.sendUserMessage(msg).catch((e: unknown) => console.error(`telegram: stuck-check not sent: ${e}`));
    }
    if (nextCheck === undefined) {
      nextCheck = Date.now() + SELF_CHECK_MINUTES * 60_000;
      onChecklist = false; // only turns that end while away count
    } else if (Date.now() >= nextCheck) {
      nextCheck = Date.now() + SELF_CHECK_MINUTES * 60_000;
      if (busy || !onChecklist) return;
      selfChecking = true;
      pi.sendUserMessage(SELF_CHECK_PROMPT).catch((e: unknown) => {
        selfChecking = false;
        console.error(`telegram: self-check not sent: ${e}`);
      });
    }
  }, 60_000);
  poll.unref();
  pi.on("session_shutdown", () => clearInterval(poll));

  pi.registerCommand("away", {
    description: "You are leaving: Telegram pings allowed; omp sessions that go idle self-check every 30 min until they confirm",
    handler: async (args, ctx) => {
      setAway(args.trim() || "left unattended");
      ctx.ui.notify(`Away set. Sessions that go idle self-check every ${SELF_CHECK_MINUTES} min until they confirm, until /back.`, "info");
    },
  });
  pi.registerCommand("back", {
    description: "You are back: no Telegram pings, self-checks stop in every session",
    handler: async (_args, ctx) => {
      rmSync(AWAY_FILE, { force: true });
      ctx.ui.notify("Back: away cleared on this machine.", "info");
    },
  });
  pi.registerCommand("status", {
    description: "Ask this session for a status report: working, blocked, pending",
    handler: async (args) => {
      await pi.sendUserMessage(STATUS_PROMPT + (args.trim() ? `\n\nFocus: ${args.trim()}` : ""));
    },
  });
  pi.registerCommand("waiting", {
    description: "Show what this session is working on or waiting for, and how long since it made progress",
    handler: async (_args, ctx) => {
      ctx.ui.notify(busy ? `Working: ${waitingFor()}` : "Idle.", "info");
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
          setAway("ask unanswered");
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
