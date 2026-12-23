"""ovnfs-gc: remove ovnfs checkouts that hold nothing worth keeping; report the rest.

Without --apply it only prints what it would do. A checkout is removed only when all of these hold:
  - nothing changed in it for --idle hours, and no process has it as cwd, open file, mapping or argument;
  - every file it wrote is in its source folder with the same content, or was committed there since, and
    every tracked or new file it deleted is gone from the folder. Ignored build output (BUILD_DIRS) does
    not count;
  - every branch, HEAD and stash is in the folder's repository, and nothing is staged that differs
    from the files;
  - it has no snapshots of its own, submodules or jj workspace, and is not a fork (too much to prove).
Anything unreadable or unexpected keeps the checkout. The removal itself passes the id and `touched`
time read at the start, so ovnfs refuses it when the checkout changed since, and never uses --force.

ovnfs's own checks are not enough: its "stale" mark (and stale_purge) survives a revert of the applied
files in the folder, and `rm` drops stashes and ignored files, and does not look for processes.
"""

import argparse
import datetime
import filecmp
import json
import os
import socket
import stat
import subprocess
import sys

STATE = os.environ.get("OVNFS_STATE") or os.path.expanduser("~/.local/state/ovnfs")
# rebuildable directories: the caches and Python environments ovnfs's built-in rules name, plus common build output
BUILD_DIRS = {
    "node_modules", "__pycache__", ".next", ".nuxt", ".turbo", ".gradle", ".pytest_cache", ".mypy_cache",
    ".ruff_cache", ".venv", "venv", ".tox", ".nox", "target", "dist", "build", "coverage", ".direnv", ".cache",
}
MAX_HISTORY_LOOKUPS = 200


class Keep(Exception):
    """Why a checkout stays."""


def run(*argv, cwd=None, input=None):
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}  # a git status must not touch the checkout's index
    p = subprocess.run(argv, cwd=cwd, input=input, env=env, capture_output=True, text=True, errors="surrogateescape")
    if p.returncode:
        raise Keep(f"cannot check it: {argv[0]} {argv[1]}: {p.stderr.strip()[:200]}")
    return p.stdout


def daemon_running():
    with socket.socket(socket.AF_UNIX) as s:
        try:
            s.connect(os.path.join(STATE, "admin.sock"))
            return True
        except OSError:
            return False


def processes_using(path):
    """Processes of this user with cwd, root, binary, open file, mapping or argument in path. Other users
    cannot enter the FUSE mount (no allow_other), so theirs need no look."""
    users = []
    for pid in filter(str.isdigit, os.listdir("/proc")):
        if int(pid) == os.getpid():
            continue
        proc = f"/proc/{pid}"
        links = [f"{proc}/{x}" for x in ("cwd", "root", "exe")]
        try:
            links += [f"{proc}/fd/{fd}" for fd in os.listdir(f"{proc}/fd")]
        except OSError:
            pass
        hit = False
        for link in links:
            try:
                target = os.readlink(link)
                hit = hit or target == path or target.startswith(path + "/")
            except OSError:
                pass
        for name in ("maps", "cmdline"):
            try:
                with open(f"{proc}/{name}", errors="surrogateescape") as f:
                    text = f.read()
                hit = hit or path + "/" in text or path + "\0" in text
            except OSError:
                pass
        if hit:
            users.append(pid)
    return users


def ignored_written(record, snapshots, name):
    """Paths the checkout wrote outside git data and build output, from ovnfs's state: `ovnfs diff` leaves out
    ignored files. Written files are in uppers/; apply, land and snap move them to layers/, where source files
    then go to the store (diff still has those) and a layer without other files has no directory."""
    def fail(err):
        raise Keep(f"cannot read what it wrote: {err}")

    tops, snap = [os.path.join(STATE, "uppers", record.get("dir") or name)], record.get("head")
    if not os.path.isdir(tops[0]):
        raise Keep(f"no {tops[0]}: ovnfs's state layout changed")
    while snap:
        layer = os.path.join(STATE, "layers", snapshots[snap].get("layer") or "none")
        if os.path.isdir(layer):
            tops.append(layer)
        snap = snapshots[snap].get("stack_parent")
    paths = set()
    for top in tops:
        for root, dirs, files in os.walk(top, onerror=fail):
            rel = os.path.relpath(root, top)
            dirs[:] = [d for d in dirs if d not in BUILD_DIRS and not (rel == "." and d == ".git")]
            links = [d for d in dirs if os.path.islink(os.path.join(root, d))]
            for file in files + links:
                # .wh.*: ovnfs's marks of deleted files and its own data
                if file not in BUILD_DIRS and not file.startswith(".wh.") and not (rel == "." and file == ".git"):
                    paths.add(os.path.normpath(os.path.join(rel, file)))
    return paths


def same(a, b):
    """Whether two paths hold the same file: content, kind and executable bit."""
    try:
        x, y = os.lstat(a), os.lstat(b)
    except FileNotFoundError:
        return False
    if stat.S_IFMT(x.st_mode) != stat.S_IFMT(y.st_mode):
        return False
    if stat.S_ISLNK(x.st_mode):
        return os.readlink(a) == os.readlink(b)
    return stat.S_ISREG(x.st_mode) and (x.st_mode ^ y.st_mode) & 0o111 == 0 and filecmp.cmp(a, b, shallow=False)


def committed(source, rel, file, since):
    """Whether a commit made on a branch of the folder's repository since the checkout opened has this content
    at this path. An older one does not count: the checkout may have gone back to it on purpose."""
    if os.path.islink(file) or not os.path.isfile(file):
        return False
    blob = run("git", "hash-object", f"--path={rel}", file, cwd=source).strip()
    if subprocess.run(["git", "cat-file", "-e", blob], cwd=source, capture_output=True).returncode:
        return False
    return bool(run("git", "log", "--branches", f"--since={since}", "-1", "--format=%H", f"--find-object={blob}", "--", rel, cwd=source))


def check_files(co, record, snapshots):
    path, source = co["path"], co["source"]
    changes = json.loads(run("ovnfs", "--json", "diff", co["name"])).get("changes") or []
    missing, lookups = [], 0
    for rel in sorted({c["path"] for c in changes} | ignored_written(record, snapshots, co["name"])):
        here, there = os.path.join(path, rel), os.path.join(source, rel)
        if not os.path.lexists(here):
            if os.path.lexists(there):
                missing.append(rel + " (deleted)")
            continue
        mode = os.lstat(here).st_mode
        if not stat.S_ISREG(mode) and not stat.S_ISLNK(mode) or same(here, there):  # sockets and pipes hold nothing
            continue
        # a chmod is in no blob, so equal bytes with another mode must not pass as committed
        mode_only = os.path.isfile(there) and filecmp.cmp(here, there, shallow=False)
        lookups += 1
        if mode_only or not co["git"] or lookups > MAX_HISTORY_LOOKUPS or not committed(source, rel, here, co["created"]):
            missing.append(rel)
    if missing:
        more = f" and {len(missing) - 3} more" if len(missing) > 3 else ""
        raise Keep("files not in the folder: " + ", ".join(missing[:3]) + more)


def check_git(path, source, gitdir):
    if os.path.isdir(os.path.join(gitdir, "modules")):
        raise Keep("has submodules or nested repositories")
    # not refs/remotes: what a fetch brought is on the remote
    refs = ("refs/heads", "refs/tags", "refs/stash")
    tips = run("git", "for-each-ref", "--format=%(objectname) %(refname)", *refs, cwd=path).splitlines()
    tips += [f"{line} stash" for line in run("git", "stash", "list", "--format=%H", cwd=path).splitlines()]
    tips.append(run("git", "rev-parse", "HEAD", cwd=path).strip() + " HEAD")
    names = {t.split(" ", 1)[0]: t.split(" ", 1)[1] for t in tips}
    found = run("git", "cat-file", "--batch-check", cwd=source, input="".join(h + "\n" for h in names))
    lost = [names[line.split()[0]] for line in found.splitlines() if line.endswith(" missing")]
    if lost:
        raise Keep("commits not in the folder's repository: " + ", ".join(sorted(set(lost))[:3]))
    for line in run("git", "status", "--porcelain", "--untracked-files=no", cwd=path).splitlines():
        if line[0] != " " and line[1] != " ":
            raise Keep(f"staged content differs from the file: {line[3:]}")


def check(co, record, snapshots, own_snapshots, idle_hours):
    """Raise Keep unless the checkout can go."""
    if not co.get("source") or not os.path.isdir(co["source"]):
        raise Keep("its source folder is not on this machine")
    if co.get("jj"):
        raise Keep("is a jj workspace")
    if own_snapshots or record.get("parent"):
        raise Keep("has snapshots or is a fork")
    age = datetime.datetime.now(datetime.timezone.utc) - datetime.datetime.fromisoformat(co["touched"])
    if age < datetime.timedelta(hours=idle_hours):
        raise Keep(f"used {age.total_seconds() / 3600:.1f} h ago")
    if pids := processes_using(co["path"]):
        raise Keep("in use by pid " + ", ".join(pids[:5]))
    if co["git"]:
        check_git(co["path"], co["source"], os.path.join(STATE, "git", record.get("dir") or co["name"]))
    check_files(co, record, snapshots)


def disk_mb(*paths):
    blocks = 0
    for top in paths:
        for root, _, files in os.walk(top):
            for name in files:
                try:
                    blocks += os.lstat(os.path.join(root, name)).st_blocks
                except OSError:
                    pass
    return blocks * 512 / 1e6


def main():
    parser = argparse.ArgumentParser(prog="ovnfs-gc", description="Remove ovnfs checkouts that hold nothing "
                                     "unapplied and are not in use; report the rest. Prints only, without --apply.")
    parser.add_argument("--apply", action="store_true", help="remove them")
    parser.add_argument("--idle", type=float, default=24, metavar="HOURS", help="hours without a change (default: 24)")
    args = parser.parse_args()
    if not daemon_running():
        print("ovnfs is not running: systemctl --user start ovnfs")
        return 0
    listing = json.loads(run("ovnfs", "--json", "ls"))
    with open(os.path.join(STATE, "state.json")) as f:
        state = json.load(f)
    records = {r["id"]: r for r in state["checkouts"]}
    snapshots = {s["id"]: s for s in state["snapshots"]}
    owners = {s["checkout"] for s in listing.get("snapshots") or []}
    failed = False
    for co in sorted(listing.get("checkouts") or [], key=lambda c: c["touched"]):
        name, record = co["name"], records.get(co["id"], {})
        where = record.get("dir") or name
        size = disk_mb(os.path.join(STATE, "uppers", where), os.path.join(STATE, "git", where))
        try:
            if not record:
                raise Keep("not in state.json yet")
            check(co, record, snapshots, name in owners, args.idle)
            if args.apply:
                run("ovnfs", "rm", name, "--if-id", co["id"], "--if-touched", co["touched"])
            verdict = "removed" if args.apply else "would remove"
            print(f"{verdict:12}  {name}  {size:.0f} MB  {co.get('source')}")
        except Keep as why:
            print(f"{'kept':12}  {name}  {size:.0f} MB  {co.get('source')}  {why}")
        except Exception as err:  # one odd checkout must not stop the rest, and must stay
            failed = True
            print(f"{'kept':12}  {name}  {size:.0f} MB  {co.get('source')}  check failed: {err!r}")
    live = {co["name"] for co in listing.get("checkouts") or []}
    if snaps := [s for s in listing.get("snapshots") or [] if s["checkout"] not in live]:
        print(f"{len(snaps)} snapshots of removed checkouts (`ovnfs ls`; `ovnfs drop ID --if-unused` removes one)")
    disk = os.statvfs(STATE)
    print(f"ovnfs state {disk_mb(STATE):.0f} MB; {disk.f_bavail * disk.f_frsize / 2**30:.0f} GiB free on its disk")
    return failed


if __name__ == "__main__":
    sys.exit(main())
