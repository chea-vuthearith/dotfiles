"""The cards of the board, made from the lists in Beads. A card is an epic with the tasks below it, or a task without a
parent. moves() has every move the user may make. Metadata read here and written elsewhere:
  from      the column before the last move
  review    what a card in review waits for, see ./github.py; without it, for the user's look
  pr        number of its pull request
"""

import json
import os
import re
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dispatcher import (
    DEPLOY_REPO,
    HOSTS,
    MOST_WORKERS,
    NOT_NEEDED,
    PROFILES,
    CommandError,
    Lock,
    auto_of,
    blockers,
    can_go_on,
    ending,
    ending_of_list,
    go_question,
    held_back,
    labels,
    limit_text,
    limits,
    lists,
    max_workers,
    may_approve_itself,
    merges,
    meta,
    new_tasks,
    pair_lock,
    pair_session,
    paused,
    released,
    sh,
    start_question,
    steps,
    transcript_of,
    waiting_start,
    wanted_profile,
    with_others,
)

COLUMNS = ("todo", "mine", "planning", "planned", "open", "in_progress", "blocked", "deferred", "in_review", "closed", "dropped")
NAMES = {status: status.replace("_", " ").capitalize() for status in COLUMNS}
OWN_LABELS = {"parallel", "quick", "feedback", "notify", "now"}  # they steer the dispatcher and are not the user's tags
FEEDBACK = re.compile(r"feedback \d+")  # on a card whose plan answers this round of comments
ON_GITHUB = {  # values of `review` that the user has to act on
    "closed": "Closed on GitHub, drop it?",
    "unmerged": "Merged on GitHub without the last work in its worktree: look at what is left",
}
NO_EDIT = "A worker already works from this text"
ANSWER_PLANNER = "Answer the planner"  # red without a message: the planner asks in its own pane
TAIL = 256 * 1024  # bytes of a transcript that hold its last message
WORKING = ("open", "in_progress", "blocked")
PUT_AWAY = ("deferred", "dropped")


def board():
    """Every card in the order of the board, the lists that could not be read, the profiles whose dispatcher is stopped,
    the pause and the workers."""
    rows = lists(personal=True)
    planners = Planners()
    with ThreadPoolExecutor(8) as pool:
        read = list(pool.map(lambda name: read_list(name, rows[name], planners), rows))
    return {
        "cards": sorted((card for found, _, _ in read for card in found), key=lambda card: COLUMNS.index(card["column"])),
        "errors": [{"list": name, "error": error} for name, (_, _, error) in zip(rows, read, strict=True) if error],
        "stopped": stopped(),
        "paused": paused(),  # `paused since TIME`, or None
        "limits": limits(),
        "workers": {
            "running": sum(running for _, running, _ in read),
            "limit": max_workers(),
            "most": MOST_WORKERS,  # the highest limit
            "waits": held_back(),
        },
        "lists": [
            # works: takes tasks for workers
            {"name": name, "repo": repo_of(row), "works": name != "personal", "profile": wanted_profile({}, row), "ending": ending_of_list(name)}
            for name, row in rows.items()
        ],
        "profiles": PROFILES,  # what a project may be set to
    }


def repo_of(row):
    return row["source"].rsplit("/", 1)[-1]


def stopped():
    return [profile for profile in PROFILES if not Lock(f"{profile}/waiting").held()]


def read_issues(name):
    return [json.loads(line) for line in sh("bd", f"@{name}", "export", timeout=30).splitlines()]


def read_list(name, row, planners):
    """Its cards, how many workers run on them, and why it could not be read."""
    try:
        issues = read_issues(name)
        return cards(name, row, issues, planners), sum(meta(issue).get("state") == "running" for issue in issues), None
    except CommandError as error:
        return [], 0, str(error)


def top(issue, known):
    """The id of the card the issue belongs to."""
    while issue["issue_type"] != "epic" and (parent := known.get(parent_id(issue))):
        issue = parent
    return issue["id"]


def cards(name, row, issues, planners=None):
    planners = planners or Planners()
    known = with_others(name, {issue["id"]: issue for issue in issues})
    home = {issue["id"]: top(issue, known) for issue in issues}
    children = defaultdict(list)
    for key in home:
        if home[key] != key:
            children[home[key]].append(known[key])
    order = lambda issue: (issue["priority"], issue["created_at"])  # noqa: E731
    found = [card(name, row, known[key], sorted(children[key], key=order), known, planners) for key in home if home[key] == key]
    return [c for _, c in sorted(found, key=lambda pair: pair[0])]


def is_tag(label):
    """Whether a label is one of the user's own."""
    return label not in OWN_LABELS and not FEEDBACK.fullmatch(label)


def parent_id(issue):
    return next((d["depends_on_id"] for d in issue.get("dependencies") or [] if d["type"] == "parent-child"), None)


def card(name, row, issue, children, known, planners=None):
    """The card, with its place inside its column."""
    m = meta(issue)
    place = column(issue, children, known)
    planner = (planners or Planners()).of(m["planner_pane"]) if place == "planning" and m.get("planner_pane") else None
    own = own_column(issue, place)
    profile = wanted_profile(issue, row)
    red = needs_user(issue, children, place, known, planner)
    wait = waits(issue, children, place, known, profile)
    holding_it = [*dropped_needs(issue, children, place, known), *needs(issue, children, place, known)]
    pr = m.get("pr")
    starts = new_tasks(children) if place == "in_review" else []
    auto = None if place in ("closed", "dropped") else auto_of(issue)
    can_stop = auto and "merged" not in m
    made = {
        "id": issue["id"],
        "list": name,
        "repo": repo_of(row),
        "title": issue["title"],
        "desc": issue.get("description", ""),
        "column": place,
        "from": m.get("from"),
        "red": red,
        "wait": wait,
        # the other cards that `red` and `wait` name as what holds this one
        "waits_for": [{"id": key, "title": known[key]["title"]} for key in other_cards(holding_it, issue, known)],
        "review": m.get("review") if place == "in_review" and m.get("review") not in ON_GITHUB else None,
        # to ask before `dispatch go ID --yes QUESTION`
        "go": (start_question(issue, starts) if starts else go_question(name, issue)) if place == "in_review" else None,
        "starts": len(starts),  # new tasks that this go starts, instead of ending the card
        # what `dispatch auto` takes; only `off` where nothing can be allowed any more, but still be taken back
        "steps": steps(name, row, issue, own) or (["off"] if can_stop else []),
        "machines": machines(name, row, issue, own),
        "tags": [label for label in labels(issue) if is_tag(label)],
        "pr": {"number": int(pr), "url": f"https://github.com/{row['source']}/pull/{pr}"} if pr else None,
        "tasks": [{"id": c["id"], "title": c["title"], "state": c["status"]} for c in children if "feedback" not in labels(c)],
        "items": [item(c) for c in children if c["status"] == "mine" or ("feedback" in labels(c) and c["status"] != "closed")],
        "agent": agent([issue, *children]),
        "comments": [{"who": c["author"], "when": c["created_at"], "text": c["text"]} for c in issue.get("comments") or []],
        "auto": auto,
        "start_at": m.get("start_at"),
        "repeat": m.get("repeat"),
        "no_edit": NO_EDIT if place in ("in_progress", "blocked") else None,  # why its text can't be changed
        "planner_pane": m.get("planner_pane"),
        "planner": planner,  # of a card in planning: its host, and its state when that is this host
        "pair_pane": m.get("pair_pane"),
        "profile": {"name": profile, "override": profile != wanted_profile({}, row)},
        "profiles": PROFILES if issue["issue_type"] == "epic" and name != "personal" else [],  # what it may be set to
    }
    made["moves"] = moves(made, own)
    return (0 if red else 2 if wait else 1, issue["priority"], issue["created_at"]), made


class Planners:
    """The omp sessions in the panes of this host. Tern is asked once, when the first card needs it."""

    def __init__(self):
        self.lock = threading.Lock()
        self.panes = None

    def of(self, pane):
        """`planner` of a card with this `planner_pane`; None when nothing plans there any more."""
        host = pane.rpartition(":")[0]
        if not is_here(pane):
            return {"host": host, "state": None}
        found = self.session(pane)
        return found and {"host": host, "state": found[0]}

    def session(self, pane):
        """The state and the transcript of the omp in a pane of this host."""
        with self.lock:
            if self.panes is None:
                self.panes = read_panes()
        found = self.panes.get(pane.rpartition(":")[2])
        if not found:
            return None
        path = Path(found["omp_session_file"])
        return planner_state(found["working"], path), path


def is_here(pane):
    return pane.rpartition(":")[0] == os.uname().nodename


def read_panes():
    # an ssh session has no XDG_RUNTIME_DIR, where tern's socket is
    place = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    try:
        panes = json.loads(sh("env", f"XDG_RUNTIME_DIR={place}", "tern", "inspect", "--json", timeout=5))["panes"]
    except CommandError:  # no Tern runs here
        return {}
    return {str(pane["pane"]): pane for pane in panes if pane.get("omp_session_file")}


def planner_state(working, path):
    """Tern calls omp `working` also while a question is open in it, and for a moment not so between two of its steps."""
    try:
        with path.open("rb") as file:
            size = file.seek(0, os.SEEK_END)
            file.seek(max(0, size - TAIL))
            lines = file.read().split(b"\n")[1 if size > TAIL else 0 : -1]
        written = path.stat().st_mtime
    except FileNotFoundError:  # nothing was said yet
        return "working" if working else "waiting"
    answered = set()
    last = None
    for line in reversed(lines):
        if b'"role":"' not in line:
            continue
        message = json.loads(line).get("message") or {}
        last = last or message.get("role")
        if message.get("role") == "toolResult":
            answered.add(message["toolCallId"])
        elif message.get("role") == "assistant":
            calls = [part for part in message["content"] if part["type"] == "toolCall"]
            if any(call["name"] == "ask" and call["id"] not in answered for call in calls):
                return "waiting"
            break
        elif message.get("role") == "user":
            break
    between = last in ("toolResult", "user") and time.time() - written < 1
    return "working" if working or between else "waiting"


def machines(name, row, issue, place):
    """Where the card can be deployed, now with `dispatch ship` or later with `dispatch auto`."""
    ships = place == "in_review" and row["source"] == DEPLOY_REPO and merges(name)
    return HOSTS if ships or "deploy" in steps(name, row, issue, place) else ()


def column(issue, children, known):
    status = issue["status"]
    if status not in COLUMNS:  # bd's own `pinned` and `hooked`; waits() says so on the card
        return "todo"
    if issue["issue_type"] != "epic" or status != "open":
        return status
    if "go" not in meta(issue):
        return "planned"
    if needs_help(issue, children, known):
        return "blocked"
    return "in_progress" if "state" in meta(issue) or any(map(started, children)) else "open"


def own_column(issue, place):
    """The column without what holds the card: one that waits for the user is shown in blocked, but nobody moved it there."""
    return "in_progress" if place == "blocked" != issue["status"] else place


def is_running(issues):
    return any(meta(i).get("state") == "running" for i in issues)


def needs_help(issue, children, known):
    """Whether nothing of the released card runs and all that is left waits for the user or something outside."""
    m = meta(issue)
    if "worker" in m or is_running(children):
        return False
    under = underneath(issue, known)
    if (under and known[under[0]]["status"] == "dropped") or any(c["id"] == m.get("below_ask") and c["status"] != "closed" for c in children):
        return True  # see follow_below() in ./dispatcher.py
    left = still_needed(children, "open", known)
    no_start = any(is_lost(need, known) for need in unfinished(issue, known))
    return bool(left) and all(is_held(task, known, no_start) for task in left)


def is_held(task, known, no_start=False):
    """Whether it can't go on, now or later, without the user or something outside. `no_start`: its card can't start new ones."""
    if "state" in meta(task) and can_go_on(task, known):
        return False
    if no_start or task["status"] not in WORKING:
        return True
    needs = unfinished(task, known)
    if not needs:
        return task["status"] == "blocked"
    home = top(task, known)
    return any(is_lost(need, known) or (top(need, known) == home and is_held(need, known)) for need in needs)


def is_lost(need, known):
    return need["status"] == "mine" or "dropped" in (need["status"], known[top(need, known)]["status"])


def started(task):
    return task["status"] in ("in_progress", "blocked", "in_review") or "started_at" in task or "state" in meta(task)


def no_edit(key, card, known):
    """Why the text of this issue, the card or a part of it, can't be changed."""
    if key == card["id"]:
        return card["no_edit"]
    return NO_EDIT if started(known[key]) else None


def underneath(card, known):
    """The ids of the cards it is built on, the nearest first."""
    found = []
    while (key := meta(card).get("below")) in known and key not in found:
        found.append(key)
        card = known[key]
    return found


def cards_needed(issues, known):
    """The ids of the other cards that these issues of one card depend on."""
    return {top(known[key], known) for issue in issues for key in blockers(issue) if key in known} - {top(issues[0], known)}


def holding(key, home, known):
    """What an issue of the card `home` that depends on `key` waits for: that, or its card while its work is only on the
    branch of that card. None when it is done, or when `home` has a branch already and can't be built on that card any more."""
    issue = known[key]
    card = known[top(issue, known)]
    if issue["status"] != "closed":
        waits_for_qa = issue is card and card["status"] == "in_review" and "merged" in meta(card)
        return None if waits_for_qa else issue
    on_branch = card["status"] != "closed" and "branch" in meta(card) and "merged" not in meta(card)
    started = home in known and "branch" in meta(known[home])
    return card if on_branch and not started and card["id"] != home else None


def unfinished(issue, known):
    """What the issue waits for. The card that its own is built on is that only while it is put away."""
    home = top(issue, known)
    under = underneath(known.get(home, issue), known)
    found = [need for key in blockers(issue) if key in known and (need := holding(key, home, known)) and need["id"] not in under]
    if issue["id"] == home and under and known[under[0]]["status"] in PUT_AWAY:
        found.append(known[under[0]])
    return found


def still_needed(children, place, known):
    """The tasks the card is not finished without, and those in todo that they depend on."""
    if place == "todo":  # nothing was taken out of a card that is itself in todo
        return [c for c in children if c["status"] not in ("closed", "dropped")]
    needed = {c["id"] for c in children if c["status"] not in NOT_NEEDED}
    later = {c["id"] for c in children if c["status"] == "todo"}
    look = list(needed)
    while look:
        found = later.intersection(blockers(known[look.pop()])) - needed
        needed |= found
        look += found
    return [c for c in children if c["id"] in needed]


def needs_user(issue, children, place, known, planner):
    if place == "planned" and any(map(FEEDBACK.fullmatch, labels(issue))):
        return "Approve the plan for the feedback"
    if ("go" in meta(issue) and place in (*WORKING, "in_review")) or (place == "planned" and may_approve_itself(issue)):
        asked = [c["title"] for c in children if c["status"] == "mine" and not unfinished(c, known)]
        if asked:
            return "; ".join(asked)
    if gone := dropped_needs(issue, children, place, known):
        names = []
        for other, title in zip(gone, titles(gone, issue, known), strict=True):
            only_task = title != other["title"] and known[top(other, known)]["status"] != "dropped"
            names.append(f"{other['title']} ({title})" if only_task else title)
        return f"Waits for what was dropped: {', '.join(dict.fromkeys(names))}. Drop this too or remove the dependency"
    if place == "in_review" and meta(issue).get("review") in ON_GITHUB:
        return ON_GITHUB[meta(issue)["review"]]
    if place == "in_review" and "review" not in meta(issue):
        undone = next((c for c in children if c["status"] == "blocked"), None)
        if undone:
            return f"See why it is not done: {reason(undone) or 'no reason noted'}"
        return "The agent review was not finished: check the result yourself" if "unreviewed" in meta(issue) else "Look at the result"
    if planner and planner["state"] == "waiting":
        return ANSWER_PLANNER
    return None


def other_cards(issues, card, known):
    """The ids of the cards these issues belong to, without `card`."""
    return [key for key in dict.fromkeys(top(i, known) for i in issues) if key != card["id"]]


def titles(issues, card, known):
    """How `card` names what holds it: its own tasks, and of others the card."""
    return [i["title"] if top(i, known) == card["id"] else known[top(i, known)]["title"] for i in issues]


def dropped_needs(issue, children, place, known):
    """What the card needs and will not get, as it was dropped."""
    if place in ("deferred", "closed", "dropped") or (place == "in_review" and "below" not in meta(issue)):
        return []
    left = [issue, *still_needed(children, place, known)]
    # dropping a card leaves the status of its tasks as it was
    return [other for i in left for other in unfinished(i, known) if "dropped" in (other["status"], known[top(other, known)]["status"])]


def needs(issue, children, place, known):
    """What holds the card, without the normal order of its own tasks."""
    if place in ("in_review", "closed", "dropped"):
        return []
    own = {issue["id"], *(c["id"] for c in children)}
    left = still_needed(children, place, known)
    # what a task needs inside the card is the normal order of the tasks or a question, which is red
    needed = unfinished(issue, known) + [other for task in left for other in unfinished(task, known) if other["id"] not in own]
    below = known.get(meta(issue).get("below"))
    if below and place in WORKING and not needed and ending(issue) != "review" and children and not left:
        needed.append(below)  # it is merged after that one
    return needed


def waits(issue, children, place, known, profile):
    if place in ("in_review", "closed", "dropped"):
        return None
    reasons = []
    if issue["status"] not in COLUMNS:
        reasons.append(f"has the status {issue['status']}, which has no column")
    if place == "in_progress" and meta(issue).get("state") == "together" and "done" not in meta(issue) and not pair_lock(issue["id"]).held():
        reasons.append("you were working on this")
    if issue["status"] == "blocked" and (why := reason(issue)):
        reasons.append(why)
    told = bool(reasons)  # the reason on a blocked card is also that of its tasks
    for task in still_needed(children, place, known):
        if task["status"] == "blocked" and not told and not unfinished(task, known):
            reasons.append(f"{task['title']}: {reason(task) or 'blocked, no reason noted'}")
    if needed := needs(issue, children, place, known):
        reasons.append("waits for " + ", ".join(dict.fromkeys(titles(needed, issue, known))))
    if place in ("open", "in_progress") and released(issue) and meta(issue).get("state") != "together" and not is_running([issue, *children]):
        if limit := limit_text(profile):
            reasons.append(f"waits for {limit}")
        elif not reasons and (still_needed(children, place, known) or "reviewed" not in meta(issue)) and waiting_start(profile):
            reasons += {"place": ["waits for a free place"], "memory": ["waits for free memory"]}.get(held_back(), [])
    if place == "blocked" and not reasons:
        return "blocked, no reason noted" if issue["status"] == "blocked" else "waits for your answer"
    return "; ".join(reasons) or None


def reason(issue):
    """The last line of the notes: who blocks an issue notes why."""
    return (issue.get("notes") or "").strip().rsplit("\n", 1)[-1]


def item(issue):
    m = meta(issue)
    text = "\n\n".join(filter(None, (issue["title"], issue.get("description"))))
    return {
        "id": issue["id"],
        "from": m.get("from"),
        "says": text,
        "verdict": m.get("verdict"),
        "answer": m.get("answer"),
        "skip": "skip" in m,
        "open": issue["status"] == "mine",  # `dispatch answer` takes it
    }


def working(issues):
    """The issue whose worker the card shows, if it has one."""
    if meta(issues[0]).get("state") == "together":
        return issues[0]
    having = [i for i in issues if "worker" in meta(i)]
    return max(having, key=lambda i: (meta(i).get("state") == "running", float(meta(i).get("since", 0))), default=None)


def agent(issues):
    """The worker of the card; `active` while it works, or the user does with it."""
    issue = working(issues)
    if issue is None:
        return None
    m = meta(issue)
    if m.get("state") == "together":
        transcript = pair_session(issue)
        return {"name": "you + worker", "state": "together", "active": pair_lock(issue["id"]).held(), "transcript": transcript and str(transcript)}
    transcript = transcript_of(m["worker"])
    return {"name": m["worker"], "state": m.get("state"), "active": m.get("state") == "running", "transcript": transcript and str(transcript)}


def moves(card, own=None):
    """Where the user may put the card, and what that does. `own`: its own_column(), when that is another one."""
    place = card["column"]
    if place == "closed":
        return []
    found = {
        "mine": {"closed": "finished"},
        "planned": {"open": "approve, a worker may start"},
        "in_progress": {"blocked": "something outside holds it"},
        "blocked": {"in_progress": "nothing holds it any more"} if own in (None, place) else {},
    }.get(place, {})
    if place in ("deferred", "dropped"):
        back = card["from"] or ("planned" if card["tasks"] else "todo")
        found = {"open" if back in WORKING else back: "go on where it stopped" if place == "deferred" else "bring it back"}
    if place not in ("deferred", "dropped"):
        found["deferred"] = "stop for now"
    if place != "dropped":
        found["dropped"] = "not wanted any more"
    return [{"to": to, "why": why} for to, why in found.items()]
