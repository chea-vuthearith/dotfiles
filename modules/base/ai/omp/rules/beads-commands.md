---
description: "bd commands that open an editor, set Beads up in a repo, start its server or pick a database"
condition:
  # Matches the bash call's JSON: a newline in the command is the two characters \n, its end is a quote.
  # A flag must have started to differ from -h/--help before it counts, because the check runs while the call streams in.
  - '(?:"command"\s*:\s*"|&&|\|\||;|\\n|\$\()\s*(?:\w+=\S*\s+)*bd(?:\s+(?:@[\w-]+|--(?:actor|dolt-auto-commit|mem-profile)\s+\S+|--?[a-z][\w=-]*))*\s+(?:(?:edit|init|bootstrap|hooks|setup|onboard|worktree|prime|remember|recall|memories|forget|dolt(?:\s+-\S+)*\s+(?:start|stop|killall))(?:"|;|\\n|\)|\s+(?:[^\s-]|--?(?!h)[a-z]))|(?:-C|--(?:directory|db|database|global))[\s="])'
scope: tool:bash
interruptMode: always
repeatMode: always
---

That `bd` command is off here. Use instead:

- `bd edit` opens an editor and hangs: `bd update <id> --title "..."`, `--acceptance "..."`, or `--body-file - <<'EOF'` for the description.
- `bd init`, `bootstrap`, `setup`, `hooks`, `onboard`: nothing. A repo's list is created on first use and never lives in the repo.
- `bd worktree`: `wt`.
- `-C`, `--directory`, `--db`, `--database`, `--global`: name another list with `bd @<name> ...`.
- `bd dolt start|stop|killall`: never. Look at `systemctl --user status beads` on the server and report it when it is down.
- `bd remember`, `recall`, `memories`, `forget`, `prime`: `bd note <id> "..."` for a task, AGENTS.md for lasting facts.
