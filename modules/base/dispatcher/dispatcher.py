"""Gives the tasks the user released in Beads (`bd`) to workers. A script: no model decides anything here.

  dispatch go EPIC [FINISH]         release a planned feature; FINISH: review (default), merge or deploy
  dispatch go CARD [--yes [QUESTION]]
                                    for one in review: the user looked and it is good. Merges its pull request where the
                                    project's settings.json has `"ending": "merge"`, else only takes it out of draft. Asks first.
                                    One with new tasks is released again instead. QUESTION is what he said yes to, from `go`
                                    of `dispatch cards`: when it is another one by now, nothing is done
  dispatch ship CARD HOST... [--yes]
                                    the same, then deploys main to exactly these machines, or `all`. Only for this repo
  dispatch move CARD COLUMN [REASON]
                                    the moves the user may make, see ./cards.py; blocked needs a reason, here or on stdin
  dispatch undo CARD                takes the last move back
  dispatch diff CARD                shows the fixes for feedback that are not pushed yet, in nvim
  dispatch plan CARD PANE [--check] hands the card to the planner in PANE (HOST:PANE, - outside Tern) and moves it to Planning.
                                    --check: only prints its repo and omp profile, or why not (../beads/plan.sh)
  dispatch pair CARD PANE           opens a worker to talk to, in the worktree of a card in review, or goes on with the
                                    one that was closed; runs until it ends (../beads/pair.sh)
  dispatch pair CARD --done         run by that worker, with what changed on stdin: pushes the branch, closes the session
                                    and gives the changes to the reviewer
  dispatch answer ITEM [TEXT | --skip]
                                    answers a question, or closes it without an answer; its worker goes on. On a piece of
                                    feedback: changes the planned answer, or leaves it out
  dispatch comment CARD [TEXT]      kept on the card, and its workers read it; never on GitHub
  dispatch edit ID                  the description in $EDITOR
  dispatch todo LIST [TEXT]         a new card in Todo; the first line is its title
  dispatch auto CARD [approve | merge | deploy HOST... | off]
                                    how far the card goes without the user; each step includes the ones before it. approve:
                                    to Open as soon as its plan is ready, once. Without a step: what is set
  dispatch at CARD [WHEN...]        when the card starts: "Mon 9:00", "tomorrow 14:00", "4 January 9:00", "in 2 hours". That is
                                    the user's go for one in Planned, Open or Deferred. In Mine it is a reminder, in Blocked the
                                    day to look at it again. Without WHEN the time is removed, and a card that this go took
                                    to Open goes back. "every Monday 9:00", "every day 8:00" or "every month on the 1st 9:00":
                                    the card stays in Open and each round starts a copy of it, but none while the last copy
                                    is not in Closed or Dropped. Without WHEN it stops and goes back to Planned
  dispatch tag CARD [+NAME | -NAME]...
                                    the user's own labels; they change nothing for the dispatcher
  dispatch quick FINISH [--profile NAME] TEXT...
                                    one task without a planner (zsh: t, tm, tmd)
  dispatch profile [LIST | EPIC [NAME | --clear]]
                                    show, set or clear the omp profile of a project (`bd lists` has the names) or of one
                                    feature; a feature without one uses its project's, a project without one `default`
  dispatch adopt LIST... [--yes]    the user's own open pull requests in these projects that have no card: what would be made for
                                    them. With --yes it is made, and from then on each new pull request gets a card by itself
  dispatch pause                    stops every worker and reviewer of all profiles and starts nothing more, also after a
                                    restart; a merge or deploy that runs is finished. `plan` and `pair` go on
  dispatch resume [PROFILE]         ends the pause: the stopped workers go on first, in their old order. With PROFILE it ends
                                    the usage limit of that omp profile, for example after a reset, and nothing else
  dispatch workers [N]              how many workers run and how many may, for all profiles together; N, 1 to 10, sets it.
                                    With a lower N the running ones finish. One that waits for its own long command, such
                                    as a test run, takes no place, so more than N may run
  dispatch cleanup                  removes the worktrees of dropped cards, once a week by itself. What is not committed there
                                    is committed to the branch first, and the branches stay. Ignored files go, and are listed
  dispatch ring                     make the services read the lists now
  dispatch ring-until-answered PROFILE
                                    the same for one service, retried until it answers (started by the bd hooks)
  dispatch status                   what is running or waiting, also for the user
  dispatch cards                    every card of the board as one line of JSON, see ./cards.py
  dispatch watch                    the same line now and after each change, until its reader is gone
  dispatch follow CARD              what its worker does, line by line, see ./follow.py; until its reader is gone

TEXT may also come on stdin.

One service (`serve`) runs per omp profile, in the Python kernel of one omp session, ./session.sh, and its workers are
subagents of that session. Each reads all lists and touches only the epics it owns. A service can be killed at any
time: what it knows is in `bd`, in the metadata of the issues:
  epic          go = the user's `finish`, copied when he released it; worktree, branch, base; reviewed = commit that passed;
                unreviewed = 1: in review although no agent finished the review;
                adopted = 1: `branch` is that of a pull request that was there before the card, and `base` follows that on GitHub;
                round = the changes on an adopted card since it was last in review: `new` and `again` (taken back and released
                again) wait for folder_of_pull_request(), `on` has begun and its worktree may have work that is not on GitHub;
                merged = 1: main has everything up to `reviewed`; fixes = tasks added by failed merges; pr = its pull request;
                deploy = when its deploy began, then `reported`: it is started once and never again by itself;
                below = the card it is built on while that is not merged, `base` is then the branch of that card;
                below_at = the commit of that branch it has; update = the task that brings in something newer, and which commit;
                below_ask = the question why the two could not be brought together;
                replaced = the commit its branch had on GitHub before the work of the card below was taken out: what it has is
                never merged back, and the next push of approved fixes replaces it;
                profile = the user's choice for this epic; runs_on = the profile whose service owns it. Only that service
                changes runs_on, while none of the epic's workers runs, so there is always exactly one owner
  task or epic  worker = name of the subagent; state = running | waiting (blocked, keeps the worktree) |
                parked (gave the worktree back) | paused (is woken next); since = when that state began;
                brings = up to which commit on GitHub this task takes over what somebody else pushed to a `replaced` branch;
                level = 0 first worker, 1 its replacement, 2 the strong model; nudged = 1; before = 1 when another worker had it;
                question = what it is asked when woken; said = the user's comments it has not read yet;
                make_room = 1: another service needs its place
                halted = when its turn began that `dispatch pause` or a usage limit stopped
                state = together: only on an epic, the user works on it with `dispatch pair`, and nothing else starts on it;
                together = the commit it began at; pair_pane = where; done = what changed, once he said it is done.
                Its session holds the lock pair/CARD as long as it is open
  The lock moving/CARD is held by a command of the user that moves the card, and by the loop while it follows its pull request
  feedback      a child of the card with this label: one comment, or a QA or check that failed. from = who; source = its id on
                GitHub; verdict = fix | disagree | question, or nothing when it asks for nothing (it is closed then);
                answer = the planned fix or the reply; answered = 1: that is the user's; skip = 1: he wants neither;
                why = what follows from the answer to a question; reply_to = where a reply goes, see reply() in ./github.py;
                reply = the text for that, of a fix from its worker; post = the user approved it, and since when it may be on
                GitHub. On one that is not closed: he took that back, and the loop still has to see whether it is there;
                posted = its id there, or that the user was asked to do it
  card          job = prepare: the agent `preparer` studies the card while it is in Todo or Planning, and this goes when it is done.
                A card that is put off or dropped meanwhile keeps it, for when it is back.
                `stop`: a planner has the card, and the loop stops the preparer that still runs.
                `prework`: it writes a brief on an idea in Todo while there is no approved work, see prework().
                brief = that text; brief_of = the title and description it is about, or for which it failed, see text_key();
                studies = the same while the preparer is at it
                It has the fields of a worker above, on the card itself; work the user approved goes before it;
                review = what a card in review waits for, from ./github.py; without it, for the user's look. `closed`: its pull
                request was closed without a merge; `unmerged`: it was merged without some of the work;
                news = 1: there is feedback that is taken up as soon as no more comes, so `changes asked` is not his yet;
                look = 1: he has to look although the pull request is no draft any more;
                stack = the pull requests that are built on `pr` and belong to the same card, the lowest first. When `pr` is
                merged, the next one takes its place;
                drafts = 1: `dispatch adopt` put it in Deferred because all of these are drafts, and it leaves when one is
                ready; every move by the user removes this;
                closed_pr = the pull requests that a drop closed;
                watched = since when its pull requests are followed: what is older is no news, except on one its own workers
                opened (`branch` without `adopted`);
                seen = the number of the pull request and the time of the newest feedback there that the card took up;
                unpushed = look: it has fixes for feedback that are only in its worktree, and nothing is pushed before the user
                looked at them; `go`: he did, and finish() pushes them;
                feedback = N: the plan for this round of feedback is being made or waits for the user, and new feedback joins it.
                Its label is `feedback N`. Goes when he approves, or when a planner takes the card up;
                approved = what the approval of a plan removed or changed, as JSON: `dispatch undo` writes it back. `pieces` in
                it: the feedback that it closed without a fix. When a plan has nothing but such feedback, also one made with
                a planner, the card goes straight to In review and no agent starts; `to` is in_review then;
                undone = 1: an approval with fixes was taken back, so its workers may have left commits nobody looked at;
                from, to = the columns of the last move; back = the `from` of a deferred card that was dropped after;
                close_pr_at = when the pull request of a dropped card is closed;
                start_at = when the card starts, in seconds, until its first worker did; on one with the status mine or blocked
                when it turns red;
                dated = as JSON, that this time was the user's go: `to`, the column the card goes back to without it, `from`,
                the `from` it had there, and `approved` = 1 when it was approved before it was put off;
                repeat = how `start_at` repeats, as when.every() writes it: this card itself never starts, see make_round();
                on a copy: copy_of = the card that repeats, round_at = the `start_at` it was made for, making = 1 while it is
                not complete;
                auto = the steps the user allowed with `dispatch auto`, and the hosts: `approve merge deploy server laptop`.
                `approve` goes when it is used; whether it merges or deploys is only in go or finish, see ending()
In files in STATES are the usage limit of a profile, in its folder: `limit` = when it ends, in seconds; `logins` = the
accounts it had then, because a new one may end it earlier; and for all profiles `preworks` = the day of the last brief that
was begun and how many were on that day.
"""

import asyncio
import fcntl
import hashlib
import json
import os
import queue
import re
import select
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import syslog
import tempfile
import threading
import time
import traceback
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

import when

OWNER = "chea-vuthearith"
DEPLOY_REPO = f"{OWNER}/dotfiles"
FINISH = ("review", "merge", "deploy")
STEPS = ("approve", "merge", "deploy")  # of `dispatch auto`
HOSTS = ("server", "laptop", "desktop")
PROFILES = os.environ["DISPATCHER_PROFILES"].split()  # every omp profile, from ../ai/profiles.nix
PROFILE = os.environ.get("DISPATCHER_PROFILE")  # the service's own
STATES = Path(os.environ.get("DISPATCHER_STATE") or Path.home() / ".local/state/dispatcher")  # a folder per profile
DEPLOYS = STATES / "deploy"  # ID.env and ID.report of the unit dispatch-deploy@ID, see ../dispatcher.nix
DEPLOY_TIME = 4 * 3600
PAUSED = STATES / "paused"  # there while the user's pause lasts; its mtime says since when
WORKERS = STATES / "workers"  # how many the user lets run, for all services together
PREWORKED = STATES / "preworks"
MODEL = os.environ.get("DISPATCHER_MODEL")  # unset: the model in the agent definition
STRONG_MODEL = os.environ.get("DISPATCHER_STRONG_MODEL", "anthropic/claude-opus-5-6:high")
RUNTIME = Path(os.environ.get("DISPATCHER_RUNTIME") or f"/run/user/{os.getuid()}/dispatcher")
SERVER = os.environ.get("DISPATCHER_HOST", "server")
KEEP_WORKTREE = int(os.environ.get("DISPATCHER_KEEP_WORKTREE", "1800"))  # seconds a worker that waits keeps it from other tasks
UNIT = os.environ.get("DISPATCHER_UNIT", f"dispatcher-{PROFILE}.service")
KEEP_BOTH = "If both changes can't be kept, or one undoes something the user decided, ask the user and don't choose yourself."
NOT_NEEDED = ("closed", "todo", "dropped")  # a feature is finished without its tasks in these
LATER = ("planned", "deferred")  # a task in these waits until it is opened again
OF_ROUND = ("feedback", "unpushed", "review", "look", "reviewed", "unreviewed", "closed_pr")  # what undo brings back with a plan for feedback
PREPARED_IN = {"prepare": ("todo", "planning"), "prework": ("todo",)}  # a card is only studied in these, for each `job`
PREWORKS = 3  # briefs begun in a day, for all services together
HOLDS = ("running", "waiting", "paused")  # a worker in these has the worktree of its feature
WORKABLE = ("open", "in_progress", "blocked", "closed")  # `bd` lets nobody claim a task in another status
TEXTS = {"answer", "reply", "done", "branch", "base", "brief"}  # metadata that someone wrote or named freely
OF_WORKER = ("worker", "state", "since", "level", "nudged", "question", "said", "before", "make_room", "halted", "studies")  # metadata that goes with the worker
PLANNABLE = ("todo", "planning", "planned", "in_review")  # a planner may take up a card in these
SKIPPED = "Round skipped,"  # begins a note on a card that repeats; its copies do not get these
UNDO = 10  # seconds until the pull request of a dropped card is closed
POLL = 300  # seconds between two looks at GitHub
QUIET = 600  # seconds without news on a pull request before the feedback is taken up
LIMIT_MINUTES = 5  # a usage limit that ends sooner is sat out
LIMIT_POLL = 300  # seconds between two looks at the usage or the logins of a profile
BEAT = 15  # seconds between heartbeats; systemd restarts the session after WatchdogSec without one
# a command without variables, pipes, redirects or brackets, whose first word is a bare name or path
PLAIN_WORD = r"""(?:[\w./:=,@%+*?~-]|'[^'\n]*'|"[^"$`\\\n]*")+"""
PLAIN_COMMAND = re.compile(rf"[\w./~+-]+(?: +{PLAIN_WORD})*")
PLAIN_CHECK = re.compile(rf"\s*{PLAIN_COMMAND.pattern}(?: *&&\s*{PLAIN_COMMAND.pattern})*\s*")
# commands that change the shell for the ones after them
SHELL_STATE = {".", "alias", "builtin", "cd", "command", "declare", "enable", "eval", "exec", "exit", "export", "hash", "popd", "pushd", "read", "set", "shopt", "source", "trap", "typeset", "ulimit", "umask", "unalias", "unset"}
MOST_WORKERS = 10
MIN_FREE_MB = int(os.environ.get("DISPATCHER_MIN_FREE_MB", "2000"))  # nothing starts below it
MAX_SESSION_MB = int(os.environ.get("DISPATCHER_MAX_SESSION_MB", "1500")) // len(PROFILES)


class CommandError(Exception):
    out = ""  # what the command printed before it failed


def sh(*argv, cwd=None, timeout=300, stdin=None):
    try:
        child = subprocess.Popen(argv, cwd=cwd, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as error:  # the folder or the command is gone
        raise CommandError(f"{shlex.join(argv)}: {error}") from error
    until = time.monotonic() + timeout
    while True:
        try:
            out, err = child.communicate(stdin, timeout=min(BEAT, max(0, until - time.monotonic())))
            break
        except subprocess.TimeoutExpired as error:
            if threading.current_thread() is threading.main_thread():
                heartbeat()
            if time.monotonic() >= until:
                child.kill()
                child.communicate()
                raise CommandError(f"{shlex.join(argv)}: no end after {timeout} s") from error
    if child.returncode:
        error = CommandError(f"{shlex.join(argv)}: exit {child.returncode}\n{(err or out).strip()[-3000:]}")
        error.out = out
        raise error
    return out


def notify(state):
    if address := os.environ.get("NOTIFY_SOCKET"):
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as conn:
            conn.sendto(state, "\0" + address[1:] if address[0] == "@" else address)


def heartbeat():
    """Replaced by the service: only the loop itself may tell systemd that it is alive."""


def bd(name, *argv, stdin=None):
    return sh("bd", *([f"@{name}"] if name else []), *argv, stdin=stdin)


def bd_json(name, *argv):
    return json.loads(bd(name, *argv, "--json") or "null") or []


def fit(title, size=500):
    """Cuts a title to what `bd` accepts: it counts bytes, and a character has up to 4."""
    raw = title.encode()
    return title if len(raw) <= size else raw[: size - len("…".encode())].decode(errors="ignore") + "…"


def git(cwd, *argv):
    return sh("git", *argv, cwd=cwd).strip()


def lists(personal=False):
    """Every list with a repo; `personal`: also the user's own one, which no dispatcher works on."""
    rows = [line.split("\t") for line in bd(None, "lists").splitlines()]
    return {row[0]: {"source": row[1], "checkout": row[2], "profile": row[3] or "default"} for row in rows if personal or row[0] != "personal"}


def telegram(text):
    try:
        sh("telegram-send", stdin=text, timeout=60)
    except CommandError as error:
        log(f"telegram failed: {error}")


def log(text):
    syslog.syslog(text)  # printed text would go to the session's model


def meta(issue):
    return issue.get("metadata") or {}


def labels(issue):
    return issue.get("labels") or []


def blockers(issue):
    """What it depends on, also in other lists: `LIST-ID` or bd's `external:LIST:LIST-ID`."""
    return [d["depends_on_id"].rsplit(":", 1)[-1] for d in issue.get("dependencies") or [] if d["type"] == "blocks"]


def with_others(name, known):
    """`known`, the issues of one list, and the issues of other lists they depend on, with their cards: `bd` does not look there."""
    missing = {key for issue in known.values() for key in blockers(issue)} - known.keys()
    if not missing:
        return known
    names = lists(personal=True)
    found = dict(known)
    while missing:
        wanted = defaultdict(list)
        for key in missing:
            wanted[max((n for n in names if key.startswith(f"{n}-")), key=len, default=name)].append(key)
        wanted.pop(name, None)  # deleted, or of no list
        new = [i | {"list": n} for n, keys in wanted.items() for i in bd_json(n, "list", "--all", "--limit", "0", "--id", ",".join(keys))]
        found |= {i["id"]: i for i in new}
        missing = {i["parent"] for i in new if i.get("parent")} - found.keys()
    return found


def wanted_profile(epic, row):
    """The profile chosen for the epic, else its project's. A name that does not exist moves nothing."""
    names = (meta(epic).get("profile"), row["profile"], meta(epic).get("runs_on"))
    return next((name for name in names if name in PROFILES), "default")


def owner(epic, row):
    """The profile whose service has the epic now. One that is no longer configured has no service."""
    return meta(epic)["runs_on"] if meta(epic).get("runs_on") in PROFILES else wanted_profile(epic, row)


def list_folder(name):
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "beads/lists" / name


def settings_of(name):
    path = list_folder(name) / "settings.json"
    return json.loads(path.read_text()) if path.exists() else {}


def change_settings(name, **fields):
    """None removes one."""
    folder = list_folder(name)
    with (folder.parent / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        settings = {key: value for key, value in {**settings_of(name), **fields}.items() if value is not None}
        new = folder / "settings.json.new"
        new.write_text(json.dumps(settings, indent=2) + "\n")
        new.replace(folder / "settings.json")


def merges(name):
    """Whether the user's go on a card in review merges its pull request."""
    return settings_of(name).get("ending") == "merge"


def steps(name, row, issue, place):
    """What `dispatch auto` may be set to on a card in this column; each step includes the ones before it."""
    if name == "personal" or "merged" in meta(issue):
        return []
    found = ["approve"] if place in ("planning", "planned") else []
    if place in ("planning", "planned", "open", "in_progress"):
        if merges(name):
            found += ["merge", *(["deploy"] if row["source"] == DEPLOY_REPO else [])]
        elif granted := auto_of(issue):  # `dispatch go CARD merge` works in every repo
            found += [step for step in granted["steps"] if step != "approve"]
    return found


def ending(issue):
    """How the card ends: `go` while it is released, else `finish`, which its next release copies to `go`."""
    m = meta(issue)
    place = m.get("from") if issue["status"] == "deferred" else issue["status"]
    # a planner sets the status with `bd update`, so an old `go` may still be there
    go = None if place in ("todo", "planning", "planned", "in_review") else m.get("go")
    return go or m.get("finish") or "review"


def auto_of(issue):
    """The steps the card takes without the user, and the hosts of `deploy`."""
    words = meta(issue).get("auto", "").split()
    end = ending(issue)
    found = ["approve"] if "approve" in words else []
    found += {"merge": ["merge"], "deploy": ["merge", "deploy"]}.get(end, [])
    hosts = [word for word in words if word not in STEPS]
    if end == "deploy" and not hosts:
        hosts = [host for host in HOSTS if host != "desktop"]  # it is off on purpose, so only naming it allows waking it
    return {"steps": found, "hosts": hosts if end == "deploy" else []} if found else None


def may_approve_itself(issue):
    return "approve" in (auto_of(issue) or {"steps": []})["steps"]


def after_approval(issue):
    """`auto` without the step that works only once."""
    return " ".join(word for word in meta(issue).get("auto", "").split() if word != "approve") or None


def with_said(issue, text):
    """The comments its worker has not read yet, then the text."""
    return f"{meta(issue)['said']}\n\n{text}" if "said" in meta(issue) else text


def by_user(card_id, text):
    return f"The user wrote on the card {card_id}:\n{text}"


def on_github(row):
    return re.fullmatch(r"[^/]+/[^/]+", row["source"]) is not None


def worktree_of(issue, row):
    """The worktree the issue has, made again when somebody removed it; None when it never had one."""
    folder = meta(issue).get("worktree")
    if folder and not Path(folder).is_dir():
        if not row["checkout"]:
            raise CommandError(f"there is no checkout of {row['source']} on this machine")
        # the user may have made it in another place than wt would
        sh("env", f"WORKTRUNK_WORKTREE_PATH={folder}", "wt", "-C", row["checkout"], "switch", meta(issue)["branch"], "--no-cd", "--yes")
    return folder


def save_work(folder, title):
    if git(folder, "status", "--porcelain"):
        git(folder, "add", "-A")
        git(folder, "commit", "--no-verify", "-m", f"wip: {title}")


def pair_lock(card_id):
    lock = Lock(f"pair/{card_id}")
    lock.path.parent.mkdir(parents=True, exist_ok=True)
    return lock


def move_lock(card_id):
    lock = Lock(f"moving/{card_id}")
    lock.path.parent.mkdir(parents=True, exist_ok=True)
    return lock


@contextmanager
def moving(card_id):
    """From reading a card to writing its move: the loop does not bring it up to date with GitHub meanwhile."""
    lock = move_lock(card_id)
    lock.take(wait=True)
    try:
        yield
    finally:
        lock.free()


def pair_session(issue):
    """The omp session the user has or had on the card, if it was saved."""
    folder = pair_sessions(issue["id"], meta(issue)["since"])
    return max(folder.glob("*.jsonl"), key=lambda path: path.stat().st_mtime, default=None)


def pair_sessions(card_id, since):
    return STATES / "pair" / f"{card_id}-{since}"


def paused():
    """`paused since TIME`, or None."""
    try:
        return f"paused since {day_and_time(PAUSED.stat().st_mtime)}"
    except FileNotFoundError:
        return None


def day_and_time(seconds):
    when = datetime.fromtimestamp(seconds)
    return f"{when.day} {when:%B %H:%M}"


def limited(profile):
    """When the usage limit of the profile ends, or None when it can work."""
    try:
        until = int((STATES / profile / "limit").read_text())
    except (OSError, ValueError):
        return None
    return until if until > time.time() else None


def limit_text(profile):
    if until := limited(profile):
        return f"the limit of the profile {profile}, until {day_and_time(until)}"
    return None


def limits():
    """A line for each profile that is at its limit."""
    return [{"profile": p, "text": f"{p} is at its limit until {day_and_time(until)}"} for p in PROFILES if (until := limited(p))]


def set_limit(profile, until):
    """None ends it."""
    path = STATES / profile / "limit"
    if until is None:
        path.unlink(missing_ok=True)
    else:
        write_whole(path, str(until))
    (RUNTIME / "changed").touch()


def write_whole(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    written = path.with_suffix(f".{os.getpid()}")
    written.write_text(text)
    written.replace(path)


def usage(profile):
    """What Anthropic says now about the use of every account of the profile."""
    sh("omp", "--profile", profile, "usage", "invalidate", "--provider", "anthropic", timeout=60)
    return json.loads(sh("omp", "--profile", profile, "usage", "-j", timeout=60))


def logins(profile):
    """The accounts saved on this machine; asks nobody."""
    return sh("omp", "--profile", profile, "usage", "accounts", timeout=60)


def limit_until(report):
    """When the profile can work again: as soon as one of its accounts can. None when it can now or that is not known."""
    accounts = []
    for account in report["reports"]:
        if account["provider"] != "anthropic":
            continue
        ends = [limit.get("window", {}).get("resetsAt") for limit in account["limits"] if limit.get("status") == "exhausted" and limit["scope"].get("shared")]
        if None in ends:
            return None
        accounts.append(max(ends, default=0))
    until = -(-min(accounts, default=0) // 1000)
    return until if until > time.time() else None


def transcript_of(worker):
    """Of a worker of any service."""
    return next(STATES.glob(f"*/sessions/*/{worker}.jsonl"), None)


def last_lines(transcript):
    """The whole lines at its end."""
    with transcript.open("rb") as file:
        file.seek(max(0, file.seek(0, os.SEEK_END) - 256 * 1024))
        return file.read().split(b"\n")[1:-1]


def refused(transcript):
    """Whether the worker sits at a usage limit: omp keeps it in its turn and tries again, so no event tells it."""
    if transcript is None:
        return False
    for line in reversed(last_lines(transcript)):
        if b'"message"' in line and (entry := json.loads(line)).get("type") == "message":
            message = entry["message"]
            return message.get("role") == "assistant" and message.get("stopReason") == "error" and message.get("errorStatus") == 429
    return False


def processes_of(worker):
    """omp names the transcript of the agent in the environment of all it starts; those of a worker's own subagents are in
    a folder with its name."""
    mark = re.compile(rb"(?:^|\0)PI_SESSION_FILE=[^\0]*/" + re.escape(worker.encode()) + rb"(?:\.jsonl|/[^\0]*)(?:\0|$)")
    for path in Path("/proc").glob("[0-9]*/environ"):
        try:
            if mark.search(path.read_bytes()):
                yield int(path.parent.name)
        except OSError:  # of another user, or gone
            pass


def stop_processes(worker):
    """Also what it left in the background, such as a test server."""
    for sign, seconds in ((signal.SIGTERM, 3), (signal.SIGKILL, 1)):
        until = time.monotonic() + seconds
        told = set()
        while found := set(processes_of(worker)):
            for pid in found - told:
                try:
                    os.kill(pid, sign)
                except OSError:
                    pass
            told |= found
            if time.monotonic() > until:
                break
            time.sleep(0.1)
        else:
            return
    log(f"{worker}: processes that did not stop: {sorted(found)}")


def max_workers():
    try:
        number = int(WORKERS.read_text())
    except (OSError, ValueError):
        return 3
    return number if 1 <= number <= MOST_WORKERS else 3


def held_back():
    """What work waits for now: `memory`, `place` or None. More workers do not help against `memory`."""
    found = {start["for"] for profile in PROFILES if (start := waiting_start(profile))}
    return next((why for why in ("memory", "place") if why in found), None)


def waiting_start(profile):
    """What the profile's dispatcher wrote in wait_for_place()."""
    lock = Lock(f"{profile}/waiting")
    if lock.held() and (text := lock.path.read_text()):
        return json.loads(text)
    return None


def running():
    """The issues with a running worker, of all services."""
    for name, row in lists().items():
        for issue in bd_json(name, "list", "--all", "--limit", "0", "--metadata-field", "state=running"):
            yield issue | {"list": name, "repo": row}


def pull_requests(issue, row):
    """All that GitHub has for the card, the newest first, also those of other people."""
    m = meta(issue)
    fields = ("-R", row["source"], "--json", "number,state,isDraft,author,headRefOid,baseRefName")
    if not on_github(row):
        return []
    if "branch" in m:
        return json.loads(sh("gh", "pr", "list", "--head", m["branch"], "--state", "all", *fields))
    if "pr" in m:
        return [json.loads(sh("gh", "pr", "view", str(m["pr"]), *fields))]
    return []


def own(found):
    """The open or merged one of these pull requests, if it is the user's."""
    return next((pr for pr in found if pr["author"]["login"] == OWNER and pr["state"] != "CLOSED"), None)


def own_pull_request(issue, row):
    return own(pull_requests(issue, row))


def stack_of(issue):
    """The numbers of the pull requests that come after its own."""
    return str(meta(issue).get("stack", "")).split()


def closed_by_drop(issue):
    return str(meta(issue).get("closed_pr", "")).split()


def closed_pull_request(issue, found):
    """The pull request of the card when it is closed without a merge. An older one of the branch may be merged."""
    pr = own(found)
    if pr and pr["state"] == "OPEN":
        return None
    closed = [other for other in found if other["state"] == "CLOSED"]
    named = [other for other in closed if str(other["number"]) == str(meta(issue).get("pr"))]
    return next(iter(named or ([] if pr else closed)), None)


def holds(pr, folder, base):
    """Whether the merged pull request or the base branch has everything of the branch. No when it cannot be told."""
    # GitHub may have updated the branch before the merge and deleted it after; this ref stays
    git(folder, "fetch", "--quiet", "origin", f"refs/pull/{pr['number']}/head")
    head = pr["headRefOid"]
    if not git(folder, "rev-list", "--max-count=1", f"{head}..HEAD"):
        return True
    git(folder, "fetch", "--quiet", "origin", base)
    without = f"origin/{base}"
    if git(folder, "rev-parse", "HEAD^{tree}") == git(folder, "rev-parse", f"{without}^{{tree}}"):
        return True
    # A merge of the branch into the base would hide a commit that undoes a part of the pull request. So the two are
    # compared directly, each brought up to the base of the other, and to a base without the pull request's own commits.
    for line in git(folder, "rev-list", "--first-parent", "--merges", "--parents", f"{head}..{without}").splitlines():
        _, before, *others = line.split()
        if head in others:
            without = before
    head_base, branch_base = git(folder, "merge-base", head, without), git(folder, "merge-base", "HEAD", without)
    if head_base == head:  # its commits came into the base another way
        return False
    try:
        return git(folder, "merge-tree", "--write-tree", head, branch_base) == git(folder, "merge-tree", "--write-tree", "HEAD", head_base)
    except CommandError:  # a conflict
        return False


def has_commit(folder, branch, commit):
    return not git(folder, "rev-list", "--max-count=1", f"{branch}..{commit}")


def waits_to_merge(epic):
    """It may not be merged before the card it is built on. Fixes for feedback go to the user before that."""
    return "below" in meta(epic) and meta(epic)["go"] != "review" and "unpushed" not in meta(epic)


def stays_local(epic):
    """Nothing of it may be pushed before the user looked at it."""
    return meta(epic).get("unpushed") == "look"


def reply_command(issue_id):
    """How a worker writes the reply to a piece of feedback."""
    return f"""bd update {issue_id} --metadata "$(cat <<'EOF'
{{"reply": "<text>"}}
EOF
)\""""


def has_reply(piece):
    """A fix whose reply is not posted and waits for the user's go on the fix."""
    m = meta(piece)
    return "feedback" in labels(piece) and piece["status"] == "closed" and "reply" in m and not {"post", "posted"} & m.keys()


def approval(issue):
    """What `approved` has: the metadata that an undo writes back, and `pieces`."""
    found = meta(issue).get("approved", {})
    return json.loads(found) if isinstance(found, str) else dict(found)


def unsettled(children):
    """Whether the user took back replies of which the loop does not know yet if they are on GitHub."""
    return any("post" in meta(c) and c["status"] != "closed" for c in children)


def released(epic):
    return epic["issue_type"] == "epic" and epic["status"] in ("open", "in_progress") and "go" in meta(epic)


def starts_later(card):
    """When a released card starts, while that time is not there yet; of one that repeats always its next round."""
    at = float(meta(card).get("start_at", 0))
    return at if released(card) and ("repeat" in meta(card) or at > time.time()) else None


def hidden_until(issue):
    """The date set with `bd update --defer`, while it is not there yet: `bd ready` leaves the issue out."""
    if issue["status"] != "open" or not issue.get("defer_until"):
        return None
    at = datetime.fromisoformat(issue["defer_until"]).timestamp()
    return at if at > time.time() else None


def may_work(epic):
    return released(epic) and not starts_later(epic)


def role_of(issue):
    """The agent that works on it."""
    if "job" in meta(issue):
        return "preparer"
    return "feature-reviewer" if issue["issue_type"] == "epic" else "worker"


def to_prepare(card):
    return card["status"] in PREPARED_IN.get(meta(card).get("job"), ())


def is_prework(issue):
    return meta(issue).get("job") == "prework"


def text_key(card):
    """Changes with the title or the description. The letter keeps `bd` from making a number of it."""
    text = f"{card['title']}\n{card.get('description') or ''}"
    return f"t{hashlib.sha256(text.encode()).hexdigest()[:16]}"


def preworks_today():
    try:
        day, count = PREWORKED.read_text().split()
    except OSError:
        return 0
    return int(count) if day == f"{datetime.now():%Y-%m-%d}" else 0


def to_build(child):
    """Whether an approval makes a task of it. Feedback that gets only a reply, or that he left out, is closed instead."""
    m = meta(child)
    return "feedback" not in labels(child) or child["status"] != "planned" or ("skip" not in m and m.get("verdict") not in ("disagree", "question"))


def nothing_to_build(epic, children):
    """Whether approving the plan starts no agent, as it is for feedback without a fix. A step of the user may still be open."""
    if any(to_build(c) and c["status"] != "mine" for c in children):
        return False
    return not children or in_round(epic) or "undone" in meta(epic) or any("feedback" in labels(c) for c in children)


def plan_approved(card):
    """Whether the user approved its plan, also when he put the card away since."""
    place = meta(card).get("from") if card["status"] in ("deferred", "dropped") else card["status"]
    return place in ("open", "in_progress", "blocked", "in_review", "closed")


def in_round(card):
    """The plan for feedback is being made or waits for the user."""
    return "feedback" in meta(card) and card["status"] in ("planning", "planned")


def unchecked(epic):
    """It was released, and its worktree may still have what the user did there since."""
    return meta(epic).get("round") in ("new", "again")


def finished(children):
    """Nothing is left to do."""
    return bool(children) and all(c["status"] in NOT_NEEDED and "worker" not in meta(c) for c in children)


def commands_of(check):
    """The commands of a check that is only plain commands joined with &&. Any other check stays whole."""
    if not PLAIN_CHECK.fullmatch(check):
        return [check]
    commands = PLAIN_COMMAND.findall(check)
    return [check] if any(command.split()[0] in SHELL_STATE for command in commands) else commands


def taken_back(issue):
    """The user gave the task another status than its worker would."""
    return issue["issue_type"] != "epic" and issue["status"] not in WORKABLE


def can_go_on(task, known):
    """For a task with a worker that is not running. A paused one is woken also when it is blocked: it has a question to answer."""
    from cards import unfinished  # it imports this module

    if taken_back(task):
        return False
    return meta(task)["state"] == "paused" or task["status"] != "blocked" or bool(blockers(task) and not unfinished(task, known))


# ---------------------------------------------------------------- commands


def ask(profile, request, timeout):
    """What the profile's dispatcher answers: `ok` or an error."""
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(timeout)
        conn.connect(str(RUNTIME / profile / "ring"))
        conn.sendall(json.dumps(request).encode() + b"\n")
        with conn.makefile() as answer:
            return answer.read()


def ring(profile, timeout):
    """True when the profile's dispatcher answered: it has seen the ring and reads all lists after it."""
    try:
        return ask(profile, {"do": "ring"}, timeout) == "ok"
    except OSError:
        return False


def ring_command():
    if os.uname().nodename != SERVER:
        return subprocess.run(["ssh", "-T", SERVER, "dispatch", "ring"]).returncode
    (RUNTIME / "changed").touch()
    silent = [profile for profile in PROFILES if not ring(profile, 30)]
    for profile in silent:
        ring_later(profile)
    return 1 if silent else 0


def ring_later(profile):
    pending = RUNTIME / profile / "pending"
    pending.parent.mkdir(parents=True, exist_ok=True)
    pending.touch()
    print(f"dispatch: the dispatcher of the profile {profile} does not answer; it is rung until it does (systemctl --user status dispatcher-{profile})", file=sys.stderr)


def pause_command():
    STATES.mkdir(parents=True, exist_ok=True)
    PAUSED.open("a").close()  # keeps the time of a pause that is on already
    (RUNTIME / "changed").touch()
    with ThreadPoolExecutor(len(PROFILES)) as pool:
        failed = [profile for profile, good in zip(PROFILES, pool.map(pause_profile, PROFILES), strict=True) if not good]
    print(f"{paused()}; go on with: dispatch resume")
    if Lock("merging").held():
        print("A merge or deploy is running and is finished first")
    return 1 if failed else 0


def pause_profile(profile):
    """Whether none of its workers runs any more and their work is saved."""
    try:
        answered = ask(profile, {"do": "pause"}, 60)
    except (FileNotFoundError, ConnectionRefusedError):
        print(f"dispatch: the dispatcher of the profile {profile} is stopped, and its workers with it; it saves their work when it is back", file=sys.stderr)
        return True
    except OSError:
        ring_later(profile)
        return False
    if answered != "ok":
        print(f"dispatch: the dispatcher of the profile {profile} tries again: {answered or 'it stopped'}", file=sys.stderr)
    return answered == "ok"


def resume_command(profile=None):
    if profile:
        if not limited(known_profile(profile)):
            sys.exit(f"dispatch: the profile {profile} is not at its limit")
        set_limit(profile, None)
        print(f"{profile} goes on")
        tell_paused()
        return ring_command()
    if not paused():
        sys.exit("dispatch: nothing is paused")
    PAUSED.unlink(missing_ok=True)
    print("resumed")
    return ring_command()


def workers_command(number):
    if number is None:
        waits = {"place": ", work waits for a free place", "memory": ", work waits for memory", None: ""}[held_back()]
        print(f"{sum(1 for _ in running())} of {max_workers()} workers run{waits}")
        return 0
    if number == "0":
        sys.exit("dispatch: at least 1 worker; to stop all work use dispatch pause")
    if number not in map(str, range(1, MOST_WORKERS + 1)):
        sys.exit(f"dispatch: the number of workers is 1 to {MOST_WORKERS}, not {number}")
    before = max_workers()
    write_whole(WORKERS, number)
    print(f"at most {number} worker{'' if number == '1' else 's'}")
    tell_paused()
    return ring_command() if int(number) > before else 0


def tell_paused():
    if since := paused():
        print(f"{since}: it starts after dispatch resume")


def ring_until_answered(profile):
    # Removed first: a change during the ringing leaves a new file, and systemd starts this again.
    (RUNTIME / profile / "pending").unlink(missing_ok=True)
    waits = [1, 5, 15, 60]
    begin = time.monotonic()
    told = False
    while not ring(profile, 30):
        if not told and time.monotonic() - begin >= 600:
            telegram(f"🔴 The dispatcher of the omp profile {profile} has not answered for 10 minutes, so its projects get no new work. It is still being rung.\n\nLog: journalctl --user -u dispatcher-{profile} -e")
            told = True
        time.sleep(waits.pop(0) if waits else 60)
    return 0


def known_profile(name):
    if name not in PROFILES:
        sys.exit(f"dispatch: there is no omp profile {name}, only {', '.join(PROFILES)}")
    return name


def find_epic(epic_id):
    name = find_list(epic_id)
    epic = bd_json(name, "show", epic_id)[0]
    if epic["issue_type"] != "epic":
        sys.exit(f"dispatch: {epic_id} is not an epic" + (f", its epic is {epic['parent']}" if epic.get("parent") else ""))
    return name, epic


def profile_command(args):
    if os.uname().nodename != SERVER:
        code = subprocess.run(["ssh", "-T", SERVER, shlex.join(["dispatch", "profile", *args])]).returncode
        return code or subprocess.run(["omp-profile", "--refresh"]).returncode
    match args:
        case []:
            for name, row in lists().items():
                print(f"{name}  {row['profile']}")
            return 0
        case [target, *change]:
            change = change[0] if change else None
            return project_profile(target, change) if target in lists() else epic_profile(target, change)


def project_profile(name, change):
    if change:
        change_settings(name, profile=None if change == "--clear" else known_profile(change))
    print(f"{name}  {lists()[name]['profile']}")
    return ring_command() if change else 0


def epic_profile(epic_id, change):
    name, epic = find_epic(epic_id)
    if change == "--clear":
        bd(name, "update", epic_id, "--unset-metadata", "profile")
        meta(epic).pop("profile", None)
    elif change:
        bd(name, "update", epic_id, "--set-metadata", f"profile={known_profile(change)}")
        epic["metadata"] = meta(epic) | {"profile": change}
    print(f"{epic_id}  {profile_of(epic, lists()[name])}")
    return ring_command() if change else 0


def profile_of(epic, row):
    chosen = meta(epic).get("profile")
    wanted = wanted_profile(epic, row)
    text = f"profile {wanted} ({'its own' if chosen == wanted else 'of the project'})"
    if chosen not in (None, wanted):
        text += f"; its own, {chosen}, does not exist"
    if released(epic) and owner(epic, row) != wanted:
        text += f"; still on {owner(epic, row)} until its workers stop"
    return text


def go(epic_id, finish, note=None, yes=False, asked=None, start=None):
    """`note`: the user's permission, when he moved the card to Open. `asked`: the question he said yes to. `start`: the
    metadata of a card that starts later, see start_later()."""
    if finish is None and note is None:
        found = find_card(epic_id, up=True)
        if asked is not None:
            still_asks(found, asked)
        if found.card["id"] == epic_id and found.card["column"] == "in_review" and not new_tasks(found.children):
            return approve(found, yes)
    name, epic = find_epic(epic_id)
    known_profile(meta(epic).get("profile") or lists()[name]["profile"])
    if epic["status"] in ("deferred", "dropped", "blocked") and not start:
        sys.exit(f"dispatch: {epic_id} is {epic['status']}; bring it back first with dispatch move")
    if in_round(epic) and epic["status"] == "planning":
        sys.exit(f"dispatch: the feedback on {epic_id} is still being studied; approve the plan when the card is in Planned")
    children = to_release(name, epic_id)
    # after an undo the commits of its workers may be all that is left
    if not children and not in_round(epic) and "undone" not in meta(epic):
        sys.exit(f"dispatch: {epic_id} has no tasks to release")
    if start and nothing_to_build(epic, children):
        sys.exit(f"dispatch: {epic_id} has only replies to post and nothing to start; approve it without a time")
    # until the loop stopped it, a worker of what is closed now would go on
    if any(meta(i).get("state") == "running" for i in (epic, *children)) and (nothing_to_build(epic, children) or any("skip" in meta(c) for c in children)):
        sys.exit(f"dispatch: an agent of {epic_id} is still being stopped; approve the plan again in a moment")
    if unsettled(children):
        sys.exit(f"dispatch: the replies of {epic_id} are still being taken back; approve the plan again in a moment")
    auto = None if finish else after_approval(epic)
    finish = finish or meta(epic).get("finish") or "review"
    if finish not in FINISH:
        sys.exit(f"dispatch: finish is one of {', '.join(FINISH)}, not {finish}")
    row = lists()[name]
    source = row["source"]
    if finish == "deploy" and source != DEPLOY_REPO:
        sys.exit(f"dispatch: only {DEPLOY_REPO} can be deployed, not {source}")
    started = release(name, row, epic, children, finish, auto, note, start)
    if start:
        print(f"{epic_id} {in_words(start)}: {started} tasks, then {finish}")
    elif started is None:
        print(f"{epic_id} is back in In review: there is nothing to fix, and the approved replies are posted")
    else:
        print(f"{epic_id} released: {started} tasks, then {finish}")
    tell_paused()
    return ring_command()


def new_tasks(children):
    """The tasks that the user's go on a card in review starts; without any it ends the card."""
    return [c for c in children if c["status"] in ("open", "planned", "in_progress")]


def still_asks(found, asked):
    if (now := found.card["go"]) != asked:
        sys.exit(f"dispatch: {found.card['id']} changed after the question, so nothing is done. " + (f"Now it is: {now}" if now else "It is not in In review any more"))


def to_release(name, epic_id):
    return [c for c in bd_json(name, "list", "--parent", epic_id, "--all", "--limit", "0") if c["status"] not in (*NOT_NEEDED, "deferred")]


def close_approved(name, piece, fields=None):
    """Closes feedback without a fix, after writing `fields` on it; post_replies() posts its answer."""
    import github  # it imports this module

    fields = fields or {}
    m = {key: value for key, value in (meta(piece) | fields).items() if value is not None}
    said = {"reply": m["answer"], "post": github.beginning()} if "skip" not in m and "reply_to" in m else {}
    free = ["--assignee", ""] if "worker" in m else []
    save(name, piece["id"], fields | said | {key: None for key in OF_WORKER if key in m}, "--status", "closed", *free)


def release(name, row, epic, children, finish, auto, note, start=None):
    """`auto`: the steps that are left. `start`: as for go(). Returns how many tasks may start; None when there is only feedback with nothing to
    fix and the card is back in In review."""
    work, pieces = [], []
    for child in children:
        if to_build(child):
            work.append(child)
            continue
        pieces.append(child["id"])
        close_approved(name, child)
    notes = ["--append-notes", note] if note else []
    left = local_head(epic, row) if "undone" in meta(epic) else None
    with_feedback = in_round(epic) or any("feedback" in labels(c) for c in children)  # a planner ends the round, but its pieces stay
    before = {key: meta(epic)[key] for key in OF_ROUND if key in meta(epic)} if with_feedback else {}
    if nothing_to_build(epic, children):
        before |= {key: meta(epic)[key] for key in ("undone", "round") if key in meta(epic)}
        fields = dict.fromkeys(("feedback", "back", "undone", "round", *OF_WORKER))
        fields |= {"auto": auto, "from": "planned", "to": "in_review", "approved": json.dumps(before | {"pieces": pieces})}
        if left:
            fields |= {"unpushed": "look", "review": None}
            if left != meta(epic).get("reviewed"):
                fields["unreviewed"] = 1
        bd(name, "update", epic["id"], "--status", "in_review", *notes, *metadata(epic, fields))
        return None
    planned = [c["id"] for c in work if c["status"] == "planned"]
    if planned:
        bd(name, "update", *planned, "--status", "open")
    fields = dict.fromkeys(("reviewed", "unreviewed", "merged", "deploy", "fixes", "review", "look", "from", "to", "back", "closed_pr", "feedback", "approved", "undone", "start_at", "dated", "repeat"))
    fields |= {"finish": finish, "go": finish, "runs_on": owner(epic, row), "auto": auto}
    if with_feedback:
        before["undone"] = 1
        fields["approved"] = json.dumps(before | {"pieces": pieces})
    if left or "unpushed" in meta(epic) or any("feedback" in labels(c) for c in work):
        fields["unpushed"] = "look"
    # a worker that still holds the worktree goes on in the same round
    if "adopted" in meta(epic) and not released(epic) and all(meta(i).get("state") not in HOLDS or role_of(i) == "preparer" for i in (epic, *children)):
        # fixes that wait for his look are commits that GitHub does not have, and so far nobody else's
        local = "unpushed" in meta(epic) and "round" not in meta(epic)
        fields["round"] = "again" if local or meta(epic).get("round") in ("on", "again") else "new"
    if note:
        fields |= {"from": "planned", "to": "open"}
    fields |= start or {}
    bd(name, "update", epic["id"], "--status", "open", *notes, *metadata(epic, fields))
    return len(work)


def local_head(epic, row):
    """The last commit of its branch when that has commits GitHub does not have."""
    ours = f"refs/heads/{meta(epic).get('branch')}"
    if not git(row["checkout"], "for-each-ref", ours) or not git(row["checkout"], "log", "--oneline", ours, "--not", "--remotes=origin"):
        return None
    return git(row["checkout"], "rev-parse", ours)


def metadata(issue, fields):
    """The arguments that write the fields; None removes one."""
    args = []
    for key, value in fields.items():
        if value is not None:
            args += ["--set-metadata", f"{key}={value}"]
        elif key in meta(issue):
            args += ["--unset-metadata", key]
    return args


def save(name, issue_id, fields, *argv):
    """Updates the issue; None removes a field. `--set-metadata` makes the number 1.2 of the text 1.20, so with one of TEXTS the
    fields go in as JSON. `bd` takes that in no command that also removes, so the removal follows."""
    kept = {key: value for key, value in fields.items() if value is not None}
    gone = [arg for key, value in fields.items() if value is None for arg in ("--unset-metadata", key)]
    if TEXTS & kept.keys():
        bd(name, "update", issue_id, *argv, "--metadata", json.dumps(kept))
        if gone:
            bd(name, "update", issue_id, *gone)
    else:
        bd(name, "update", issue_id, *argv, *(arg for key, value in kept.items() for arg in ("--set-metadata", f"{key}={value}")), *gone)


class Found(NamedTuple):
    name: str
    row: dict
    card: dict  # as the board shows it
    issue: dict
    children: list
    known: dict  # every issue of the list


def find_card(card_id, up=False):
    """The card; `up`: also by the id of one of its tasks."""
    import cards  # it imports this module

    name = find_list(card_id, personal=True)
    row = lists(personal=True)[name]
    known = with_others(name, {issue["id"]: issue for issue in cards.read_issues(name)})
    if card_id not in known:
        sys.exit(f"dispatch: there is no {card_id}")
    home = cards.top(known[card_id], known)
    if home != card_id and not up:
        sys.exit(f"dispatch: {card_id} is a part of the card {home}; name that")
    children = [i for key, i in known.items() if key != home and cards.top(i, known) == home]
    return Found(name, row, cards.card(name, row, known[home], children, known)[1], known[home], children, known)


def machines(words):
    hosts = list(HOSTS) if words == ["all"] else list(dict.fromkeys(words))
    if not hosts or set(hosts) - set(HOSTS):
        sys.exit(f"dispatch: deploy needs the names of machines: {', '.join(HOSTS)}, or all")
    return hosts


def ship(card_id, words):
    from cards import NAMES  # it imports this module

    hosts = machines([word for word in words if word != "--yes"])
    found = find_card(card_id)
    source = found.row["source"]
    if source != DEPLOY_REPO:
        sys.exit(f"dispatch: only {DEPLOY_REPO} can be deployed, not {source}")
    if not merges(found.name):
        sys.exit(f"dispatch: {source} is set to end without a merge, so its cards are not deployed")
    if found.card["column"] != "in_review":
        sys.exit(f"dispatch: {card_id} is in {NAMES[found.card['column']]}; only a card in In review can be merged and deployed")
    return approve(found, "--yes" in words, hosts)


def approve(found, yes, hosts=()):
    """The user looked at a card in review and it is good. `hosts`: the machines that get it after the merge."""
    name, row, _, epic, children, _ = found
    key = epic["id"]
    if any("worker" in meta(i) for i in (epic, *children)):
        sys.exit(f"dispatch: an agent is still working on {key}; wait until it is done")
    if unfinished := [f"{c['title']} ({c['status']})" for c in children if c["status"] not in NOT_NEEDED]:
        sys.exit(f"dispatch: {key} is not finished: {', '.join(unfinished)}")
    found_prs = pull_requests(epic, row)
    closed = closed_pull_request(epic, found_prs)
    if "unpushed" in meta(epic):
        if closed:
            sys.exit(f"dispatch: #{closed['number']} is closed on GitHub; open it again there before the fixes go to it")
        return push_fixes(found, yes, hosts)
    pr = closed or own(found_prs)
    merge = merges(name)
    other_way = f"If GitHub does not allow that, plan a change with dispatch plan {key} (Space o on the board): the card then gets a new pull request." if "branch" in meta(epic) and "adopted" not in meta(epic) else ""
    # only what a drop closed; somebody who closed it by hand meant it
    if closed and (closed["author"]["login"] != OWNER or str(closed["number"]) not in closed_by_drop(epic)):
        sys.exit(f"dispatch: the pull request of {key}, #{closed['number']}, is closed, so nothing is done. Open it again on GitHub and approve the card again. {other_way}")
    if pr is None or (pr["state"] == "MERGED" and not merge):
        sys.exit(f"dispatch: {key} has no open pull request of yours; when nothing is left to do, close it with: bd @{name} close {key}")
    epic["metadata"] = meta(epic) | {"pr": pr["number"]}
    if merge:
        m = meta(epic)
        if epic["issue_type"] != "epic" or not children or "branch" not in m or "base" not in m:
            sys.exit(f"dispatch: {key} was not built by the dispatcher, so it cannot merge #{pr['number']}; merge it on GitHub")
        folder = m.get("worktree")
        there = folder and Path(folder).is_dir()
        if there and git(folder, "status", "--porcelain"):
            sys.exit(f"dispatch: {folder} has changes that are not committed, so they would not be merged")
        head = git(folder, "rev-parse", "HEAD") if there else git(row["checkout"], "rev-parse", m["branch"])
    if not yes:
        again = "with --yes" if hosts else f"as: dispatch go {key} --yes {shlex.quote(found.card['go'])}"
        confirm(go_question(name, epic, hosts), again)
        still_asks(find_card(key), found.card["go"])
    if closed:
        try:
            sh("gh", "pr", "reopen", str(pr["number"]), "-R", row["source"])
        except CommandError as error:
            sys.exit(f"dispatch: the pull request of {key}, #{pr['number']}, is closed and could not be opened again, so nothing is done. Open it again on GitHub and approve the card again. {other_way}\n{error}")
    still_closed = [number for number in closed_by_drop(epic) if number in stack_of(epic)]
    fields = dict.fromkeys(("from", "to", "back", "unreviewed", "look")) | {"pr": pr["number"], "closed_pr": " ".join(still_closed) or None}
    if not merge:
        if pr["isDraft"]:
            sh("gh", "pr", "ready", str(pr["number"]), "-R", row["source"])
        bd(name, "update", key, *metadata(epic, fields | {"review": "coworker review"}))
        print(f"{key}: #{pr['number']} is out of draft and waits for coworker review")
        return ring_command()
    # The loop merges it like a released feature; `reviewed` tells it that this commit needs no agent review.
    fields |= dict.fromkeys(("merged", "deploy", "fixes", "review")) | {"go": "merge", "reviewed": head, "runs_on": owner(epic, row)}
    if "adopted" in m:
        fields["round"] = "on"
    if hosts:
        fields |= {"go": "deploy", "auto": " ".join(["merge", "deploy", *hosts])}
    bd(name, "update", key, "--status", "open", *metadata(epic, fields))
    print(f"{key}: #{pr['number']} " + (f"is merged after {meta(epic)['below']}" if "below" in meta(epic) else "is being merged") + (f", then main is deployed to {', '.join(hosts)}" if hosts else ""))
    tell_paused()
    return ring_command()


def push_fixes(found, yes, hosts):
    """The user looked at the fixes for feedback. The loop pushes them and posts their replies."""
    name, row, card, epic, *_ = found
    key = epic["id"]
    if hosts:
        sys.exit(f"dispatch: {key} has fixes that are not pushed; approve them first with dispatch go {key}")
    folder = worktree_of(epic, row)
    if git(folder, "status", "--porcelain"):
        sys.exit(f"dispatch: {folder} has changes that are not committed, so they would not be pushed")
    head = git(folder, "rev-parse", "HEAD")
    if not yes:
        confirm(card["go"], f"as: dispatch go {key} --yes {shlex.quote(card['go'])}")
        still_asks(find_card(key), card["go"])
    fields = dict.fromkeys(("from", "to", "back", "unreviewed", "look", "review", "merged", "deploy", "fixes"))
    fields |= {"unpushed": "go", "go": "review", "reviewed": head, "runs_on": owner(epic, row)}
    if "adopted" in meta(epic):
        fields["round"] = "on"
    bd(name, "update", key, "--status", "open", *metadata(epic, fields))
    print(f"{key}: the fixes are being pushed, then their replies are posted")
    tell_paused()
    return ring_command()


def go_question(name, issue, hosts=()):
    """What the user is asked before his go on a card in review."""
    m = meta(issue)
    pr = f"#{m['pr']}" if "pr" in m else "its pull request"
    if "unpushed" in m:
        return f"Push the fixes for {pr} and post the replies to them? It is not merged."
    if merges(name):
        base = m.get("base", "the main branch")
        wake = " The desktop is woken if it is off." if "desktop" in hosts else ""
        if "below" in m:
            deploy = f", deploy it to {', '.join(hosts)}" if hosts else ""
            return f"Merge {pr} as soon as {m['below']}, which it is built on, is merged{deploy} and close the card?{wake}"
        if hosts:
            return f"Merge {pr} into {base}, deploy it to {', '.join(hosts)} and close the card?{wake}"
        return f"Merge {pr} into {base} and close the card?"
    return f"Take {pr} out of draft for coworker review? It is not merged."


def start_question(issue, tasks):
    """The same for a card that got new tasks."""
    many = "1 new task" if len(tasks) == 1 else f"{len(tasks)} new tasks"
    after = {
        "review": "Then the card comes back to In review.",
        "merge": "After them the feature is merged without asking you again.",
        "deploy": "After them the feature is merged and deployed without asking you again.",
    }["review" if "unpushed" in meta(issue) else ending(issue)]
    return f"Start {many}: {', '.join(t['title'] for t in tasks)}? {after}"


def confirm(question, again):
    if not sys.stdin.isatty():
        sys.exit(f"dispatch: {question} If yes, run this again {again}")
    if input(f"{question} [y/N] ").strip().lower() not in ("y", "yes"):
        sys.exit("dispatch: nothing done")


def move(card_id, to, words):
    import cards  # it imports this module

    if to not in cards.COLUMNS:
        sys.exit(f"dispatch: there is no column {to}, only {', '.join(cards.COLUMNS)}")
    found = find_card(card_id)
    place = found.card["column"]
    allowed = [m["to"] for m in found.card["moves"]]
    if place == to:
        sys.exit(f"dispatch: {card_id} is already in {cards.NAMES[to]}")
    if (place, to) == ("in_review", "open"):
        sys.exit(f"dispatch: {card_id} does not go from In review to Open: Space o plans the change with you, Space w works on it with you")
    if to not in allowed:
        there = f"goes only to {' or '.join(cards.NAMES[a] for a in allowed)}" if allowed else "does not move any more"
        sys.exit(f"dispatch: {card_id} is in {cards.NAMES[place]} and {there}, not to {cards.NAMES[to]}")
    if words and to != "blocked":
        sys.exit("dispatch: only a move to blocked takes a reason")
    if place == "planned" and to == "open":
        return approve_plan(found)
    note = None
    if to == "blocked":
        # one line: the board shows the last line of the notes
        note = " ".join(text_of(words).split())
        if not note:
            sys.exit(f"dispatch: say what holds {card_id}: dispatch move {card_id} blocked REASON")
    return put(found, to, note)


def approve_plan(found):
    name, _, card, issue, *_ = found
    if name == "personal":
        sys.exit("dispatch: no agent works on the list personal, so its cards do not go to Open")
    return go(epic_of(name, card, issue), None, note=f"Permission, {today()}: moved to Open by the user on the board")


def epic_of(name, card, issue):
    """The id of the card as an epic, because only these are released; a loose task gets one."""
    if issue["issue_type"] == "epic":
        return issue["id"]
    own = {k: v for k, v in meta(issue).items() if k in ("finish", "profile", "planner_pane")}
    if auto := after_approval(issue):  # with `approve` the loop would release the new card by itself
        own["auto"] = auto
    epic = bd_json(
        name, "create", issue["title"], "--type", "epic", "--status", "planned", "--priority", str(issue["priority"]),
        "--description", issue.get("description", ""), "--labels", ",".join(card["tags"]), "--metadata", json.dumps(own),
    )
    if comments := bd_json(name, "comments", issue["id"]):
        # `bd comments add` would date them today; --allow-stale: `bd` may round the time of the new epic up, past the one it printed
        copies = [{k: c[k] for k in ("author", "text", "created_at")} for c in comments]
        bd(name, "import", "--allow-stale", "-", stdin=json.dumps(epic | {"comments": copies}))
    bd(name, "update", issue["id"], "--parent", epic["id"])
    return epic["id"]


def at(card_id, words):
    import cards  # it imports this module

    found = find_card(card_id)
    name, _, card, issue, children, _ = found
    text = " ".join(words).strip()
    if not text:
        return remove_time(found)
    if why := cards.no_time(name, issue, card["column"], children):
        sys.exit(f"dispatch: {card_id} {why}")
    try:
        rule, time_set = when.every(text, datetime.now()) if when.repeats(text) else (None, when.parse(text, datetime.now()))
    except when.Unclear as error:
        sys.exit(f"dispatch: {error}")
    if rule and (why := cards.no_repeat(issue, card["column"], children)):
        sys.exit(f"dispatch: {card_id} {why}")
    times = {"start_at": int(time_set.timestamp()), "repeat": rule}
    note = f"Permission, {today()}: {in_words(times)}, set by the user"
    remember = ["--defer", ""] if issue.get("defer_until") else []  # bd's own date would hide the card or open it
    if card["column"] in ("mine", "blocked"):
        bd(name, "update", card_id, *remember, *metadata(issue, times))
        print(f"{card_id} turns red {when.full(time_set)}")
        return ring_command()
    if remember:
        bd(name, "update", card_id, *remember)
    if released(issue):
        bd(name, "update", card_id, "--append-notes", note, *metadata(issue, times))
        print(f"{card_id} {in_words(times)}")
        return ring_command()
    return start_later(found, times, note)


def in_words(times):
    day = when.full(datetime.fromtimestamp(times["start_at"]))
    return f"repeats {times['repeat']}, first {day}" if times["repeat"] else f"starts {day}"


def start_later(found, times, note):
    """The user's go for a card that is not released, from a time on: `times` has `start_at` and `repeat`. `dated` says how
    to take it back."""
    import cards  # it imports this module

    name, _, card, issue, children, _ = found
    place, m = card["column"], meta(issue)
    back = {"to": "planned"}
    if place == "deferred":
        back = {"to": place, "from": m.get("from") or ("planned" if children else "todo")}
        if "go" in m and m.get("from") in cards.WORKING:
            print(f"{issue['id']} {in_words(times)}")
            return put(found, "open", note, more=times | {"dated": json.dumps(back | {"approved": 1})})
        # one task, or a card put away by hand together with its tasks
        put_off = [c["id"] for c in children if c["status"] == place] if "from" not in m else []
        if issue["issue_type"] != "epic":
            put_off = [issue["id"]]
        if put_off:
            bd(name, "update", *put_off, "--status", "planned")
    start = times | {"dated": json.dumps(back), "from": place, "to": "open"}
    if "drafts" in m:
        start["drafts"] = None
    return go(epic_of(name, card, issue), None, note=note, start=start)


def remove_time(found):
    issue = found.issue
    m = meta(issue)
    if "start_at" not in m:
        print(f"{issue['id']} has no time")
        return 0
    if "repeat" in m and released(issue):
        return put(found, "planned", undone=True)
    if "dated" in m and released(issue):
        return take_time_back(found)
    bd(found.name, "update", issue["id"], *metadata(issue, {"start_at": None, "dated": None, "repeat": None}))
    print(f"{issue['id']} has no time any more" + (" and starts now" if released(issue) else ""))
    return ring_command()


def take_time_back(found):
    """Puts a card that a time took to Open back where it was."""
    dated = meta(found.issue)["dated"]
    back = json.loads(dated) if isinstance(dated, str) else dated
    if back["to"] == "planned":
        return put(found, "planned", undone=True)
    left = {"from": back["from"], "start_at": None, "dated": None, "repeat": None}
    note = f"Permission taken back, {today()}: the time to start was removed by the user"
    if "approved" in back:
        return put(found, "deferred", note, undone=True, more=left)
    return put(found, "planned", note, undone=True, more=left, status="deferred")


def plan(card_id, pane, check):
    import cards  # it imports this module

    found = find_card(card_id)
    name, row, card, issue, *_ = found
    place = card["column"]
    if place not in PLANNABLE:
        sys.exit(f"dispatch: {card_id} is in {cards.NAMES[place]}; a planner takes up only cards in {', '.join(cards.NAMES[p] for p in PLANNABLE)}")
    now = card["planner_pane"]
    if now and now != pane and has_planner(now):
        sys.exit(f"dispatch: {card_id} already has a planner, in the pane {now}")
    if check:
        where = {"list": name, "source": row["source"], "checkout": row["checkout"]}
        print(json.dumps(where | {"column": cards.NAMES[place], "profile": wanted_profile(issue, row)}))
        return
    fields = {"planner_pane": None if pane == "-" else pane, "feedback": None}
    if "job" in meta(issue):  # only the loop can stop a preparer that runs
        fields |= {"job": "stop"} if meta(issue).get("state") == "running" else dict.fromkeys(("job", *OF_WORKER))
    fields = metadata(issue, fields)
    if issue["issue_type"] != "epic":  # the changes become tasks under it
        fields += ["--type", "epic"]
    if place != "planning":
        put(found, "planning", f"Changes planned, {today()}" if place == "in_review" else None, fields=fields)
    elif fields:
        bd(name, "update", card_id, *fields)


def has_planner(pane):
    """Whether omp runs in the pane HOST:PANE. A host that does not answer counts as no."""
    host, _, block = pane.rpartition(":")
    # an ssh session has no XDG_RUNTIME_DIR, where tern's socket is
    ask = f"XDG_RUNTIME_DIR=${{XDG_RUNTIME_DIR:-/run/user/$(id -u)}} tern process {shlex.quote(block)} --json"
    where = ["sh", "-c"] if host == os.uname().nodename else ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "--", host]
    try:
        return json.loads(sh(*where, ask, timeout=20))["foreground"]["name"] == "omp"
    except CommandError:
        return False


def today():
    now = datetime.now()
    return f"{now.day} {now:%B %Y}"


def pair(card_id, pane):
    if not sys.stdin.isatty():
        sys.exit("dispatch: pair is a session to talk to and needs a terminal")
    lock = pair_lock(card_id)
    until = time.monotonic() + 2  # who only looks whether it is held has it for a moment
    while not lock.take():
        if time.monotonic() > until:
            there = find_card(card_id).card["pair_pane"]
            sys.exit(f"dispatch: you work on {card_id} already" + (f", in the pane {there}" if there else ""))
        time.sleep(0.1)
    with moving(card_id):
        found = find_card(card_id)
        name, row, _, issue, *_ = found
        since = meta(issue).get("since") if meta(issue).get("state") == "together" else None
        refuse_pair(found, going_on=since is not None)
        folder = worktree_of(issue, row)
        where = {"pair_pane": None if pane == "-" else pane}
        if since is None:
            since = int(time.time())
            # he looks at the changes before anything is merged, also when they get a new plan
            fields = where | dict.fromkeys(("from", "to", "back", "auto", "review", "fixes")) | {
                "state": "together", "since": since, "together": git(folder, "rev-parse", "HEAD"), "go": "review", "finish": "review", "runs_on": owner(issue, row),
            }
            if "adopted" in meta(issue):
                fields["round"] = "on"
            bd(name, "update", card_id, "--status", "in_progress", "--append-notes", f"Changed together, {today()}", *metadata(issue, fields))
            session = None
        else:
            if where["pair_pane"] != meta(issue).get("pair_pane"):
                bd(name, "update", card_id, *metadata(issue, where))
            session = pair_session(issue)
    sessions = pair_sessions(card_id, since)
    sessions.mkdir(parents=True, exist_ok=True)
    prompt = f"/skill:pair Card: {card_id} (bd @{name} show {card_id}). Worktree: {folder}. Base branch: {meta(issue)['base']}."
    what = ["--restore", str(session)] if session else ["--model", "@task", prompt]
    run_pair(lock, ["omp", "--session-dir", str(sessions), *what], folder, wanted_profile(issue, row))
    (RUNTIME / "changed").touch()
    if "done" not in meta(bd_json(name, "show", card_id)[0]):
        print(f"{card_id} stays in In progress; go on with: pair {card_id}")
        return 0
    print(f"{card_id}: the reviewer checks the changes, then it is back in In review")
    return ring_command()


def refuse_pair(found, going_on):
    import cards  # it imports this module

    _, row, card, issue, children, _ = found
    key = card["id"]
    m = meta(issue)
    place = cards.NAMES[card["column"]]
    if going_on:
        if card["column"] != "in_progress":
            sys.exit(f"dispatch: {key} is in {place}; bring it back first with dispatch move")
        if "done" in m:
            sys.exit(f"dispatch: you said {key} is done; its reviewer starts next")
        return
    if any("worker" in meta(i) for i in (issue, *children)):
        sys.exit(f"dispatch: an agent is working on {key}; pair takes it up when it is in In review")
    if card["column"] != "in_review":
        sys.exit(f"dispatch: {key} is in {place}; pair takes up only cards in In review")
    if issue["issue_type"] != "epic" or not {"worktree", "branch", "base"} <= m.keys():
        sys.exit(f"dispatch: {key} was not built by the dispatcher, so it has no worktree to work in")
    pr = own_pull_request(issue, row)
    if "merged" in m or (pr and pr["state"] == "MERGED"):
        sys.exit(f"dispatch: {key} is merged already; make a new card for more changes")


def run_pair(lock, argv, folder, profile):
    """Runs omp and holds the lock until it is gone, also when the pane is closed."""

    def end(*_):
        child.terminate()

    def end_soon(*_):  # from pair_done(), which the session itself runs: its answer is shown first
        threading.Timer(5, end).start()

    signal.signal(signal.SIGINT, lambda *_: None)  # a handler and not SIG_IGN, which omp would inherit
    child = subprocess.Popen(argv, cwd=folder, env=os.environ | {"OMP_PROFILE": profile})
    signal.signal(signal.SIGHUP, end)  # a closed pane tells only this process, when it leads the terminal's session
    signal.signal(signal.SIGTERM, end)
    signal.signal(signal.SIGUSR1, end_soon)
    lock.file.truncate(0)
    lock.file.write(str(os.getpid()))
    lock.file.flush()
    child.wait()
    lock.free()


def pair_done(card_id):
    text = needed_text([], f"dispatch pair {card_id} --done").strip()
    name, row, _, issue, children, _ = find_card(card_id)
    m = meta(issue)
    if m.get("state") != "together":
        sys.exit(f"dispatch: nobody works on {card_id} with pair")
    folder = worktree_of(issue, row)
    if git(folder, "branch", "--show-current") != m["branch"]:
        sys.exit(f"dispatch: {folder} is not on the branch {m['branch']}")
    if git(folder, "status", "--porcelain"):
        sys.exit(f"dispatch: {folder} has changes that are not committed")
    if git(folder, "rev-parse", "HEAD") != m["together"]:
        if left := [f"{c['id']} {c['title']} ({c['status']})" for c in children if c["status"] not in NOT_NEEDED]:
            sys.exit(f"dispatch: close these first, or ask the user whether to drop them: {', '.join(left)}")
        if on_github(row) and not stays_local(issue):
            git(folder, "push", "origin", m["branch"])
    save(name, card_id, {"done": text})
    lock = pair_lock(card_id)
    if not lock.held():
        return ring_command()
    os.kill(int(lock.path.read_text()), signal.SIGUSR1)
    print("Done. This session closes in 5 seconds; change nothing more.")
    return 0


def undo(card_id):
    import cards  # it imports this module

    found = find_card(card_id, up=True)  # his go gave a loose task an epic
    m = meta(found.issue)
    same = ("open", "in_progress")  # a worker may have started since
    place = cards.own_column(found.issue, found.card["column"])
    if "from" not in m or "to" not in m or (place != m["to"] and not (place in same and m["to"] in same)):
        sys.exit(f"dispatch: {card_id} is in {cards.NAMES[found.card['column']]} and has no move to take back")
    if place == "in_review" and "approved" in m:
        pieces = approval(found.issue)["pieces"]
        if not any(c["id"] in pieces and c["status"] == "closed" and "posted" not in meta(c) for c in found.children):
            sys.exit(f"dispatch: every reply of {card_id} is posted already, so there is nothing to take back")
    if "dated" in m and m["to"] == "open":
        return take_time_back(found)
    return put(found, m["from"], undone=True)


def put(found, to, note=None, undone=False, fields=(), more=None, status=None):
    """Writes a move, together with `more` metadata and `fields`, more arguments for `bd update`. `status`: the one the
    card gets when that is not `to`. The dispatcher stops the workers of a card that is no longer released."""
    from cards import own_column, unfinished  # it imports this module

    name, row, card, issue, children, known = found
    m = meta(issue)
    place = own_column(issue, card["column"])
    away = ("deferred", "dropped")
    moved = {
        "from": m.get("back") if (place, to) == ("dropped", "deferred") else place,
        "to": to,
        "back": m.get("from") if (place, to) == ("deferred", "dropped") else None,
        "drafts": None,
        "approved": None,
        "close_pr_at": int(time.time()) + UNDO if to == "dropped" and on_github(row) and ("pr" in m or "branch" in m) else None,
    }
    if undone or (place, to) == ("dropped", "deferred"):
        moved["to"] = None
        if to not in away:
            moved["from"] = None
    # a card that is put away keeps its time for when it is back where it was
    if to not in away and (place not in away or to != m.get("from")):
        moved |= {"start_at": None, "dated": None, "repeat": None}
    end = status or to
    epic = issue["issue_type"] == "epic"
    if epic and to in ("open", "in_progress"):
        end = "open" if "go" in m and m.get("state") != "together" else "in_progress"
    if to == "planned":
        reset = ["open"] if "go" in m else []
        before = approval(issue)
        pieces = before.pop("pieces", [])
        if undone and before:
            moved |= dict.fromkeys((*OF_ROUND, "news")) | before
            # he may skip or answer these again; the worker of one goes on if he does not
            if begun := [c["id"] for c in children if "feedback" in labels(c) and c["status"] in ("in_progress", "blocked")]:
                bd(name, "update", *begun, "--status", "planned")
        if place in away and "from" not in m:  # put away by hand, together with its tasks
            reset.append(place)
        if tasks := [c["id"] for c in children if c["status"] in reset]:
            bd(name, "update", *tasks, "--status", "planned")
        if "go" in m:
            moved["go"] = None
        if undone and place not in away and not note and ("go" in m or "approved" in m):
            note = f"Permission taken back, {today()}: moved to Planned by the user on the board"
        for child in children:
            if child["id"] in pieces and child["status"] == "closed" and "posted" not in meta(child):
                bd(name, "update", child["id"], "--status", "planned")  # post_replies() does the rest
    if place == "blocked" and to == "in_progress":
        # one that waits for an answer goes on when it has it
        if tasks := [c["id"] for c in children if c["status"] == "blocked" and not unfinished(c, known)]:
            bd(name, "update", *tasks, "--status", "open")
    moved |= more or {}
    bd(name, "update", issue["id"], "--status", end, *(["--append-notes", note] if note else []), *metadata(issue, moved), *fields)
    print(f"{issue['id']}: {card['column']} -> {status or to}")
    return ring_command()


def cleanup():
    """Removes the worktrees of dropped cards. Their metadata stays: worktree_of() makes one again when the card is back."""
    before = {name: every_issue(name) for name in lists()}
    in_use = {meta(i).get("worktree") for known in before.values() for i in known.values() if known.get(i.get("parent"), i)["status"] not in ("closed", "dropped")}
    failed = False
    for name, known in before.items():
        for card_id, card in known.items():
            if card["status"] != "dropped" or card.get("parent") or not with_worktree(card_id, known):
                continue
            with moving(card_id):
                now = every_issue(name)
                if now[card_id]["status"] != "dropped":  # he took it back meanwhile
                    continue
                if pair_lock(card_id).held() or any(meta(i).get("state") not in (None, "parked", "together") for i in family(card_id, now)):
                    tell(f"{card_id}: keeps its worktree, an agent still has it")
                    continue
                for issue in with_worktree(card_id, now):
                    folder = meta(issue)["worktree"]
                    try:
                        if why := "another card uses it" if folder in in_use else remove_worktree(issue):
                            tell(f"{issue['id']}: keeps {folder}, {why}")
                    except CommandError as error:
                        tell(f"{issue['id']}: keeps {folder}: {error}")
                        failed = True
    return 1 if failed else 0


def remove_worktree(issue):
    """Its work is on its branch after. Returns why it was kept instead."""
    folder, branch = meta(issue)["worktree"], meta(issue)["branch"]
    if (now := git(folder, "branch", "--show-current")) != branch:
        return f"it is on {now or 'no branch'} and not on {branch}"
    # git would add only the commit of a repo in it, without its files
    if repos := [path for path in git(folder, "ls-files", "--others", "--exclude-standard").splitlines() if path.strip('"').endswith("/")]:
        return f"it has other git repos in it: {', '.join(repos)}"
    save_work(folder, issue["title"])
    for path in git(folder, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory").splitlines():
        tell(f"{issue['id']}: ignored, so not on {branch}: {path}")
    sh("wt", "-C", folder, "remove", "--foreground", "--no-delete-branch")
    tell(f"{issue['id']}: removed {folder}, the branch {branch} stays")
    return None


def every_issue(name):
    return {issue["id"]: issue for issue in bd_json(name, "list", "--all", "--limit", "0")}


def family(card_id, known):
    return [issue for issue in known.values() if card_id in (issue["id"], issue.get("parent"))]


def with_worktree(card_id, known):
    return [i for i in family(card_id, known) if "worktree" in meta(i) and Path(meta(i)["worktree"]).is_dir()]


def tell(text):
    log(text)
    print(text, flush=True)


def find_list(issue_id, personal=False):
    known = lists(personal)
    fits = [name for name in known if issue_id.startswith(f"{name}-")]
    if not fits:
        sys.exit(f"dispatch: no list for {issue_id}")
    return max(fits, key=len)


def text_of(words):
    """The user's text, from the arguments or stdin."""
    return " ".join(words) or ("" if sys.stdin.isatty() else sys.stdin.read())


def needed_text(words, usage):
    text = text_of(words)
    if not text.strip():
        sys.exit(f"dispatch: there is no text: {usage} TEXT, or the text on stdin")
    return text


def answer(item_id, words):
    skip = words == ["--skip"]
    text = None if skip else needed_text(words, f"dispatch answer {item_id}")
    name = find_list(item_id, personal=True)
    item = bd_json(name, "show", item_id)[0]
    if "feedback" in labels(item) and item.get("parent"):
        with moving(item["parent"]):
            return answer_item(name, item_id, skip, text)
    return answer_item(name, item_id, skip, text)


def answer_item(name, item_id, skip, text):
    item = bd_json(name, "show", item_id)[0]
    taken_in = {"skip": None} if "skip" in meta(item) else {}
    if "feedback" in labels(item) and item["status"] in ("planned", "mine"):
        fields = {"answered": 1, "skip": 1} if skip else {"answered": 1, "answer": text} | taken_in
        card = bd_json(name, "show", item["parent"])[0] if item.get("parent") else None
        after = item | {"status": "planned", "metadata": {k: v for k, v in (meta(item) | fields).items() if v is not None}}
        if card and plan_approved(card) and not to_build(after):
            if "approved" in meta(card):  # an undo of the approval takes this answer back too
                before = approval(card)
                before["pieces"] = [*before["pieces"], item_id]
                bd(name, "update", card["id"], *metadata(card, {"approved": json.dumps(before)}))
            close_approved(name, item, fields)
        else:  # it stays, as a part of the plan
            save(name, item_id, fields, "--status", "planned")
        print(f"{item_id}: {'skipped' if skip else 'answered'}")
        return ring_command()
    if has_reply(item):  # it is posted when he approves the fix
        save(name, item_id, {"skip": 1} if skip else {"reply": text} | taken_in)
        print(f"{item_id}: {'no reply' if skip else 'reply changed'}")
        return ring_command()
    if item["status"] != "mine":
        sys.exit(f"dispatch: {item_id} is not an open question")
    note = f"Skipped by the user without an answer, {today()}" if skip else f"Answer from the user, {today()}:\n{text}"
    bd(name, "update", item_id, "--append-notes", note, "--status", "closed")
    print(f"{item_id}: {'skipped' if skip else 'answered'}")
    return ring_command()


def comment(card_id, words):
    text = needed_text(words, f"dispatch comment {card_id}")
    found = find_card(card_id, up=True)
    name, row, card, issue, children, _ = found
    bd(name, "comments", "add", card["id"], "--file", "-", stdin=text)
    (RUNTIME / "changed").touch()
    print(f"{card['id']}: comment kept on the card")
    if not released(issue) and not any("worker" in meta(i) for i in (issue, *children)):
        return 0
    profile = owner(issue, row)
    try:
        answered = ask(profile, {"do": "comment", "id": card["id"], "text": text}, 30)
    except (FileNotFoundError, ConnectionRefusedError):  # nobody else writes to its workers now
        for i in (issue, *children):
            if "worker" in meta(i):
                bd(name, "update", i["id"], *metadata(i, {"said": with_said(i, by_user(card["id"], text))}))
        print(f"dispatch: the dispatcher of the profile {profile} is stopped; the agent reads the comment when it is back", file=sys.stderr)
        return 0
    except OSError:
        sys.exit(f"dispatch: the comment is on the card, but the dispatcher of the profile {profile} does not answer, so the agent may not get it")
    if answered != "ok":
        sys.exit(f"dispatch: the comment is on the card, but the agent did not get it: {answered or 'its dispatcher stopped'}")
    return 0


def diff(card_id):
    _, row, _, issue, *_ = find_card(card_id)
    if "unpushed" not in meta(issue):
        sys.exit(f"dispatch: {card_id} has no fixes that wait for your look")
    folder = worktree_of(issue, row)
    theirs = f"refs/remotes/origin/{meta(issue)['branch']}"
    if not git(folder, "for-each-ref", theirs):
        theirs = f"refs/remotes/origin/{meta(issue)['base']}"
    with tempfile.NamedTemporaryFile("w", prefix=f"{card_id}-", suffix=".diff") as file:
        file.write(git(folder, "diff", "--no-color", "--no-ext-diff", "--patch-with-stat", f"{theirs}...HEAD") or "Nothing changed")
        file.flush()
        return subprocess.run([*shlex.split(os.environ.get("EDITOR") or "nvim"), "-R", file.name]).returncode


def edit(issue_id):
    name = find_list(issue_id, personal=True)
    before = bd_json(name, "show", issue_id)[0].get("description", "")
    folder = STATES / "edits"  # not in /tmp: his text must outlive a lost connection
    folder.mkdir(parents=True, exist_ok=True)
    handle, path = tempfile.mkstemp(prefix=f"{issue_id}-", suffix=".md", dir=folder)
    with open(handle, "w") as file:
        file.write(before)
    path = Path(path)
    kept = f"your text is in {path} on {SERVER}"
    try:
        failed = subprocess.run([*shlex.split(os.environ.get("EDITOR") or "nvim"), str(path)]).returncode
    except OSError as error:
        path.unlink()
        sys.exit(f"dispatch: the editor did not start: {error}")
    text = path.read_text()
    if text.rstrip("\n") == before.rstrip("\n"):  # editors end the last line
        path.unlink()
        print(f"{issue_id}: not changed")
        return 0
    if failed:
        sys.exit(f"dispatch: the editor ended with an error, nothing is saved; {kept}")
    try:
        if bd_json(name, "show", issue_id)[0].get("description", "") != before:
            sys.exit(f"dispatch: the description of {issue_id} changed meanwhile, nothing is saved; {kept}")
        bd(name, "update", issue_id, "--allow-empty-description", "--body-file", "-", stdin=text.rstrip("\n"))
    except CommandError as error:
        sys.exit(f"dispatch: nothing is saved; {kept}\n{error}")
    path.unlink()
    print(f"{issue_id}: description saved")
    return ring_command()


def todo(name, words):
    if name != "personal" and name not in lists():  # `bd` makes the list personal on first use
        sys.exit(f"dispatch: there is no list {name}, only {', '.join(lists(personal=True))}")
    text = needed_text(words, f"dispatch todo {name}").strip("\n")
    first, _, rest = text.partition("\n")
    title = first.strip()[:120]
    desc = rest.strip("\n") if title == first.strip() else text
    body = ["--body-file", "-"] if desc else []
    print(bd(name, "create", f"--title={title}", "--status", "todo", *body, "--silent", stdin=desc or None).strip())
    return ring_command()


def tag(card_id, changes):
    from cards import is_tag  # it imports this module

    found = find_card(card_id)
    args = []
    for change in changes:
        sign, label = change[:1], change[1:].strip()
        if sign not in ("+", "-") or not label or "," in label:
            sys.exit(f"dispatch: {change} is not +NAME or -NAME, a name without a comma")
        if not is_tag(label):
            sys.exit(f"dispatch: the label {label} steers the dispatcher and is not one of your own")
        args.append(("--add-label=" if sign == "+" else "--remove-label=") + label)
    if args:
        bd(found.name, "update", card_id, *args)
        found = find_card(card_id)
    for label in found.card["tags"]:
        print(label)
    return ring_command() if args else 0


def auto(card_id, words):
    from cards import NAMES, own_column  # it imports this module

    found = find_card(card_id)
    name, row, card, issue, *_ = found
    if not words:
        print(" ".join([*card["auto"]["steps"], *card["auto"]["hosts"]]) if card["auto"] else "off")
        return 0
    step, *hosts = words
    if step not in (*STEPS, "off"):
        sys.exit(f"dispatch: {step} is not one of {', '.join(STEPS)}, off")
    if "merged" in meta(issue) or card["column"] in ("closed", "dropped"):
        sys.exit(f"dispatch: {card_id} is {'merged' if 'merged' in meta(issue) else card['column']}, so there is nothing left to allow or take back")
    if hosts and step != "deploy":
        sys.exit("dispatch: only deploy takes machines")
    if step == "off":
        finish, left = "review", None
        note = f"Permission taken back, {today()}: auto off, by the user"
    else:
        place = own_column(issue, card["column"])
        allowed = steps(name, row, issue, place)
        if step not in allowed:
            sys.exit(f"dispatch: {why_not(step, name, row, card | {'column': place}, NAMES)}")
        if step == "deploy":
            hosts = machines(hosts)
        finish = "review" if step == "approve" else step
        left = " ".join([*allowed[: allowed.index(step) + 1], *hosts])
        note = f"Permission, {today()}: auto {' '.join(words)}, by the user"
    fields = {"auto": left, "finish": finish} | ({"go": finish} if "go" in meta(issue) else {})
    bd(name, "update", card_id, "--append-notes", note, *metadata(issue, fields))
    print(f"{card_id}: auto {left or 'off'}")
    return ring_command()


def why_not(step, name, row, card, names):
    """Why `dispatch auto` refuses a step that is not in steps()."""
    place = card["column"]
    if name == "personal":
        return "no agent works on the list personal, so its cards take no auto"
    if step == "deploy" and row["source"] != DEPLOY_REPO:
        return f"only {DEPLOY_REPO} can be deployed, not {row['source']}"
    if step != "approve" and not merges(name):
        return f"{row['source']} is set to end without a merge, so its cards take only auto approve"
    if step == "approve" and place in ("open", "in_progress"):
        return f"{card['id']} is approved already"
    allowed = "Planning and Planned" if step == "approve" else "Planning, Planned, Open and In progress"
    return f"{card['id']} is in {names[place]}; auto {step} is set in {allowed}"


QUICK_RULES = """
The user's words are above. He has no planner on this and is not asked anything:
- First look for work that already does this: open and merged PRs, branches, issues, this list. Found: build on it, or note it and stop.
- Take the simplest choice and write it in the notes.
- Delete data, accounts or secrets only when his words say so.
- Unclear what he wants: note why and answer `blocked`.
- The repo is on GitHub: open a draft PR."""


def quick(finish, words):
    profile = None
    if words[:1] == ["--profile"]:
        profile = known_profile(words[1] if len(words) > 1 else "")
        words = words[2:]
    text = " ".join(words)
    if finish not in FINISH or not text:
        sys.exit("usage: dispatch quick review|merge|deploy [--profile NAME] TEXT")
    known = lists()
    words = set(re.findall(r"[a-z0-9][a-z0-9_.-]*[a-z0-9]", text.lower()))
    named = [name for name, row in known.items() if words & {name, row["source"].rsplit("/", 1)[-1].lower()}]
    if len(named) > 1:
        sys.exit(f"dispatch: the text names several repos: {', '.join(named)}")
    target = named[0] if named else None
    # Without a name in the text `bd` takes the current folder's repo, and refuses outside one.
    try:
        epic = bd_json(target, "create", text[:120], "--type", "epic", "--labels", "quick", "--status", "planned")
        target = find_list(epic["id"])
        row = lists()[target]
        source = row["source"]
        allowed = finish
        if not source.startswith(f"{OWNER}/"):
            allowed = "review"
        elif finish == "deploy" and source != DEPLOY_REPO:
            allowed = "merge"
        bd(target, "create", text[:120], "--parent", epic["id"], "--description", f"{text}\n{QUICK_RULES}")
        if profile:
            epic["metadata"] = {"profile": profile}
        fields = meta(epic) | {"finish": allowed, "go": allowed, "runs_on": known_profile(profile or row["profile"])}
        bd(target, "update", epic["id"], "--status", "open", *(arg for key, value in fields.items() for arg in ("--set-metadata", f"{key}={value}")))
    except CommandError as error:
        sys.exit(f"dispatch: {error}")
    note = "" if allowed == finish else f" (not {finish}: {source} is not one of the repos that allows it)"
    print(f"{epic['id']} in {source}, then {allowed}{note}")
    tell_paused()
    return ring_command()


def adopt(words):
    import github  # it imports this module

    names = [word for word in words if word != "--yes"]
    known = lists()
    if not names:
        sys.exit("usage: dispatch adopt LIST... [--yes]")
    for name in names:
        if name not in known or not on_github(known[name]):
            sys.exit(f"dispatch: there is no list {name} with a repo on GitHub, only {', '.join(key for key, row in known.items() if on_github(row))}")
    yes = "--yes" in words
    lock = Lock("adopt")
    lock.take(wait=True)
    try:
        found = github.without_card({name: known[name] for name in names})
        for new in found:
            print(new.text())
            if yes:
                new.save()
    finally:
        lock.free()
    if not yes:
        print(("Nothing is made yet. To make it" if found else "Every open pull request of yours has a card. To keep it so") + f": dispatch adopt {' '.join(names)} --yes")
        return 0
    for name in names:
        change_settings(name, adopt=True)
    print(f"{len(found)} saved. From now on new pull requests in {', '.join(names)} get a card by themselves.")
    return ring_command()


def status():
    import cards  # it imports this module

    if since := paused():
        print(since)
    for limit in limits():
        print(limit["text"])
    for name, row in lists().items():
        epics = {e["id"]: e for e in bd_json(name, "list", "--all", "--type", "epic", "--limit", "0")}
        for issue in bd_json(name, "list", "--all", "--limit", "0", "--has-metadata-key", "state"):
            m = meta(issue)
            minutes = int((time.time() - float(m["since"])) / 60)
            epic = epics.get(issue.get("parent"), issue)
            print(f"{issue['id']}  {m['state']} for {minutes} min on {owner(epic, row)}  {issue['title']}")
        for epic in epics.values():
            if "profile" in meta(epic) and epic["status"] != "closed":
                print(f"{epic['id']}  {profile_of(epic, row)}  {epic['title']}")
    for card in cards.board()["cards"]:
        if card["red"]:
            print(f"{card['id']}  needs you: {card['red']}  {card['title']}")
    return 0


def show_from_server():
    if os.uname().nodename != SERVER:
        # The options end a `watch` whose network is gone. ssh replaces this process: who stops it stops ssh.
        alive = ["-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=2"]
        os.execvp("ssh", ["ssh", "-T", *alive, SERVER, shlex.join(["dispatch", *sys.argv[1:]])])


def board_command(name):
    show_from_server()
    import cards  # it imports this module

    if name == "cards":
        print(json.dumps(cards.board()))
        return 0
    return watch(cards)


def follow_command(card_id):
    show_from_server()
    import follow  # it imports this module

    return follow.follow(card_id)


def watch(cards):
    """Prints when the bd hooks touched `changed` or a dispatcher stopped or came back. The rest, such as a list that can
    be read again, is found every 30 seconds."""
    reader = select.poll()
    reader.register(sys.stdout, 0)  # only tells when the other end is closed
    changed = RUNTIME / "changed"
    printed = seen = None
    read_at = 0
    while not reader.poll(300):
        now = (changed.stat().st_mtime_ns if changed.exists() else 0, cards.stopped(), paused(), max_workers(), held_back(), limits())
        if now == seen and time.monotonic() < read_at + 30:
            continue
        seen = now  # before reading: a change meanwhile is read next
        read_at = time.monotonic()
        try:
            line = json.dumps(cards.board())
        except CommandError as error:  # not even the names of the lists
            line = json.dumps({"cards": [], "errors": [{"list": None, "error": str(error)}], "stopped": now[1], "paused": now[2], "limits": now[5], "workers": None, "lists": []})
        if line != printed:
            print(line, flush=True)
            printed = line
    return 0


# ---------------------------------------------------------------- service


class Lock:
    """Shared by the services of all profiles. The kernel frees it when its holder dies."""

    def __init__(self, name):
        self.path = RUNTIME / name
        self.file = None

    def take(self, wait=False):
        if self.file is None:
            file = self.path.open("a+")
            try:
                fcntl.flock(file, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
            except BlockingIOError:
                file.close()
                return False
            self.file = file
        return True

    def free(self):
        if self.file is not None:
            self.file.close()
            self.file = None

    def held(self):
        """Whether another process has it."""
        if self.path.exists() and not self.take():
            return True
        self.free()
        return False


@dataclass
class Request:
    """One line from the socket."""

    conn: socket.socket
    asked: object

    def answer(self, text):
        try:
            self.conn.sendall(text.encode())
        except OSError:
            pass  # who asked gave up; a ring comes again
        self.conn.close()


class RedCards:
    """Tells the user on Telegram which cards turned red, except those in NOT_TOLD. One service does it for all; when it ends, another goes on."""

    def __init__(self):
        self.telling = Lock("telling")
        self.path = STATES / "red.json"  # list -> key() of its red cards the user knows of; null: it could not be read yet
        self.due = None  # when the cards that turned red are told, all in one message
        self.reminder = None  # when the next card turns red by itself

    def run(self):
        self.telling.take(wait=True)
        changed = RUNTIME / "changed"
        seen = None
        while True:
            now = changed.stat().st_mtime_ns if changed.exists() else 0
            if now != seen or (self.due and time.monotonic() >= self.due) or (self.reminder and time.time() >= self.reminder):
                try:
                    seen = now if self.look() else None
                except Exception:
                    log(traceback.format_exc())
                    seen = None
                    time.sleep(50)
            time.sleep(10)

    def look(self):
        """Whether every list could be read."""
        from cards import NOT_TOLD, board  # it imports this module

        found = board()
        unread = [error["list"] for error in found["errors"]]
        red = defaultdict(dict)
        times = [c["start_at"]["at"] for c in found["cards"] if c["start_at"] and c["column"] in ("mine", "blocked")]
        self.reminder = min((at for at in times if at > time.time()), default=None)
        for card in found["cards"]:
            if card["red"] and card["red"] != NOT_TOLD.get(card["column"]):
                red[card["list"]][self.key(card)] = card
        names = {*unread, *(card["list"] for card in found["cards"])}
        if self.path.exists():
            before = json.loads(self.path.read_text())
            known = {name: before.get(name, []) for name in names}
        else:
            known = dict.fromkeys(names)
        for name in names - {*unread}:
            known[name] = [key for key in red[name] if known[name] is None or key in known[name]]
        new = [card for name in names for key, card in red[name].items() if key not in known[name]]
        if not new or paused():
            self.due = None
        elif self.due is None:
            self.due = time.monotonic() + 60
        elif time.monotonic() >= self.due:
            self.due = time.monotonic() + 60  # when it is tried again, if this fails
            sh("telegram-send", stdin="\n\n".join(map(self.lines, new))[:4000], timeout=60)
            self.due = None
            for card in new:
                known[card["list"]].append(self.key(card))
        self.save(known)
        return not unread

    @staticmethod
    def key(card):
        """What is told once. GitHub can go from one label to the next without a time in which the card is not red."""
        return f"{card['id']} {card['review']}" if card["review"] else card["id"]

    def lines(self, card):
        return "\n".join(" ".join(text.split())[:300] for text in (f"🔴 {card['repo']}", card["title"], card["red"]))

    def save(self, known):
        write_whole(self.path, json.dumps(known))


class Dispatcher:
    """One thread owns all decisions. Workers ending, rings and finished merges arrive as events."""

    def __init__(self, workers):
        self.workers = workers
        self.events = queue.Queue()  # a Request, a tuple (worker, its last text) or None (look again)
        self.finisher = ThreadPoolExecutor(1)
        self.merging = Lock("merging")  # one merge at a time, for all repos and profiles: its checks are heavy
        self.places = Lock("places")  # held from counting the workers until the new one counts
        self.waiting = Lock(f"{PROFILE}/waiting")  # held while this service lives; says which start waits for a place
        self.failed = {}  # epic id -> (tries to finish that failed, time of the next)
        self.busy = set()  # epic ids in the finisher
        self.ended = {}  # worker -> its last text, not handled yet
        self.refused = {}  # issue id -> (starts that failed in a row, the last error)
        self.still = {}  # id of an epic that nothing moves -> (its facts, since when)
        self.adopting = {}  # this service's lists where every pull request of the user gets a card
        self.followed = []  # this service's cards whose pull request is asked about: in review, or in a round of feedback
        self.drafts = []  # those that wait in Deferred until a draft is ready
        self.ideas = []  # this service's cards in Todo that have no brief on their text
        self.in_open = False  # whether any list has a card in Open whose time has come
        self.poll_at = 0  # when GitHub is asked about them again
        self.clock = None  # when to look again without an event
        self.halting = False  # workers were stopped for a pause or a limit and may not all be put away yet
        self.asking = False  # a thread looks at the usage or the logins
        self.ask_at = 0  # when the next one may

    def listen(self):
        path = RUNTIME / PROFILE / "ring"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        self.waiting.take(wait=True)
        self.wait_for_place(None)
        server = socket.socket(socket.AF_UNIX)
        server.bind(str(path))
        server.listen(64)

        def accept():
            while True:
                conn = server.accept()[0]
                conn.settimeout(5)
                try:
                    with conn.makefile() as lines:
                        asked = json.loads(lines.readline())
                except (OSError, ValueError):
                    conn.close()
                    continue
                if asked == {"do": "pause"}:  # stopped here, because the loop may be in the middle of a long round
                    self.halting = True
                    self.workers.stop_running()
                self.events.put(Request(conn, asked))

        threading.Thread(target=accept, daemon=True).start()

    def run(self):
        self.go_on()
        self.listen()
        self.events.put(None)
        steady_at = time.monotonic() + 600
        while True:
            heartbeat()
            self.watch_limit()
            if steady_at and time.monotonic() > steady_at:
                steady_at = None
                # systemd counts restarts forever; without this a crash next month would wait as long as the tenth in a row
                sh("systemctl", "--user", "reset-failed", UNIT)
            wait = min(BEAT, max(0, self.clock - time.time())) if self.clock else BEAT
            try:
                got = [self.events.get(timeout=wait)]
            except queue.Empty:
                if not self.clock or time.time() < self.clock:
                    continue
                got = []
            while not self.events.empty():
                got.append(self.events.get())
            # ends first: what is said to a worker that has ended waits for its next turn
            for event in sorted(filter(None, got), key=lambda event: isinstance(event, Request)):
                if isinstance(event, Request):
                    event.answer(self.do(event.asked))
                    continue
                worker, job, text = event
                if self.workers.jobs.get(worker) == job:  # else it was stopped or woken since
                    self.ended[worker] = text
            self.round()

    def do(self, asked):
        """`ok` or an error, for who asked."""
        match asked:
            case {"do": "ring"}:
                return "ok"
            case {"do": "pause"}:
                try:
                    return "\n".join(self.halt()) or "ok"
                except CommandError as error:
                    self.halting = True
                    return str(error)
            case {"do": "comment", "id": str(card), "text": str(text)}:
                try:
                    self.comment(card, text)
                except (CommandError, RuntimeError, SystemExit) as error:  # find_card() ends a command
                    return str(error)
                return "ok"
        return f"the dispatcher does not know {json.dumps(asked)}"

    def comment(self, card_id, text):
        """Tells every worker of the card: in the middle of its turn at once, any other when it is woken."""
        found = find_card(card_id)
        if owner(found.issue, found.row) != PROFILE:
            raise CommandError(f"{card_id} belongs to the dispatcher of the profile {owner(found.issue, found.row)}")
        text = by_user(card_id, text)
        for issue in (found.issue, *found.children):
            if "worker" not in meta(issue):
                continue
            worker = meta(issue)["worker"]
            busy = meta(issue)["state"] == "running" and worker in self.workers.jobs and worker not in self.ended
            if busy and self.workers.say(worker, self.tell(issue, text), self.events):
                log(f"{issue['id']}: {worker} got a comment")
            else:
                self.update(issue | {"list": found.name}, said=with_said(issue, text))

    def go_on(self):
        """After a restart: every worker that was in the middle of a task goes on with it, before anything new starts."""
        while True:
            try:
                return self.wake_interrupted()
            except CommandError as error:  # after a boot the Beads server may still be starting
                log(f"{error}")
                heartbeat()
                time.sleep(2)

    def wake_interrupted(self):
        for name, row in lists().items():
            for issue in self.own(name, row, "--metadata-field", "state=running"):
                if paused() or limited(PROFILE):  # the first round puts them away, also when this is over by then
                    self.halting = True
                    return
                worker = meta(issue)["worker"]
                if worker in self.workers.jobs or not (may_work(issue["epic"]) or to_prepare(issue)):  # the first round puts these away
                    continue
                if taken_back(issue) and not to_prepare(issue):
                    self.update(issue, state="waiting", since=int(time.time()))
                    continue
                text = with_said(issue, "Your process was stopped and is back. Look at what is done and do only what is missing.")
                if self.workers.wake(worker, self.tell(issue, text), self.events):
                    log(f"{issue['id']}: {worker} goes on")
                    if "said" in meta(issue):
                        self.update(issue, said=None)
                else:
                    self.replace(issue, int(meta(issue).get("level", 0)))

    def own(self, name, row, *query):
        """The issues found that belong to this service's epics."""
        found = bd_json(name, "list", "--all", "--limit", "0", *query)
        epics = {e["id"]: e for e in bd_json(name, "list", "--all", "--type", "epic", "--limit", "0")} if found else {}
        found = [i | {"list": name, "repo": row, "epic": epics.get(i.get("parent"), i)} for i in found]
        return [i for i in found if owner(i["epic"], row) == PROFILE]

    def look_again(self, when):
        self.clock = min(self.clock or when, when)

    def round(self):
        self.clock = None
        until = limited(PROFILE)
        # during a limit a failed save must not hold up the merges below
        if (paused() or (self.halting and not until)) and self.halt():
            return self.look_again(time.time() + 5)
        if until:
            self.look_again(until)
            _, errors = self.stop_all("Your profile was at its usage limit and goes on now. Your work so far is committed; go on.", "its profile is at its limit")
            if errors:
                self.look_again(time.time() + 5)
        waiting = []
        self.followed = []
        self.drafts = []
        self.adopting = {}
        self.ideas = []
        self.in_open = False
        all_read = True
        for name, row in lists().items():
            if paused():
                return None
            try:
                if on_github(row) and owner({}, row) == PROFILE and self.adopts(name):
                    self.adopting[name] = row
                waiting += self.read(name, row)
            except CommandError as error:
                log(f"{name}: {error}")
                self.look_again(time.time() + 60)
                all_read = False
        if until:  # merges and the like went on, they need no model
            waiting = []
        elif self.ideas:
            self.prework(waiting, all_read)
        self.fill(waiting)
        self.follow_pull_requests()
        if not waiting and not self.busy:
            self.rest()

    def adopts(self, name):
        try:
            return settings_of(name).get("adopt")
        except ValueError as error:
            log(f"{name}: settings.json: {error}")
            return False

    def adopt(self):
        """Gives the user's new pull requests a card."""
        import github  # it imports this module

        lock = Lock("adopt")
        if not lock.take():
            return
        try:
            for new in github.without_card(self.adopting):
                log(new.text())
                new.save()
        except (CommandError, ValueError, KeyError) as error:
            log(f"new pull requests not read: {error!r}")
        finally:
            lock.free()

    def follow_pull_requests(self):
        """Brings the cards in review, and those in Deferred that wait for a draft, up to date with GitHub and takes up feedback."""
        import github  # it imports this module

        if not self.followed and not self.drafts and not self.adopting:
            return
        if time.time() >= self.poll_at:
            self.poll_at = time.time() + POLL
            if self.adopting:
                self.adopt()
            try:
                found = github.poll(self.followed + self.drafts)
            except (CommandError, ValueError, KeyError) as error:  # the last two: a broken settings.json
                log(f"pull requests not read: {error!r}")
                found = {}
            for card in self.followed + self.drafts:
                if card["id"] in found:
                    lock = move_lock(card["id"])
                    if not lock.take():  # the user moves it right now
                        self.poll_at = min(self.poll_at, time.time() + 30)
                        continue
                    try:
                        if card["status"] == "deferred":
                            self.follow_drafts(card, found[card["id"]])
                        else:
                            self.follow_pull_request(card, found[card["id"]][0])
                    except CommandError as error:
                        log(f"{card['id']}: {error}")
                    finally:
                        lock.free()
        self.look_again(self.poll_at)

    def follow_pull_request(self, card, found):
        import github  # it imports this module

        now = self.fresh(card)
        if now["status"] != card["status"] or meta(now) != meta(card):  # the user did something meanwhile
            return
        if in_round(card):
            return self.follow_feedback(card, found)
        if "adopted" in meta(card) and found.pr["baseRefName"] != meta(card)["base"]:
            self.update(card, base=found.pr["baseRefName"])
        label = found.label
        if found.state != "open" and stack_of(card):
            if found.state == "closed" or self.remove_merged(card, found.pr):
                self.next_of_stack(card, found)
                return
            label = "unmerged"
        elif found.state == "merged" and all(c["status"] in NOT_NEEDED for c in self.tasks(card)):
            if self.close_merged(card, found.pr):
                return
            label = "unmerged"
        fields = {"review": label, "watched": meta(card).get("watched") or github.beginning()}
        fields["news"] = 1 if found.state == "open" and found.news else None
        if found.pr["state"] == "MERGED" and "merged" not in meta(card) and not stack_of(card):
            fields["merged"] = 1  # what is built on it does not wait for QA
        if changed := {key: value for key, value in fields.items() if meta(card).get(key) != value}:
            log(f"{card['id']}: #{found.pr['number']} on GitHub: {changed}")
            self.update(card, **changed)
        self.follow_feedback(card, found)

    # ------------------------------------------------ feedback on pull requests

    def follow_feedback(self, card, found):
        """Takes up the news after some quiet minutes. Without any, a round that was studied to the end goes on."""
        news = found.news if found.state == "open" else []
        if news:
            quiet = datetime.fromisoformat(news[-1].at).timestamp() + QUIET
            if time.time() < quiet:
                self.poll_at = min(self.poll_at, quiet)
            else:
                self.take_up(card, found.pr, news)
        elif card["status"] == "planning" and "job" not in meta(card):
            self.end_round(card)

    def take_up(self, card, pr, news):
        """Every piece of news becomes a child of the card, and the card goes to Planning for the preparer. The children
        come first: after a crash in between the same news is found again, and `source` tells what is there already. Only
        a plan that waits for approval goes back to Planning before them, so that no piece is approved without a verdict.
        `review` becomes what the pull request waits for once this news is answered, for a round that ends without a fix."""
        import github  # it imports this module

        number = pr["number"]
        if card["status"] == "planned":
            self.update(card, "--status", "planning")
        there = {meta(child).get("source") for child in self.tasks(card)}
        for one in news:
            if one.id in there:
                continue
            first, _, rest = one.text.strip().partition("\n")
            title = fit(first if len(first) <= 200 else f"{first[:199]}…", 440)  # leaves room for the titles made from it
            if title != first:
                rest = one.text
            bd(
                card["list"], "create", f"--title={title.strip() or '(no text)'}", "--parent", card["id"], "--status", "planned", "--labels", "feedback",
                "--metadata", json.dumps({"from": one.who, "source": one.id} | ({"reply_to": f"{number} {one.reply_to}"} if one.reply_to else {})), "--body-file", "-", "--silent",
                stdin="\n\n".join(filter(None, (rest.strip(), one.place, one.url))),
            )
        seen = f"{number} {news[-1].at}"
        answered = github.read(card | {"metadata": meta(card) | {"seen": seen}}, pr)
        fields = {"job": "prepare", "seen": seen, "news": None, "review": answered.label}
        if "job" not in meta(card):  # what a stopped reviewer left would be woken as the preparer, with tools that write
            if worker := meta(card).get("worker"):
                self.workers.stop(worker)
                stop_processes(worker)
            fields |= self.forget()
        args = []
        if in_round(card):
            log(f"{card['id']}: {len(news)} more pieces of feedback on #{number}")
        else:
            old = [label for label in labels(card) if label.startswith("feedback ")]
            fields |= {"feedback": 1 + max((int(label.split()[1]) for label in old), default=0), "from": "in_review"}
            fields |= dict.fromkeys(("go", "to", "back", "approved"))
            args = [*(f"--remove-label={label}" for label in old), f"--add-label=feedback {fields['feedback']}"]
            if card["issue_type"] != "epic":
                args += ["--type", "epic"]
            log(f"{card['id']}: feedback {fields['feedback']}, {len(news)} pieces on #{number}")
        self.update(card, "--status", "planning", *args, **fields)
        self.events.put(None)

    def not_studied(self, card):
        return [c for c in self.tasks(card) if "feedback" in labels(c) and c["status"] == "planned" and "verdict" not in meta(c)]

    def end_round(self, card):
        """Everything was studied: the user gets the plan. With auto approve he only gets the questions, before it."""
        children = self.tasks(card)
        if any(c["status"] == "mine" for c in children):
            return
        planned = [c for c in children if c["status"] == "planned"]
        asked = [c["id"] for c in planned if meta(c).get("verdict") == "question" and "answered" not in meta(c)]
        if asked and may_approve_itself(card):
            log(f"{card['id']}: waits for an answer to {', '.join(asked)}")
            bd(card["list"], "update", *asked, "--status", "mine")
        elif planned:
            log(f"{card['id']}: the plan for its feedback is ready")
            self.update(card, "--status", "planned")
        else:
            log(f"{card['id']}: the feedback asks for nothing")
            self.update(card, "--status", "in_review", feedback=None, **{"from": None})
        self.events.put(None)

    def post_replies(self, issues, row):
        """Posts what the user approved. reply() finds one that is on GitHub already, so a crash before the save posts nothing
        twice. One he took back is only looked for: it may have been sent at that moment."""
        import github  # it imports this module

        for piece in issues.values():
            card = issues.get(piece.get("parent"))
            m = meta(piece)
            if card is None or card["status"] == "dropped" or owner(card, row) != PROFILE:
                continue
            if "posted" in m and "feedback" in labels(piece) and ("post" in m or piece["status"] in ("planned", "mine")):
                self.update(piece, "--status", "closed", post=None)  # an undo or approval wrote over it while it was saved
                continue
            if "post" not in m:
                continue
            back = piece["status"] != "closed"
            key = f"{piece['id']} {'taken back' if back else 'reply'}"
            tries, retry_at = self.failed.get(key, (0, 0))
            if time.time() < retry_at:
                self.look_again(retry_at)
                continue
            now = {i["id"]: i for i in bd_json(piece["list"], "show", card["id"], piece["id"])}
            if any(now[i["id"]]["status"] != i["status"] for i in (card, piece)) or meta(now[piece["id"]]) != m:
                self.events.put(None)  # the user did something meanwhile
                continue
            taken = {str(meta(i)["posted"]) for i in issues.values() if "posted" in meta(i)}
            try:
                posted = github.reply(row["source"], m["reply_to"], piece["title"], m["reply"], m["post"], taken, only_find=back)
            except (CommandError, ValueError, KeyError, TypeError) as error:  # all but the first: no answer in JSON
                tries += 1
                log(f"{piece['id']}: {'cannot see whether its reply is on GitHub' if back else 'its reply is not posted'} ({tries}): {error!r}")
                if tries < 3 or back or self.fresh(piece)["status"] != "closed":
                    self.failed[key] = (tries, time.time() + POLL * min(tries, 3))
                    self.look_again(time.time() + POLL * min(tries, 3))
                    continue
                self.failed.pop(key)
                number = m["reply_to"].split()[0]
                bd(
                    piece["list"], "create", f"Post a reply to {m['from']} on #{number} yourself", "--parent", card["id"], "--status", "mine", "--body-file", "-",
                    stdin=f"It could not be posted. Close this when it is on GitHub.\n\nThey wrote: {piece['title']}\n\nThe reply:\n\n{m['reply']}\n\nThe error:\n\n{error}",
                )
                self.update(piece, post=None, posted="by the user")
                self.events.put(None)
                continue
            for what in ("reply", "taken back"):
                self.failed.pop(f"{piece['id']} {what}", None)
            if posted is None:
                log(f"{piece['id']}: its reply was taken back")
                self.update(piece, post=None, reply=None)
                continue
            log(f"{piece['id']}: its reply is on GitHub, {posted}")
            self.update(piece, "--status", "closed", post=None, posted=posted)  # an undo meanwhile planned it again
            if back:
                self.events.put(None)  # end_empty_rounds()

    def end_empty_rounds(self, issues, row):
        """An undo of an approval without fixes that came too late: all its replies turned out to be on GitHub, so the card
        goes back to In review. After an approval with fixes the user decides, as their commits may be left. `from` is gone
        after an undo; a plan that still has it is one a planner is writing."""
        def needed(child):
            return child["status"] not in NOT_NEEDED and (child["status"] != "mine" or "feedback" in labels(child))

        left = {i.get("parent") for i in issues.values() if needed(i)}
        posted = {i.get("parent") for i in issues.values() if "posted" in meta(i)}
        for card in issues.values():
            if card["status"] != "planned" or card["id"] not in posted - left or not (in_round(card) or "from" not in meta(card)) or "undone" in meta(card) or owner(card, row) != PROFILE:
                continue
            lock = move_lock(card["id"])
            if not lock.take():  # the user moves it right now
                self.look_again(time.time() + 10)
                continue
            try:
                now = self.fresh(card)
                if now["status"] == "planned" and meta(now) == meta(card) and not any(map(needed, self.tasks(card))):
                    log(f"{card['id']}: its replies were on GitHub before they were taken back")
                    release(card["list"], row, now, [], "review", meta(now).get("auto"), None)
                    self.events.put(None)
            finally:
                lock.free()

    def follow_drafts(self, card, found):
        """Moves a card out of Deferred when one of its pull requests is no draft any more, or none is open."""
        now = self.fresh(card)
        if now["status"] != "deferred" or meta(now) != meta(card):  # the user did something meanwhile
            return
        left = [one for one in found if one.state != "merged"]
        if not left and all(c["status"] in NOT_NEEDED for c in self.tasks(card)):
            self.close_merged(card, found[-1].pr)
            return
        first = next((at for at, one in enumerate(left) if one.state == "open"), 0)
        left = left[first:]  # like in review, the next open one takes the place of a closed one
        lowest = left[0] if left else found[-1]
        rest = [str(one.pr["number"]) for one in left[1:]]
        fields = {}
        if [str(meta(card)["pr"]), *stack_of(card)] != [str(lowest.pr["number"]), *rest]:
            fields = {"pr": lowest.pr["number"], "stack": " ".join(rest) or None}
        # one that is merged and waits for QA is still `open` here
        ready = any(one.state == "open" and (one.pr["state"] == "MERGED" or not one.pr["isDraft"]) for one in left)
        status = []
        if ready or lowest.state != "open":
            status = ["--status", "in_review"]
            fields |= {"drafts": None, "from": None, "review": lowest.label if left else "unmerged"}
        if fields:
            log(f"{card['id']}: {'moved to In review' if status else 'still only drafts'}, #{lowest.pr['number']} on GitHub: {fields}")
            self.update(card, *status, **fields)

    def next_of_stack(self, card, found):
        """The pull request of the card is done and the next one takes its place, without anything of the branch before."""
        branch, base, rest = meta(card).get("branch"), meta(card).get("base"), stack_of(card)
        if branch and found.state == "merged":  # GitHub does this only when the merged branch is deleted
            for number in rest:
                pr = own_pull_request({"metadata": {"pr": number}}, card["repo"])
                if pr and pr["state"] == "OPEN" and pr["baseRefName"] == branch:
                    self.set_base(card, pr, base)
        log(f"{card['id']}: #{found.pr['number']} is {found.state}, #{rest[0]} is next")
        old = ("look", "worktree", "branch", "base", "adopted", "round", "reviewed", "unreviewed", "merged", "fixes", "unpushed", "from", "to", "approved")
        self.update(card, pr=rest[0], stack=" ".join(rest[1:]) or None, **dict.fromkeys(old))
        self.poll_at = time.time()

    def remove_merged(self, card, pr):
        """Removes the worktree of a merged card. False when it has work that was not merged."""
        folder = meta(card).get("worktree")
        if folder and Path(folder).is_dir():
            if git(folder, "status", "--porcelain") or not holds(pr, folder, meta(card)["base"]):
                return False
            sh("wt", "-C", folder, "remove", "--foreground")
        return True

    def close_merged(self, card, pr):
        """Closes the card, unless its worktree has work that was not merged."""
        if not self.remove_merged(card, pr):
            return False
        log(f"{card['id']}: #{pr['number']} is merged")
        # `bd` counts dropped and todo tasks as open
        self.update(card, "--status", "closed", "--force", **dict.fromkeys(("worktree", "auto", "deploy", "review", "look", "drafts", "unpushed")))
        self.tell_finished(card)
        return True

    def tell_finished(self, card):
        if "notify" in labels(card):
            telegram(f"🟢 {card['id']} is finished: {card['title']}")

    def halt(self):
        """Puts every running worker away for a pause and returns what went wrong. A worker whose turn has just ended is
        left out: its answer is handled after the pause."""
        halted, errors = self.stop_all("Everything was paused and goes on now. Your work so far is committed; go on.", "everything is paused")
        # so that after the pause no other service gives its place to something new
        self.wait_for_place(None if limited(PROFILE) else min(halted, key=self.urgency, default=None))
        return errors

    def stop_all(self, why, reason):
        """Puts every running worker away, to be woken first and with `why`. Returns the wakes this and earlier stops left,
        and what went wrong."""
        self.halting = False  # first: a pause that arrives meanwhile sets it again
        self.still.clear()
        self.workers.stop_running()
        halted = []
        errors = []
        for name, row in lists().items():
            try:
                issues = self.own(name, row, "--has-metadata-key", "state")
            except CommandError as error:
                errors.append(f"{name}: {error}")
                continue
            for issue in issues:
                try:
                    if meta(issue)["state"] == "running" and meta(issue)["worker"] not in self.ended:
                        self.pause(issue, why, "paused", halted=meta(issue)["since"])
                        log(f"{issue['id']}: stopped, {reason}")
                    if "halted" in meta(issue):
                        halted.append({"epic": issue["epic"], "issue": issue, "wake": True})
                except (CommandError, RuntimeError) as error:
                    errors.append(f"{issue['id']}: {error}")
        for error in errors:
            log(error)
        self.halting = self.halting or bool(errors)
        return halted, errors

    def watch_limit(self):
        """Has a thread ask for the usage when a worker is refused, and look for a new login while the profile is at its
        limit. Without one of these nobody asks."""
        if self.asking or time.time() < self.ask_at:
            return
        if limited(PROFILE):
            look = self.look_for_login
        elif any(refused(transcript_of(worker)) for worker in self.workers.busy()):
            look = self.look_for_limit
        else:
            return

        def run():
            try:
                look()
            except Exception as error:
                log(f"the usage limit is not known: {error!r}")
            finally:
                # after its end a refused worker counts at once
                self.ask_at = min(time.time() + LIMIT_POLL, limited(PROFILE) or float("inf"))
                self.asking = False

        self.asking = True
        threading.Thread(target=run, daemon=True).start()

    def look_for_limit(self):
        until = limit_until(usage(PROFILE))
        if until and until > time.time() + LIMIT_MINUTES * 60:
            (STATES / PROFILE / "logins").unlink(missing_ok=True)
            self.change_limit(until)
            self.keep_logins(logins(PROFILE))

    def look_for_login(self):
        now = logins(PROFILE)
        path = STATES / PROFILE / "logins"
        if not path.exists():
            self.keep_logins(now)
        elif now != path.read_text():
            until = limit_until(usage(PROFILE))
            if limited(PROFILE):  # else the user ended it meanwhile
                self.change_limit(until)
            self.keep_logins(now)

    def keep_logins(self, text):
        write_whole(STATES / PROFILE / "logins", text)

    def change_limit(self, until):
        log(f"at the usage limit until {day_and_time(until)}" if until else "the usage limit is over")
        set_limit(PROFILE, until)
        self.events.put(None)

    def rest(self):
        """Ended subagents keep their memory until the session restarts, so it restarts when nothing runs."""
        if not self.workers.jobs or session_mb() < MAX_SESSION_MB:
            return
        states = [meta(i)["state"] for name, row in lists().items() for i in self.own(name, row, "--has-metadata-key", "state")]
        if "running" in states:
            return
        if not states:  # nobody has to be woken in this session any more
            (STATES / PROFILE / "session").unlink(missing_ok=True)
        log("restarting the session to free its memory")
        sh("systemctl", "--user", "restart", "--no-block", UNIT)
        time.sleep(60)  # systemd ends this process

    def update(self, issue, *argv, **fields):
        """Writes to `bd`; a field set to None is removed."""
        save(issue["list"], issue["id"], fields, *argv)
        issue["metadata"] = {k: v for k, v in {**meta(issue), **fields}.items() if v is not None}

    # ------------------------------------------------ one list

    def read(self, name, row):
        """Handles what changed in a list and returns the starts and wakes that wait for a free place."""
        from cards import column  # it imports this module

        def query(*argv):
            found = bd_json(name, *argv, "--limit", "0")
            for issue in found:
                issue.update(list=name, repo=row)
            return found

        # Includes tasks their worker already closed: it may still be running.
        for issue in query("list", "--all", "--metadata-field", "state=running"):
            self.check(issue, query)
            if meta(issue).get("state") == "running" and "make_room" in meta(issue) and meta(issue)["worker"] in self.workers.jobs:
                self.pause(issue)

        # without --all `bd` leaves out frozen statuses such as `mine`
        issues = {i["id"]: i for i in query("list", "--all")}
        self.put_away(issues, row)
        self.post_replies(issues, row)
        self.end_empty_rounds(issues, row)
        self.approve_plans(issues)
        self.make_rounds(issues)
        known = with_others(name, issues)
        family = defaultdict(list)
        for issue in issues.values():
            family[issue.get("parent")].append(issue)
        mine = [i for i in issues.values() if i["issue_type"] == "epic" and owner(i, row) == PROFILE and i["id"] not in self.busy]
        for epic in mine:
            if epic["status"] == "in_review" and {"below", "branch"} <= meta(epic).keys() and "merged" not in meta(epic):
                self.follow_below(epic, family[epic["id"]], known)
            elif released(epic) and not {"branch", "repeat"} & meta(epic).keys() and on_github(row):
                self.choose_below(epic, known, family)
        self.followed += [
            i for i in issues.values()
            if (i["status"] == "in_review" or in_round(i)) and (i["issue_type"] == "epic" or not i.get("parent")) and "pr" in meta(i) and on_github(row) and owner(i, row) == PROFILE
        ]
        self.drafts += [i for i in issues.values() if i["status"] == "deferred" and "drafts" in meta(i) and on_github(row) and owner(i, row) == PROFILE]
        ready = self.ready({i["id"] for i in query("ready")}, issues, known)
        waiting = self.to_study(issues, family, row)
        self.ideas += self.find_ideas(issues, row)
        self.in_open = self.in_open or any(
            card["status"] == "open" and not card.get("parent") and column(card, family[card["id"]], known) == "open" and not starts_later(card) and not hidden_until(card)
            for card in issues.values()
        )
        still = []
        for epic in filter(released, issues.values()):
            if owner(epic, row) != PROFILE:
                self.still.pop(epic["id"], None)
                continue
            children = query("list", "--all", "--parent", epic["id"])
            wanted = wanted_profile(epic, row)
            if wanted != PROFILE:
                if epic["id"] not in self.busy and all(meta(i).get("state") != "running" for i in (epic, *children)):
                    log(f"{epic['id']}: goes to the profile {wanted}")
                    self.update(epic, runs_on=wanted)
                continue
            if meta(epic).get("runs_on") != PROFILE:
                self.update(epic, runs_on=PROFILE)
            for issue in (epic, *children):
                if at := hidden_until(issue):
                    self.look_again(at)
            if at := starts_later(epic):
                self.still.pop(epic["id"], None)
                if at > time.time():  # else make_rounds() could not make the round and tries again
                    self.look_again(at)
                continue
            starts = self.feature(epic, children, known, ready)
            waiting += starts
            if any(not self.keeps_failing(s["issue"]) for s in starts) or any(meta(c).get("state") == "running" for c in children):
                self.still.pop(epic["id"], None)
            else:
                still.append(epic)
        if still and not limited(PROFILE):
            self.report_stuck(still, query("list", "--all"), ready)
        return waiting

    def to_study(self, issues, family, row):
        """The starts of preparers. A card with an open question waits for its answer."""
        starts = []
        for card in issues.values():
            if is_prework(card) or not to_prepare(card) or owner(card, row) != PROFILE or meta(card).get("state") == "running":
                continue
            if meta(card).get("runs_on") != (wanted := wanted_profile(card, row)):
                self.update(card, runs_on=wanted)
            if wanted == PROFILE and all(child["status"] != "mine" for child in family[card["id"]]):
                starts.append(self.job(card, card, wake="worker" in meta(card)))
        return starts

    def find_ideas(self, issues, row):
        """The cards for prework(), also one whose brief is not finished."""
        found = []
        for card in issues.values():
            m = meta(card)
            if card["status"] != "todo" or card.get("parent") or not row["checkout"]:
                continue
            wanted = wanted_profile(card, row)
            if is_prework(card):
                if owner(card, row) != PROFILE:
                    continue
                if wanted != PROFILE and m.get("state") != "running":
                    self.update(card, runs_on=wanted)
                    continue
            elif "job" in m or "state" in m or wanted != PROFILE or m.get("brief_of") == text_key(card):
                continue
            found.append(card)
        return found

    def prework(self, waiting, all_read):
        """While no service has approved work, a preparer writes a brief on one idea; it stops as soon as there is some."""
        if not self.places.take():
            return self.look_again(time.time() + 2)
        try:
            active = list(running())
            work = waiting or self.in_open or any(self.waiting_elsewhere()) or not all(map(is_prework, active))
            if work:
                for idea in self.ideas:
                    if meta(idea).get("state") == "running" and meta(idea)["worker"] in self.workers.jobs:
                        log(f"{idea['id']}: stopped, there is approved work")
                        self.pause(idea)
            elif not active and all_read and self.events.empty():  # an event may bring work
                self.write_brief()
        except (CommandError, RuntimeError) as error:
            log(f"prework: {error}")
            self.look_again(time.time() + 60)
        finally:
            self.places.free()
        return None

    def write_brief(self):
        """Goes on with a brief that was stopped, else begins the next one if the day has any left."""
        tries = lambda idea: self.refused.get(idea["id"], (0, ""))[0]  # noqa: E731
        ideas = sorted(self.ideas, key=lambda i: (tries(i), not is_prework(i), i["priority"], i["created_at"]))
        count = preworks_today()
        idea = next((i for i in ideas if is_prework(i) or count < PREWORKS), None)
        if idea is None:
            tomorrow = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
            return self.look_again(tomorrow.timestamp())
        if free_mb() < MIN_FREE_MB:
            return self.look_again(time.time() + 60)
        if not is_prework(idea):
            write_whole(PREWORKED, f"{datetime.now():%Y-%m-%d} {count + 1}")  # first: a crash after it must not allow one more
            old = ["--remove-label", "preworked"] if "preworked" in labels(idea) else []
            self.update(idea, *old, job="prework", runs_on=PROFILE, brief=None, brief_of=None)
        try:
            self.update(idea, studies=text_key(idea))
            self.start(idea, idea, wake="worker" in meta(idea))
            self.refused.pop(idea["id"], None)
        except (CommandError, RuntimeError) as error:
            self.refused[idea["id"]] = (tries(idea) + 1, str(error))
            raise
        return None

    def end_prework(self, idea):
        """With a brief or without: the same text is not studied again."""
        tag = ["--add-label", "preworked"] if "brief" in meta(idea) else []
        self.update(idea, *tag, **self.forget() | {"job": None, "brief_of": meta(idea)["studies"]})

    def ready(self, found, issues, known):
        """The tasks that may start. `found` is what `bd` says, which knows nothing of cards on top of others or in other lists."""
        from cards import cards_needed, unfinished  # it imports this module

        ready = set()
        for task in issues.values():
            epic = issues.get(task.get("parent"))
            if epic is None or not (task["id"] in found or (task["status"] == "open" and cards_needed([task, epic], known))):
                continue
            if not hidden_until(task) and not hidden_until(epic) and not unfinished(task, known) and not unfinished(epic, known):
                ready.add(task["id"])
        return ready

    # ------------------------------------------------ cards the user took back

    def put_away(self, known, row):
        """Stops the workers of cards that are not released any more and closes the pull requests of dropped ones."""
        for issue in known.values():
            epic = known.get(issue.get("parent"), issue)
            if owner(epic, row) != PROFILE:
                continue
            if not released(issue):
                self.still.pop(issue["id"], None)
            try:
                if "job" in meta(issue):
                    if not to_prepare(issue):
                        self.end_preparing(issue)
                elif epic["issue_type"] == "epic" and not may_work(epic) and meta(issue).get("state") not in (None, "parked", "together"):
                    log(f"{issue['id']}: stopped, {epic['id']} {'starts later' if released(epic) else 'is ' + epic['status']}")
                    self.pause(issue, "Your card was stopped and goes on now. Your work so far is committed. Read the task and its notes again first.")
                if "close_pr_at" in meta(issue):
                    self.close_pull_request(issue, row)
            except (CommandError, RuntimeError) as error:
                log(f"{issue['id']}: {error}")
                self.look_again(time.time() + 60)

    def end_preparing(self, card):
        """The user moved the card on, or a planner has it. One he put off or dropped is studied anew when it is back,
        unless all its feedback has a verdict."""
        m = meta(card)
        may_return = card["status"] in (*LATER, "dropped") and m["job"] == "prepare"
        if may_return and "worker" not in m:
            return
        if m.get("worker") in self.workers.jobs:
            self.workers.stop(m["worker"])
        log(f"{card['id']}: not studied any more, {'a planner has it' if m['job'] == 'stop' else 'it is ' + card['status']}")
        keep = may_return and ("feedback" not in m or self.not_studied(card))
        self.update(card, **self.forget() | ({} if keep else {"job": None}))

    def approve_plans(self, known):
        """Releases the plans that are ready and that the user allowed to start without him."""
        for issue in known.values():
            if issue["status"] not in ("planned", "open") or issue.get("parent") or not may_approve_itself(issue) or owner(issue, issue["repo"]) != PROFILE:
                continue
            found = find_card(issue["id"])
            if found.card["column"] != "planned" or any(c["status"] == "mine" for c in found.children):
                continue
            if issue["issue_type"] == "epic" and not to_release(found.name, issue["id"]):
                continue
            if unsettled(found.children):
                continue
            epic = bd_json(found.name, "show", epic_of(found.name, found.card, found.issue))[0]
            note = f"Permission, {today()}: moved to Open by itself, as the user allowed with auto approve"
            release(found.name, found.row, epic, to_release(found.name, epic["id"]), meta(epic).get("finish") or "review", after_approval(epic), note)
            log(f"{epic['id']}: its plan is ready, released by auto approve")
            self.events.put(None)

    def make_rounds(self, issues):
        """Makes the copies of the cards that repeat and whose time has come."""
        for card in list(issues.values()):
            if "repeat" not in meta(card) or not released(card) or owner(card, card["repo"]) != PROFILE or float(meta(card)["start_at"]) > time.time():
                continue
            lock = move_lock(card["id"])
            if not lock.take():  # the user moves it right now
                self.look_again(time.time() + 5)
                continue
            try:
                now = self.fresh(card)
                if now["status"] == card["status"] and meta(now) == meta(card):
                    self.make_round(card, issues)
                self.events.put(None)
            except CommandError as error:
                log(f"{card['id']}: its round is not made: {error}")
                self.look_again(time.time() + 60)
            finally:
                lock.free()

    def make_round(self, card, issues):
        """One copy, also when several rounds were missed. After a crash the same round goes on where it stopped."""
        from cards import NAMES  # it imports this module

        key, m = card["id"], meta(card)
        due = int(m["start_at"])
        day = when.full(datetime.fromtimestamp(due))
        copies = [i for i in issues.values() if meta(i).get("copy_of") == key]
        last = max(copies, key=lambda copy: meta(copy)["round_at"], default=None)
        tasks = [i for i in issues.values() if i.get("parent") == key and i["status"] in ("open", "in_progress", "blocked", "mine")]
        tasks.sort(key=lambda i: (i["created_at"], len(i["id"]), i["id"]))
        note = []
        if last is None or "making" in meta(last) or (meta(last)["round_at"] != due and last["status"] in ("closed", "dropped")):
            if tasks:
                self.copy_card(card, tasks, last if last and "making" in meta(last) else None, due, day)
            else:
                note = ["--append-notes", f"{SKIPPED} {day}: the card has no open tasks"]
        elif meta(last)["round_at"] != due:
            note = ["--append-notes", f"{SKIPPED} {day}: {last['id']} is still in {NAMES.get(last['status'], last['status'])}"]
        if note:
            log(f"{key}: {note[1]}")
        self.update(card, *note, start_at=int(when.every(m["repeat"], datetime.now())[1].timestamp()))

    def copy_card(self, card, tasks, begun, due, day):
        """Makes the copy, or completes the one that was `begun`, and releases it. Until then it is in Planning."""
        name, key, m = card["list"], card["id"], meta(card)
        fields = {k: m[k] for k in ("finish", "go", "auto", "profile", "runs_on") if k in m}
        link = {"copy_of": key, "round_at": due, "making": 1}
        copy = begun or bd_json(name, "create", card["title"], "--type", "epic", "--status", "planning", "--metadata", json.dumps(link))
        if begun:
            self.update(copy, **link)
        ids = {key: copy["id"]} | {task["id"]: f"{copy['id']}.{n}" for n, task in enumerate(tasks, 1)}
        notes = [line for line in (card.get("notes") or "").splitlines() if not line.startswith(SKIPPED)]
        notes.append(f"Permission, {today()}: the round of {day} of {key}, which the user set to repeat {m['repeat']}")
        rows = []
        made = datetime.now(UTC) - timedelta(seconds=len(tasks))
        for n, issue in enumerate((card, *tasks)):
            new = ids[issue["id"]]
            row = {k: issue[k] for k in ("title", "description", "design", "acceptance_criteria", "notes", "priority", "issue_type", "labels") if k in issue}
            row |= {"id": new, "status": "open" if issue["status"] == "in_progress" else issue["status"]}
            row["created_at"] = f"{made + timedelta(seconds=n):%Y-%m-%dT%H:%M:%SZ}"  # the tasks start in this order
            row["metadata"] = {k: meta(issue)[k] for k in ("check",) if k in meta(issue)}
            row["dependencies"] = [
                {"issue_id": new, "depends_on_id": ids.get(d["depends_on_id"], d["depends_on_id"]), "type": d["type"]} for d in issue.get("dependencies") or []
            ]
            if issue is card:
                row |= {"status": "planning", "notes": "\n".join(notes), "metadata": link}
                row["dependencies"].append({"issue_id": new, "depends_on_id": key, "type": "related"})
            if comments := bd_json(name, "comments", issue["id"]):
                row["comments"] = [{k: c[k] for k in ("author", "text", "created_at")} for c in comments]
            rows.append(json.dumps(row))
        # --allow-stale: a round that goes on writes the same rows again
        bd(name, "import", "--allow-stale", "-", stdin="\n".join(rows))
        copy |= {"list": name, "metadata": link}
        self.update(copy, "--status", "open", **fields, start_at=due, making=None, **{"from": "planned", "to": "open"})
        log(f"{key}: the round of {day} is {copy['id']}")

    def close_pull_request(self, issue, row):
        at = float(meta(issue)["close_pr_at"])
        if time.time() < at:
            return self.look_again(at)
        if issue["status"] != "dropped":  # its merge or deploy ended after the drop and closed it
            return self.update(issue, close_pr_at=None)
        found = [own_pull_request(issue, row), *(own_pull_request({"metadata": {"pr": number}}, row) for number in stack_of(issue))]
        if self.fresh(issue)["status"] != "dropped":  # he took it back meanwhile
            return None
        numbers = [str(pr["number"]) for pr in found if pr and pr["state"] == "OPEN"]
        if numbers:
            log(f"{issue['id']}: closes {', '.join(f'#{number}' for number in numbers)}")
            # approve() opens only these again
            self.update(issue, closed_pr=" ".join(dict.fromkeys([*closed_by_drop(issue), *numbers])))
        for number in numbers:
            sh("gh", "pr", "close", number, "-R", row["source"])
        self.update(issue, close_pr_at=None)

    # ------------------------------------------------ stuck features

    def report_stuck(self, epics, issues, ready):
        """A released feature that nothing moves becomes a question for the user, which is then what it waits for. One in
        progress of which a task is blocked by something outside goes to Blocked instead. One that only another card
        holds, also one in a round of feedback, stays where it is: nothing would take it out of Blocked when that card
        goes on or its drop is undone."""
        from cards import top, unfinished  # it imports this module

        known = with_others(epics[0]["list"], {i["id"]: i for i in issues})
        children = defaultdict(list)
        for issue in issues:
            children[issue.get("parent")].append(issue)
        for epic in epics:
            key = epic["id"]
            if self.moves(epic, known, children, ready):
                self.still.pop(key, None)
                continue
            outside = [c for c in children[key] if c["status"] == "blocked" and not unfinished(c, known)]
            block = outside and self.held(epic, known, children, ("blocked",))
            # it waits for another card; what waits for something dropped is red without a question, see needs_user()
            if not block and self.held(epic, known, children, ("blocked", "deferred", "dropped")):
                self.still.pop(key, None)
                continue
            facts = "\n".join(self.facts(i, known) for i in [epic, *children[key]] if i["status"] != "closed")
            before, since = self.still.get(key, (None, 0))
            if facts != before:
                since = time.time()
                self.still[key] = (facts, since)
            if time.time() < since + 60:  # the second look: a change can take several `bd` commands
                self.look_again(since + 60)
                continue
            if block:
                self.block(epic, outside)
                continue
            errors = "".join(f"\n{i['id']} does not start: {self.refused[i['id']][1]}" for i in [epic, *children[key]] if self.keeps_failing(i))
            log(f"{key}: stuck\n{facts}{errors}")
            needs = {n["id"]: n for i in [epic, *children[key]] if i["status"] not in NOT_NEEDED for n in unfinished(i, known)}
            left = "".join(
                f"It waits for {need['id']} ({need['title']}), which is in {need['status']}, but {card['id']} ({card['title']}) ends without it. "
                "Remove the dependency or drop this.\n\n"
                for need, card in ((n, known[top(n, known)]) for n in needs.values())
                if self.left_behind(need, card, known, children)
            )
            question = bd_json(
                epic["list"], "create", fit(f"Nothing moves: {epic['title']}"), "--parent", key, "--status", "mine", "--description",
                "No task of this feature runs, can start or waits for you. Change what holds it, for example set a task to open "
                f"or remove a dependency, then close this.\n\n{left}{facts}{errors}",
            )
            question |= {"parent": key, "list": epic["list"]}
            known[question["id"]] = question  # what waits for this feature waits for the same answer
            children[key].append(question)
            self.still.pop(key)

    def held(self, issue, known, children, by, seen=frozenset()):
        """Whether it is blocked by something outside `bd`, or depends on an issue or card with a status in `by`. A
        feature is when all that is left of it is."""
        from cards import top, unfinished  # it imports this module

        if issue["id"] in seen:
            return False
        seen |= {issue["id"]}
        needs = unfinished(issue, known)
        if issue["status"] == "blocked" and not needs:
            return True
        for need in needs:
            card = known[top(need, known)]
            look = [] if self.left_behind(need, card, known, children) else [need]
            if card is not need and card["status"] not in ("in_review", "closed"):
                look.append(card)
            if any(i["status"] in by or self.held(i, known, children, by, seen) for i in look):
                return True
        left = [c for c in children[issue["id"]] if c["status"] not in NOT_NEEDED] if issue["issue_type"] == "epic" else []
        return bool(left) and all(self.held(c, known, children, by, seen) for c in left)

    def left_behind(self, task, card, known, children):
        """Whether the card ends, or has ended, without this task of it: then nothing does the task, and the card does not
        turn red for what holds it. What waits for a dropped task is red itself."""
        from cards import still_needed  # it imports this module

        if task is card or task["status"] == "dropped":
            return False
        return card["status"] == "closed" or (task["status"] == "todo" and task not in still_needed(children[card["id"]], card["status"], known))

    def block(self, epic, tasks):
        from cards import reason  # it imports this module

        why = "; ".join(f"{c['title']}: {reason(c) or 'no reason noted'}" for c in tasks)
        log(f"{epic['id']}: blocked: {why}")
        self.update(epic, "--status", "blocked", "--append-notes", why, **{"from": "in_progress", "to": "blocked"})
        epic["status"] = "blocked"
        self.still.pop(epic["id"])
        telegram(f"🟠 {epic['id']} is blocked: {epic['title']}\n\n{why}")

    def moves(self, epic, known, children, ready):
        """Whether anything the feature needs, directly or through dependencies, runs, can start or waits for the user."""
        from cards import unfinished  # it imports this module

        todo = [epic["id"]]
        seen = set()
        while todo:
            key = todo.pop()
            issue = known.get(key)
            if key in seen or issue is None or (issue["status"] == "closed" and "state" not in meta(issue)):
                continue
            seen.add(key)
            parent = known.get(issue.get("parent"))
            if (self.moves_there(issue) if issue["list"] != epic["list"] else self.is_moving(issue, parent, children[key], known, ready)):
                return True
            todo += [n["id"] for n in unfinished(issue, known)]
            todo += [k for k in blockers(issue) if k in known and known[k]["status"] == "closed"]  # its worker may still run
            # a dependency in another feature waits for what holds that feature, but the end of a review or round does not start it
            if parent and not ((parent["status"] == "in_review" or in_round(parent)) and self.left_behind(issue, parent, known, children)):
                todo.append(parent["id"])
            if issue["issue_type"] == "epic":
                todo += [c["id"] for c in children[key] if c["status"] not in NOT_NEEDED]
        return False

    def moves_there(self, issue):
        """The same for one in another list: when it is stuck, that is told there."""
        return issue["status"] in ("open", "in_progress", "in_review", "mine") or in_round(issue)

    def is_moving(self, issue, parent, children, known, ready):
        state = meta(issue).get("state")
        if issue["status"] == "mine" or in_round(issue):
            return True
        if state == "running" or issue["id"] in self.busy:
            return True
        if starts_later(parent or issue) or hidden_until(issue):
            return True
        if self.keeps_failing(issue):
            return False
        if issue["issue_type"] == "epic":  # in review: the user has it
            return state is not None or issue["status"] == "in_review" or (released(issue) and finished(children))
        if parent is None or not released(parent):
            return False
        return can_go_on(issue, known) if state else issue["id"] in ready

    def keeps_failing(self, issue):
        return self.refused.get(issue["id"], (0, ""))[0] >= 3

    def facts(self, issue, known):
        needs = [f"{key} ({known[key]['status'] if key in known else 'unknown'})" for key in blockers(issue)]
        fields = {k: v for k, v in meta(issue).items() if k != "since"}  # a failed wake changes it
        return f"{issue['id']}: {issue['status']}, labels {labels(issue)}, depends on {needs}, {json.dumps(fields, sort_keys=True)}"

    # ------------------------------------------------ one feature

    def feature(self, epic, children, known, ready):
        """Starts for one feature. A task that is not `parallel` holds the feature's worktree while it runs or waits."""
        if epic["id"] in self.busy:
            return []
        if meta(epic).get("state") == "together":
            if "done" in meta(epic):
                self.take_over(epic)
            return []
        if {"below", "branch"} <= meta(epic).keys() and not self.follow_below(epic, children, known):
            return []
        if "worker" in meta(epic):  # under review
            return [self.job(epic, epic, wake=True)] if meta(epic)["state"] != "running" else []
        for task in children:
            if meta(task).get("state") in ("waiting", "parked", "paused") and task["status"] in ("todo", "dropped", *LATER):
                self.free_worktree(epic, task, children)
        if finished(children):
            return self.complete(epic, children)
        starts = []
        holder = None
        for task in children:
            state = meta(task).get("state")
            free = state is None or can_go_on(task, known)
            if state == "waiting" and not free:
                limit = float(meta(task)["since"]) + KEEP_WORKTREE
                if time.time() < limit:
                    self.look_again(limit)
                else:
                    save_work(self.folder(epic, task), task["title"])
                    self.update(task, state="parked", since=int(time.time()))
                    state = "parked"
            if state in HOLDS and "parallel" not in labels(task):
                holder = task
            if state in ("waiting", "parked", "paused") and free:
                starts.append(self.job(epic, task, wake=True))
            elif state is None and task["id"] in ready and task["status"] != "mine" and task["issue_type"] != "epic":
                starts.append(self.job(epic, task))
        update = str(meta(epic).get("update", "")).partition(" ")[0]
        if any(s["issue"]["id"] == update for s in starts):  # the other tasks need what it brings
            starts = [s for s in starts if s["issue"]["id"] == update]
        if holder is None:
            return starts
        for start in starts:
            if "now" in labels(start["issue"]) and meta(holder)["state"] == "running":
                start["instead_of"] = holder
        return [s for s in starts if s["alone"] or s["issue"] is holder or s["instead_of"]]

    def free_worktree(self, epic, task, children):
        """The user took the task back while its worker did not run: its work is committed and it holds up no other
        task. The worker of a task that is only put off is kept for when that is opened again."""
        m = meta(task)
        put_off = task["status"] in LATER
        if put_off and m["state"] == "parked":
            return
        others = [c for c in children if c is not task and "parallel" not in labels(c)]
        # else the changes are another worker's, or the user's
        if "parallel" in labels(task) or (not unchecked(epic) and all(meta(c).get("state") not in HOLDS for c in others)):
            save_work(self.folder(epic, task), task["title"])
        if put_off:
            self.update(task, state="parked", since=int(time.time()))
        else:
            log(f"{task['id']}: {m['worker']} is let go, the task is {task['status']}")
            self.update(task, "--assignee", "", **self.forget() | {"before": 1})

    def take_over(self, epic):
        """The user is done with the changes he made with `pair`: from here on it is a feature like any other."""
        lock = pair_lock(epic["id"])
        if not lock.take():  # its session is still open
            return self.look_again(time.time() + 10)
        try:
            m = meta(epic)
            folder = self.folder(epic)
            if git(folder, "status", "--porcelain"):  # changed after he was done: it waits for him again
                return self.update(epic, done=None)
            left = dict.fromkeys(("state", "since", "together", "pair_pane", "done"))
            if git(folder, "rev-parse", "HEAD") == m["together"]:
                log(f"{epic['id']}: nothing changed together")
                return self.update(epic, "--status", "in_review", round=None, **left)
            title, _, text = m["done"].partition("\n")
            commits = git(folder, "log", "--reverse", "--format=- %h %s", f"{m['together']}..HEAD")
            text = f"{text.strip()}\n\nCommits:\n{commits}".strip()
            task = bd(epic["list"], "create", f"--title={title.strip()[:120]}", "--parent", epic["id"], "--body-file", "-", "--silent", stdin=text).strip()
            bd(epic["list"], "close", task, "--reason", "Changed together with the user")
            log(f"{epic['id']}: changed together, {task}")
            self.update(epic, "--status", "open", **left)
            self.events.put(None)
        finally:
            lock.free()

    def job(self, epic, issue, wake=False):
        return {"epic": epic, "issue": issue, "alone": "parallel" in labels(issue), "wake": wake, "instead_of": None}

    # ------------------------------------------------ workers

    def check(self, issue, query):
        """Handles the end of a worker, if it has ended."""
        worker = meta(issue)["worker"]
        if worker in self.ended:
            self.settle(issue, self.ended[worker], query)
            del self.ended[worker]  # only now: when `bd` fails above, the next round handles it again

    def settle(self, issue, text, query):
        key = issue["id"]
        word, _, about = text.strip().rsplit("\n", 1)[-1].strip(" `*.").partition(" ")
        log(f"{key}: ended with {word if about == key else 'no answer'}")
        role = role_of(issue)
        if meta(issue).get("job") == "stop":
            self.end_preparing(issue)
        elif taken_back(issue) and role == "worker":
            self.update(issue, state="waiting", since=int(time.time()))
        elif about != key and limited(PROFILE):
            self.workers.jobs.pop(meta(issue)["worker"], None)  # there is no turn to stop
            self.pause(issue, "Your profile was at its usage limit and goes on now. Look at what is done and finish the rest.", "paused", halted=meta(issue)["since"])
        elif about != key:
            self.no_answer(issue, "You stopped without your one line. Look at what is done and finish the rest.")
        elif is_prework(issue) and word == "done":
            if "brief" in meta(issue):
                self.end_prework(issue)
            else:
                self.no_answer(issue, "The brief is not on the card yet. Write it with `card` and `brief`.")
        elif role == "preparer":
            if word == "done" and (left := self.not_studied(issue)):
                ids = ", ".join(c["id"] for c in left)
                if all(datetime.fromisoformat(c["created_at"]).timestamp() >= float(meta(issue)["since"]) for c in left):
                    self.update(issue, state="paused", since=int(time.time()), question=f"More feedback came in meanwhile. Go through it too: {ids}")
                else:
                    self.no_answer(issue, f"These pieces of feedback have no verdict yet: {ids}")
            elif word == "done":
                self.update(issue, job=None, **self.forget())
                if in_round(issue):
                    self.poll_at = 0  # it goes on only when nothing new was said meanwhile
            elif word == "failed":
                self.next_level(issue, 2)
            else:
                self.no_answer(issue, f"`{word}` is not one of the answers.")
        elif issue["issue_type"] == "epic":
            self.reviewed(issue, word, query)
        elif word == "done":
            epic = self.parent(issue)
            if git(self.folder(epic, issue), "status", "--porcelain"):
                self.no_answer(issue, "The worktree has uncommitted changes. Commit or remove them.")
            elif "reply_to" in meta(issue) and not isinstance(meta(issue).get("reply"), str):
                self.no_answer(issue, f"The reply to {meta(issue)['from']} is missing. Write it as JSON:\n{reply_command(key)}")
            else:
                # one that depends on the card below is closed before that card
                self.update(issue, "--status", "closed", "--force", **self.forget())
        elif word == "blocked":
            epic = self.parent(issue)
            if "quick" in labels(epic):
                self.stop_quick(epic, issue)
            else:
                self.update(issue, "--status", "blocked", state="waiting", since=int(time.time()))
        elif word == "failed":
            self.next_level(issue, 2)
        else:
            self.no_answer(issue, f"`{word}` is not one of the answers.")

    def forget(self):
        return dict.fromkeys(OF_WORKER)

    def fresh(self, issue, key=None):
        found = bd_json(issue["list"], "show", key or issue["id"])[0]
        return found | {"list": issue["list"], "repo": issue["repo"]}

    def parent(self, task):
        return self.fresh(task, task["parent"])

    def no_answer(self, issue, question):
        """Woken once with a question; the second time a fresh worker takes over."""
        if "nudged" not in meta(issue):
            self.update(issue, nudged=1, state="paused", since=int(time.time()), question=question)
        else:
            self.next_level(issue, int(meta(issue).get("level", 0)) + 1)

    def next_level(self, issue, level):
        if is_prework(issue):  # nobody asked for it, so it is no question to the user either
            self.end_prework(issue)
        elif int(meta(issue).get("level", 0)) >= 2:
            self.ask_user(issue)
        else:
            self.replace(issue, level)

    def replace(self, issue, level):
        log(f"{issue['id']}: a fresh worker takes over")
        back = ["--status", "open", "--assignee", ""] if role_of(issue) == "worker" else []
        self.update(issue, *back, **self.forget() | {"level": level, "before": 1})
        self.events.put(None)

    def ask_user(self, issue):
        role = role_of(issue)
        epic = self.parent(issue) if role == "worker" else issue
        if "quick" in labels(epic) and role != "preparer":
            return self.stop_quick(epic, issue)
        question = bd_json(
            issue["list"], "create", fit(f"Agents are stuck: {issue['title']}"), "--parent", epic["id"], "--status", "mine",
            "--description", f"Three workers could not finish {issue['id']}; their notes are on it. Close this when they can go on.",
        )
        if issue is epic:
            self.update(epic, **self.forget())  # its open question keeps the card from a new reviewer or preparer
        else:
            bd(issue["list"], "dep", "add", issue["id"], question["id"])
            self.update(issue, "--status", "blocked", **self.forget() | {"worker": meta(issue)["worker"], "state": "parked", "since": int(time.time())})

    def stop_quick(self, epic, issue):
        if issue is epic:
            self.update(epic, **self.forget())
            self.to_review(epic, unfinished=True, unreviewed=1)
        else:
            self.update(issue, "--status", "blocked", **self.forget())
            self.to_review(epic, unfinished=True)

    # ------------------------------------------------ starting

    def fill(self, starts):
        """Gives free places to the most urgent starts. `now` pauses the newest worker for its place."""
        if not starts:
            return self.wait_for_place(None)
        if not self.places.take():
            return self.look_again(time.time() + 2)
        try:
            self.give_places(starts)
        finally:
            self.places.free()

    def give_places(self, starts):
        starts.sort(key=self.urgency)
        used = set()  # worktrees given away in this round
        for start in starts:
            place = start["issue"]["id"] if start["alone"] else start["epic"]["id"]
            if place in used:
                continue
            if any(other < self.urgency(start) for other in self.waiting_elsewhere()):
                self.wait_for_place(start)
                return self.look_again(time.time() + 5)
            if start["instead_of"]:
                self.pause(start["instead_of"])
            active = self.active()
            limit = max_workers()
            if len(active) >= limit and not to_prepare(start["issue"]):
                self.make_room(active, limit, "now" in labels(start["issue"]))
                active = self.active()
            free = free_mb()
            if len(active) >= limit or free < MIN_FREE_MB:
                # A place can come free without an event: a worker waits for its own test run, memory is freed.
                log(f"{start['issue']['id']}: waits for a place: {len(active)} of {limit} running, {free} MB free")
                self.wait_for_place(start, "memory" if free < MIN_FREE_MB else "place")
                return self.look_again(time.time() + 60)
            used.add(place)
            try:
                self.start(start["epic"], start["issue"], start["wake"])
                if "start_at" in meta(start["epic"]) and meta(start["issue"]).get("state") == "running":
                    self.update(start["epic"], start_at=None)
                self.refused.pop(start["issue"]["id"], None)
            except (CommandError, RuntimeError) as error:
                tries = self.refused.get(start["issue"]["id"], (0, ""))[0] + 1
                self.refused[start["issue"]["id"]] = (tries, str(error))
                log(f"{start['issue']['id']}: not started: {error}")
                self.look_again(time.time() + 60)
        self.wait_for_place(None)
        return None

    def urgency(self, start):
        """Sorts the most urgent start first, also between the services."""
        issue = start["issue"]
        halted = float(meta(issue).get("halted", "inf"))
        due = float(meta(start["epic"]).get("start_at", "inf"))  # a card whose time has come is before all that has none
        return [to_prepare(issue), "now" not in labels(issue), halted, due, issue["priority"], not start["wake"], issue["created_at"]]

    def wait_for_place(self, start, why=None):
        """Tells the other services which start waits here, so that a free place goes to the most urgent one of all, and
        the user what it waits for: `place`, `memory` or, behind a more urgent start or a pause, None."""
        self.waiting.file.truncate(0)
        if start:
            self.waiting.file.write(json.dumps({"urgency": self.urgency(start), "for": why}))
            self.waiting.file.flush()

    def waiting_elsewhere(self):
        for profile in PROFILES:
            if profile != PROFILE and (start := waiting_start(profile)):
                yield start["urgency"]

    def make_room(self, active, limit, urgent):
        """Pauses preparers, and for an urgent start then the newest workers that are not urgent, until there is a free
        place, or has their own service pause them."""
        leaving = [i for i in active if "make_room" in meta(i)]
        others = [i for i in active if "make_room" not in meta(i) and (to_prepare(i) or (urgent and "now" not in labels(i)))]
        missing = len(active) - len(leaving) - limit + 1
        if missing > len(others):  # it would wait all the same
            return
        for issue in sorted(others, key=lambda i: (to_prepare(i), float(meta(i)["since"])), reverse=True)[: max(0, missing)]:
            if meta(issue)["worker"] in self.workers.jobs:
                self.pause(issue)
            else:
                self.update(issue, make_room=1)

    def active(self):
        return [issue for issue in running() if not self.workers.own_job(meta(issue)["worker"])]

    def pause(self, issue, why="You were paused for something urgent. Your work so far is committed; go on.", state="parked", **fields):
        if meta(issue)["state"] == "running" and meta(issue)["worker"] in self.workers.jobs:
            self.workers.stop(meta(issue)["worker"])
        if "worker" in meta(issue):
            stop_processes(meta(issue)["worker"])
        if role_of(issue) == "worker":
            save_work(self.folder(self.parent(issue), issue), issue["title"])
        elif role_of(issue) == "preparer":
            why = "You were paused. Read the card again, it may have changed, and go on; your notes are on it."
        self.update(issue, state=state, since=int(time.time()), make_room=None, question=meta(issue).get("question", why), **fields)

    def tell(self, issue, text):
        answers = {"worker": "`done`, `blocked` or `failed`", "feature-reviewer": "`pass` or `fix`", "preparer": "`done` or `failed`"}[role_of(issue)]
        return f"{text}\nSend no message to anyone. End with one line: {answers} and {issue['id']}."

    def start(self, epic, issue, wake):
        role = role_of(issue)
        if role == "preparer":
            if not to_prepare(self.fresh(issue)):  # a planner took it up since this round began
                return
            folder = self.folder_to_read(epic)
        else:
            if unchecked(epic):
                self.folder_of_pull_request(epic)
            folder = self.folder(epic, issue)
        if paused() or limited(PROFILE):
            return
        m = meta(issue)
        claim = ["--claim"] if role == "worker" else []  # with the state in one command: a claimed task without one is never started
        if role == "worker" and issue["status"] in ("blocked", "closed"):  # `bd` does not claim these
            bd(issue["list"], "update", issue["id"], "--status", "open")
        now = int(time.time())
        if wake:
            text = with_said(issue, m.get("question") or "You can go on: what you waited for is done. Read the task again first.")
            self.update(issue, *claim, state="running", since=now, question=None, said=None, make_room=None, halted=None)
            log(f"{issue['id']}: wake {m['worker']}")
            try:
                found = self.workers.wake(m["worker"], self.tell(issue, text), self.events)
            except Exception:
                self.update(issue, state="paused", question=m.get("question"), said=m.get("said"), halted=m.get("halted"))
                raise
            if not found:
                self.replace(issue, int(m.get("level", 0)))
            return
        level = int(m.get("level", 0))
        kind = {"worker": "Task", "feature-reviewer": "Epic", "preparer": "Card"}[role]
        text = f"Worktree: {folder}\n{kind}: {issue['id']}"
        if "adopted" in meta(epic) and role != "preparer":
            text += (
                f"\nThis feature changes the pull request #{meta(epic)['pr']}, from the branch {meta(epic)['branch']} into {meta(epic)['base']}. "
                "Its commits go to that branch, and its worker updates the body of that pull request. Open another one only when the task says so."
            )
        if "below" in meta(epic) and role != "preparer":
            base = meta(epic)["base"]
            text += (
                f"\nThis feature is built on the branch {base} of the card {meta(epic)['below']}, which is not merged yet. Its base branch is {base}: "
                f"its pull request goes into that (gh pr create --base {base}) and has nothing of that card. "
                "What depends on that card can start and end now; `bd close` takes such a task with --force."
            )
        if "feedback" in labels(issue) and "answer" in m:  # without a verdict it is the user's, given before the preparer came to it
            plan = "The user himself says about it" if "answered" in m else "The user approved this plan for it"
            text += f"\nThis is feedback on a pull request, from {m['from']}. {plan}:\n{m['answer']}\n"
        if "feedback" in labels(issue) and "reply_to" in m:
            text += (
                f"\nBefore you close it, write the reply to {m['from']} as the user would, in one or two sentences: what changed, or why nothing did. "
                f"He reads it before it is posted word for word. Write it as JSON:\n{reply_command(issue['id'])}"
            )
        if stays_local(epic) and role != "preparer":
            text += (
                "\nThis card answers feedback, and the user looks at the changes before anybody else sees them. So commit, but do not push, and write nothing "
                "on GitHub: no reply, no comment, no change to a pull request. This counts also where your rules or the task say to push."
            )
        if is_prework(issue):
            text += "\nThis card is an idea: write its brief."
        if "before" in m:
            text += "\nAnother worker started on it and is gone. Read its notes and what it changed first."
        if comments := bd_json(epic["list"], "comments", epic["id"]):
            text += "\n\nThe comments on the card, oldest first:" + "".join(f"\n\n{c['author']}, {c['created_at'][:10]}:\n{c['text']}" for c in comments) + "\n"
        # Written before the start: a crash in between finds no such worker, and the task gets a new one.
        worker = f"{issue['id'].replace('.', '-')}-{now}"
        self.update(issue, *claim, worker=worker, state="running", since=now)
        log(f"{issue['id']}: start {worker} in {folder}")
        try:
            self.workers.start(worker, self.tell(issue, text), role, level == 2, self.events)
        except Exception:
            back = ["--status", "open", "--assignee", ""] if role == "worker" else []
            self.update(issue, *back, worker=None, state=None, since=None)
            raise

    # ------------------------------------------------ worktrees

    def folder(self, epic, issue=None):
        """The feature's worktree, or the task's own for a parallel task; made on first use."""
        alone = issue is not None and "parallel" in labels(issue)
        owner = issue if alone else epic
        if folder := worktree_of(owner, epic["repo"]):
            return folder
        if not alone and "pr" in meta(epic) and "branch" not in meta(epic):
            return self.folder_of_pull_request(epic)
        checkout, remote = self.fetched_checkout(epic)
        stacked = {}
        if alone:
            self.folder(epic)
            base = meta(epic)["branch"]
        elif "below" in meta(epic):
            base = meta(self.fresh(epic, meta(epic)["below"]))["branch"]
            stacked = {"below_at": git(checkout, "rev-parse", f"refs/heads/{base}")}
        else:
            base = self.main_branch(checkout)
        taken = set(git(checkout, "for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads").split())
        taken |= {ref.removeprefix("origin/") for ref in git(checkout, "for-each-ref", "--format=%(refname:lstrip=2)", "refs/remotes/origin").split()}
        slug = "-".join(re.findall(r"[a-z0-9]+", owner["title"].lower()))[:40].strip("-") or "task"
        wanted = branch = meta(owner).get("branch") or f"feat/{slug}"
        number = 2
        while branch in taken:
            branch = f"{wanted}-{number}"
            number += 1
        start = base if alone or stacked or not remote else f"origin/{base}"
        sh("wt", "-C", checkout, "switch", "--create", branch, "--base", start, "--no-cd", "--yes")
        folder = git(checkout, "for-each-ref", "--format=%(worktreepath)", f"refs/heads/{branch}")
        self.update(owner, worktree=folder, branch=branch, base=base, **stacked)
        return folder

    def folder_to_read(self, card):
        """The card's worktree if it has one, else the main checkout: a preparer changes nothing in it."""
        folder = worktree_of(card, card["repo"]) or card["repo"]["checkout"]
        if not folder:
            raise CommandError(f"the list {card['list']} has no checkout on this machine")
        return folder

    def fetched_checkout(self, epic):
        """The checkout of the repo, and whether it has a remote."""
        checkout = epic["repo"]["checkout"]
        if not checkout:
            raise CommandError(f"the list {epic['list']} has no checkout on this machine")
        remote = "origin" in git(checkout, "remote").split()
        if remote:
            git(checkout, "fetch", "--quiet", "origin")
        return checkout, remote

    def folder_of_pull_request(self, epic):
        """The worktree of the branch of a pull request that was there before the card, up to date with GitHub; every round
        of changes begins here. What the user has there and GitHub does not is never touched."""
        checkout, _ = self.fetched_checkout(epic)
        number = meta(epic)["pr"]
        pr = json.loads(sh("gh", "pr", "view", str(number), "-R", epic["repo"]["source"], "--json", "state,headRefName,baseRefName,isCrossRepository"))
        branch = pr["headRefName"]
        if pr["state"] != "OPEN":
            raise CommandError(f"#{number} is {pr['state'].lower()}, so no changes can go into it")
        if pr["isCrossRepository"]:
            raise CommandError(f"#{number} comes from a fork, and the dispatcher only works on branches of {epic['repo']['source']}")
        if branch == self.main_branch(checkout):
            raise CommandError(f"#{number} comes from {branch}, the main branch, which no worker may change")
        theirs, ours = f"refs/remotes/origin/{branch}", f"refs/heads/{branch}"
        if not git(checkout, "for-each-ref", ours):
            git(checkout, "branch", "--quiet", "--track", branch, theirs)
        folder = git(checkout, "for-each-ref", "--format=%(worktreepath)", ours)
        if folder and Path(folder).resolve() == Path(checkout).resolve():
            raise CommandError(f"the branch {branch} of #{number} is checked out in {folder}, which no worker may use; switch that to another branch")
        if folder and Path(folder).is_dir() and git(folder, "status", "--porcelain"):
            raise CommandError(f"{folder} has changes that are not committed; commit and push them, or remove them, before a worker changes #{number}")
        pushed = has_commit(checkout, theirs, ours)
        if not pushed and meta(epic).get("round") != "again":  # else the workers of the round made commits before it was taken back
            raise CommandError(f"the branch {branch} in {folder or checkout} has commits that are not on GitHub; push them, or remove them, before a worker changes #{number}")
        if not folder or not Path(folder).is_dir():
            sh("wt", "-C", checkout, "switch", branch, "--no-cd", "--yes")
            folder = git(checkout, "for-each-ref", "--format=%(worktreepath)", ours)
        if pushed:
            git(folder, "merge", "--quiet", "--ff-only", theirs)
        self.update(epic, worktree=folder, branch=branch, base=pr["baseRefName"], adopted=1, round="on")
        return folder

    def main_branch(self, checkout):
        return sh("wt", "-C", checkout, "config", "state", "default-branch").strip()

    # ------------------------------------------------ cards built on another card

    def choose_below(self, epic, known, family):
        """Finds the card in review that this one is built on, as long as it has no branch. Of several it takes the one on
        top of the most others; it still waits until the rest is merged."""
        from cards import holding, still_needed, underneath  # it imports this module

        issues = [epic, *still_needed(family[epic["id"]], epic["status"], known)]
        needs = [need for issue in issues for key in blockers(issue) if key in known and (need := holding(key, epic["id"], known))]
        fit = {
            need["id"]: need for need in needs
            if need["status"] == "in_review" and need["issue_type"] == "epic" and need["list"] == epic["list"]
            and {"branch", "pr"} <= meta(need).keys() and finished(family[need["id"]]) and not stays_local(need)
        }
        below = max(fit, key=lambda key: len(fit.keys() & underneath(fit[key], known)), default=None)
        if "pr" in meta(epic):  # its branch is there already, and built on something else
            below = None
        if below != meta(epic).get("below"):
            self.update(epic, below=below)

    def follow_below(self, epic, children, known):
        """Keeps a card up to date with the one it is built on, between the turns of its workers. Returns whether it may go on."""
        from cards import PUT_AWAY, cards_needed  # it imports this module

        key = meta(epic)["below"]
        below = known.get(key, {"id": key, "title": key, "status": "gone"})
        needed = key in cards_needed([epic, *children], known)
        if needed and below["status"] in PUT_AWAY:
            return False
        if any(c["id"] == meta(epic).get("below_ask") and c["status"] != "closed" for c in children):
            return False
        if "worker" in meta(epic) or any(meta(c).get("state") in HOLDS and "parallel" not in labels(c) for c in children):
            return True
        failing = f"{epic['id']} below"
        tries, retry_at = self.failed.get(failing, (0, 0))
        if time.time() < retry_at:
            self.look_again(retry_at)
            return False
        try:
            if below["status"] != "gone" and meta(below).get("branch") != meta(epic)["base"]:  # that card went on to the next of its stack
                good = self.leave_merged(epic, children, self.before_next(epic, below))
            elif below["status"] == "closed" or (below["status"] == "in_review" and "merged" in meta(below)):
                good = self.leave_merged(epic, children, below)
            elif not needed:
                good = self.leave_unmerged(epic, children, below)
            else:
                # a push of this card would bring what the one below has only here to GitHub
                good = below["status"] != "in_review" or stays_local(below) or self.new_version(epic, children, below)
            self.failed.pop(failing, None)
            return good
        except CommandError as error:
            tries += 1
            log(f"{epic['id']}: not brought together with {key} ({tries}): {error}")
            self.failed[failing] = (tries, time.time() + 60 * tries)
            self.look_again(time.time() + 60 * tries)
            if tries >= 3:
                self.failed.pop(failing)
                about = f"{epic['id']} is built on {key}, and bringing the two together failed.\n\n{error}\n\nClose this to try again."
                question = bd(epic["list"], "create", fit(f"Could not follow {below['title']}"), "--parent", epic["id"], "--status", "mine", "--description", about, "--silent")
                self.update(epic, below_ask=question.strip())
            return False

    def before_next(self, epic, below):
        """The card below as it was while its pull request was the one that this card is built on."""
        was = {"branch": meta(epic)["base"]}
        pr = own_pull_request({"metadata": was}, below["repo"])
        return below | {"metadata": was | {"base": pr["baseRefName"] if pr else self.main_branch(epic["repo"]["checkout"])}}

    def new_version(self, epic, children, below):
        """A task for what the card below got since."""
        folder = self.folder(epic)
        m = meta(epic)
        branch = meta(below)["branch"]
        head = git(folder, "rev-parse", f"refs/heads/{branch}")
        if head == m["below_at"]:
            return True
        if has_commit(folder, "HEAD", head):
            self.update(epic, below_at=head, update=None)
            return True
        task, _, version = m.get("update", "").partition(" ")
        if version == head or any(c["id"] == task and c["status"] not in ("closed", "dropped") for c in children):
            return True
        self.add_update(
            epic, children, f"Update to the new version of {below['title']}",
            f"This feature is built on the branch {branch} of {below['id']}, which changed. Merge its commit {head} (git merge {head}), "
            "make this feature work with it and push. Merge nothing newer from the local branch: that may not be meant for GitHub yet. "
            f"If that branch is gone, its card is merged: merge the base branch of this card. {KEEP_BOTH}", head,
        )
        return False

    def leave_merged(self, epic, children, below):
        """The card below is merged: from here on this one is built on what that was merged into."""
        folder = self.folder(epic)
        before = git(folder, "rev-parse", "HEAD")
        base = meta(below)["base"]
        git(folder, "fetch", "--quiet", "origin")
        clean = self.take_merged(epic, folder, below, base)
        self.change_base(epic, folder, base)
        head = git(folder, "rev-parse", "HEAD")
        fields = {"base": base, "below": meta(below).get("below"), "below_at": meta(below).get("below_at"), "update": None}
        if head != before and meta(epic).get("reviewed") == before:
            fields["reviewed"] = head
        log(f"{epic['id']}: {below['id']} is merged, its base is {base} now")
        if not clean:
            self.add_update(
                epic, children, f"Update the branch to {base}",
                f"This feature was built on {below['id']} ({below['title']}), which is closed now, and its base is {base}. Merge origin/{base} into the branch. "
                f"Where both have work of {below['id']}, the one in {base} counts, except for what this feature itself changed. "
                f"If {base} does not have the work of {below['id']}, ask the user. {KEEP_BOTH}",
            )
        self.update(epic, **fields | ({} if clean else {"update": meta(epic)["update"]}))
        return clean

    def take_merged(self, epic, folder, below, base):
        """Merges the base into the branch. Git alone would see the squashed commit of the card below as other work on the
        same lines, so it is told that the branch has that card already. False when that is not sure or both changed the same."""
        pr = own_pull_request(below, below["repo"])
        if pr is None or pr["state"] != "MERGED":
            return False
        git(folder, "fetch", "--quiet", "origin", f"refs/pull/{pr['number']}/head")
        had = meta(epic)["below_at"]
        if not has_commit(folder, pr["headRefOid"], had) or not has_commit(folder, "HEAD", had):
            return False
        theirs = f"origin/{base}"
        if has_commit(folder, "HEAD", theirs):
            return True
        try:
            tree = git(folder, "merge-tree", "--write-tree", f"--merge-base={had}", "HEAD", theirs)
        except CommandError:  # a conflict
            return False
        git(folder, "merge", "--quiet", "--ff-only", git(folder, "commit-tree", tree, "-p", "HEAD", "-p", theirs, "-m", f"Merge {base}"))
        return True

    def leave_unmerged(self, epic, children, below):
        """The user removed the dependency, so this feature may not bring in the work of that card."""
        folder = self.folder(epic)
        had = meta(epic)["below_at"]
        base = self.main_branch(epic["repo"]["checkout"])
        self.change_base(epic, folder, base)
        git(folder, "fetch", "--quiet", "origin")
        theirs = f"origin/{meta(epic)['branch']}"
        replaced = git(folder, "merge-base", "HEAD", theirs) if git(folder, "for-each-ref", f"refs/remotes/{theirs}") else None
        push = "Do not push: the user looks at the branch first." if stays_local(epic) else "Push with --force-with-lease."
        self.add_update(
            epic, children, f"Take the work of {below['title']} out of the branch",
            f"This feature was built on {below['id']} and does not depend on it any more, so it may not bring in its work. "
            f"The commits up to {had} are not of this feature. Put only its own commits on origin/{base}, for example with "
            f"git rebase --onto origin/{base} {had}, and make them work without the others. {push} {KEEP_BOTH}",
        )
        self.update(epic, base=base, below=None, below_at=None, replaced=replaced)
        return False

    def change_base(self, epic, folder, base):
        pr = own_pull_request(epic, epic["repo"])
        if pr and pr["state"] == "OPEN":
            if not stays_local(epic):
                git(folder, "push", "origin", meta(epic)["branch"])
            self.set_base(epic, pr, base)

    def set_base(self, epic, pr, base):
        if pr["baseRefName"] != base:
            sh("gh", "pr", "edit", str(pr["number"]), "--base", base, "-R", epic["repo"]["source"])

    def add_update(self, epic, children, title, text, version=""):
        """A task that comes before the others. A card in review is released again for it, and comes back to the user's look."""
        task = bd(epic["list"], "create", fit(title), "--parent", epic["id"], "--description", text, "--silent").strip()
        log(f"{epic['id']}: {title}, {task}")
        fields = {"update": f"{task} {version}".strip()}
        # with tasks that are left, the user decides when they start
        if epic["status"] == "in_review" and finished(children) and self.fresh(epic)["status"] == "in_review":
            fields |= dict.fromkeys(("review", "unreviewed", "look", "fixes", "from", "to", "back")) | {"go": "review"}
            self.update(epic, "--status", "open", **fields)
            epic["status"] = "open"
        else:
            self.update(epic, **fields)
        self.events.put(None)

    # ------------------------------------------------ review and finish

    def complete(self, epic, children):
        if "branch" not in meta(epic) or unchecked(epic):  # start() makes or checks the worktree, and an error there becomes a question on the card
            return [self.job(epic, epic)]
        folder = self.folder(epic)
        for task in children:
            if task["status"] == "closed" and "parallel" in labels(task) and "worktree" in meta(task) and "merged" not in meta(task):
                task = task | {"list": epic["list"], "repo": epic["repo"]}
                if not self.merge_into(folder, meta(task)["branch"]):
                    self.add_fix(epic, f"Merge {meta(task)['branch']} into {meta(epic)['branch']}", f"The two branches conflict. Merge them so that both changes keep working. {KEEP_BOTH}")
                    self.update(task, merged=1)
                    return []
                self.update(task, merged=1)
                if Path(meta(task)["worktree"]).is_dir():
                    sh("wt", "-C", meta(task)["worktree"], "remove", "--foreground")
        if "merged" not in meta(epic) and meta(epic).get("reviewed") != git(folder, "rev-parse", "HEAD"):
            return [self.job(epic, epic)]
        if waits_to_merge(epic):
            return []
        _, retry_at = self.failed.get(epic["id"], (0, 0))
        if time.time() < retry_at:
            self.look_again(retry_at)
            return []
        self.busy.add(epic["id"])
        self.finisher.submit(self.finish, epic, folder)
        return []

    def reviewed(self, epic, word, query):
        still_open = [c for c in query("list", "--all", "--parent", epic["id"]) if c["status"] not in NOT_NEEDED]
        log(f"{epic['id']}: open after the review: {[(c['id'], c['status'], *labels(c)) for c in still_open]}")
        if word == "pass" and not still_open:
            self.update(epic, reviewed=git(self.folder(epic), "rev-parse", "HEAD"), unreviewed=None, **self.forget())
        elif word == "fix" and any(c["status"] not in ("deferred", "planned") for c in still_open):  # nobody would release these
            self.update(epic, **self.forget())
        else:
            self.no_answer(epic, "`pass` needs all tasks closed, `fix` needs at least one new task with the status open.")

    def merge_into(self, folder, ref):
        return self.without_conflict(folder, "merge", "--no-edit", ref)

    def without_conflict(self, folder, command, *argv):
        """Runs `git merge` or `git cherry-pick`. False when that conflicts, and then nothing has changed."""
        try:
            git(folder, command, *argv)
            return True
        except CommandError:
            if not (Path(git(folder, "rev-parse", "--absolute-git-dir")) / f"{command.upper().replace('-', '_')}_HEAD").exists():
                raise
            git(folder, command, "--abort")
            return False

    def add_fix(self, epic, title, text, **fields):
        fixes = int(meta(epic).get("fixes", 0)) + 1
        self.update(epic, fixes=fixes)
        who = ["--status", "mine"] if fixes > 3 else []
        bd(epic["list"], "create", title, "--parent", epic["id"], "--description", text, "--metadata", json.dumps(fields), *who)

    def finish(self, epic, folder):
        """Runs in the finisher thread. Every step looks at what is already done, so it can be repeated."""
        try:
            self.merging.take(wait=True)
            if paused():
                return
            self.finish_steps(self.fresh(epic), folder)  # the user may have changed `go` meanwhile
            self.failed.pop(epic["id"], None)
            if "notify" in labels(epic) and bd_json(epic["list"], "show", epic["id"])[0]["status"] == "closed":  # one in review is red
                self.tell_finished(epic)
        except Exception as error:
            tries = self.failed.get(epic["id"], (0, 0))[0] + 1
            self.failed[epic["id"]] = (tries, time.time() + 60 * tries)
            log(f"{epic['id']}: finishing failed ({tries}): {error!r}")
            if tries >= 3:
                self.failed.pop(epic["id"])
                bd(epic["list"], "create", fit(f"Could not finish: {epic['title']}"), "--parent", epic["id"], "--status", "mine", "--description", f"{error}\n\nClose this to try again.")
        finally:
            self.merging.free()
            self.busy.discard(epic["id"])
            self.events.put(None)

    def tasks(self, epic):
        return bd_json(epic["list"], "list", "--parent", epic["id"], "--all", "--limit", "0")

    def finish_steps(self, epic, folder):
        """A task can be added at any time, also during the push, the checks, the merge and the deploy. Then this stops, and
        the next round starts the task."""
        children = self.tasks(epic)
        if not released(epic) or not finished(children) or waits_to_merge(epic):
            return None
        goal = meta(epic)["go"]
        branch = meta(epic)["branch"]
        base = meta(epic)["base"]
        if not on_github(epic["repo"]) or stays_local(epic):
            return self.to_review(epic)

        if "merged" not in meta(epic):
            pr = own_pull_request(epic, epic["repo"])
            if pr and "adopted" in meta(epic) and pr["baseRefName"] != base:
                base = pr["baseRefName"]
                self.update(epic, base=base)
                git(folder, "fetch", "--quiet", "origin", base)
            merged = pr is not None and pr["state"] == "MERGED"
            if not git(folder, "log", "--oneline", f"origin/{base}..HEAD") and not (merged and holds(pr, folder, base)):
                return self.after_push(epic, children, pr) if "unpushed" in meta(epic) else self.to_review(epic)
            if pr is None:
                git(folder, "push", "--set-upstream", "origin", branch)
                return self.add_fix(epic, "Open the draft PR", f"The branch {branch} is pushed but has no PR.")
            self.update(epic, pr=pr["number"])
            if pr["state"] == "OPEN":
                self.set_base(epic, pr, base)
                if goal == "review":
                    if "unpushed" in meta(epic):
                        return self.push_approved(epic, folder, children, pr)
                    git(folder, "push", "origin", branch)
                    return self.to_review(epic, look=None if pr["isDraft"] else 1)
                if not self.merge(epic, folder, children, branch, base):
                    return None
                pr = own_pull_request(epic, epic["repo"]) or pr  # somebody may have merged an older commit during the checks
            if pr["state"] == "MERGED" and not holds(pr, folder, base):
                return self.add_fix(epic, "Open a draft PR for the new commits", f"#{pr['number']} of the branch {branch} is merged already, without the last commits of the branch. Fetch, merge origin/{branch} if it still exists and then origin/{base} into the branch, push it, and open a new draft PR from it into {base} that describes only what #{pr['number']} did not have. {KEEP_BOTH}")
            if "unpushed" in meta(epic):
                return self.after_push(epic, children, pr)
            self.update(epic, merged=1, reviewed=git(folder, "rev-parse", "HEAD"), deploy=None)

        if goal == "deploy":
            if paused() and "deploy" not in meta(epic):
                return None
            self.deploy(epic)
        if not finished(self.tasks(epic)):
            return None
        if git(folder, "log", "--oneline", f"{meta(epic)['reviewed']}..HEAD", f"^origin/{base}"):
            return self.update(epic, merged=None)  # work of a task added since the merge: it gets its own review and pull request
        if settings_of(epic["list"]).get("qa"):  # follow_pull_request() closes it when QA passed
            return self.to_review(epic, review="QA")
        if stack_of(epic):  # follow_pull_request() goes on to the next one
            self.poll_at = 0
            return self.to_review(epic, auto=None, deploy=None)
        sh("wt", "-C", folder, "remove", "--foreground")
        # `bd` counts dropped and todo tasks as open; a task added during the removal must still stop this
        force = ["--force"] if finished(self.tasks(epic)) else []
        return self.update(epic, "--status", "closed", *force, worktree=None, auto=None, deploy=None)

    def push_approved(self, epic, folder, children, pr):
        """The user looked at the fixes for feedback: they go to GitHub, and then the replies to them may be posted."""
        branch, base = meta(epic)["branch"], meta(epic)["base"]
        git(folder, "fetch", "--quiet", "origin", branch, base)
        theirs = git(folder, "rev-parse", f"refs/remotes/origin/{branch}")
        replaced = meta(epic).get("replaced")
        if replaced and not has_commit(folder, "HEAD", git(folder, "merge-base", replaced, theirs)):
            known = [replaced, *(meta(c)["brings"] for c in children if "brings" in meta(c) and c["status"] == "closed")]
            new = git(folder, "rev-list", "--reverse", "--topo-order", "--parents", theirs, "--not", "HEAD", f"origin/{base}", *known).splitlines()
            commits = [line.split()[0] for line in new]
            merges_too = any(line.count(" ") > 1 for line in new)
            if new and (merges_too or not self.without_conflict(folder, "cherry-pick", "--allow-empty", "--empty=drop", *commits)):
                self.update(epic, unpushed="look")
                return self.add_fix(
                    epic, f"Bring in what is new on {branch}",
                    f"Somebody else pushed to {branch}, and that does not go onto the commits here by itself. These commits are new there: {', '.join(commits)}. "
                    f"Do not merge origin/{branch}: it still has the work of another card, which was taken out of the branch here. Bring in only what the new commits "
                    f"themselves change, for example with git cherry-pick, and nothing of that card, so that both changes keep working. {KEEP_BOTH}",
                    brings=theirs,
                )
            git(folder, "push", f"--force-with-lease={branch}:{theirs}", "origin", branch)
            self.update(epic, replaced=None)
            return self.after_push(epic, children, pr)
        if not self.merge_into(folder, theirs):
            self.update(epic, unpushed="look")
            return self.add_fix(epic, f"Bring in what is new on {branch}", f"Somebody else pushed to {branch}, and that conflicts with the commits here. Merge origin/{branch} so that both changes keep working. {KEEP_BOTH}")
        git(folder, "push", "origin", branch)
        return self.after_push(epic, children, pr)

    def after_push(self, epic, children, pr):
        import github  # it imports this module

        for piece in children:
            if has_reply(piece) and "skip" not in meta(piece):
                self.update(piece | {"list": epic["list"]}, post=github.beginning())
        self.poll_at = 0
        # until GitHub is asked again, so that the card is not red meanwhile
        waits = pr and pr["state"] == "OPEN" and not pr["isDraft"] and not merges(epic["list"])
        self.to_review(epic, look=None, unpushed=None, review="coworker review" if waits else None)
        if "unpushed" in meta(epic):  # it has a new task, which is no part of what he looked at
            self.update(epic, unpushed=None)

    def to_review(self, epic, unfinished=False, **fields):
        """Unless the user took the card back, changed how it ends or added a task meanwhile. `unfinished`: also with tasks
        that are left."""
        now = self.fresh(epic)
        if released(now) and meta(now)["go"] == meta(epic)["go"] and (unfinished or finished(self.tasks(epic))):
            self.update(epic, "--status", "in_review", round=None, **fields)

    def merge(self, epic, folder, children, branch, base):
        git(folder, "fetch", "--quiet", "origin")
        if not self.merge_into(folder, f"origin/{base}"):
            self.add_fix(epic, f"Update the branch to {base}", f"origin/{base} conflicts with the branch. Merge it so that both changes keep working. {KEEP_BOTH}")
            return False
        head = git(folder, "rev-parse", "HEAD")
        self.update(epic, reviewed=head)
        checks = (meta(c)["check"] for c in children if c["status"] == "closed" and meta(c).get("check"))
        for check in dict.fromkeys(command for check in checks for command in commands_of(check)):
            try:
                sh("bash", "-c", check, cwd=folder, timeout=3600)
            except CommandError as error:
                self.add_fix(epic, f"Check fails after the update to {base}", f"{error}")
                return False
        git(folder, "push", "origin", branch)
        sh("gh", "pr", "ready", branch, cwd=folder)
        try:
            sh("gh", "pr", "checks", branch, "--watch", "--fail-fast", cwd=folder, timeout=2 * 3600)
        except CommandError as error:
            if "no checks reported" not in str(error):
                self.add_fix(epic, "Checks on GitHub fail", f"{error}")
                return False
        now = self.fresh(epic)
        # the user may change his mind or add a task during the checks
        if paused() or not released(now) or meta(now)["go"] != meta(epic)["go"] or not finished(self.tasks(epic)):
            return False
        sh("gh", "pr", "merge", branch, "--squash", "--match-head-commit", head, cwd=folder)
        return True

    def deploy(self, epic):
        """Deploys main once and writes the result of each machine on the card. The deploy may restart this service, so it
        is a unit of its own, and the next service only waits for its end."""
        if meta(epic).get("deploy") == "reported":
            return
        key = epic["id"]
        hosts = auto_of(epic)["hosts"]
        unit = f"dispatch-deploy@{key}.service"
        report = DEPLOYS / f"{key}.report"
        if "deploy" not in meta(epic):
            DEPLOYS.mkdir(parents=True, exist_ok=True)
            report.unlink(missing_ok=True)
            (DEPLOYS / f"{key}.env").write_text(f'HOSTS="{" ".join(hosts)}"\n')
            began = int(time.time())
            self.update(epic, deploy=began)
            try:
                sh("systemctl", "--user", "start", unit, timeout=DEPLOY_TIME)
            except CommandError as error:  # also when only one machine failed; the report says which
                log(f"{key}: {error}")
        else:
            began = int(meta(epic)["deploy"])
        missing = "failed; the deploy stopped before this machine had a result"
        while sh("systemctl", "--user", "show", "--property", "ActiveState", "--value", unit).strip() in ("activating", "deactivating"):
            if time.time() > began + DEPLOY_TIME:
                missing = f"failed; no end after {DEPLOY_TIME // 3600} hours, the deploy may still be running"
                break
            time.sleep(5)
        lines = report.read_text().splitlines() if report.exists() else []
        found = dict(line.split(": ", 1) for line in lines)
        results = {host: found.get(host, missing) for host in hosts}
        text = "\n".join(f"- {host}: {result}" for host, result in results.items())
        bd(epic["list"], "comments", "add", key, "--file", "-", stdin=f"Deploy of main:\n{text}")
        failed = {host: result for host, result in results.items() if result != "done"}
        for host, result in failed.items():
            about = f"{key} ({epic['title']}) is merged, but the deploy to {host} is not done: {result}\n\nIt is not tried again by itself. All output, on the server: journalctl --user -u {unit}"
            bd(epic["list"], "create", f"Deploy main to {host}: {result.partition(';')[0]}", "--status", "mine", "--description", about)
        # `dispatch go` for a task added meanwhile removed these
        self.update(epic, deploy="reported", merged=1, reviewed=meta(epic)["reviewed"])
        if failed:
            telegram(f"🔴 {key} is merged, but not deployed everywhere: {epic['title']}\n\n{text}")


class Workers:
    """Workers as subagents of this omp session. `agent`, `wait`, `write` and `tool` are omp's own, from its Python prelude."""

    def __init__(self, agent, wait, write, tool):
        self.agent = agent
        self.wait = wait
        self.write = write
        self.tool = tool
        self.jobs = {}  # worker -> the omp job of its current turn

    def start(self, worker, prompt, role, strong, events):
        model = {"model": STRONG_MODEL} if strong else {"model": MODEL} if MODEL else {}
        handle = self.agent(prompt, agent=role, label=worker, **model)
        if handle.id != worker:
            handle.cancel()
            raise RuntimeError(f"omp named the worker {handle.id}, not {worker}")
        self.watch(worker, worker, events)

    def wake(self, worker, message, events):
        """False when this session has no such worker."""
        job = self.next_job(worker)
        if self.send(worker, message) is None:
            return False
        self.follow(worker, job, events)
        return True

    def say(self, worker, message, events):
        """For a worker in the middle of its turn. False when this session has no such worker."""
        job = self.next_job(worker)
        outcome = self.send(worker, message)
        if outcome is None:
            return False
        if outcome != "injected":  # its turn had just ended and this woke it
            self.follow(worker, job, events)
        return True

    def send(self, worker, message):
        """What omp did with the message, None when nobody got it."""
        # not `write`, which returns normally then too
        answer = asyncio.run(self.tool.write(path=f"agent://{worker}", content=message))
        if answer.get("hasError"):
            log(f"{worker}: did not get a message: {answer.get('text')}")
            return None
        return answer["details"]["message"]["receipts"][0]["outcome"]

    def next_job(self, worker):
        """omp names the job of a woken worker with the first free name of: worker, worker-2, worker-3 ..."""
        job = worker
        number = 2
        while self.known(job):
            job = f"{worker}-{number}"
            number += 1
        return job

    def follow(self, worker, job, events):
        until = time.monotonic() + 30
        while not self.known(job):
            if time.monotonic() > until:
                raise RuntimeError(f"{worker} got the message but did not start")
            time.sleep(0.1)
        self.watch(worker, job, events)

    def known(self, job):
        try:
            self.wait([job], timeout=0)
        except TimeoutError:
            pass  # still running
        except RuntimeError as error:
            return "unknown agent handle" not in str(error)
        return True

    def watch(self, worker, job, events):
        """Waits for the worker's end in a thread. A job somebody waits for is not reported to the session's model too."""
        self.jobs[worker] = job

        def run():
            try:
                text = self.wait([job])[0]
            except RuntimeError as error:
                text = f"error: {error}"
                log(f"{worker}: {text}")
            events.put((worker, job, text))

        threading.Thread(target=run, daemon=True).start()

    def stop(self, worker):
        if job := self.jobs.pop(worker, None):  # None: another thread was faster
            self.write(f"proc://{job}/kill", "")

    def busy(self):
        """Every worker in the middle of a turn."""
        for worker, job in list(self.jobs.items()):
            try:
                self.wait([job], timeout=0)
            except TimeoutError:
                yield worker
            except RuntimeError:
                pass  # its turn has ended with an error

    def stop_running(self):
        """Also called outside the loop's thread."""
        for worker in self.busy():
            try:
                self.stop(worker)
            except RuntimeError as error:
                log(f"{worker}: not stopped: {error}")

    def own_job(self, worker):
        """For a worker of any service: true while it sits in a command or a wait of more than a minute, such as its test run."""
        transcript = transcript_of(worker)
        if transcript is None:
            return False
        open_calls = {}
        for line in last_lines(transcript):
            if b'"tool_execution_start"' in line:
                call = json.loads(line)["data"]
                open_calls[call["toolCallId"]] = call
            elif b'"toolResult"' in line:
                open_calls.pop(json.loads(line).get("message", {}).get("toolCallId"), None)
        minute_ago = datetime.now(UTC) - timedelta(minutes=1)
        return any(c["toolName"] in ("bash", "wait") and datetime.fromisoformat(c["startedAt"]) < minute_ago for c in open_calls.values())


def serve(agent, wait, write, tool):
    """The loop. Called once by the session (./loop-model.ts), in a cell that never ends."""
    global heartbeat
    os.environ["DISPATCHER"] = PROFILE  # the bd hooks ring only the other dispatchers for its own changes
    workers = Workers(agent, wait, write, tool)

    def heartbeat():
        workers.known("heartbeat")  # hangs when omp hangs, so systemd hears nothing
        notify(b"WATCHDOG=1")

    notify(b"READY=1")
    threading.Thread(target=RedCards().run, daemon=True).start()
    try:
        Dispatcher(workers).run()
    except Exception:
        log(traceback.format_exc())  # nothing else shows it; without the loop's heartbeat systemd restarts the session
        raise


def session_mb():
    """Memory and swap of this service, without file caches."""
    group = Path("/sys/fs/cgroup") / Path("/proc/self/cgroup").read_text().strip().split("::/")[1]
    stat = dict(line.split() for line in (group / "memory.stat").read_text().splitlines())
    return (int(stat["anon"]) + int((group / "memory.swap.current").read_text())) >> 20


def free_mb():
    info = dict(line.split(":") for line in Path("/proc/meminfo").read_text().splitlines())
    return int(info["MemAvailable"].split()[0]) // 1024


ON_SERVER = ("go", "ship", "move", "undo", "plan", "pair", "answer", "comment", "diff", "edit", "todo", "auto", "at", "tag", "pause", "resume", "workers", "adopt", "cleanup")


def main():
    if sys.argv[1:2] and sys.argv[1] in ON_SERVER and os.uname().nodename != SERVER:
        terminal = "-t" if sys.stdin.isatty() else "-T"  # for the question of `go` and the editor
        os.execvp("ssh", ["ssh", terminal, SERVER, shlex.join(["dispatch", *sys.argv[1:]])])
    try:
        return command()
    except CommandError as error:
        sys.exit(f"dispatch: {error}")


def command():
    match sys.argv[1:]:
        case ["go", card, "--yes", *asked] if len(asked) < 2:
            with moving(card):
                return go(card, None, yes=True, asked=asked[0] if asked else None)
        case ["go", epic, *finish] if len(finish) < 2:
            with moving(epic):
                return go(epic, finish[0] if finish else None)
        case ["ship", card, *words]:
            with moving(card):
                return ship(card, words)
        case ["move", card, column, *reason]:
            with moving(card):
                return move(card, column, reason)
        case ["undo", card]:
            with moving(card):
                return undo(card)
        case ["plan", card, pane, *check] if check in ([], ["--check"]):
            with moving(card):
                return plan(card, pane, bool(check))
        case ["pair", card, "--done"]:
            return pair_done(card)
        case ["pair", card, pane]:
            return pair(card, pane)
        case ["answer", item, *text]:
            return answer(item, text)
        case ["comment", card, *text]:
            return comment(card, text)
        case ["diff", card]:
            return diff(card)
        case ["edit", issue]:
            return edit(issue)
        case ["todo", name, *text]:
            return todo(name, text)
        case ["auto", card, *words]:
            return auto(card, words)
        case ["at", card, *words]:
            with moving(card):
                return at(card, words)
        case ["tag", card, *changes]:
            return tag(card, changes)
        case ["quick", finish, *text]:
            return quick(finish, text)
        case ["profile", *args] if len(args) < 3:
            return profile_command(args)
        case ["adopt", *words]:
            return adopt(words)
        case ["pause"]:
            return pause_command()
        case ["resume", *profile] if len(profile) < 2:
            return resume_command(*profile)
        case ["workers", *number] if len(number) < 2:
            return workers_command(number[0] if number else None)
        case ["cleanup"]:
            return cleanup()
        case ["ring"]:
            return ring_command()
        case ["ring-until-answered", profile]:
            return ring_until_answered(profile)
        case ["status"]:
            return status()
        case ["cards" | "watch" as name]:
            return board_command(name)
        case ["follow", card]:
            return follow_command(card)
    sys.exit(__doc__)


if __name__ == "__main__":
    import dispatcher  # as ./cards.py has it: a second copy would have its own CommandError

    sys.exit(dispatcher.main())
