// Sends as the Telegram bot. Shared by the omp extensions (telegram.ts, crash-resume.ts) and the
// `telegram-send` command (telegram-send.ts); the config is written by ../../telegram.nix.
import { readFileSync } from "node:fs";
import path from "node:path";

const CONFIG_FILE = "/etc/telegram-bot.json"; // {"tokenFile": "/run/secrets/…", "chatId": "…"}

export function readBot(): { token: string; chatId: string } {
  const { tokenFile, chatId } = JSON.parse(readFileSync(CONFIG_FILE, "utf8"));
  try {
    return { token: readFileSync(tokenFile, "utf8").trim(), chatId };
  } catch {
    throw new Error(`token missing at ${tokenFile}`);
  }
}

// With `file`, sends it as a document (caption = text, cut to Telegram's 1024-char caption limit).
export async function sendTelegram(text: string, signal?: AbortSignal, file?: string): Promise<string | undefined> {
  let bot: ReturnType<typeof readBot>;
  try {
    bot = readBot();
  } catch (e) {
    return String((e as Error).message);
  }
  let init: RequestInit;
  if (file) {
    const form = new FormData();
    form.append("chat_id", bot.chatId);
    form.append("caption", text.slice(0, 1024));
    form.append("document", new Blob([readFileSync(file)]), path.basename(file));
    init = { method: "POST", body: form };
  } else {
    init = {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ chat_id: bot.chatId, text, disable_web_page_preview: true }),
    };
  }
  const res = await fetch(`https://api.telegram.org/bot${bot.token}/${file ? "sendDocument" : "sendMessage"}`, {
    ...init,
    signal: signal ?? AbortSignal.timeout(file ? 60_000 : 15_000),
  });
  return res.ok ? undefined : `Telegram API ${res.status}: ${await res.text()}`;
}
