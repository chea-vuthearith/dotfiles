// The model of the dispatcher's own omp session (./session.sh). It asks no real model: it starts the loop with the code
// in the prompt, tells a worker that writes to the session that nobody reads there, and answers `ok` to anything else.
import type { AssistantMessage, Context, ToolCall } from "@oh-my-pi/pi-ai";
import { AssistantMessageEventStream } from "@oh-my-pi/pi-ai/utils/event-stream";
import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";
import { AgentRegistry } from "@oh-my-pi/pi-coding-agent/registry/agent-registry";

const NAME = "dispatcher-loop";
const NOBODY_READS =
	"Nobody reads messages here and nothing was decided. Put what must be known on your task with bd note. " +
	"A question for the user: a mine task that your task depends on, then end with blocked, as your instructions say.";
const FROM_AGENT = /^<irc>\s*Incoming IRC message from agent `([^`]+)`(.*):\n/;

/** The text blocks of the user messages that no turn has answered. omp puts blocks of its own beside the prompt. */
function unanswered({ messages }: Context): string[] {
	const news = messages.slice(messages.findLastIndex(message => message.role === "assistant") + 1);
	return news.flatMap(message => {
		if (message.role !== "user") return [];
		if (typeof message.content === "string") return [message.content];
		return message.content.flatMap(block => (block.type === "text" ? [block.text] : []));
	});
}

function call(name: string, args: Record<string, unknown>): ToolCall {
	return { type: "toolCall", id: `loop-${crypto.randomUUID()}`, name, arguments: args };
}

function toolCalls(context: Context): ToolCall[] {
	const texts = unanswered(context);
	const calls: ToolCall[] = [];
	const code = texts.findLast(text => text.startsWith("import sys;"));
	if (code) calls.push(call("eval", { language: "py", timeout: 0, code }));
	for (const text of texts) {
		const [, sender, kind] = FROM_AGENT.exec(text) ?? [];
		if (!sender) continue;
		process.stderr.write(`message from ${sender}: ${text.replace(/\s+/g, " ")}\n`);
		// An answer would wake a worker that has ended, and what is itself an answer needs none.
		if (kind || AgentRegistry.global().get(sender)?.status !== "running") continue;
		calls.push(call("write", { path: `agent://${sender}`, content: NOBODY_READS }));
	}
	return calls;
}

export default function (pi: ExtensionAPI) {
	pi.registerProvider(NAME, {
		baseUrl: "https://dispatcher-loop.invalid/",
		apiKey: "unused",
		api: NAME,
		streamSimple(model, context) {
			const stream = new AssistantMessageEventStream();
			const calls = toolCalls(context);
			const reason = calls.length ? "toolUse" : "stop";
			const message: AssistantMessage = {
				role: "assistant",
				content: calls.length ? calls : [{ type: "text", text: "ok" }],
				api: model.api,
				provider: model.provider,
				model: model.id,
				usage: {
					input: 0,
					output: 0,
					cacheRead: 0,
					cacheWrite: 0,
					totalTokens: 0,
					cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 },
				},
				stopReason: reason,
				timestamp: Date.now(),
			};
			stream.push({ type: "start", partial: message });
			for (const [contentIndex, toolCall] of calls.entries()) {
				stream.push({ type: "toolcall_start", contentIndex, partial: message });
				stream.push({ type: "toolcall_end", contentIndex, toolCall, partial: message });
			}
			stream.push({ type: "done", reason, message });
			return stream;
		},
		models: [
			{
				id: "start",
				name: "Dispatcher loop",
				reasoning: false,
				input: ["text"],
				cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
				contextWindow: 100_000_000, // never full: a real model would have to shorten it
				maxTokens: 16_000,
			},
		],
	});
}
