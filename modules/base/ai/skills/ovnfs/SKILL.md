---
name: ovnfs
description: "Open throwaway copy-on-write checkouts of a folder with ovnfs, and clean them up or free the disk they use. Use for a risky experiment or a test beside someone's work, when asked to clean up ovnfs checkouts or ovnfs storage, or when `ovnfs` says the disk is too full; not for PR branches, which use `wt`."
---

# ovnfs checkouts

`ovnfs new` opens a copy-on-write view of a folder at `~/checkouts/<name>` in under a second. Writes stay
there until you apply them.

## `wt` or ovnfs

| Need | Use |
|---|---|
| A branch that becomes a PR, or work that lasts more than a day | `wt add` |
| Try something, run a build or test beside uncommitted work, then throw it away or apply it | `ovnfs new` |
| Heavy file writing (large builds, many small files) | `wt add`: writes in a checkout are several times slower |

## Open, apply, remove
```sh
cd <folder> && ovnfs new --name <name>   # prints the path; the folder as it is now, uncommitted edits included
ovnfs new --name <name> --rev <rev>      # tracked files from a commit instead
ovnfs diff <name> -p                     # what changed
ovnfs apply <name>                       # into the folder, uncommitted; `--dry-run` first
ovnfs apply <name> --branch <branch>     # its commits as a branch of the folder's repository
ovnfs rm <name>                          # as soon as you are done
```

- `apply` exits 1 on a conflict and leaves markers in the folder. Prefer `ovnfs pull <name>`: it puts them in
  the checkout. Resolve there, then apply.
- `apply` never brings ignored files back (`.env`, notes in an ignored folder). Copy those yourself.
- "nothing to apply" means the folder got these changes once, not that it still has them. If someone threw
  them away since, copy the files over.
- A checkout has no `.venv`. Run `uv sync` in it.
- It isolates files, not processes: absolute paths, ports and databases are the real ones.

## Clean up
`ovnfs-gc` runs every 6 hours. It removes a checkout only when nothing changed in it for 24 hours, no process
uses it, and the folder has all its files, branches and stashes. Never use `ovnfs prune`, or `rm --force` on a
checkout you did not open: both discard unapplied work.

1. Run `ovnfs-gc`. It removes nothing; it lists every checkout with its size, folder and the reason it stays.
2. Run `ovnfs-gc --apply` to remove those marked "would remove". `--idle 1` lowers the 24 hours to 1.
3. For each one kept, act on the reason:

| Reason | Do |
|---|---|
| `files not in the folder` | `ovnfs diff <name>`. Yours: apply it or drop it. Someone else's: report it |
| `commits not in the folder's repository` | `ovnfs apply <name> --branch <branch>`; for a stash, `git stash pop` and commit in the checkout first |
| `in use by pid` | Leave it. `ps -fp <pid>` shows whose it is |
| `has snapshots or is a fork` | `ovnfs ls <name>` lists the snapshots. Remove it by hand once nobody needs them |

4. Tell the user what you removed, what is left with its size and reason, and what needs their decision.

`ovnfs rm` asks nothing: it drops uncommitted files, stashes and ignored files, even while a process is
inside. Use it only on your own checkouts, or when the user names one.

## Disk
- `du -sh ~/.local/state/ovnfs` is what all checkouts hold together. Never delete anything in it by hand.
- Below 10 GiB free, `ovnfs new` refuses. Below 3 GiB, with over 1 GiB in checkouts, the daemon is stopped.
  Nothing written is lost; the next `ovnfs` command starts it again.
- The largest checkouts usually hold a build or an install. Delete that output inside the checkout first.
- ovnfs is rarely what fills the disk. Check worktrees too: `wt ls`, then `wt rm <path>` for merged ones.

## Daemon
`systemctl --user status ovnfs`; the log is `~/.local/state/ovnfs/serve.log` or `journalctl --user -u ovnfs`.
"Transport endpoint is not connected" means the daemon restarted: `cd` into the checkout again. `ovnfs restart`
breaks every process inside a checkout, so run it only when `ovnfs-gc` shows none in use.
