// Refuses bash calls that create, move or remove git worktrees behind `wt`'s (Worktrunk's) back
// (`git worktree add|move|remove|prune`, `omp worktree ...`): raw git removal skips the hooks that
// save work (base/worktrunk). Also refuses the `wt` commands that push to a local main or touch
// other agents' worktrees. The command is split into simple commands (quotes respected),
// and only a command whose argv[0] is git/omp/wt counts, so `rg "git worktree add"` still runs.
// Remote commands of `ssh host '...'` and `bash|sh|zsh -c '...'` are checked the same way.
// `git worktree list` stays allowed. `wt` itself runs git inside its own process, which
// never passes through this tool_call hook.

import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";

const RAW_REASON =
  "Blocked: create and remove worktrees only through `wt` (Worktrunk). " +
  "Create: `wt -C <repo> switch --create <branch> --base <base> --no-cd`, then " +
  '`wt -C <repo> config state vars set purpose="<PR or item>" --branch <branch>` (same for `owner`). ' +
  "Remove: `wt -C <worktree> remove --foreground`. List: `wt -C <repo> list`. Read-only `git worktree list` is allowed.";
const WT_REASON =
  "Blocked: `wt merge`, `wt step push` and `wt step promote` change a local checkout's branch (work lands through GitHub PRs), " +
  "and `wt step prune` and `wt step relocate` remove or move other agents' worktrees. " +
  "Remove your own with `wt -C <worktree> remove --foreground`.";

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
const WT_VALUE_OPTS: Record<string, boolean> = { "-C": true, "--config": true, "--config-set": true };
const WT_STEPS: Record<string, boolean> = { push: true, promote: true, prune: true, relocate: true };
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

// index of the first word from `j` on that is neither an option nor an option's value
function skipOptions(argv: string[], j: number, valueOpts: Record<string, boolean>): number {
  while (j < argv.length && argv[j].startsWith("-")) j += valueOpts[argv[j]] === true ? 2 : 1;
  return j;
}

// why the command is refused, or undefined
function blocked(words: string[]): string | undefined {
  let i = 0;
  while (
    i < words.length &&
    (PREFIXES[words[i]] === true || /^[A-Za-z_]\w*=/.test(words[i]) || (i > 0 && words[i].startsWith("-") && PREFIXES[words[i - 1]] === true))
  )
    i++;
  const argv = words.slice(i);
  const cmd = (argv[0] ?? "").split("/").at(-1) ?? "";
  if (cmd === "git") {
    const j = skipOptions(argv, 1, GIT_VALUE_OPTS);
    return argv[j] === "worktree" && WRITE_SUBCOMMANDS[argv[j + 1]] === true ? RAW_REASON : undefined;
  }
  if (cmd === "wt") {
    const j = skipOptions(argv, 1, WT_VALUE_OPTS);
    const step = argv[j] === "step" && WT_STEPS[argv[skipOptions(argv, j + 1, WT_VALUE_OPTS)]] === true;
    return step || argv[j] === "merge" ? WT_REASON : undefined;
  }
  if (cmd === "omp") return argv.slice(1).find((a) => !a.startsWith("-")) === "worktree" ? RAW_REASON : undefined;
  if (cmd === "ssh") return check(argv.slice(skipOptions(argv, 1, SSH_VALUE_OPTS) + 1).join(" "));
  if (["bash", "sh", "zsh"].includes(cmd)) {
    const k = argv.findIndex((a) => /^-\w*c\w*$/.test(a));
    return k !== -1 && k + 1 < argv.length ? check(argv[k + 1]) : undefined;
  }
}

function check(command: string): string | undefined {
  for (const words of simpleCommands(command)) {
    const reason = blocked(words);
    if (reason) return reason;
  }
}

export default function (pi: ExtensionAPI) {
  pi.on("tool_call", (event) => {
    if (event.toolName !== "bash" || typeof event.input.command !== "string") return;
    const reason = check(event.input.command);
    if (reason) return { block: true, reason };
  });
}
