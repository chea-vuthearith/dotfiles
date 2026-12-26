"""What the worker of a card does, or its planner on this host, read from the transcript omp keeps of it. `dispatch follow` prints lines of JSON:
  {"worker", "state", "waiting", "new"}  the worker of the card and the user's comments it has not read yet, now and after
                                         each change; worker is null when the card never had one. new: another transcript
                                         starts here, what was printed before is over. worker is `planner` for a planner,
                                         with the state working or waiting
  {"who", "text"}                        who: worker for its texts, tool for one line per tool call, you for what the user
                                         wrote to it
"""

import json
import os
import re
import select
import sys
import time
from collections import deque
from pathlib import Path
from typing import NamedTuple

import cards
from dispatcher import PLANNER_POLL, RUNTIME, STATES, CommandError, by_user, find_card, meta

LAST = 200  # entries of a transcript that is opened
TOGETHER = "you + worker"
PLANNER = "planner"
WANTED = (b'"role":"assistant"', b'"role":"user"', b'"customType":"irc:incoming"')
TELLING = ("title", "command", "pattern", "path", "query", "code", "input")  # arguments that say what a tool call does


class Worker(NamedTuple):
    name: str | None
    state: str | None
    waiting: list
    transcript: Path | None


class Transcript:
    def __init__(self, path):
        self.path = path
        self.file = path.open("rb")
        self.inode = os.fstat(self.file.fileno()).st_ino

    def replaced(self):
        """omp may write a session to a new file and rename that."""
        try:
            return self.path.stat().st_ino != self.inode
        except FileNotFoundError:
            return False

    def read(self):
        """The new lines that matter, at most the last ones."""
        found = deque(maxlen=LAST)
        while line := self.file.readline():
            if not line.endswith(b"\n"):  # still being written
                self.file.seek(-len(line), os.SEEK_CUR)
                break
            if any(mark in line for mark in WANTED):
                found.append(line)
        return found


def follow(card_id):
    """Prints until its reader is gone."""
    reader = select.poll()
    reader.register(sys.stdout, 0)  # only tells when the other end is closed
    changed = RUNTIME / "changed"
    found = worker = transcript = shown = printed = seen = None
    read_at = looked_at = 0
    while True:
        # before the card: a comment is kept on the card before the worker gets it
        lines = transcript.read() if transcript else []
        now = changed.stat().st_mtime_ns if changed.exists() else 0
        stale = now != seen or time.monotonic() >= read_at + 30
        if stale:
            seen = now
            read_at = time.monotonic()
            try:
                found = find_card(card_id, up=True)
            except CommandError:  # the Beads server may be starting again
                if found is None:
                    raise
        for entry in [entry for line in lines for entry in entries(json.loads(line), found.card)][-LAST:]:
            say(entry)
        due = planner_pane(found) and time.monotonic() >= looked_at + PLANNER_POLL
        if stale or due or (transcript.replaced() if transcript else worker.name):
            looked_at = time.monotonic()
            worker = look(found)
        new = shown != (worker.name, worker.transcript) or bool(transcript and transcript.replaced())
        if new:
            shown = (worker.name, worker.transcript)
            transcript = Transcript(worker.transcript) if worker.transcript else None
        head = {"worker": worker.name, "state": worker.state, "waiting": worker.waiting}
        if new or head != printed:
            say(head | {"new": new})
            printed = head
        if reader.poll(0 if new else 300):
            return 0


def say(entry):
    print(json.dumps(entry), flush=True)


def planner_pane(found):
    """The pane on this host where the card may have its planner, if no worker is on the card."""
    pane = found.card["planner_pane"]
    here = found.card["column"] == "planning" and pane and cards.is_here(pane)
    return pane if here and not cards.working([found.issue, *found.children]) else None


def look(found):
    """The worker the board shows on the card, else its planner, else the last worker it had."""
    issues = [found.issue, *found.children]
    if issue := cards.working(issues):
        agent = cards.agent(issues)
        path = agent["transcript"]
        return Worker(agent["name"], agent["state"], written(meta(issue).get("said", ""), found.card), path and Path(path))
    if (pane := planner_pane(found)) and (session := cards.Planners().session(pane)):
        state, path = session
        return Worker(PLANNER, state, [], path if path.exists() else None)
    path = max((path for issue in issues for path in transcripts(issue["id"])), key=lambda path: path.stat().st_mtime, default=None)
    if path is None:
        return Worker(None, None, [], None)
    return Worker(TOGETHER if path.parents[1] == STATES / "pair" else path.stem, "finished", [], path)


def transcripts(issue_id):
    """Of every worker the issue had: the dispatcher names them ID-TIME, and the folder of a session with the user."""
    name = issue_id.replace(".", "-")
    yield from (path for path in STATES.glob(f"*/sessions/*/{name}-*.jsonl") if path.stem.removeprefix(f"{name}-").isdigit())
    yield from STATES.glob(f"pair/{issue_id}-*/*.jsonl")


def entries(line, card):
    """What a line of a transcript shows."""
    if line.get("customType") == "irc:incoming":
        return [{"who": "you", "text": text} for text in written(line["details"]["message"], card)]
    message = line.get("message") or {}
    if "parentIrc" in message:  # omp keeps it so when the worker was in the middle of its turn
        return [{"who": "you", "text": text} for text in written(message["parentIrc"]["body"], card)]
    content = message.get("content") or []
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    if message.get("role") == "user":
        text = "\n".join(part["text"] for part in content if part["type"] == "text")
        mine = message.get("attribution") == "user" and text.strip() and not text.startswith("/skill:pair ")
        return [{"who": "you", "text": text}] if mine else []
    if message.get("role") != "assistant":
        return []
    found = []
    for part in content:
        if part["type"] == "text" and part["text"].strip():
            found.append({"who": "worker", "text": part["text"].strip()})
        elif part["type"] == "toolCall":
            found.append({"who": "tool", "text": f"{part['name']}  {summary(part['arguments'])}".rstrip()})
    return found


def summary(arguments):
    text = next((arguments[key] for key in TELLING if isinstance(arguments.get(key), str)), "")
    text = re.sub(r"^\s*cd \S+\s*(;|&&|\n)\s*", "", text).removeprefix("@@:open ")
    text = " ".join(text.replace(str(Path.home()), "~").split())
    return text if len(text) <= 160 else text[:159] + "…"


def written(message, card):
    """The user's comments inside a message of the dispatcher, which may hold more than them."""
    found = {}
    for comment in card["comments"]:
        text = comment["text"].rstrip()
        place = f"{message}\n".find(by_user(card["id"], text) + "\n")
        if place >= 0 and len(text) > len(found.get(place, "")):
            found[place] = text
    return [found[place] for place in sorted(found)]
