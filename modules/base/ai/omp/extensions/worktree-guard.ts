// Refuses bash calls that create, move or remove git worktrees behind `wt`'s back
// (`git worktree add|move|remove|prune`, `omp worktree ...`): those leave worktrees the
// wt registry does not know. The command is split into simple commands (quotes respected),
// and only a command whose argv[0] is git/omp counts, so `rg "git worktree add"` still runs.
// Remote commands of `ssh host '...'` and `bash|sh|zsh -c '...'` are checked the same way.
// `git worktree list` stays allowed. `wt` itself runs git inside its own process, which
// never passes through this tool_call hook.

import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";

const REASON =
  "Blocked: create and remove worktrees only through `wt`, which keeps the one registry of every worktree. " +
  'Use `wt add -C <repo> -b <branch> <path> <base> --for "<PR or item>"` to create, `wt rm <path>` to remove, ' +
  "`wt adopt` for an existing one, `wt ls` to list. Read-only `git worktree list` is allowed.";

// static lookup tables; read as `TABLE[word] === true` so inherited keys never match
const WRITE_SUBCOMMANDS: Record<string, boolean> = { add: true, move: true, mv: true, remove: true, rm: true, prune: true };
// git global options whose value may be the next word
const GIT_VALUE_OPTS: Record<string, boolean> = {
  "-C": true,
  "-c": true,
  "--git-dir": true,
  "--work-tree": true,
  "--namespace": true,
  "--super-prefix": true,
  "--config-env": true,
  "--exec-path": true,
};
// ssh options that take a value
const SSH_VALUE_OPTS = Object.fromEntries("bcDEeFIiJLlmOoPpQRSWw".split("").map((c) => [`-${c}`, true]));
const PREFIXES: Record<string, boolean> = { sudo: true, env: true, command: true, exec: true, nohup: true, time: true, builtin: true };

// Split a shell command into simple commands (arrays of words, quotes removed).
function simpleCommands(src: string) {
  const cmds: string[][] = [];
  let words: string[] = [];
  let word: string | null = null;
  const endWord = () => {
    if (word !== null) words.push(word);
    word = null;
  };
  const endCmd = () => {
    endWord();
    if (words.length) cmds.push(words);
    words = [];
  };
  for (let i = 0; i < src.length; i++) {
    const c = src[i];
    if (c === "\\") {
      word = (word ?? "") + (src[++i] ?? "");
    } else if (c === "'") {
      const end = src.indexOf("'", i + 1);
      const stop = end === -1 ? src.length : end;
      word = (word ?? "") + src.slice(i + 1, stop);
      i = stop;
    } else if (c === '"') {
      let s = "";
      for (i++; i < src.length && src[i] !== '"'; i++) {
        if (src[i] === "\\" && i + 1 < src.length) i++;
        s += src[i];
      }
      word = (word ?? "") + s;
    } else if (";&|()\n`{}".includes(c)) {
      endCmd();
    } else if (/\s/.test(c)) {
      endWord();
    } else {
      word = (word ?? "") + c;
    }
  }
  endCmd();
  return cmds;
}

function blocked(words: string[]): boolean {
  let i = 0;
  while (
    i < words.length &&
    (PREFIXES[words[i]] === true || /^[A-Za-z_]\w*=/.test(words[i]) || (i > 0 && words[i].startsWith("-") && PREFIXES[words[i - 1]] === true))
  )
    i++;
  const argv = words.slice(i);
  const cmd = (argv[0] ?? "").split("/").at(-1) ?? "";
  if (cmd === "git") {
    let j = 1;
    while (j < argv.length && argv[j].startsWith("-")) j += GIT_VALUE_OPTS[argv[j]] === true ? 2 : 1;
    return argv[j] === "worktree" && WRITE_SUBCOMMANDS[argv[j + 1]] === true;
  }
  if (cmd === "omp") return argv.slice(1).find((a) => !a.startsWith("-")) === "worktree";
  if (cmd === "ssh") {
    let j = 1;
    while (j < argv.length && argv[j].startsWith("-")) j += SSH_VALUE_OPTS[argv[j]] === true ? 2 : 1;
    return check(argv.slice(j + 1).join(" "));
  }
  if (["bash", "sh", "zsh"].includes(cmd)) {
    const k = argv.findIndex((a) => /^-\w*c\w*$/.test(a));
    return k !== -1 && k + 1 < argv.length && check(argv[k + 1]);
  }
  return false;
}

function check(command: string) {
  return simpleCommands(command).some(blocked);
}

export default function (pi: ExtensionAPI) {
  pi.on("tool_call", (event) => {
    if (event.toolName !== "bash" || typeof event.input.command !== "string") return;
    if (check(event.input.command)) return { block: true, reason: REASON };
  });
}
