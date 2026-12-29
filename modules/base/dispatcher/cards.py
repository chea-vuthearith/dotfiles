"""The cards of the board, made from the lists in Beads. A card is an epic with the tasks below it, or a task without a
parent. moves() has every move the user may make. Metadata read here and written elsewhere:
  from      the column before the last move
  review    what a card in review waits for, see ./github.py; without it, for the user's look
  pr        number of its pull request
  start_at  its time from `dispatch at`, see ./dispatcher.py; repeat = when it comes again
"""

import json
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import when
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
    go_question,
    has_reply,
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
    starts_later,
    stays_local,
    steps,
    transcript_of,
    waiting_start,
    wanted_profile,
    with_others,
)

COLUMNS = ("todo", "mine", "planning", "planned", "open", "in_progress", "blocked", "deferred", "in_review", "closed", "dropped")
NAMES = {status: status.replace("_", " ").capitalize() for status in COLUMNS}
OWN_LABELS = {"parallel", "quick", "feedback", "notify", "now"}  # they steer the dispatcher and are not the user's tags
FEEDBACK = re.compile(r"feedback \d+")  # counts the rounds and stays; the metadata `feedback` says that one is on
ON_GITHUB = {  # values of `review` that the user has to act on
    "closed": "Closed on GitHub, drop it?",
    "unmerged": "Merged on GitHub without the last work in its worktree: look at what is left",
    "changes asked": "Changes asked on GitHub: plan the fixes",
    "ready to merge": "Merge it on GitHub",
}
NOT_LABELS = ("closed", "unmerged")  # values of `review` that the card does not also show as a label
NOT_TOLD = {"mine": "Yours to do", "planned": "Approve the plan"}  # red without a message: he put it there or was told already
ASK_TIME = {
    "mine": "When should it remind you?",
    "planned": "When may it start?",
    "open": "When may it start?",
    "blocked": "When do you want to look at it again?",
    "deferred": "When may it start?",
}
TIME_LABEL = {"mine": "reminder", "blocked": "look again"}
NOT_WORKED_ON = ("todo", "deferred", "closed", "dropped")
WORKING = ("open", "in_progress", "blocked")
PUT_AWAY = ("deferred", "dropped")


def board():
    """Every card in the order of the board, the lists that could not be read, the profiles whose dispatcher is stopped,
    the pause and the workers."""
    rows = lists(personal=True)
    with ThreadPoolExecutor(8) as pool:
        read = list(pool.map(lambda name: read_list(name, rows[name]), rows))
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
        "lists": [{"name": name, "repo": repo_of(row)} for name, row in rows.items()],
    }


def repo_of(row):
    return row["source"].rsplit("/", 1)[-1]


def stopped():
    return [profile for profile in PROFILES if not Lock(f"{profile}/waiting").held()]


def read_issues(name):
    return [json.loads(line) for line in sh("bd", f"@{name}", "export", timeout=30).splitlines()]


def read_list(name, row):
    """Its cards, how many workers run on them, and why it could not be read."""
    try:
        issues = read_issues(name)
        return cards(name, row, issues), sum(meta(issue).get("state") == "running" for issue in issues), None
    except CommandError as error:
        return [], 0, str(error)


def top(issue, known):
    """The id of the card the issue belongs to."""
    while issue["issue_type"] != "epic" and (parent := known.get(parent_id(issue))):
        issue = parent
    return issue["id"]


def cards(name, row, issues):
    known = with_others(name, {issue["id"]: issue for issue in issues})
    home = {issue["id"]: top(issue, known) for issue in issues}
    children = defaultdict(list)
    for key in home:
        if home[key] != key:
            children[home[key]].append(known[key])
    order = lambda issue: (issue["priority"], issue["created_at"])  # noqa: E731
    found = [card(name, row, known[key], sorted(children[key], key=order), known) for key in home if home[key] == key]
    return [c for _, c in sorted(found, key=lambda pair: pair[0])]


def is_tag(label):
    """Whether a label is one of the user's own."""
    return label not in OWN_LABELS and not FEEDBACK.fullmatch(label)


def parent_id(issue):
    return next((d["depends_on_id"] for d in issue.get("dependencies") or [] if d["type"] == "parent-child"), None)


def card(name, row, issue, children, known):
    """The card, with its place inside its column."""
    m = meta(issue)
    place = column(issue, children, known)
    own = own_column(issue, place)
    profile = wanted_profile(issue, row)
    red = needs_user(issue, children, place, known)
    wait = waits(issue, children, place, known, profile)
    pr = m.get("pr")
    starts = new_tasks(children) if place == "in_review" else []
    look = place == "in_review" and stays_local(issue)
    auto = None if place in ("closed", "dropped") else auto_of(issue)
    can_stop = auto and "merged" not in m
    made = {
        "id": issue["id"],
        "list": name,
        "repo": repo_of(row),
        "title": issue["title"],
        "desc": issue.get("description", ""),
        "brief": m.get("brief"),  # what a preparer wrote about it as an idea
        "column": place,
        "from": m.get("from"),
        "red": red,
        "wait": wait,
        "review": m.get("review") if place == "in_review" and m.get("review") not in NOT_LABELS else None,
        # to ask before `dispatch go ID --yes QUESTION`
        "go": (start_question(issue, starts) if starts else go_question(name, issue)) if place == "in_review" else None,
        "starts": len(starts),  # new tasks that this go starts, instead of ending the card
        # what `dispatch auto` takes; only `off` where nothing can be allowed any more, but still be taken back
        "steps": steps(name, row, issue, own) or (["off"] if can_stop else []),
        "machines": machines(name, row, issue, own),
        # to ask for the time that `dispatch at` takes; None where it takes none
        "ask_time": None if no_time(name, issue, place, children) else ASK_TIME[place],
        "tags": [label for label in labels(issue) if is_tag(label)],
        "feedback": next(filter(FEEDBACK.fullmatch, labels(issue)), None),  # `feedback N`: its last round
        "pr": {"number": int(pr), "url": f"https://github.com/{row['source']}/pull/{pr}"} if pr else None,
        "tasks": [{"id": c["id"], "title": c["title"], "state": c["status"]} for c in children if "feedback" not in labels(c)],
        "items": [item(c) for c in children if c["status"] == "mine" or ("feedback" in labels(c) and c["status"] != "closed") or (look and has_reply(c))],
        "unpushed": look,  # `dispatch diff` shows the fixes, and `items` has the replies to them
        "agent": agent([issue, *children]),
        "comments": [{"who": c["author"], "when": c["created_at"], "text": c["text"]} for c in issue.get("comments") or []],
        "auto": auto,
        "start_at": start_at(issue),
        "repeat": m.get("repeat"),
        "planner_pane": m.get("planner_pane"),
        "pair_pane": m.get("pair_pane"),
        "profile": {"name": profile, "override": profile != wanted_profile({}, row)},
        "profiles": PROFILES if issue["issue_type"] == "epic" and name != "personal" else [],  # what it may be set to
    }
    made["moves"] = moves(made, own)
    return (0 if red else 2 if wait else 1, issue["priority"], issue["created_at"]), made


def machines(name, row, issue, place):
    """Where the card can be deployed, now with `dispatch ship` or later with `dispatch auto`."""
    ships = place == "in_review" and row["source"] == DEPLOY_REPO and merges(name) and not stays_local(issue)
    return HOSTS if ships or "deploy" in steps(name, row, issue, place) else ()


def column(issue, children, known):
    status = issue["status"]
    if status not in COLUMNS:  # bd's own `pinned` and `hooked`; waits() says so on the card
        return "todo"
    if issue["issue_type"] != "epic" or status != "open":
        return status
    if "go" not in meta(issue):
        return "planned"
    if "repeat" in meta(issue):  # its copies do the work
        return "open"
    if needs_help(issue, children, known):
        return "blocked"
    if "start_at" in meta(issue) and not is_running([issue, *children]):  # also with work from before it had a time
        return "open"
    return "in_progress" if "state" in meta(issue) or any(map(started, children)) else "open"


def start_at(issue):
    """The time from `dispatch at`: in seconds, in full, and as a label while it is not there yet or repeats."""
    kind = "starts" if released(issue) else TIME_LABEL.get(issue["status"])
    if not kind or "start_at" not in meta(issue):
        return None
    at = datetime.fromtimestamp(meta(issue)["start_at"])
    now = datetime.now()
    if "repeat" in meta(issue):
        return {"at": int(at.timestamp()), "date": when.full(at), "label": f"repeats, next {when.short(at, now)}"}
    return {"at": int(at.timestamp()), "date": when.full(at), "label": f"{kind} {when.short(at, now)}" if at > now else None}


def no_time(name, issue, place, children):
    """Why `dispatch at` can't set a time on the card, or None."""
    if place not in ASK_TIME:
        return f"is in {NAMES[place]}; a time can be set in {', '.join(NAMES[p] for p in ASK_TIME)}"
    if place == "mine" or issue["status"] == "blocked":
        return None
    if place == "blocked":
        return "waits for your answer; it goes on when it has that"
    if name == "personal":
        return "is on the list personal, where no agent works"
    if meta(issue).get("state") == "together":
        return "is one you work on yourself with pair"
    if place == "deferred" and "job" in meta(issue):
        return "has feedback that was not studied to the end; bring it back first with dispatch move"
    put_off = () if place == "deferred" and "from" not in meta(issue) else ("deferred",)
    if issue["issue_type"] == "epic" and all(c["status"] in (*NOT_NEEDED, *put_off) for c in children):
        return "has no tasks that can start; plan it first"
    return None


def no_repeat(issue, place, children):
    """Why a time that `dispatch at` can set on the card can't repeat, or None."""
    if place in TIME_LABEL:
        return f"is in {NAMES[place]}, where a time does not repeat; {when.EXAMPLE}"
    if {"branch", "worktree", "pr"} & meta(issue).keys() or any(map(started, children)):
        return "has begun, and only a card without any work can repeat; make a new one for it"
    return None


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


def needs_user(issue, children, place, known):
    """What the user has to do, when the work can't be finished without it. This makes the card red, and nothing else does."""
    if place in NOT_WORKED_ON or (place == "open" and "repeat" in meta(issue)):  # each copy asks for itself
        return None
    if place == "planned" and "feedback" in meta(issue) and not may_approve_itself(issue):
        return "Approve the plan for the feedback"
    asks = ("go" in meta(issue) and place in (*WORKING, "in_review")) or (place == "planned" and may_approve_itself(issue))
    asks = asks or (place == "in_review" and any(map(FEEDBACK.fullmatch, labels(issue))))  # a reply that could not be posted
    if asks or (place == "planning" and "feedback" in meta(issue)):
        asked = [c["title"] for c in children if c["status"] == "mine" and not unfinished(c, known)]
        if asked:
            return "; ".join(asked)
    if place != "in_review" or "below" in meta(issue):
        left = [issue, *still_needed(children, place, known)]
        gone = []
        for other in (other for i in left for other in unfinished(i, known)):
            # dropping a card leaves the status of its tasks as it was
            gone += [i["title"] for i in (known[top(other, known)], other) if i["status"] == "dropped"][:1]
        if gone:
            return f"Waits for what was dropped: {', '.join(dict.fromkeys(gone))}. Drop this too or remove the dependency"
    if "start_at" in meta(issue) and issue["status"] in ("mine", "blocked"):
        if start_at(issue)["label"]:
            return None
        return "Reminder: yours to do" if place == "mine" else "Can it go on?"
    if place in NOT_TOLD and not (place == "planned" and may_approve_itself(issue)):
        return NOT_TOLD[place]
    review = meta(issue).get("review")
    if place == "in_review" and review in ON_GITHUB and not (review == "changes asked" and "news" in meta(issue)):
        return ON_GITHUB[review]
    if place == "in_review" and "review" not in meta(issue):
        undone = next((c for c in children if c["status"] == "blocked"), None)
        if undone:
            return f"See why it is not done: {reason(undone) or 'no reason noted'}"
        if "unreviewed" in meta(issue):
            return "The agent review was not finished: check the result yourself"
        return "Look at the fixes" if stays_local(issue) else "Look at the result"
    return None


def waits(issue, children, place, known, profile):
    if place in ("in_review", "closed", "dropped") or (place == "open" and starts_later(issue)):
        return None
    reasons = []
    if issue["status"] not in COLUMNS:
        reasons.append(f"has the status {issue['status']}, which has no column")
    if place == "in_progress" and meta(issue).get("state") == "together" and "done" not in meta(issue) and not pair_lock(issue["id"]).held():
        reasons.append("you were working on this")
    if issue["status"] == "blocked" and (why := reason(issue)):
        reasons.append(why)
    own = {issue["id"], *(c["id"] for c in children)}
    needed = unfinished(issue, known)
    told = bool(reasons)  # the reason on a blocked card is also that of its tasks
    for task in still_needed(children, place, known):
        # what it needs inside the card is the normal order of the tasks or a question, which is red
        needed += [other for other in unfinished(task, known) if other["id"] not in own]
        if task["status"] == "blocked" and not told and not unfinished(task, known):
            reasons.append(f"{task['title']}: {reason(task) or 'blocked, no reason noted'}")
    below = known.get(meta(issue).get("below"))
    if below and place in WORKING and not needed and ending(issue) != "review" and children and not still_needed(children, place, known):
        needed.append(below)  # it is merged after that one
    if needed:
        reasons.append("waits for " + ", ".join(dict.fromkeys(other["title"] for other in needed)))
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
        "answer": m["reply"] if has_reply(issue) else m.get("answer"),
        "why": m.get("why"),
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
    issue = working(issues)
    if issue is None:
        return None
    m = meta(issue)
    if m.get("state") == "together":
        transcript = pair_session(issue)
        return {"name": "you + worker", "state": "together", "transcript": transcript and str(transcript)}
    transcript = transcript_of(m["worker"])
    return {"name": m["worker"], "state": m.get("state"), "transcript": transcript and str(transcript)}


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
