"""What waits on the user: commitments from Google Chat, Gemini meeting notes and GitHub become cards
on their Vikunja board, and cards they move to Tasked go to the repo's orchestrator agent.

Modes (`commitments MODE`, run by commitments.nix):
  poll      nightly: new Chat messages, grouped by DM / room thread with some earlier messages as
            context (Claude Haiku via the Claude Code CLI lists the open work commitments, each quoting the message that
            sets it up; social and personal ones such as lunch or coffee are skipped; code checks the quote and decides the direction and due date) and action items naming the user in new
            "Notes by Gemini" docs become Backlog cards in the matching repo project, else the Inbox (Vikunja project 1).
            Open Chat cards are then rechecked one by one against their own DM or thread: when the
            side that owes it settled it later, the model quotes that whole message and a yes/no call
            agrees it settles the card, the card moves to Done. Model calls run one at a time; a
            conversation or card whose call fails is queued and retried with backoff until 07:00.
            GitHub: review requests in groundup-ai repos (skipped once the user has a draft or submitted
            review on the PR) and failing checks on the user's own open PRs;
            each becomes a card that goes straight to Tasked, so the repo's orchestrator drafts the
            review (pending, never submitted) or fixes the checks, then moves the card to Review
            for the user.
  dispatch  every minute: a card in Tasked goes to its repo's live orchestrator (Tern tab
            orch-<repo> or an omp pane in the repo; a dead one is revived with omp --continue, a
            missing one spawned); Inbox cards need a repo-<name> label first. The orchestrator
            acks by moving the card to Doing; no ack in 15 min: one resend, then Blocked + needs-you.
  auth      one-time Google consent: prints a URL, reads back the redirect URL, prints the
            authorized-user JSON for the sops secret commitments-google.
  run       start a poll now (systemctl --user start commitments).
  selftest  checks that run at build time (the Chat read-only guard).

Google Chat is strictly read-only: request() refuses any non-GET call to chat.googleapis.com.

Inputs (environment):
  CREDENTIALS      authorized-user JSON (client_id, client_secret, refresh_token).
  STATE_DIRECTORY  systemd StateDirectory: poll.json, dispatch.json.
  BOARD            command prefix of the board CLI (bun .../board.ts), the only Vikunja client.
  CLAUDE, MODEL    Claude Code binary and model (default claude, haiku); CLAUDE_CONFIG_DIR holds the user's login.
  GH               gh binary, logged in as the user. Repo checkouts come from the board projects'
                   "repo:"/"path:" lines (cloned with gh if missing).
  DRY_RUN=1        print what would be created, change nothing.
"""

import base64
import datetime as dt
import difflib
import fcntl
import io
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

UTC = dt.timezone.utc
FIRST_RUN_LOOKBACK = dt.timedelta(days=3)
MAX_BODY = 1500  # chars per message handed to the LLM
MAX_ITEMS = 200  # Chat messages per run; the rest wait for the next run
CONTEXT_MSGS = 6  # earlier messages of a DM/thread shown to the model with the new ones
CONVO_MSGS = 12  # new messages per model call; longer conversations are split into windows
RETRY_UNTIL_HOUR = 7  # failed model calls are retried until 07:00 local
CLAUDE_TIMEOUT = 300  # seconds per Claude Code call
FOLLOW_UP_DAYS = 3  # working days to wait on someone who gave no deadline
DEDUPE_WINDOW = dt.timedelta(days=3)
INBOX = "Inbox"
SOURCES = ("github", "chat", "meeting")
GH_ORG = "groundup-ai"
QA_FAIL = "Tested - Fail"  # QA's label for a failed manual test; "Tested - Pass" replaces it after a retest
DRY_RUN = os.environ.get("DRY_RUN") == "1"

# Audience of a Chat message, decided in code (see audience_chat).
ME = "me"  # only me (DM, only I am mentioned)
ME_AND_OTHERS = "me and others"  # I am among the addressees, or @all
OTHERS = "others"  # addressed to specific people, not me: skipped
GROUP = "group"  # group message with no explicit addressee: the model decides


def log(*a):
    print(*a, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- HTTP / auth


class ReadOnlyViolation(RuntimeError):
    pass


def request(method, url, token=None, body=None, params=None, timeout=60):
    if urllib.parse.urlsplit(url).hostname == "chat.googleapis.com" and method != "GET":
        raise ReadOnlyViolation(f"Google Chat is read-only here: refused {method} {url}")
    if params:
        url += "?" + urllib.parse.urlencode(params, doseq=True)
    data = None
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json; charset=UTF-8"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{method} {url}: HTTP {e.code} {e.read().decode()[:500]}") from None
    return json.loads(raw) if raw else {}


SCOPES = ["openid", "email", "profile"] + [
    "https://www.googleapis.com/auth/" + s
    for s in ("drive.readonly", "chat.messages.readonly", "chat.spaces.readonly", "directory.readonly")
]
REDIRECT = "http://127.0.0.1:8085/"


def credentials():
    return json.loads(Path(os.environ["CREDENTIALS"]).read_text())


def access_token(creds):
    """Returns (access_token, id token claims). `sub` is the Google account id, which
    is also the Chat `users/{id}` of the user."""
    data = urllib.parse.urlencode(
        {
            "client_id": creds["client_id"],
            "client_secret": creds["client_secret"],
            "refresh_token": creds["refresh_token"],
            "grant_type": "refresh_token",
        }
    ).encode()
    with urllib.request.urlopen("https://oauth2.googleapis.com/token", data, timeout=30) as r:
        tok = json.load(r)
    payload = tok["id_token"].split(".")[1]
    payload += "=" * (-len(payload) % 4)
    return tok["access_token"], json.loads(base64.urlsafe_b64decode(payload))


def auth():
    """Consent for the Desktop OAuth client of project chea-commitments. The browser lands on a
    dead 127.0.0.1 page whose address carries the code; paste that address (or the code)."""
    client = json.loads(Path(sys.argv[2]).read_text()) if len(sys.argv) > 2 else credentials()
    params = {
        "client_id": client["client_id"],
        "redirect_uri": REDIRECT,
        "response_type": "code",
        "access_type": "offline",
        "prompt": "consent",
        "scope": " ".join(SCOPES),
    }
    print("https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(params), file=sys.stderr)
    answer = input("redirect URL or code: ").strip()
    code = urllib.parse.parse_qs(urllib.parse.urlsplit(answer).query).get("code", [answer])[0]
    data = urllib.parse.urlencode(
        {"code": code, "client_id": client["client_id"], "client_secret": client["client_secret"], "redirect_uri": REDIRECT, "grant_type": "authorization_code"}
    ).encode()
    with urllib.request.urlopen("https://oauth2.googleapis.com/token", data, timeout=30) as r:
        tok = json.load(r)
    log("granted:", tok["scope"])
    print(json.dumps({"type": "authorized_user", "client_id": client["client_id"], "client_secret": client["client_secret"], "refresh_token": tok["refresh_token"]}))


def paged(token, url, key, params):
    params = dict(params)
    while True:
        page = request("GET", url, token, params=params)
        yield from page.get(key, [])
        if not page.get("nextPageToken"):
            return
        params["pageToken"] = page["nextPageToken"]


def identity(token):
    """(display name, words of the user's names) for audience and action-item matching."""
    person = request("GET", "https://people.googleapis.com/v1/people/me", token, params={"personFields": "names,emailAddresses"})
    name = (person.get("names") or [{}])[0]
    me = name.get("displayName") or person["emailAddresses"][0]["value"]
    # Directory names look like "[Chea] VuThearith": match each bracket-free word.
    my_names = {w for n in (name.get("givenName"), name.get("displayName")) if n for w in re.findall(r"[^\s\[\]]{3,}", n)}
    return me, my_names


# ---------------------------------------------------------------- state and board


def state_dir():
    return Path(os.environ.get("STATE_DIRECTORY", Path.home() / ".local/state/commitments"))


def load(name):
    path = state_dir() / name
    return json.loads(path.read_text()) if path.exists() else {}


def save(name, data):
    """Atomic: a crash leaves the old file, never a torn one."""
    if DRY_RUN:
        return
    path = state_dir() / name
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    tmp.replace(path)


def board(action, **args):
    cmd = shlex.split(os.environ.get("BOARD", "bun board.ts"))
    out = subprocess.run([*cmd, action, json.dumps(args)], capture_output=True, text=True)
    if out.returncode:
        raise RuntimeError(f"board {action}: {out.stderr.strip()}")
    return json.loads(out.stdout)


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


ROUTE_PROMPT = """A work item for the user, from {source} ({place}):
---
{quote}
---
Which project does it belong to? Projects (code repositories): {projects}.
First copy into "evidence" the exact words from the item that name or clearly point at that project's product
(empty if none). Answer "{inbox}" when there is no such evidence. "reason" is one short sentence."""


def route(c, projects, ask=None):
    """(project, reason): GitHub by repo; Chat and meetings by a project name in the space,
    meeting title or text (longest name wins, so GinaV2-PMARS beats GinaV2), else the model
    picks one or Inbox."""
    repos = [p for p in projects if p != INBOX]
    if c.get("repo"):
        hit = next((p for p in repos if p.lower() == c["repo"].lower()), None)
        return (hit, f"GitHub repo {GH_ORG}/{c['repo']}") if hit else (INBOX, f"no project for GitHub repo {c['repo']}")
    for where in ("place", "quote"):
        hay = norm(c.get(where, ""))
        hits = sorted((p for p in repos if len(norm(p)) >= 4 and norm(p) in hay), key=lambda p: -len(norm(p)))
        if hits:
            return hits[0], f"project name {hits[0]!r} in the {'space/meeting name' if where == 'place' else 'message'}"
    if ask and repos:
        props = {"evidence": {"type": "string"}, "project": {"type": "string", "enum": [*repos, INBOX]}, "reason": {"type": "string"}}
        schema = {"type": "object", "properties": props, "required": list(props)}
        try:
            r = ask(ROUTE_PROMPT.format(source=c["source"], place=c.get("place", ""), quote=c["quote"][:MAX_BODY], projects=", ".join(repos), inbox=INBOX), schema)
            words = re.findall(r"[a-z0-9]{3,}", r["evidence"].lower())
            evidence = r["evidence"].strip()
            # The small model guesses a project for vague items ("fix this issue"); only evidence it quoted counts.
            hay = (c["quote"] + " " + c.get("place", "")).lower()
            if r["project"] == INBOX or not words or not all(w in hay for w in words):
                return INBOX, f"model found no evidence for a project ({r['reason'].strip()})"
            return r["project"], f"model: {r['reason'].strip()} (evidence: {evidence!r})"
        except Exception as e:
            return INBOX, f"model failed ({e}); no project name matched"
    return INBOX, "no repo project matched"


def file_cards(found, now):
    """Writes commitments as cards. poll.json `cards` maps source id -> card id (never written twice)
    and keeps recent cards for the cross-source dedupe: same counterpart + similar action within
    DEDUPE_WINDOW becomes a note on the existing card."""
    state = load("poll.json")
    cards = state.setdefault("cards", {})
    recent = [r for r in state.get("recent", []) if now - dt.datetime.fromisoformat(r["at"]) < DEDUPE_WINDOW]
    projects = None
    for c in found:
        if c["id"] in cards:
            continue
        # Review requests are one card per PR already; similar PR titles in one repo are different work.
        dup = None if c.get("tasked") else next(
            (
                r
                for r in recent
                if r["who"].casefold() == c["who"].casefold() and difflib.SequenceMatcher(None, r["what"].lower(), c["what"].lower()).ratio() >= 0.6
            ),
            None,
        )
        if dup:
            log(f"{'would note' if DRY_RUN else 'noting'} on #{dup['card']}:", c["title"], c["link"])
            if not DRY_RUN:
                board("note", task=dup["card"], text=f"Also from {c['source']}: {c['link']}\n> {c['quote'][:500]}")
            cards[c["id"]] = dup["card"]
            save("poll.json", {**state, "recent": recent})
            continue
        if projects is None:
            projects = board("projects")
        project, reason = route(c, projects, ask=llm)
        labels = [c["source"], "i-owe" if c["direction"] == "i_owe" else "owed-to-me", *c.get("labels", [])]
        head = [f"source: {c['source']}", f"link: {c['link']}", f"{'from' if c['direction'] == 'i_owe' else 'to'}: {c['who']}"]
        head += [f"direction: {'owe' if c['direction'] == 'i_owe' else 'owed'}", f"due: {c['due']}"]
        quote = "\n".join("> " + line for line in c["quote"].strip().splitlines()[:30])
        log(f"{'would add' if DRY_RUN else 'adding'} [{project}: {reason}]:", c["title"], c["link"])
        if DRY_RUN:
            continue
        card = board("add", project=project, title=c["title"][:250], text="\n".join(head) + "\n" + quote, labels=labels, due=f"{c['due']}T09:00:00{local_offset()}")
        board("note", task=card["id"], text=f"routed to {project}: {reason}")
        if c.get("tasked"):
            board("move", task=card["id"], state="Tasked")
        cards[c["id"]] = card["id"]
        recent.append({"card": card["id"], "who": c["who"], "what": c["what"], "at": now.isoformat()})
        save("poll.json", {**state, "recent": recent})  # after every card: a crash never re-creates one


def local_offset():
    off = dt.datetime.now().astimezone().strftime("%z")
    return off[:3] + ":" + off[3:]


# ---------------------------------------------------------------- Chat (read-only)


def mentioned_users(msg):
    return [
        a["userMention"]["user"]
        for a in msg.get("annotations", [])
        if a.get("type") == "USER_MENTION" and a.get("userMention", {}).get("user", {}).get("name")
    ]


def mentions_name(text, my_names):
    return any(re.search(rf"\b{re.escape(n)}\b", text, re.I) for n in my_names)


def audience_chat(space, msg, my_id, my_names):
    if space.get("spaceType") == "DIRECT_MESSAGE":
        return ME
    mentioned = {u["name"] for u in mentioned_users(msg)}
    if "users/all" in mentioned:
        return ME_AND_OTHERS
    if f"users/{my_id}" in mentioned:
        return ME if len(mentioned) == 1 else ME_AND_OTHERS
    if mentioned:
        return OTHERS
    text = msg.get("text", "")
    # Named, or addressed to the whole room: includes me.
    if mentions_name(text, my_names) or re.search(r"\b(everyone|everybody|all of you|y'?all|whole team)\b", text, re.I):
        return ME_AND_OTHERS
    # "Mike, please ..." / "Mike: can you ..." names its addressee up front.
    if re.match(r"\s*[A-Z][a-z]+(\s+[A-Z][a-z]+)?\s*[,:]", text) and not re.match(r"\s*(hi|hey|hello|ok|okay|so|also|guys|team|all|everyone|folks)\b", text, re.I):
        return OTHERS
    return GROUP


def fetch_chat(token, since, my_id, my_names):
    """(conversations, cursor). New messages (at most MAX_ITEMS, oldest first) grouped into
    conversations: a whole DM, a room's top-level flow or one room thread, each with up to
    CONTEXT_MSGS earlier messages. Room conversations count only when the user wrote in them or a new
    message there is addressed to them. cursor is the newest message taken when the cap cut the
    rest, else None."""
    base = "https://chat.googleapis.com/v1"
    stamp = since.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    people = {}

    def display_name(user):
        """Chat omits displayName under user auth; the People API resolves it."""
        uid = user.get("name", "").removeprefix("users/")
        if user.get("displayName") or not uid:
            return user.get("displayName") or uid
        if uid not in people:
            try:
                p = request("GET", f"https://people.googleapis.com/v1/people/{uid}", token, params={"personFields": "names"})
                people[uid] = p["names"][0]["displayName"]
            except (RuntimeError, KeyError, IndexError):
                people[uid] = user["name"]
        return people[uid]

    def human(m):  # bots and webhooks (alerts, CI) never owe or are owed anything
        return m.get("text") and m.get("sender", {}).get("type") != "BOT"

    def is_mine(m):
        return m["sender"].get("name") == f"users/{my_id}"

    new = []
    for space in paged(token, f"{base}/spaces", "spaces", {"pageSize": 1000}):
        if space.get("lastActiveTime", "9") < stamp:
            continue
        msgs = paged(token, f"{base}/{space['name']}/messages", "messages", {"filter": f'createTime > "{stamp}"', "pageSize": 1000})
        new += [(space, m) for m in msgs if human(m)]
    new.sort(key=lambda sm: sm[1]["createTime"])
    cursor = new[MAX_ITEMS - 1][1]["createTime"] if len(new) > MAX_ITEMS else None
    groups = {}
    for space, m in new[:MAX_ITEMS]:
        # A room thread reply belongs to its thread; a room's top-level messages and a DM are one flow.
        key = m["thread"]["name"] if space.get("spaceType") != "DIRECT_MESSAGE" and m.get("threadReply") else space["name"]
        groups.setdefault(key, (space, []))[1].append(m)

    convos = []
    for key, (space, msgs) in groups.items():
        is_dm = space.get("spaceType") == "DIRECT_MESSAGE"
        flow = key == space["name"]
        if not is_dm and not any(is_mine(m) or audience_chat(space, m, my_id, my_names) in (ME, ME_AND_OTHERS) for m in msgs):
            continue  # room chatter the user neither joined nor was addressed in
        flt = f'createTime < "{msgs[0]["createTime"]}"' + ("" if flow else f' AND thread.name = "{key}"')
        page = request("GET", f"{base}/{space['name']}/messages", token, params={"filter": flt, "orderBy": "createTime desc", "pageSize": 4 * CONTEXT_MSGS})
        earlier = [m for m in page.get("messages", []) if human(m) and (is_dm or not flow or not m.get("threadReply"))][:CONTEXT_MSGS][::-1]
        # DM spaces have no name; call them after the other person.
        peer = next((display_name(m["sender"]) for m in earlier + msgs if not is_mine(m)), "direct message")
        title = peer if is_dm else space.get("displayName") or "group chat"
        space_id = space["name"].removeprefix("spaces/")

        def entry(m, is_new):
            thread = m.get("thread", {}).get("name", "")
            return {
                "id": f"chat:{m['name']}",
                "time": m["createTime"],
                "space": title,
                "from": display_name(m["sender"]),
                "sent_by_me": is_mine(m),
                "audience": None if is_mine(m) else audience_chat(space, m, my_id, my_names),
                "mentions": [display_name(u) for u in mentioned_users(m) if u["name"] not in (f"users/{my_id}", "users/all")],
                "text": m["text"][:MAX_BODY],
                "new": is_new,
                # Opens this exact message in its space/DM.
                "link": f"https://chat.google.com/{'dm' if is_dm else 'room'}/{space_id}/{thread.rsplit('/', 1)[-1]}/{m['name'].rsplit('/', 1)[-1]}",
            }

        convos.append({"space": title, "dm": is_dm, "peer": peer, "messages": [entry(m, False) for m in earlier] + [entry(m, True) for m in msgs]})
    log(f"chat: {len(new)} new messages since {since.isoformat()}, {len(convos)} conversations with the user")
    return convos, cursor


# ---------------------------------------------------------------- LLM

# The model reads one conversation and quotes; who owes whom, the audience check and
# the date maths are done in code, and a quote that is not in the conversation drops the item.
CONVO_PROMPT = """A Google Chat {place}. Lines marked [new] arrived since the last check; [earlier] lines are context.
---
{transcript}
---
List the commitments set up in the [new] lines that involve {me} and are still open at the end:
- someone asks {me} to do, send, answer, check or decide something concrete, or {me} promises to do something;
- {me} asks someone to do something for him, or someone promises {me} something.
Skip anything done, answered or called off later in the conversation, anything between other people,
greetings, thanks, acknowledgements ("ok", "yep", "clear now"), jokes, banter, FYIs, status updates and
questions already answered. Most conversations have none: then return an empty list.
For each commitment:
"quote" copies the words of the one message that sets it up exactly as written (without the [new] tag and name);
"act" is "request" when the quoted message asks someone to do it, "promise" when its writer commits to doing it;
"what" is a short imperative naming the concrete thing;
"deadline" copies the words that say when it is due, exactly as written ("tomorrow", "by Nov 10"), or "" if none;
"work" is true when it is about work, false when it is social or personal (lunch, dinner, coffee, drinks,
hangouts, games, personal errands or favours).
"""


def convo_schema():
    props = {
        "quote": {"type": "string"},
        "act": {"type": "string", "enum": ["request", "promise"]},
        "what": {"type": "string"},
        "deadline": {"type": "string"},
        "work": {"type": "boolean"},
    }
    item = {"type": "object", "properties": props, "required": list(props)}
    return {"type": "object", "properties": {"commitments": {"type": "array", "items": item}}, "required": ["commitments"]}


def flat(s):
    """Lowercase, one space between words: how quotes are matched against message text."""
    return " ".join(s.lower().split())


def quoted(quote):
    return re.sub(r"^\[(new|earlier)\]\s*", "", flat(quote).strip(" \"'“”`")).rstrip(" .!?,")


WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def add_workdays(d, n):
    while n:
        d += dt.timedelta(1)
        n -= d.weekday() < 5
    return d


def resolve_due(phrase, today, default_days):
    """(date, explicit) for a deadline phrase; small models get calendar maths wrong."""
    p = phrase.lower()
    if m := re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", p):
        return dt.date(*map(int, m.groups())), True
    month = r"\b(" + "|".join(MONTHS) + r")[a-z]*\.?"
    m = re.search(month + r"\s+(\d{1,2})\b", p) or re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + month, p)
    if m:
        a, b = m.groups()
        mon, day = (a, b) if a.isalpha() else (b, a)
        try:
            d = dt.date(today.year, MONTHS.index(mon[:3]) + 1, int(day))
            return (d if d >= today else d.replace(year=today.year + 1)), True
        except ValueError:
            pass
    if re.search(r"\b(today|tonight|asap|eod|end of (the )?day)\b", p):
        return today, True
    if "tomorrow" in p:
        return today + dt.timedelta(1), True
    for i, name in enumerate(WEEKDAYS):
        if re.search(rf"\b{name[:3]}({name[3:]})?\b", p):
            return today + dt.timedelta((i - today.weekday()) % 7 or 7), True
    if "next week" in p:
        return today + dt.timedelta(7 - today.weekday()), True
    if re.search(r"\b(end of (the )?week|eow|this week)\b", p):
        return today + dt.timedelta((4 - today.weekday()) % 7), True
    return add_workdays(today, default_days), False


class LLMError(RuntimeError):
    """Claude Code failed (usage limit, network, bad reply): the call is queued and retried (see retry_queue)."""


def llm(prompt, fmt):
    """One Claude Code call (MODEL, default haiku) on the user's own login (CLAUDE_CONFIG_DIR): prompt on
    stdin, reply checked against the JSON schema `fmt`. No tools, MCP servers, settings, CLAUDE.md or
    skills, and an empty working directory, so it sees nothing but the prompt."""
    cmd = [
        os.environ.get("CLAUDE", "claude"), "-p", "--model", os.environ.get("MODEL", "haiku"),
        "--safe-mode", "--setting-sources", "", "--tools", "", "--strict-mcp-config",
        "--disable-slash-commands", "--no-session-persistence",
        "--system-prompt", "You read workplace chat and answer only in the requested JSON.",
        "--output-format", "json", "--json-schema", json.dumps(fmt),
    ]
    # One model call at a time, also across processes (a manual run next to the timer's).
    with open(state_dir() / "model.lock", "a") as lock, tempfile.TemporaryDirectory() as cwd:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, cwd=cwd, timeout=CLAUDE_TIMEOUT)
            out = json.loads(r.stdout)
        except (OSError, subprocess.TimeoutExpired, ValueError) as e:
            raise LLMError(f"claude: {e}") from None
        if r.returncode or out.get("is_error") or not isinstance(out.get("structured_output"), dict):
            raise LLMError(f"claude: exit {r.returncode}, {out.get('subtype')}: {str(out.get('result'))[:200]}")
        return out["structured_output"]


def retry_queue(jobs, until):
    """Runs each (name, fn) in order. One that fails on the model goes to the back of the queue and
    is retried after 1, 2, 4 ... (at most 15) minutes, while other jobs go on, until `until` (epoch
    seconds). Returns the names still failing then; other errors propagate."""
    queue = [(0.0, 0, name, fn) for name, fn in jobs]  # (not before, failures, name, fn)
    failed = []
    while queue:
        queue.sort(key=lambda j: j[0])
        at, n, name, fn = queue.pop(0)
        time.sleep(max(0.0, at - time.time()))
        try:
            fn()
        except LLMError as e:
            wait = min(60 * 2**n, 900)
            if time.time() + wait > until:
                log(f"{name}: {e}; giving up, past the retry deadline")
                failed.append(name)
            else:
                log(f"{name}: {e}; retry {n + 1} in {wait}s")
                queue.append((time.time() + wait, n + 1, name, fn))
    return failed


def retry_deadline():
    """Failed model calls are retried until 07:00 local (the nightly run may take all night)."""
    now = dt.datetime.now()
    end = now.replace(hour=RETRY_UNTIL_HOUR, minute=0, second=0, microsecond=0)
    return (end if end > now else end + dt.timedelta(1)).timestamp()


def classify(convo, me):
    """[(message, {direction, who, what, deadline})] for the open commitments the model finds in
    the conversation's new messages. Each must quote the message that sets it up: a quote that is
    not verbatim in one new message (paraphrase, invention, earlier context) or has under three
    words besides links ("630", "usb hub", a bare doc link) drops the item. One card per quoted message."""
    msgs = convo["messages"]
    place = f"direct message between {me} and {convo['peer']}" if convo["dm"] else f'conversation in the group space "{convo["space"]}"'
    found, seen = [], set()
    first = next(i for i, m in enumerate(msgs) if m["new"])
    for start in range(first, len(msgs), CONVO_MSGS):
        lo, fresh = max(0, start - CONTEXT_MSGS), msgs[start : start + CONVO_MSGS]
        lines = [f"[{'new' if i >= start else 'earlier'}] {m['from']}: {' '.join(m['text'].split())}" for i, m in enumerate(msgs[lo : start + CONVO_MSGS], lo)]
        for c in llm(CONVO_PROMPT.format(place=place, me=me, transcript="\n".join(lines)), convo_schema())["commitments"]:
            q = quoted(c["quote"])
            hit = next((m for m in fresh if q and (q in flat(m["text"]) or q in flat(f"{m['from']}: {m['text']}"))), None)
            if not hit or len(re.findall(r"[a-z]{2,}", re.sub(r"\S*://\S*", "", q))) < 3:
                log(f"chat: dropped {c['what']!r}: quote {c['quote'][:80]!r} is not a new message in {convo['space']} or too short")
                continue
            if hit["audience"] == OTHERS or hit["id"] in seen or not c["what"].strip() or not c["work"]:
                continue  # addressed to someone else, a second item from one message, or social/personal (the user tracks work only)
            seen.add(hit["id"])
            # The quoted message's author is the counterpart; for the user's own message, whoever they wrote to.
            who = hit["from"] if not hit["sent_by_me"] else ", ".join(hit["mentions"]) or (convo["peer"] if convo["dm"] else convo["space"])
            # Their request / my promise: I owe. Their promise / my request: owed to me.
            direction = "i_owe" if (c["act"] == "request") != hit["sent_by_me"] else "owed_to_me"
            what = c["what"].strip()
            found.append((hit, {"direction": direction, "who": who, "what": what, "deadline": c["deadline"]}))
            log(f"chat: {what!r} quotes {hit['from']}: {' '.join(hit['text'].split())[:120]!r}")
    return found


RESOLVE_PROMPT = """The user's board has this open item from Google Chat: {title}
It was set up by this message:
---
{quote}
---
The same conversation after it:
---
{later}
---
Did {side} later do, deliver, answer or call off this specific item?
A general acknowledgement ("ok", "noted", "yep I am clear now") or a reply about something else does not
settle it, unless the item only asked for that confirmation.
"evidence" copies that one whole later message from {side} exactly as written, or "" if none settles it."""

CONFIRM_PROMPT = """Open item on the user's board: {title}
It was set up by this message: "{quote}"
Later {side} wrote: "{evidence}"
Does this later message say the item is done, delivered, answered or no longer needed? Answer "done": true or false."""


def resolve_chat(token, my_id, until):
    """Moves open Chat cards to Done once the side that owes them settled them later in the same DM
    or thread (see settles). A message quoted for several cards is a generic ack ("yep I am clear
    now") and closes none of them. Cards the user or an agent moved out of Backlog are settled and never
    checked again. Each card is one job in retry_queue; returns the cards still failing at `until`."""
    base = "https://chat.googleapis.com/v1"
    state = load("poll.json")
    settled = set(state.get("settled", []))
    seen = set()  # several messages can share one card
    closes = []  # (card id, card, side, evidence, settling message)
    jobs = []
    for key, cid in state.get("cards", {}).items():
        if not key.startswith("chat:") or cid in settled or cid in seen:
            continue
        seen.add(cid)
        card = board("get", task=cid)
        if card["state"] != "Backlog":
            settled.add(cid)
            continue
        name = key.removeprefix("chat:")
        try:
            msg = request("GET", f"{base}/{name}", token)
        except RuntimeError:
            continue  # deleted or no longer visible
        space = name.split("/messages/")[0]
        flt = f'createTime > "{msg["createTime"]}"'
        if "/dm/" not in card["text"]:  # DMs are one conversation; in rooms only the thread counts
            flt += f' AND thread.name = "{msg.get("thread", {}).get("name", "")}"'
        page = request("GET", f"{base}/{space}/messages", token, params={"filter": flt, "pageSize": 50})
        later = [
            {"mine": m["sender"].get("name") == f"users/{my_id}", "text": m["text"], "name": m["name"]}
            for m in page.get("messages", [])
            if m.get("text") and m.get("sender", {}).get("type") != "BOT"
        ][:20]

        def job(cid=cid, card=card, quote=msg.get("text", ""), later=later):
            if hit := settles(card, quote, later, "/dm/" in card["text"]):
                closes.append((cid, card, "the user" if hit["mine"] else "the other person", hit["evidence"], hit["name"]))

        jobs.append((f"chat resolve #{cid}", job))
    failed = retry_queue(jobs, until)
    used = [c[4] for c in closes]
    for cid, card, side, evidence, settling in closes:
        if used.count(settling) > 1:
            log(f"keeping #{cid}: {card['title']}: {evidence[:80]!r} is quoted for {used.count(settling)} cards")
            continue
        log(f"{'would close' if DRY_RUN else 'closing'} #{cid}: {card['title']} <- {evidence[:80]!r}")
        if DRY_RUN:
            continue
        board("note", task=cid, text=f"Resolved in chat by {side}:\n> {evidence[:500]}")
        board("move", task=cid, state="Done")
        settled.add(cid)
        save("poll.json", {**load("poll.json"), "settled": sorted(settled)})
    save("poll.json", {**load("poll.json"), "settled": sorted(settled)})
    return failed


def settles(card, quote, later, dm):
    """The later message ({mine, text, name} plus the model's "evidence") from the side that owes
    the card which settles it, or None. The model must quote one whole later message from that side
    (a "yep" inside a longer message settles nothing); in a DM it needs three words or more, since
    a bare "yep" there may answer anything, while in a room thread every reply answers the thread.
    A second yes/no call must then agree the message says the item is done or no longer needed."""
    mine = "i-owe" in card["labels"]
    owing = [m for m in later if m["mine"] == mine]
    if not owing:
        return None
    side = "the user" if mine else "the other person"
    transcript = "\n".join(f"{'the user' if m['mine'] else 'the other person'}: {' '.join(m['text'][:MAX_BODY].split())}" for m in later)
    schema = {"type": "object", "properties": {"evidence": {"type": "string"}}, "required": ["evidence"]}
    reply = llm(RESOLVE_PROMPT.format(title=card["title"], quote=quote[:MAX_BODY], side=side, later=transcript), schema)
    evidence = norm(reply["evidence"])
    hit = next((m for m in owing if evidence and evidence == norm(m["text"])), None)
    if not hit or (dm and len(re.findall(r"\w+", hit["text"])) < 3):
        return None
    schema = {"type": "object", "properties": {"done": {"type": "boolean"}}, "required": ["done"]}
    prompt = CONFIRM_PROMPT.format(title=card["title"], quote=" ".join(quote[:MAX_BODY].split()), side=side, evidence=" ".join(hit["text"][:MAX_BODY].split()))
    if not llm(prompt, schema)["done"]:
        log(f"keeping #{card.get('id')}: {card['title']}: the check says {hit['text'][:80]!r} does not settle it")
        return None
    return {**hit, "evidence": hit["text"].strip()}


def chat_commitment(item, c, today):
    # Something I owe defaults to the next working day; a follow-up waits longer. Only the
    # model's deadline phrase counts: stray weekday words elsewhere in the text are no deadline.
    due, _ = resolve_due(c["deadline"], today, 1 if c["direction"] == "i_owe" else FOLLOW_UP_DAYS)
    verb = "Owe" if c["direction"] == "i_owe" else "Follow up with"
    return {
        "id": item["id"],
        "source": "chat",
        "direction": c["direction"],
        "who": c["who"],
        "what": c["what"],
        "title": f"{verb} {c['who']}: {c['what']}",
        "due": due.isoformat(),
        "link": item["link"],
        "place": item["space"],
        "quote": f"{item['from']} in {item['space']}: {item['text']}",
    }


# ---------------------------------------------------------------- meetings (Gemini notes)


MEETING_RETRY = dt.timedelta(days=7)


def fetch_meetings(token, since, my_names, today, failures, problems, now):
    """Action items naming the user in "Notes by Gemini" docs created since `since`. The docs end
    with a "Suggested next steps" list of "<Name> will ..." lines. Yields (createdTime, items)
    per doc; createdTime is None for a doc retried from `failures`, so the cursor never moves back.
    A doc whose export fails goes into `failures` ({doc id: {"file", "since"}}, updated in place)
    and is retried first on every later run, with a line in `problems` each run, until it exports
    or MEETING_RETRY has passed since its first failure; then it is dropped with a final report."""

    def export(f):
        req = urllib.request.Request(f"https://www.googleapis.com/drive/v3/files/{f['id']}/export?mimeType=text/plain", headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read().decode("utf-8-sig")

    retry = [(x["file"], dt.datetime.fromisoformat(x["since"])) for x in failures.values()]
    q = f"name contains 'Notes by Gemini' and mimeType = 'application/vnd.google-apps.document' and createdTime > '{since.strftime('%Y-%m-%dT%H:%M:%S')}' and trashed = false"
    files = paged(token, "https://www.googleapis.com/drive/v3/files", "files", {"q": q, "orderBy": "createdTime", "fields": "nextPageToken,files(id,name,webViewLink,createdTime)"})
    for f, first in [*retry, *((f, None) for f in files if f["id"] not in failures)]:
        try:
            text = export(f)
        except Exception as e:
            if first is None:
                failures[f["id"]] = {"file": {k: f[k] for k in ("id", "name", "webViewLink", "createdTime")}, "since": now.isoformat()}
                problems.append(f"meeting {f['name']}: export failed, retried next run ({e})")
                yield f["createdTime"], []
            elif now - first >= MEETING_RETRY:
                del failures[f["id"]]
                problems.append(f"meeting {f['name']}: gave up after {MEETING_RETRY.days} days of failed exports, its action items are not filed ({e}); {f['webViewLink']}")
            else:
                problems.append(f"meeting {f['name']}: export still failing since {first:%Y-%m-%d %H:%M}, retried next run ({e})")
            continue
        failures.pop(f["id"], None)
        # "Next steps" (older docs: "Suggested next steps") lists "* [[First] Last] Action: detail" lines,
        # up to the "Want to see more?" footer.
        steps = re.split(r"(?im)^\s*(?:suggested )?next steps\s*$", text, maxsplit=1)
        meeting = re.split(r"\s+[–-]\s+", f["name"])[0].strip()
        items = []
        for n, line in enumerate(steps[1].split("Want to see more?")[0].splitlines() if len(steps) > 1 else []):
            m = re.match(r"[\s*•-]*\[(\[[^\]]*\][^\]]*)\]\s*(.+)", line)
            if not m:
                continue
            owner = re.sub(r"[\[\]]", "", m[1]).strip()
            action = m[2].strip()
            mine = all(re.search(rf"\b{re.escape(w)}\b", owner, re.I) for w in my_names)
            # Someone else's step that names me (e.g. "open a PR so Chea can review it") is owed to me.
            if not mine and not mentions_name(action, my_names):
                continue
            what = action.split(":", 1)[0].strip()
            items.append(
                {
                    "id": f"meet:{f['id']}:{n}",
                    "source": "meeting",
                    "direction": "i_owe" if mine else "owed_to_me",
                    "who": meeting if mine else owner,
                    "what": what,
                    "title": f"{meeting}: {what}" if mine else f"Follow up with {owner}: {what}",
                    "due": resolve_due(action, today, 1 if mine else FOLLOW_UP_DAYS)[0].isoformat(),
                    "link": f["webViewLink"],
                    "place": meeting,
                    "quote": f"{owner}: {action}",
                }
            )
        yield (f["createdTime"] if first is None else None), items


# ---------------------------------------------------------------- GitHub


def fetch_github(since, today):
    """Review requests on groundup-ai PRs (one card per PR), and failing checks (one card per failing
    head commit) or a failed QA manual test (one card per time QA labels it QA_FAIL) on the user's own
    open PRs; all go straight to Tasked. Polled: the user has no admin on these repos, so no webhooks.
    Assignments and mentions are left to GitHub."""
    token = subprocess.run([os.environ.get("GH", "gh"), "auth", "token"], capture_output=True, text=True, check=True).stdout.strip()

    def get(url, params=None):
        if params:
            url += "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read() or b"null")

    me = get("https://api.github.com/user")["login"]
    items = []
    for page in range(1, 20):
        batch = get("https://api.github.com/notifications", {"all": "false", "since": since.strftime("%Y-%m-%dT%H:%M:%SZ"), "per_page": 50, "page": page})
        for n in batch:
            repo, subject = n["repository"], n["subject"]
            if repo["owner"]["login"] != GH_ORG or n["reason"] != "review_requested" or not subject.get("url"):
                continue
            # A review of mine already exists, a draft (PENDING, visible only to me) or submitted: no card.
            reviews = get(subject["url"] + "/reviews", {"per_page": 100})
            if any((r.get("user") or {}).get("login") == me for r in reviews):
                log("already reviewed:", subject["url"])
                continue
            link = subject["url"].replace("api.github.com/repos", "github.com").replace("/pulls/", "/pull/")
            items.append(
                {
                    "id": f"gh-review:{link}",  # one card per PR, however often the thread updates
                    "source": "github",
                    "direction": "i_owe",
                    "who": repo["name"],
                    "what": f"review {subject['title']}",
                    "title": f"{repo['name']}: review {subject['title']}"[:250],
                    "due": add_workdays(today, 1).isoformat(),
                    "link": link,
                    "repo": repo["name"],
                    "quote": f"{repo['full_name']} PR: {subject['title']}",
                    "labels": ["review-request", f"repo-{repo['name']}"],
                    "tasked": True,
                }
            )
        if len(batch) < 50:
            break
    query = f"is:pr is:open author:@me org:{GH_ORG}"
    for hit in get("https://api.github.com/search/issues", {"q": query, "per_page": 100})["items"]:
        pr = get(hit["pull_request"]["url"])
        repo, sha = pr["base"]["repo"], pr["head"]["sha"]
        runs = get(f"{repo['url']}/commits/{sha}/check-runs", {"per_page": 100})["check_runs"]
        failed = sorted({r["name"] for r in runs if r["conclusion"] in ("failure", "timed_out")})
        fixes = []
        if failed:
            # a fix pushed and failing again is new work
            fixes.append((f"gh-ci:{pr['html_url']}:{sha}", "CI", f"at {sha[:9]}: failing {', '.join(failed)}"))
        if any(lb["name"] == QA_FAIL for lb in pr["labels"]):
            # QA swaps the label to "Tested - Pass" after a good retest; a fresh fail label is new work
            events = []
            for page in range(1, 20):
                batch = get(f"{repo['url']}/issues/{pr['number']}/timeline", {"per_page": 100, "page": page})
                events += batch
                if len(batch) < 100:
                    break
            labeled = [e for e in events if e.get("event") == "labeled" and e["label"]["name"] == QA_FAIL][-1]
            report = [e for e in events if e.get("event") == "commented" and e["created_at"] <= labeled["created_at"] and e["user"]["login"] == labeled["actor"]["login"]]
            fixes.append(
                (
                    f"gh-qa:{pr['html_url']}:{labeled['created_at']}",
                    "QA",
                    f"QA manual test failed ({labeled['actor']['login']} labeled {QA_FAIL!r}): {report[-1]['body'] if report else 'no report comment'}",
                )
            )
        for id, kind, why in fixes:
            items.append(
                {
                    "id": id,
                    "source": "github",
                    "direction": "i_owe",
                    "who": repo["name"],
                    "what": f"fix failing {kind} on {pr['title']}",
                    "title": f"{repo['name']}: fix {kind} on {pr['title']}"[:250],
                    "due": add_workdays(today, 1).isoformat(),
                    "link": pr["html_url"],
                    "repo": repo["name"],
                    "quote": f"{repo['full_name']} PR #{pr['number']} {why}"[:900],
                    "labels": ["ci-fix", f"repo-{repo['name']}"],
                    "tasked": True,
                }
            )
    return items


# ---------------------------------------------------------------- modes


def poll():
    """Each source runs alone and keeps its own cursor: one failing never blocks or re-runs another.
    Exits non-zero if any source failed, so the journal and `systemctl --failed` show it."""
    state = load("poll.json")
    now = dt.datetime.now(UTC)
    today = dt.datetime.now().date()
    since = {k: dt.datetime.fromisoformat(state[k]) if k in state else now - FIRST_RUN_LOOKBACK for k in SOURCES}
    failed = []
    until = retry_deadline()

    def advance(key, value):
        s = load("poll.json")
        s[key] = value
        save("poll.json", s)

    try:
        file_cards(fetch_github(since["github"], today), now)
        advance("github", now.isoformat())
    except Exception as e:
        failed.append(f"github: {e}")

    google = None
    try:
        token, claims = access_token(credentials())
        google = token, claims["sub"], identity(token)
    except Exception as e:
        failed.append(f"google auth: {e}")

    if google:
        token, my_id, (me, my_names) = google
        try:
            failures, problems = load("poll.json").get("meeting_failed", {}), []
            for created, items in fetch_meetings(token, since["meeting"], my_names, today, failures, problems, now):
                file_cards(items, now)
                save("poll.json", {**load("poll.json"), "meeting_failed": failures})
                if created:
                    advance("meeting", created)
            save("poll.json", {**load("poll.json"), "meeting_failed": failures})  # a doc given up on yields nothing
            failed.extend(problems)
        except Exception as e:
            failed.append(f"meeting: {e}")
        try:
            convos, cursor = fetch_chat(token, since["chat"], my_id, my_names)
            # Cards already filed for a message are skipped, so a re-read window or retried job files nothing twice.
            jobs = [(f"chat classify {c['space']}", lambda c=c: file_cards([chat_commitment(m, x, today) for m, x in classify(c, me)], now)) for c in convos]
            if left := retry_queue(jobs, until):
                failed.append(f"chat: model failed until the deadline for {', '.join(left)}; the window is read again next run")
            else:
                advance("chat", cursor or now.isoformat())
        except Exception as e:
            failed.append(f"chat: {e}")
        try:
            token, _ = access_token(credentials())  # the first one may have expired during a long classify
            if left := resolve_chat(token, my_id, until):
                failed.append(f"chat resolve: model failed until the deadline for {', '.join(left)}")
        except Exception as e:
            failed.append(f"chat resolve: {e}")

    for f in failed:
        log(f)
    if failed:
        sys.exit(1)


ORCH_BRIEF = """You are the orchestrator for the {repo} repo ({path}). Read skill://orchestrator and follow it: \
state in ~/.local/state/omp-orchestrator/{repo}/. Tasks arrive from the user's board as tern-msg TASK messages; \
for each, plan and brief owners per the skill and ask the user (spec-cycle) before code changes."""
ACK_TIMEOUT = dt.timedelta(minutes=15)
INBOX_WAIT = 120  # seconds for omp's inbox socket after a start


def tern(*args):
    out = subprocess.run([os.environ.get("TERN", "tern"), *args], capture_output=True, text=True)
    if out.returncode:
        raise RuntimeError(f"tern {' '.join(args[:2])}: {(out.stderr or out.stdout).strip()[:300]}")
    return out.stdout


def inbox(pid):
    return Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "omp-inbox" / f"{pid}.sock"


def alive(block, path):
    """(live, foreground) for a block: live = omp in the foreground, cwd in the repo, and its inbox
    socket accepts a connection. A shell, a dead omp or a stale socket is not live."""
    try:
        fg = json.loads(tern("process", str(block), "--json"))["foreground"]
    except (RuntimeError, KeyError, TypeError, json.JSONDecodeError):
        return False, None
    if fg.get("name") != "omp" or not fg.get("cwd", "").startswith(str(path)):
        return False, fg
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(3)
            s.connect(str(inbox(fg["pid"])))
        return True, fg
    except OSError:
        return False, fg


def candidates(repo, path):
    """Live blocks of tab orch-<repo> first, then blocks whose cwd is in the repo."""
    tabs = [t for s in json.loads(tern("ls", "--json"))["sessions"] for t in s["tabs"]]
    named = [b for t in tabs if t.get("name") == f"orch-{repo}" for b in t["blocks"] if b.get("live")]
    in_repo = [b for t in tabs for b in t["blocks"] if b.get("live") and (b.get("cwd") or "").startswith(str(path)) and b not in named]
    return named, in_repo


def wait_inbox(block, path):
    deadline = time.monotonic() + INBOX_WAIT
    while time.monotonic() < deadline:
        if alive(block, path)[0]:
            return
        time.sleep(3)
    raise RuntimeError(f"omp in block {block} opened no inbox within {INBOX_WAIT}s")


def orchestrator(repo, path, steps):
    """(block, fresh): a live orchestrator; a dead orch-<repo> pane gets omp restarted in place
    (`omp --continue` resumes its last session there); none at all: a new tab orch-<repo> in session
    `orchestrators`. `steps` collects what was tried, for the card note."""
    named, in_repo = candidates(repo, path)
    for b in named + in_repo:
        if alive(b["id"], path)[0]:
            steps.append(f"reused live omp in block {b['id']}")
            return b["id"], False
    for b in named:  # dead orchestrator pane: revive it in place
        _, fg = alive(b["id"], path)
        if fg and fg.get("name") == "omp":  # hung omp with a dead socket
            subprocess.run(["kill", str(fg["pid"])], capture_output=True)
            time.sleep(5)
        tern("run", str(b["id"]), f"cd {shlex.quote(str(path))} && omp --continue")
        steps.append(f"revived omp --continue in block {b['id']}")
        wait_inbox(b["id"], path)
        return b["id"], True
    sessions = {s["name"] for s in json.loads(tern("ls", "--json"))["sessions"]}
    # A shell tab with omp typed into it, so a dead omp can be revived in the same pane later.
    out = tern("new", "tab" if "orchestrators" in sessions else "session", "orchestrators", "--json", "--cwd", str(path), "--keep-open")
    block = json.loads(out)["block"]
    tern("rename", str(block), f"orch-{repo}")
    time.sleep(1)
    tern("run", str(block), "omp")
    steps.append(f"spawned tab orch-{repo} (block {block})")
    wait_inbox(block, path)
    return block, True


def repo_path(project):
    """Main checkout recorded on the board project (with its owner/name); cloned if missing."""
    info = board("project", name=project)
    if not info.get("repo") or not info.get("path"):
        raise RuntimeError(f"board project {project} records no repo/path (run `bun board.ts project` in its checkout)")
    path = Path(info["path"])
    if not path.exists():
        out = subprocess.run([os.environ.get("GH", "gh"), "repo", "clone", info["repo"], str(path)], capture_output=True, text=True)
        if out.returncode:
            raise RuntimeError(f"gh repo clone {info['repo']}: {out.stderr.strip()[:300]}")
    return path


def tern_msg(block, kind, text):
    out = subprocess.run(["tern-msg", str(block), kind, text], capture_output=True, text=True)
    if out.returncode:
        raise RuntimeError(f"tern-msg {block} {kind}: {(out.stderr or out.stdout).strip()[:300]}")


def send(repo, card, attempt):
    """One delivery attempt; returns the note text. Raises with every step tried in the message."""
    steps = []
    try:
        path = repo_path(repo)
        block, fresh = orchestrator(repo, path, steps)
        if fresh:
            tern_msg(block, "INFO", ORCH_BRIEF.format(repo=repo, path=path))
        task = (
            f"card #{card['id']} in board project {card['project']} ({card['url']}), moved to Tasked by the user: "
            f"{card['title']}\nMove the card to Doing when you start (that is the ack). Run `board get` on it first: "
            "the blocker it had and the user's newest comments may hold their decision.\n"
            f"{card['text'][:1500]}"
        )
        if "review-request" in card["labels"]:
            task = (
                f"card #{card['id']} in board project {card['project']} ({card['url']}): the user was asked to review "
                f"{card['title']}.\nMove the card to Doing now (that is the ack). Draft the review per skill://pr-review: "
                "findings go to ONE pending draft review (pr_review_draft), never submitted. When the draft is up, "
                "note its summary on the card and move the card to Review with pr=<the PR url>: the user reviews your "
                f"review and submits it themselves.\n{card['text'][:1500]}"
            )
        if "ci-fix" in card["labels"]:
            task = (
                f"card #{card['id']} in board project {card['project']} ({card['url']}): checks or QA's manual test "
                f"fail on the user's PR {card['title']}.\nMove the card to Doing now (that is the ack). Have an owner find "
                "the cause (skill://systematic-debugging; for QA, from QA's test report quoted below), fix it on the "
                "PR's branch, push, and wait for the checks to go green. Then note the cause and fix on the card "
                "(and, for QA, comment on the PR asking QA to retest) and move it to Review with pr=<the PR url>: "
                f"the user reviews the fix.\n{card['text'][:1500]}"
            )
        tern_msg(block, "TASK", task)
        steps.append(f"TASK sent to block {block}")
    except Exception as e:
        raise RuntimeError(f"dispatch attempt {attempt} to orch-{repo} failed: {e}. Tried: {'; '.join(steps) or 'nothing'}") from None
    return f"dispatch attempt {attempt} to orch-{repo}: {'; '.join(steps)}. Waiting up to 15 min for the card to reach Doing."


def block_card(card, reason):
    log("dispatch:", f"#{card['id']}:", reason)
    board("note", task=card["id"], text=reason)
    board("move", task=card["id"], state="Blocked", blocker=reason[:400], needs_user=True)


def dispatch():
    """Cards the user moves to Tasked go to their repo's orchestrator (Inbox cards need a repo-<name>
    label). The orchestrator acks by moving the card to Doing; without an ack in ACK_TIMEOUT the
    send is retried once, then the card goes to Blocked + needs-you. Every attempt is a card note.
    No lock is held: the unit is a oneshot (never overlaps itself) and dispatch.json (cards awaiting
    an ack) is written atomically after each change."""
    pending = load("dispatch.json").get("pending", {})
    now = dt.datetime.now(UTC)
    tasked = {}
    for project in board("projects"):
        for card in board("list", project=project, state="Tasked"):
            tasked[str(card["id"])] = {**card, "project": project}
    for cid in [c for c in pending if c not in tasked]:
        log(f"#{cid} left Tasked (acked or moved)")
        del pending[cid]
        save("dispatch.json", {"pending": pending})
    for cid, card in tasked.items():
        repo = card["project"]
        if repo == INBOX:
            repo = next((label.removeprefix("repo-") for label in card["labels"] if label.startswith("repo-")), None)
            if not repo:
                continue  # waits for a repo-<name> label
        p = pending.get(cid)
        if p and now - dt.datetime.fromisoformat(p["sent"]) < ACK_TIMEOUT:
            continue
        attempt = p["tries"] + 1 if p else 1
        if attempt > 2:
            block_card(card, f"orch-{repo} did not move the card to Doing within 15 min after 2 sends")
            del pending[cid]
            save("dispatch.json", {"pending": pending})
            continue
        log(f"{'would dispatch' if DRY_RUN else 'dispatching'} #{cid} to {repo} (attempt {attempt})")
        if DRY_RUN:
            continue
        try:
            note = send(repo, card, attempt)
        except Exception as e:
            block_card(card, str(e))
            pending.pop(cid, None)
            save("dispatch.json", {"pending": pending})
            continue
        pending[cid] = {"sent": now.isoformat(), "tries": attempt, "repo": repo}
        save("dispatch.json", {"pending": pending})
        board("note", task=card["id"], text=note)


def selftest():
    try:
        request("POST", "https://chat.googleapis.com/v1/spaces/x/messages", body={"text": "x"})
    except ReadOnlyViolation:
        pass
    else:
        raise SystemExit("selftest: a POST to chat.googleapis.com was not refused")
    for method in ("PUT", "PATCH", "DELETE"):
        try:
            request(method, "https://chat.googleapis.com/v1/spaces/x")
            raise SystemExit(f"selftest: {method} to Chat was not refused")
        except ReadOnlyViolation:
            pass
    projects = ["dotfiles", "GinaV2", "GinaV2-PMARS", INBOX]
    assert route({"repo": "GinaV2"}, projects)[0] == "GinaV2"
    assert route({"repo": "other"}, projects)[0] == INBOX
    assert route({"place": "GinaV2 PMARS standup", "quote": ""}, projects)[0] == "GinaV2-PMARS"
    assert route({"place": "random", "quote": "hi"}, projects)[0] == INBOX
    # Meeting docs whose export fails are retried from the state and never block later docs.
    docs = [{"id": f"d{i}", "name": f"Sync {i} - Notes by Gemini", "webViewLink": "", "createdTime": f"2026-12-0{i}T10:00:00Z"} for i in (1, 2, 3)]
    real_paged, real_urlopen = globals()["paged"], urllib.request.urlopen
    bad = set()

    class Doc(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def urlopen(req, timeout=None):
        if any(f"/{d}/" in req.full_url for d in bad):
            raise TimeoutError("export timed out")
        return Doc(b"Next steps\n* [[Chea] Sok] Fix the cursor: today\n")

    def run(cursor, failures, now):
        filed, problems = [], []
        for created, items in fetch_meetings("t", dt.datetime.fromisoformat(cursor), ["Chea"], now.date(), failures, problems, now):
            filed += [i["id"].split(":")[1] for i in items]
            cursor = created or cursor
        return cursor, filed, problems

    globals()["paged"] = lambda *a: [d for d in docs if d["createdTime"][:19] > a[3]["q"].split("createdTime > '")[1][:19]]
    urllib.request.urlopen = urlopen
    try:
        t0, failures = dt.datetime(2026, 12, 4, tzinfo=dt.timezone.utc), {}
        # Transient: d2 fails once, then exports; every doc is filed exactly once, later docs are not held back.
        bad = {"d2"}
        cursor, filed1, problems = run("2026-12-01T00:00:00+00:00", failures, t0)
        assert filed1 == ["d1", "d3"] and cursor == docs[2]["createdTime"] and list(failures) == ["d2"] and problems, (filed1, cursor, failures)
        bad = set()
        cursor, filed2, problems = run(cursor, failures, t0 + dt.timedelta(minutes=30))
        assert filed2 == ["d2"] and not failures and not problems, (filed2, failures, problems)
        # Permanent: d2 never exports; reported every run, d3 filed at once, d2 dropped with one report after 7 days.
        bad = {"d2"}
        cursor, filed1, _ = run("2026-12-01T00:00:00+00:00", failures, t0)
        assert filed1 == ["d1", "d3"], filed1
        cursor, filed2, problems = run(cursor, failures, t0 + dt.timedelta(days=6))
        assert filed2 == [] and list(failures) == ["d2"] and "still failing" in problems[0], problems
        cursor, _, problems = run(cursor, failures, t0 + MEETING_RETRY)
        assert not failures and "gave up" in problems[0], (failures, problems)
        cursor, _, problems = run(cursor, failures, t0 + MEETING_RETRY + dt.timedelta(minutes=30))
        assert not problems, problems
    finally:
        globals()["paged"], urllib.request.urlopen = real_paged, real_urlopen
    print("selftest ok")


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "poll"
    if mode == "run":  # on demand, from any host: ssh server commitments run
        subprocess.run(["systemctl", "--user", "start", "--no-block", "commitments.service"], check=True)
        return log("commitments poll started; journalctl --user -fu commitments")
    {"poll": poll, "dispatch": dispatch, "auth": auth, "selftest": selftest}[mode]()


if __name__ == "__main__":
    main()
