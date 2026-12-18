// Inbox for tern-msg: delivers agent-to-agent messages straight into the session, so a
// draft the user is typing in the prompt is never touched (typing them into the pane
// would submit or clobber it).
// Listens on $XDG_RUNTIME_DIR/omp-inbox/<pid>.sock for the life of the process; tern-msg
// finds the pid of the target pane's omp via `tern process`. Each connection carries one
// message (UTF-8, closed by the sender); idle it starts a turn, while working it is queued
// as a steer. Only inside a Tern pane (TERN_PANE set).
// omp rebinds this factory to every in-process subagent session (same pid), so only a main
// session claims the inbox, at session_start: the process binds the socket once, and the
// latest main session (/new, resume) receives. Subagents never touch it.
// @ts-nocheck

import fs from "node:fs";
import net from "node:net";
import path from "node:path";

const inbox = (globalThis[Symbol.for("dotfiles.omp-inbox")] ??= { target: undefined, bound: false });

export default function (pi) {
  if (!process.env.TERN_PANE) return;
  pi.on("session_start", (_event, ctx) => {
    if (ctx.agent.kind !== "main") return;
    inbox.target = pi;
    if (inbox.bound) return;
    inbox.bound = true;
    const dir = path.join(process.env.XDG_RUNTIME_DIR || "/tmp", "omp-inbox");
    const sock = path.join(dir, `${process.pid}.sock`);
    fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
    fs.rmSync(sock, { force: true });

    const server = net.createServer((conn) => {
      const chunks = [];
      conn.on("data", (c) => chunks.push(c));
      conn.on("end", () => {
        const text = Buffer.concat(chunks).toString("utf8").trim();
        if (text) inbox.target.sendUserMessage(text);
        conn.end();
      });
      conn.on("error", () => {});
    });
    server.on("error", (err) => console.error(`omp-inbox: ${sock}: ${err.message}`));
    server.listen(sock);
    server.unref();
    process.on("exit", () => fs.rmSync(sock, { force: true }));
  });
}
