// The `telegram-send` command: sends its stdin to the user on Telegram.
import { sendTelegram } from "./telegram-bot.ts";

const error = await sendTelegram((await Bun.stdin.text()).trim());
if (error) {
  console.error(`telegram-send: ${error}`);
  process.exit(1);
}
