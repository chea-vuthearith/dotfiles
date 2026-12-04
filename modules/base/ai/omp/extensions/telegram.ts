// omp extension: `telegram` tool. Agents ping kuro on Telegram (@cheaserverbot) only while he is away
// from this machine, or with `force` whenever he explicitly told the agent to ping him; a ping can carry a file (sendDocument).
// Installed by modules/base/ai/telegram.nix, which substitutes the @…@ placeholders.
//
// Away = laptop lid closed (only where Nix sets checkLid, i.e. the laptop; the server is a laptop that stays shut),
// or the away flag set via `telegram away` after kuro says he is leaving.
// The flag is per machine (shared by all omp sessions) and is cleared by `telegram back` or by
// kuro typing into any omp session on this machine.
//
// Separately, an `ask` form left unanswered for ASK_PING_MINUTES pings kuro (away or not) and sets the
// away flag. The form stays open: omp's `ask.timeout` (auto-submit) stays off.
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

// With `file`, sends it as a document (caption = text, cut to Telegram's 1024-char caption limit).
async function sendTelegram(text: string, signal?: AbortSignal, file?: string): Promise<string | undefined> {
  let token: string;
  try {
    token = readFileSync(TOKEN_FILE, "utf8").trim();
  } catch {
    return `token missing at ${TOKEN_FILE}`;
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

  // kuro typing into a session means he is at this machine. Agent messages (tern-msg) and the
  // "continue" from tern_worktree / tern-ship arrive as input too, so they do not count.
  pi.on("input", (event) => {
    if (event.source !== "interactive") return;
    const text = event.text.trim();
    if (text.startsWith("[tern from:") || text.startsWith("continue")) return;
    rmSync(AWAY_FILE, { force: true });
  });

  // The timer starts when the ask actually runs (tool_execution_start, after earlier tools in its batch)
  // and tool_execution_end fires for every outcome (answered, cancelled, errored, aborted), so it is always cleared.
  // An ask answered after its ping fired means kuro is back, so that also clears the away flag.
  const askTimers = new Map<string, NodeJS.Timeout>();
  const askPinged = new Set<string>();
  pi.on("tool_execution_start", (event, ctx) => {
    if (event.toolName !== "ask") return;
    const args = event.args;
    const html = typeof args === "object" && args !== null && "html" in args ? String(args.html) : "";
    const where = `${hostname()} · ${path.basename(ctx.cwd)}`;
    askTimers.set(
      event.toolCallId,
      setTimeout(() => {
        askTimers.delete(event.toolCallId);
        askPinged.add(event.toolCallId);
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
    if (askPinged.delete(event.toolCallId) && !event.isError) rmSync(AWAY_FILE, { force: true });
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
      "`away`: call when the user says they are leaving you unattended. " +
      "`back`: call when the user says they are back. " +
      "`status`: check whether the user is away.",
    parameters: z.object({
      action: z.enum(["ping", "away", "back", "status"]),
      message: z
        .string()
        .optional()
        .describe("ping: the message; for an unforced ping, what blocks you and exactly what you need, one or two lines; away: optional note"),
      force: z
        .boolean()
        .optional()
        .describe("ping: send even if the user is not away; set it whenever the user explicitly told you to ping or message them"),
      file: z.string().optional().describe("ping: absolute path of a file to send as a document"),
    }),
    async execute(_id, { action, message, force, file }, signal, _onUpdate, ctx) {
      switch (action) {
        case "away":
          mkdirSync(path.dirname(AWAY_FILE), { recursive: true });
          writeFileSync(AWAY_FILE, `${message ?? "left unattended"} (${new Date().toISOString()})\n`);
          return result("Away flag set: urgent blocking pings will reach the user on Telegram until they return.");
        case "back":
          rmSync(AWAY_FILE, { force: true });
          return result("Away flag cleared; no Telegram pings.");
        case "status":
          return result(awayReason() ?? "User is at the computer; Telegram pings are refused.");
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
