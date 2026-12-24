"""Gives the tasks kuro released in Beads (`bd`) to workers. A script: no model decides anything here.

  dispatch go EPIC [FINISH]         release a planned feature; FINISH: review (default), merge or deploy
  dispatch quick FINISH [--profile NAME] TEXT...
                                    one task without a planner (zsh: t, tm, tmd)
  dispatch profile [LIST | EPIC [NAME | --clear]]
                                    show, set or clear the omp profile of a project (`bd lists` has the names) or of one
                                    feature; a feature without one uses its project's, a project without one `default`
  dispatch ring                     make the services read the lists now
  dispatch ring-until-answered PROFILE
                                    the same for one service, retried until it answers (started by the bd hooks)
  dispatch status                   what is running or waiting, also for kuro
  dispatch cards                    every card of the board as one line of JSON, see ./cards.py
  dispatch watch                    the same line now and after each change, until its reader is gone

One service (`serve`) runs per omp profile, in the Python kernel of one omp session, ./session.sh, and its workers are
subagents of that session. Each reads all lists and touches only the epics it owns. A service can be killed at any
time: what it knows is in `bd`, in the metadata of the issues:
  epic          go = kuro's `finish`, copied when he released it; worktree, branch, base; reviewed = commit that passed;
                merged = 1; fixes = tasks added by failed merges;
                profile = kuro's choice for this epic; runs_on = the profile whose service owns it. Only that service
                changes runs_on, while none of the epic's workers runs, so there is always exactly one owner
  task or epic  worker = name of the subagent; state = running | waiting (blocked, keeps the worktree) |
                parked (gave the worktree back) | paused (is woken next); since = when that state began;
                level = 0 first worker, 1 its replacement, 2 the strong model; nudged = 1; before = 1 when another worker had it;
                question = what it is asked when woken; make_room = 1: another service needs its place
"""

import fcntl
import json
import os
import queue
import re
import select
import shlex
import shutil
import socket
import subprocess
import sys
import syslog
import threading
import time
import traceback
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

OWNER = "chea-vuthearith"
DEPLOY_REPO = f"{OWNER}/dotfiles"
FINISH = ("review", "merge", "deploy")
PROFILES = os.environ["DISPATCHER_PROFILES"].split()  # every omp profile, from ../ai/profiles.nix
PROFILE = os.environ.get("DISPATCHER_PROFILE")  # the service's own
STATES = Path(os.environ.get("DISPATCHER_STATE") or Path.home() / ".local/state/dispatcher")  # a folder per profile
MODEL = os.environ.get("DISPATCHER_MODEL")  # unset: the model in the agent definition
STRONG_MODEL = os.environ.get("DISPATCHER_STRONG_MODEL", "anthropic/claude-opus-5-6:high")
RUNTIME = Path(os.environ.get("DISPATCHER_RUNTIME") or f"/run/user/{os.getuid()}/dispatcher")
SERVER = os.environ.get("DISPATCHER_HOST", "server")
HOUR = int(os.environ.get("DISPATCHER_HOUR", "3600"))
UNIT = os.environ.get("DISPATCHER_UNIT", f"dispatcher-{PROFILE}.service")
NOT_NEEDED = ("closed", "todo", "dropped")  # a feature is finished without its tasks in these
BEAT = 15  # seconds between heartbeats; systemd restarts the session after WatchdogSec without one
MAX_WORKERS = 3  # of all services together, like the next one
MIN_FREE_MB = int(os.environ.get("DISPATCHER_MIN_FREE_MB", "2000"))
MAX_SESSION_MB = int(os.environ.get("DISPATCHER_MAX_SESSION_MB", "1500")) // len(PROFILES)


class CommandError(Exception):
    pass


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
        raise CommandError(f"{shlex.join(argv)}: exit {child.returncode}\n{(err or out).strip()[-3000:]}")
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


def git(cwd, *argv):
    return sh("git", *argv, cwd=cwd).strip()


def lists(personal=False):
    """Every list with a repo; `personal`: also kuro's own one, which no dispatcher works on."""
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
    return [d["depends_on_id"] for d in issue.get("dependencies") or [] if d["type"] == "blocks"]


def wanted_profile(epic, row):
    """The profile chosen for the epic, else its project's. A name that does not exist moves nothing."""
    names = (meta(epic).get("profile"), row["profile"], meta(epic).get("runs_on"))
    return next((name for name in names if name in PROFILES), "default")


def owner(epic, row):
    """The profile whose service has the epic now. One that is no longer configured has no service."""
    return meta(epic)["runs_on"] if meta(epic).get("runs_on") in PROFILES else wanted_profile(epic, row)


def released(epic):
    return epic["issue_type"] == "epic" and epic["status"] in ("open", "in_progress") and "go" in meta(epic)


def finished(children):
    """Nothing is left to do."""
    return bool(children) and all(c["status"] in NOT_NEEDED and "worker" not in meta(c) for c in children)


def can_go_on(task, unclosed):
    """For a task with a worker that is not running. A paused one is woken in any case but `mine`: it has a question to answer."""
    if task["status"] == "mine":
        return False
    asked = blockers(task)
    return meta(task)["state"] == "paused" or task["status"] != "blocked" or bool(asked and not unclosed.keys() & asked)


# ---------------------------------------------------------------- commands


def ring(profile, timeout):
    """True when the profile's dispatcher answered: it has seen the ring and reads all lists after it."""
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(timeout)
        try:
            conn.connect(str(RUNTIME / profile / "ring"))
            return conn.recv(8) == b"ok"
        except OSError:
            return False


def ring_command():
    if os.uname().nodename != SERVER:
        return subprocess.run(["ssh", "-T", SERVER, "dispatch", "ring"]).returncode
    (RUNTIME / "changed").touch()
    silent = [profile for profile in PROFILES if not ring(profile, 30)]
    for profile in silent:
        pending = RUNTIME / profile / "pending"
        pending.parent.mkdir(parents=True, exist_ok=True)
        pending.touch()
        print(f"dispatch: the dispatcher of the profile {profile} does not answer; it is rung until it does (systemctl --user status dispatcher-{profile})", file=sys.stderr)
    return 1 if silent else 0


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
        folder = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "beads/lists" / name
        with (folder.parent / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            path = folder / "settings.json"
            settings = json.loads(path.read_text()) if path.exists() else {}
            settings.pop("profile", None)
            if change != "--clear":
                settings["profile"] = known_profile(change)
            new = folder / "settings.json.new"
            new.write_text(json.dumps(settings, indent=2) + "\n")
            new.replace(path)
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


def go(epic_id, finish):
    name, epic = find_epic(epic_id)
    known_profile(meta(epic).get("profile") or lists()[name]["profile"])
    if epic["status"] in ("deferred", "dropped"):
        sys.exit(f"dispatch: {epic_id} is {epic['status']}; set it and the tasks it needs to planned first")
    children = [c for c in bd_json(name, "list", "--parent", epic_id, "--all", "--limit", "0") if c["status"] not in (*NOT_NEEDED, "deferred")]
    if not children:
        sys.exit(f"dispatch: {epic_id} has no tasks to release")
    finish = finish or meta(epic).get("finish") or "review"
    if finish not in FINISH:
        sys.exit(f"dispatch: finish is one of {', '.join(FINISH)}, not {finish}")
    row = lists()[name]
    source = row["source"]
    if finish == "deploy" and source != DEPLOY_REPO:
        sys.exit(f"dispatch: only {DEPLOY_REPO} can be deployed, not {source}")
    planned = [c["id"] for c in children if c["status"] == "planned"]
    if planned:
        bd(name, "update", *planned, "--status", "open")
    clear = [arg for key in ("reviewed", "merged", "fixes") if key in meta(epic) for arg in ("--unset-metadata", key)]
    bd(name, "update", epic_id, "--status", "open", "--set-metadata", f"finish={finish}", "--set-metadata", f"go={finish}", "--set-metadata", f"runs_on={owner(epic, row)}", *clear)
    print(f"{epic_id} released: {len(children)} tasks, then {finish}")
    return ring_command()


def find_list(issue_id):
    known = lists()
    fits = [name for name in known if issue_id.startswith(f"{name}-")]
    if not fits:
        sys.exit(f"dispatch: no list for {issue_id}")
    return max(fits, key=len)


QUICK_RULES = """
Kuro's words are above. He has no planner on this and is not asked anything:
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
    return ring_command()


def status():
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
        for issue in bd_json(name, "list", "--status", "mine", "--limit", "0"):
            print(f"{issue['id']}  waits for kuro  {issue['title']}")
    return 0


def board_command(name):
    if os.uname().nodename != SERVER:
        os.execvp("ssh", ["ssh", "-T", SERVER, "dispatch", name])  # replaces this process: who stops it stops ssh
    import cards  # it imports this module

    if name == "cards":
        print(json.dumps(cards.board()))
        return 0
    return watch(cards)


def watch(cards):
    """Prints when the bd hooks touched `changed` or a dispatcher stopped or came back. The rest, such as a list that can
    be read again, is found every 30 seconds."""
    reader = select.poll()
    reader.register(sys.stdout, 0)  # only tells when the other end is closed
    changed = RUNTIME / "changed"
    printed = seen = None
    read_at = 0
    while not reader.poll(300):
        now = (changed.stat().st_mtime_ns if changed.exists() else 0, cards.stopped())
        if now == seen and time.monotonic() < read_at + 30:
            continue
        seen = now  # before reading: a change meanwhile is read next
        read_at = time.monotonic()
        try:
            line = json.dumps(cards.board())
        except CommandError as error:  # not even the names of the lists
            line = json.dumps({"cards": [], "errors": [{"list": None, "error": str(error)}], "stopped": now[1]})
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


class Dispatcher:
    """One thread owns all decisions. Workers ending, rings and finished merges arrive as events."""

    def __init__(self, workers):
        self.workers = workers
        self.events = queue.Queue()  # a connection (ring), a tuple (worker, its last text) or None (look again)
        self.finisher = ThreadPoolExecutor(1)
        self.merging = Lock("merging")  # one merge at a time, for all repos and profiles: its checks are heavy
        self.places = Lock("places")  # held from counting the workers until the new one counts
        self.waiting = Lock(f"{PROFILE}/waiting")  # held while this service lives; says which start waits for a place
        self.failed = {}  # epic id -> (tries to finish that failed, time of the next)
        self.busy = set()  # epic ids in the finisher
        self.ended = {}  # worker -> its last text, not handled yet
        self.refused = {}  # issue id -> (starts that failed in a row, the last error)
        self.still = {}  # id of an epic that nothing moves -> (its facts, since when)
        self.clock = None  # when to look again without an event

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
                self.events.put(server.accept()[0])

        threading.Thread(target=accept, daemon=True).start()

    def run(self):
        self.go_on()
        self.listen()
        self.events.put(None)
        steady_at = time.monotonic() + 600
        while True:
            heartbeat()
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
            for event in got:
                if isinstance(event, tuple):
                    worker, job, text = event
                    if self.workers.jobs.get(worker) == job:  # else it was stopped or woken since
                        self.ended[worker] = text
                elif event is not None:
                    try:
                        event.sendall(b"ok")
                    except OSError:
                        pass  # the ringer gave up; it rings again
                    event.close()
            self.round()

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
                worker = meta(issue)["worker"]
                if worker in self.workers.jobs:
                    continue
                if self.workers.wake(worker, self.tell(issue, "Your process was stopped and is back. Look at what is done and do only what is missing."), self.events):
                    log(f"{issue['id']}: {worker} goes on")
                else:
                    self.replace(issue, int(meta(issue).get("level", 0)))

    def own(self, name, row, *query):
        """The issues found that belong to this service's epics."""
        found = bd_json(name, "list", "--all", "--limit", "0", *query)
        epics = {e["id"]: e for e in bd_json(name, "list", "--all", "--type", "epic", "--limit", "0")} if found else {}
        return [i | {"list": name, "repo": row} for i in found if owner(epics.get(i.get("parent"), i), row) == PROFILE]

    def look_again(self, when):
        self.clock = min(self.clock or when, when)

    def round(self):
        self.clock = None
        waiting = []
        for name, row in lists().items():
            try:
                waiting += self.read(name, row)
            except CommandError as error:
                log(f"{name}: {error}")
                self.look_again(time.time() + 60)
        self.fill(waiting)
        if not waiting and not self.busy:
            self.rest()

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
        args = list(argv)
        for key, value in fields.items():
            args += ["--unset-metadata", key] if value is None else ["--set-metadata", f"{key}={value}"]
        bd(issue["list"], "update", issue["id"], *args)
        issue["metadata"] = {k: v for k, v in {**meta(issue), **fields}.items() if v is not None}

    # ------------------------------------------------ one list

    def read(self, name, row):
        """Handles what changed in a list and returns the starts and wakes that wait for a free place."""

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
        unclosed = {i["id"]: i for i in query("list", "--all") if i["status"] != "closed"}
        ready = {i["id"] for i in query("ready")}
        waiting = []
        still = []
        for epic in filter(released, unclosed.values()):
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
            starts = self.feature(epic, children, unclosed, ready)
            waiting += starts
            if any(not self.keeps_failing(s["issue"]) for s in starts) or any(meta(c).get("state") == "running" for c in children):
                self.still.pop(epic["id"], None)
            else:
                still.append(epic)
        if still:
            self.report_stuck(still, query("list", "--all"), unclosed, ready)
        return waiting

    # ------------------------------------------------ stuck features

    def report_stuck(self, epics, issues, unclosed, ready):
        """A released feature that nothing moves becomes a question for kuro, which is then what it waits for."""
        known = {i["id"]: i for i in issues}
        children = defaultdict(list)
        for issue in issues:
            children[issue.get("parent")].append(issue)
        for epic in epics:
            key = epic["id"]
            if self.moves(epic, known, children, unclosed, ready):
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
            errors = "".join(f"\n{i['id']} does not start: {self.refused[i['id']][1]}" for i in [epic, *children[key]] if self.keeps_failing(i))
            log(f"{key}: stuck\n{facts}{errors}")
            question = bd_json(
                epic["list"], "create", f"Nothing moves: {epic['title']}", "--parent", key, "--status", "mine", "--description",
                "No task of this feature runs, can start or waits for you. Change what holds it, for example set a task to open "
                f"or remove a dependency, then close this.\n\n{facts}{errors}",
            )
            question |= {"parent": key}
            known[question["id"]] = question  # what waits for this feature waits for the same answer
            children[key].append(question)
            self.still.pop(key)
            telegram(f"🔴 {key} is stuck, {question['id']} says why: {epic['title']}")

    def moves(self, epic, known, children, unclosed, ready):
        """Whether anything the feature needs, directly or through dependencies, runs, can start or waits for kuro."""
        todo = [epic["id"]]
        seen = set()
        while todo:
            key = todo.pop()
            issue = known.get(key)
            if key in seen or issue is None or (issue["status"] == "closed" and "state" not in meta(issue)):
                continue
            seen.add(key)
            parent = known.get(issue.get("parent"))
            if self.is_moving(issue, parent, children[key], unclosed, ready):
                return True
            todo += blockers(issue)
            if parent:  # a dependency in another feature waits for what holds that feature
                todo.append(parent["id"])
            if issue["issue_type"] == "epic":
                todo += [c["id"] for c in children[key] if c["status"] not in NOT_NEEDED]
        return False

    def is_moving(self, issue, parent, children, unclosed, ready):
        state = meta(issue).get("state")
        if issue["status"] == "mine":
            return True
        if state == "running" or issue["id"] in self.busy:
            return True
        if self.keeps_failing(issue):
            return False
        if issue["issue_type"] == "epic":  # in review: kuro has it
            return state is not None or issue["status"] == "in_review" or (released(issue) and finished(children))
        if parent is None or not released(parent):
            return False
        return can_go_on(issue, unclosed) if state else issue["id"] in ready

    def keeps_failing(self, issue):
        return self.refused.get(issue["id"], (0, ""))[0] >= 3

    def facts(self, issue, known):
        needs = [f"{key} ({known[key]['status'] if key in known else 'unknown'})" for key in blockers(issue)]
        fields = {k: v for k, v in meta(issue).items() if k != "since"}  # a failed wake changes it
        return f"{issue['id']}: {issue['status']}, labels {labels(issue)}, depends on {needs}, {json.dumps(fields, sort_keys=True)}"

    # ------------------------------------------------ one feature

    def feature(self, epic, children, unclosed, ready):
        """Starts for one feature. A task that is not `parallel` holds the feature's worktree while it runs or waits."""
        if epic["id"] in self.busy:
            return []
        if "worker" in meta(epic):  # under review
            return [self.job(epic, epic, wake=True)] if meta(epic)["state"] != "running" else []
        if finished(children):
            return self.complete(epic, children)
        starts = []
        holder = None
        for task in children:
            state = meta(task).get("state")
            free = state is None or can_go_on(task, unclosed)
            if state == "waiting" and not free:
                limit = float(meta(task)["since"]) + HOUR
                if time.time() < limit:
                    self.look_again(limit)
                else:
                    self.save_work(self.folder(epic, task), task["title"])
                    self.update(task, state="parked", since=int(time.time()))
                    state = "parked"
            if state in ("running", "waiting", "paused") and "parallel" not in labels(task):
                holder = task
            if state in ("waiting", "parked", "paused") and free:
                starts.append(self.job(epic, task, wake=True))
            elif state is None and task["id"] in ready and task["status"] != "mine" and task["issue_type"] != "epic":
                starts.append(self.job(epic, task))
        if holder is None:
            return starts
        for start in starts:
            if "now" in labels(start["issue"]) and meta(holder)["state"] == "running":
                start["instead_of"] = holder
        return [s for s in starts if s["alone"] or s["issue"] is holder or s["instead_of"]]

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
        if about != key:
            self.no_answer(issue, "You stopped without your one line. Look at what is done and finish the rest.")
        elif issue["issue_type"] == "epic":
            self.reviewed(issue, word, query)
        elif word == "done":
            epic = self.parent(issue)
            if git(self.folder(epic, issue), "status", "--porcelain"):
                self.no_answer(issue, "The worktree has uncommitted changes. Commit or remove them.")
            else:
                self.update(issue, "--status", "closed", **self.forget())
        elif word == "blocked":
            epic = self.parent(issue)
            if "quick" in labels(epic):
                self.stop_quick(epic, issue, "is unclear")
            else:
                self.update(issue, "--status", "blocked", state="waiting", since=int(time.time()))
        elif word == "failed":
            self.next_level(issue, 2)
        else:
            self.no_answer(issue, f"`{word}` is not one of the answers.")

    def forget(self):
        return dict.fromkeys(("worker", "state", "since", "level", "nudged", "question", "before", "make_room"))

    def parent(self, task):
        epic = bd_json(task["list"], "show", task["parent"])[0]
        return epic | {"list": task["list"], "repo": task["repo"]}

    def no_answer(self, issue, question):
        """Woken once with a question; the second time a fresh worker takes over."""
        if "nudged" not in meta(issue):
            self.update(issue, nudged=1, state="paused", since=int(time.time()), question=question)
        else:
            self.next_level(issue, int(meta(issue).get("level", 0)) + 1)

    def next_level(self, issue, level):
        if int(meta(issue).get("level", 0)) >= 2:
            self.ask_kuro(issue)
        else:
            self.replace(issue, level)

    def replace(self, issue, level):
        log(f"{issue['id']}: a fresh worker takes over")
        back = [] if issue["issue_type"] == "epic" else ["--status", "open", "--assignee", ""]
        self.update(issue, *back, **self.forget() | {"level": level, "before": 1})
        self.events.put(None)

    def ask_kuro(self, issue):
        epic = issue if issue["issue_type"] == "epic" else self.parent(issue)
        if "quick" in labels(epic):
            return self.stop_quick(epic, issue, "failed")
        question = bd_json(
            issue["list"], "create", f"Agents are stuck: {issue['title']}", "--parent", epic["id"], "--status", "mine",
            "--description", f"Three workers could not finish {issue['id']}; their notes are on it. Close this when they can go on.",
        )
        if issue is epic:
            self.update(epic, **self.forget())  # its open question keeps the feature from a new review
        else:
            bd(issue["list"], "dep", "add", issue["id"], question["id"])
            self.update(issue, "--status", "blocked", **self.forget() | {"worker": meta(issue)["worker"], "state": "parked", "since": int(time.time())})

    def stop_quick(self, epic, issue, why):
        self.update(issue, "--status", "blocked", **self.forget())
        self.update(epic, "--status", "in_review")
        telegram(f"🟠 {epic['id']} {why} and waits for you in review: {epic['title']}")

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
        self.wait_for_place(None)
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
            if len(active) >= MAX_WORKERS and "now" in labels(start["issue"]):
                self.make_room(active)
                active = self.active()
            if len(active) >= MAX_WORKERS or free_mb() < MIN_FREE_MB:
                # A place can come free without an event: a worker waits for its own test run, memory is freed.
                log(f"{start['issue']['id']}: waits for a place: {len(active)} running, {free_mb()} MB free")
                self.wait_for_place(start)
                return self.look_again(time.time() + 60)
            used.add(place)
            try:
                self.start(start["epic"], start["issue"], start["wake"])
                self.refused.pop(start["issue"]["id"], None)
            except (CommandError, RuntimeError) as error:
                tries = self.refused.get(start["issue"]["id"], (0, ""))[0] + 1
                self.refused[start["issue"]["id"]] = (tries, str(error))
                log(f"{start['issue']['id']}: not started: {error}")
                self.look_again(time.time() + 60)

    def urgency(self, start):
        """Sorts the most urgent start first, also between the services."""
        issue = start["issue"]
        return ["now" not in labels(issue), issue["priority"], not start["wake"], issue["created_at"]]

    def wait_for_place(self, start):
        """Tells the other services which start waits here, so that a free place goes to the most urgent one of all."""
        self.waiting.file.truncate(0)
        if start:
            self.waiting.file.write(json.dumps(self.urgency(start)))
            self.waiting.file.flush()

    def waiting_elsewhere(self):
        for profile in PROFILES:
            lock = Lock(f"{profile}/waiting")
            if profile != PROFILE and lock.held() and (text := lock.path.read_text()):
                yield json.loads(text)

    def make_room(self, active):
        """Pauses the newest worker that is not urgent, or has its own service pause it."""
        if any("make_room" in meta(i) for i in active):
            return
        newest = max((i for i in active if "now" not in labels(i)), key=lambda i: float(meta(i)["since"]), default=None)
        if newest and meta(newest)["worker"] in self.workers.jobs:
            self.pause(newest)
        elif newest:
            self.update(newest, make_room=1)

    def active(self):
        running = []
        for name, row in lists().items():
            for issue in bd_json(name, "list", "--all", "--limit", "0", "--metadata-field", "state=running"):
                if not self.workers.own_job(meta(issue)["worker"]):
                    running.append(issue | {"list": name, "repo": row})
        return running

    def pause(self, issue):
        self.workers.stop(meta(issue)["worker"])
        if issue["issue_type"] != "epic":
            self.save_work(self.folder(self.parent(issue), issue), issue["title"])
        self.update(issue, state="parked", since=int(time.time()), make_room=None, question="You were paused for something urgent. Your work so far is committed; go on.")

    def tell(self, issue, text):
        answers = "`pass` or `fix`" if issue["issue_type"] == "epic" else "`done`, `blocked` or `failed`"
        return f"{text}\nSend no message to anyone. End with one line: {answers} and {issue['id']}."

    def start(self, epic, issue, wake):
        folder = self.folder(epic, issue)
        m = meta(issue)
        review = issue["issue_type"] == "epic"
        claim = [] if review else ["--claim"]  # with the state in one command: a claimed task without one is never started
        if not review and issue["status"] in ("blocked", "closed"):  # `bd` does not claim these
            bd(issue["list"], "update", issue["id"], "--status", "open")
        now = int(time.time())
        if wake:
            text = m.get("question") or "You can go on: what you waited for is done. Read the task again first."
            self.update(issue, *claim, state="running", since=now, question=None, make_room=None)
            log(f"{issue['id']}: wake {m['worker']}")
            try:
                found = self.workers.wake(m["worker"], self.tell(issue, text), self.events)
            except Exception:
                self.update(issue, state="paused")
                raise
            if not found:
                self.replace(issue, int(m.get("level", 0)))
            return
        level = int(m.get("level", 0))
        text = f"Worktree: {folder}\n{'Epic' if review else 'Task'}: {issue['id']}"
        if "before" in m:
            text += "\nAnother worker started on it and is gone. Read its notes and what it changed first."
        # Written before the start: a crash in between finds no such worker, and the task gets a new one.
        worker = f"{issue['id'].replace('.', '-')}-{now}"
        self.update(issue, *claim, worker=worker, state="running", since=now)
        log(f"{issue['id']}: start {worker} in {folder}")
        try:
            self.workers.start(worker, self.tell(issue, text), review, level == 2, self.events)
        except Exception:
            back = [] if review else ["--status", "open", "--assignee", ""]
            self.update(issue, *back, worker=None, state=None, since=None)
            raise

    # ------------------------------------------------ worktrees

    def folder(self, epic, issue=None):
        """The feature's worktree, or the task's own for a parallel task; made on first use."""
        alone = issue is not None and "parallel" in labels(issue)
        owner = issue if alone else epic
        folder = meta(owner).get("worktree")
        if folder and Path(folder).is_dir():
            return folder
        checkout = epic["repo"]["checkout"]
        if not checkout:
            raise CommandError(f"the list {epic['list']} has no checkout on this machine")
        if folder:  # somebody removed it; the branch has the work
            sh("wt", "-C", checkout, "switch", meta(owner)["branch"], "--no-cd", "--yes")
            return folder
        remote = "origin" in git(checkout, "remote").split()
        if remote:
            git(checkout, "fetch", "--quiet", "origin")
        if alone:
            self.folder(epic)
            base = meta(epic)["branch"]
        else:
            base = sh("wt", "-C", checkout, "config", "state", "default-branch").strip()
        taken = set(git(checkout, "for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads").split())
        taken |= {ref.removeprefix("origin/") for ref in git(checkout, "for-each-ref", "--format=%(refname:lstrip=2)", "refs/remotes/origin").split()}
        slug = "-".join(re.findall(r"[a-z0-9]+", owner["title"].lower()))[:40].strip("-") or "task"
        wanted = branch = meta(owner).get("branch") or f"feat/{slug}"
        number = 2
        while branch in taken:
            branch = f"{wanted}-{number}"
            number += 1
        start = base if alone or not remote else f"origin/{base}"
        sh("wt", "-C", checkout, "switch", "--create", branch, "--base", start, "--no-cd", "--yes")
        folder = git(checkout, "for-each-ref", "--format=%(worktreepath)", f"refs/heads/{branch}")
        self.update(owner, worktree=folder, branch=branch, base=base)
        return folder

    def save_work(self, folder, title):
        if git(folder, "status", "--porcelain"):
            git(folder, "add", "-A")
            git(folder, "commit", "--no-verify", "-m", f"wip: {title}")

    # ------------------------------------------------ review and finish

    def complete(self, epic, children):
        folder = self.folder(epic)
        for task in children:
            if "parallel" in labels(task) and "worktree" in meta(task) and "merged" not in meta(task):
                task = task | {"list": epic["list"], "repo": epic["repo"]}
                if not self.merge_into(folder, meta(task)["branch"]):
                    self.add_fix(epic, f"Merge {meta(task)['branch']} into {meta(epic)['branch']}", "The two branches conflict. Merge them so that both changes keep working.")
                    self.update(task, merged=1)
                    return []
                self.update(task, merged=1)
                sh("wt", "-C", meta(task)["worktree"], "remove", "--foreground")
        if "merged" not in meta(epic) and meta(epic).get("reviewed") != git(folder, "rev-parse", "HEAD"):
            return [self.job(epic, epic)]
        _, retry_at = self.failed.get(epic["id"], (0, 0))
        if time.time() < retry_at:
            self.look_again(retry_at)
            return []
        self.busy.add(epic["id"])
        self.finisher.submit(self.finish, epic, folder, children)
        return []

    def reviewed(self, epic, word, query):
        still_open = [c for c in query("list", "--all", "--parent", epic["id"]) if c["status"] not in NOT_NEEDED]
        log(f"{epic['id']}: open after the review: {[(c['id'], c['status'], *labels(c)) for c in still_open]}")
        if word == "pass" and not still_open:
            self.update(epic, reviewed=git(self.folder(epic), "rev-parse", "HEAD"), **self.forget())
        elif word == "fix" and any(c["status"] not in ("deferred", "planned") for c in still_open):  # nobody would release these
            self.update(epic, **self.forget())
        else:
            self.no_answer(epic, "`pass` needs all tasks closed, `fix` needs at least one new task with the status open.")

    def merge_into(self, folder, ref):
        try:
            git(folder, "merge", "--no-edit", ref)
            return True
        except CommandError:
            if not (Path(git(folder, "rev-parse", "--absolute-git-dir")) / "MERGE_HEAD").exists():
                raise
            git(folder, "merge", "--abort")
            return False

    def add_fix(self, epic, title, text):
        fixes = int(meta(epic).get("fixes", 0)) + 1
        self.update(epic, fixes=fixes)
        who = ["--status", "mine"] if fixes > 3 else []
        bd(epic["list"], "create", title, "--parent", epic["id"], "--description", text, *who)

    def finish(self, epic, folder, children):
        """Runs in the finisher thread. Every step looks at what is already done, so it can be repeated."""
        try:
            self.merging.take(wait=True)
            self.finish_steps(epic, folder, children)
            self.failed.pop(epic["id"], None)
            if "notify" in labels(epic) and bd_json(epic["list"], "show", epic["id"])[0]["status"] in ("in_review", "closed"):
                telegram(f"🟢 {epic['id']} is finished: {epic['title']}")
        except Exception as error:
            tries = self.failed.get(epic["id"], (0, 0))[0] + 1
            self.failed[epic["id"]] = (tries, time.time() + 60 * tries)
            log(f"{epic['id']}: finishing failed ({tries}): {error!r}")
            if tries >= 3:
                self.failed.pop(epic["id"])
                bd(epic["list"], "create", f"Could not finish: {epic['title']}", "--parent", epic["id"], "--status", "mine", "--description", f"{error}\n\nClose this to try again.")
        finally:
            self.merging.free()
            self.busy.discard(epic["id"])
            self.events.put(None)

    def finish_steps(self, epic, folder, children):
        goal = meta(epic)["go"]
        branch = meta(epic)["branch"]
        base = meta(epic)["base"]
        on_github = re.fullmatch(r"[^/]+/[^/]+", epic["repo"]["source"]) is not None
        if not on_github or not git(folder, "log", "--oneline", f"origin/{base}..HEAD"):
            return self.update(epic, "--status", "in_review")

        if "merged" not in meta(epic):
            pr = self.pull_request(folder, branch)
            if pr is None:
                git(folder, "push", "--set-upstream", "origin", branch)
                return self.add_fix(epic, "Open the draft PR", f"The branch {branch} is pushed but has no PR.")
            if pr["state"] == "OPEN":
                if goal == "review":
                    git(folder, "push", "origin", branch)
                    return self.update(epic, "--status", "in_review")
                if not self.merge(epic, folder, children, branch, base):
                    return None
            self.update(epic, merged=1)

        if goal == "deploy" and not self.deploy(epic, folder):
            return self.update(epic, "--status", "in_review")
        sh("wt", "-C", folder, "remove", "--foreground")
        return self.update(epic, "--status", "closed", worktree=None)

    def pull_request(self, folder, branch):
        found = json.loads(sh("gh", "pr", "list", "--head", branch, "--state", "all", "--json", "number,state,isDraft", cwd=folder))
        found = [pr for pr in found if pr["state"] != "CLOSED"]
        return found[0] if found else None

    def merge(self, epic, folder, children, branch, base):
        git(folder, "fetch", "--quiet", "origin")
        if not self.merge_into(folder, f"origin/{base}"):
            self.add_fix(epic, f"Update the branch to {base}", f"origin/{base} conflicts with the branch. Merge it so that both changes keep working.")
            return False
        head = git(folder, "rev-parse", "HEAD")
        self.update(epic, reviewed=head)
        for check in dict.fromkeys(meta(c)["check"] for c in children if meta(c).get("check")):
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
        sh("gh", "pr", "merge", branch, "--squash", "--match-head-commit", head, cwd=folder)
        return True

    def deploy(self, epic, folder):
        """The deploy restarts this service, so it is a unit of its own (dispatch-deploy@); starting it again joins it."""
        if not shutil.which("deploy-main"):
            telegram(f"🟠 {epic['id']} is merged but not deployed, the deploy job is not installed yet: {epic['title']}")
            return False
        unit = f"dispatch-deploy@{sh('systemd-escape', '--path', folder).strip()}.service"
        try:
            sh("systemctl", "--user", "start", unit, timeout=4 * 3600)
            return True
        except CommandError:
            result = sh("journalctl", "--user", "--unit", unit, "--identifier", "bash", "--output", "cat", "--lines", "8")
            telegram(f"🔴 {epic['id']} is merged, but the deploy failed or is half done: {epic['title']}\n\n{result}")
            return False


class Workers:
    """Workers as subagents of this omp session. The three functions are omp's own, from its Python prelude."""

    def __init__(self, agent, wait, write):
        self.agent = agent
        self.wait = wait
        self.write = write
        self.jobs = {}  # worker -> the omp job of its current turn

    def start(self, worker, prompt, review, strong, events):
        model = {"model": STRONG_MODEL} if strong else {"model": MODEL} if MODEL else {}
        handle = self.agent(prompt, agent="feature-reviewer" if review else "worker", label=worker, **model)
        if handle.id != worker:
            handle.cancel()
            raise RuntimeError(f"omp named the worker {handle.id}, not {worker}")
        self.watch(worker, worker, events)

    def wake(self, worker, message, events):
        """False when this session has no such worker."""
        # omp names the job of a woken worker with the first free name of: worker, worker-2, worker-3 ...
        job = worker
        number = 2
        while self.known(job):
            job = f"{worker}-{number}"
            number += 1
        try:
            self.write(f"agent://{worker}", message)
        except RuntimeError as error:
            log(f"{worker}: not woken: {error}")
            return False
        until = time.monotonic() + 30
        while not self.known(job):
            if time.monotonic() > until:
                raise RuntimeError(f"{worker} got the message but did not start")
            time.sleep(0.1)
        self.watch(worker, job, events)
        return True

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
        self.write(f"proc://{self.jobs.pop(worker)}/kill", "")

    def own_job(self, worker):
        """For a worker of any service: true while it sits in a command or a wait of more than a minute, such as its test run."""
        transcript = next(STATES.glob(f"*/sessions/*/{worker}.jsonl"), None)
        if transcript is None:
            return False
        with transcript.open("rb") as file:
            file.seek(max(0, file.seek(0, os.SEEK_END) - 256 * 1024))
            lines = file.read().split(b"\n")[1:]
        open_calls = {}
        for line in lines:
            if b'"tool_execution_start"' in line:
                call = json.loads(line)["data"]
                open_calls[call["toolCallId"]] = call
            elif b'"toolResult"' in line:
                open_calls.pop(json.loads(line).get("message", {}).get("toolCallId"), None)
        minute_ago = datetime.now(UTC) - timedelta(minutes=1)
        return any(c["toolName"] in ("bash", "wait") and datetime.fromisoformat(c["startedAt"]) < minute_ago for c in open_calls.values())


def serve(agent, wait, write):
    """The loop. Called once by the model of the session, in a cell that never ends."""
    global heartbeat
    os.environ["DISPATCHER"] = PROFILE  # the bd hooks ring only the other dispatchers for its own changes
    workers = Workers(agent, wait, write)

    def heartbeat():
        workers.known("heartbeat")  # hangs when omp hangs, so systemd hears nothing
        notify(b"WATCHDOG=1")

    notify(b"READY=1")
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


def main():
    match sys.argv[1:]:
        case ["go", epic, *finish] if len(finish) < 2:
            return go(epic, finish[0] if finish else None)
        case ["quick", finish, *text]:
            return quick(finish, text)
        case ["profile", *args] if len(args) < 3:
            return profile_command(args)
        case ["ring"]:
            return ring_command()
        case ["ring-until-answered", profile]:
            return ring_until_answered(profile)
        case ["status"]:
            return status()
        case ["cards" | "watch" as name]:
            return board_command(name)
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main())
