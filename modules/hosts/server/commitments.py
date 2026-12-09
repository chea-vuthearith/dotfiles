"""What waits on kuro: digest Gmail, Google Chat, Gemini meeting notes and GitHub, let him
triage it on Telegram, and hand approved work to the repo's orchestrator agent.

Modes (`commitments MODE`, run by commitments.nix):
  scan   daily + `commitments run`: Gmail + Chat newer than the last scan. Code works out who
         each message is addressed to (Chat mentions, DM vs space, email To vs Cc) and drops bulk
         mail and messages aimed at others; the local Ollama model decides request vs promise.
         Each item is filed with a link to its message (stated deadline -> event with a popup on
         the Commitments calendar, else a task on the Commitments list), and what kuro owes is
         queued for triage.
  watch  every 10 min: action items for kuro in new "Notes by Gemini" docs, and GitHub
         notifications in groundup-ai repos that wait on him, queued for triage.
  bot    Telegram long-poll: posts queued items with Do / Skip / Snooze buttons; Do sends the
         task to the repo's orchestrator (Tern tab orch-<repo>, created with omp if missing).
  run    start a scan now (systemctl --user start commitments).

Inputs (environment):
  CREDENTIALS          authorized-user JSON (client_id, client_secret, refresh_token) plus
                       calendarId and taskListId of the Commitments calendar and task list.
  STATE_DIRECTORY      systemd StateDirectory; keeps state.json, watch.json, queue.json.
  OLLAMA_URL           Ollama base URL (default: http://127.0.0.1:11434).
  MODEL                Ollama model (default: qwen2.5:3b).
  TELEGRAM_TOKEN_FILE  bot token; TELEGRAM_CHAT_ID: kuro's chat (only it may press buttons).
  GH                   gh binary, logged in as kuro; REPO_ROOT: clones (~/code/work/groundup).
  DRY_RUN=1            print what would be created/queued, change nothing.
"""

import base64
import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from email.utils import getaddresses
from pathlib import Path
from zoneinfo import ZoneInfo

UTC = dt.timezone.utc
FIRST_RUN_LOOKBACK = dt.timedelta(days=3)
MAX_BODY = 1500  # chars per message handed to the LLM
MAX_ITEMS = 300  # messages per run; the rest wait for the next run
FOLLOW_UP_DAYS = 3  # working days to wait on someone who gave no deadline
DRY_RUN = os.environ.get("DRY_RUN") == "1"

# Audience of a message, decided in code (see audience_* below).
ME = "me"  # only me (DM, sole To, only I am mentioned)
ME_AND_OTHERS = "me and others"  # I am among the addressees, or @all
OTHERS = "others"  # addressed to specific people, not me: skipped
GROUP = "group"  # group message with no explicit addressee: the model decides


def log(*a):
    print(*a, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- HTTP / auth


def request(method, url, token=None, body=None, params=None, timeout=60):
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


def access_token(creds):
    """Returns (access_token, id token claims). `sub` is the Google account id, which
    is also the Chat `users/{id}` of the user; `name`/`given_name` need the profile scope."""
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


def paged(token, url, key, params):
    params = dict(params)
    while True:
        page = request("GET", url, token, params=params)
        yield from page.get(key, [])
        if not page.get("nextPageToken"):
            return
        params["pageToken"] = page["nextPageToken"]


# ---------------------------------------------------------------- sources


def gmail_text(payload):
    """Plain-text body of a Gmail message payload (first text/plain part,
    else tag-stripped text/html)."""
    parts = [payload]
    html = None
    while parts:
        p = parts.pop(0)
        parts.extend(p.get("parts", []))
        data = p.get("body", {}).get("data")
        if not data:
            continue
        text = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
        if p.get("mimeType") == "text/plain":
            return text
        if p.get("mimeType") == "text/html" and html is None:
            html = re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style).*?</\1>", "", text))
    return html or ""


def strip_quotes(text):
    """Drops quoted history so only the new part of a reply reaches the LLM."""
    out = []
    for line in text.splitlines():
        if line.startswith(">") or re.match(r"^On .{5,200} wrote:\s*$", line):
            break
        out.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def is_bulk(headers):
    """Newsletters, notifications and other machine mail: never a personal ask."""
    sender = getaddresses([headers.get("from", "")])[0][1].lower()
    return bool(
        "list-unsubscribe" in headers
        or "list-id" in headers
        or headers.get("precedence", "").lower() in ("bulk", "list", "junk")
        or headers.get("auto-submitted", "no").lower() != "no"
        or re.match(r"(no-?reply|do-?not-?reply|notifications?|mailer-daemon|bounce)", sender)
    )


def names(field):
    return [n or a for n, a in getaddresses([field])]


def audience_email(headers, me, my_names):
    to = [a.lower() for _, a in getaddresses([headers.get("to", "")])]
    cc = [a.lower() for _, a in getaddresses([headers.get("cc", "")])]
    if me in to:
        return ME if len(to) == 1 and not cc else ME_AND_OTHERS
    if me in cc:
        return ME_AND_OTHERS if mentions_name(headers.get("_body", ""), my_names) else OTHERS
    return GROUP  # list or alias address


def mentioned_users(msg):
    return [
        a["userMention"]["user"]
        for a in msg.get("annotations", [])
        if a.get("type") == "USER_MENTION" and "userMention" in a
    ]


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


def mentions_name(text, my_names):
    return any(re.search(rf"\b{re.escape(n)}\b", text, re.I) for n in my_names)


def fetch_gmail(token, since, my_names):
    base = "https://gmail.googleapis.com/gmail/v1/users/me"
    me = request("GET", f"{base}/profile", token)["emailAddress"].lower()
    q = f"after:{int(since.timestamp())} -category:promotions -category:social -category:updates -category:forums -in:spam -in:trash -in:chats"
    items = []
    for ref in paged(token, f"{base}/messages", "messages", {"q": q, "maxResults": 100}):
        m = request("GET", f"{base}/messages/{ref['id']}", token, params={"format": "full"})
        h = {x["name"].lower(): x["value"] for x in m["payload"].get("headers", [])}
        mine = "SENT" in m.get("labelIds", [])
        if not mine and is_bulk(h):
            continue
        text = strip_quotes(gmail_text(m["payload"]))[:MAX_BODY]
        h["_body"] = text
        msgid = h.get("message-id", "").strip("<>")
        items.append(
            {
                "id": f"gmail:{m['id']}",
                "source": "email",
                "time": dt.datetime.fromtimestamp(int(m["internalDate"]) / 1000, UTC).isoformat(),
                "from": names(h.get("from", ""))[0] if h.get("from") else "",
                "to": ", ".join(names(h.get("to", ""))),
                "cc": ", ".join(names(h.get("cc", ""))),
                "subject": h.get("subject", ""),
                "sent_by_me": mine,
                "audience": None if mine else audience_email(h, me, my_names),
                "text": text,
                # Opens this exact message (not just its thread).
                "link": f"https://mail.google.com/mail/u/{me}/#search/rfc822msgid%3A{urllib.parse.quote(msgid)}"
                if msgid
                else f"https://mail.google.com/mail/u/{me}/#all/{m['id']}",
            }
        )
    return items


def fetch_chat(token, since, my_id, my_names):
    base = "https://chat.googleapis.com/v1"
    stamp = since.strftime("%Y-%m-%dT%H:%M:%SZ")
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

    items = []
    for space in paged(token, f"{base}/spaces", "spaces", {"pageSize": 1000}):
        if space.get("lastActiveTime", "9") < stamp:
            continue
        is_dm = space.get("spaceType") == "DIRECT_MESSAGE"
        msgs = [
            m
            for m in paged(
                token,
                f"{base}/{space['name']}/messages",
                "messages",
                {"filter": f'createTime > "{stamp}"', "pageSize": 1000},
            )
            # Bots and webhooks (alerts, CI) never owe or are owed anything.
            if m.get("text") and m.get("sender", {}).get("type") != "BOT"
        ]
        mine = {m["name"] for m in msgs if m["sender"].get("name") == f"users/{my_id}"}
        # Threads I wrote in: un-addressed group messages there may be aimed at me.
        my_threads = {m.get("thread", {}).get("name") for m in msgs if m["name"] in mine}
        # DM spaces have no name; call them after the other person.
        peer = next((display_name(m["sender"]) for m in msgs if m["name"] not in mine), "direct message")
        title = peer if is_dm else space.get("displayName") or "group chat"
        space_id = space["name"].removeprefix("spaces/")
        for m in msgs:
            thread = m.get("thread", {}).get("name", "")
            audience = None
            if m["name"] not in mine:
                audience = audience_chat(space, m, my_id, my_names)
                if audience == GROUP and thread not in my_threads:
                    audience = OTHERS  # group chatter in a conversation I am not part of
            items.append(
                {
                    "id": f"chat:{m['name']}",
                    "source": "chat",
                    "time": m["createTime"],
                    "space": title,
                    "dm": is_dm,
                    "from": display_name(m["sender"]),
                    "sent_by_me": m["name"] in mine,
                    "audience": audience,
                    "mentions": [display_name(u) for u in mentioned_users(m) if u["name"] not in (f"users/{my_id}", "users/all")],
                    "text": m["text"][:MAX_BODY],
                    # Opens this exact message in its space/DM.
                    "link": f"https://chat.google.com/{'dm' if is_dm else 'room'}/{space_id}/{thread.rsplit('/', 1)[-1]}/{m['name'].rsplit('/', 1)[-1]}",
                }
            )
    return items


# ---------------------------------------------------------------- LLM

# Small local model (qwen2.5:3b): one message per call, and the model only picks
# labels; who owes whom, the audience and the date maths are done in code.
PROMPT = """{kind} message{context}:
---
{text}
---

Classify what this message does. "act" is one of:
- "request": the writer asks {reader} to do, send, answer, check or decide something
  (any question or "let me know" counts)
- "promise": the writer commits to doing something themselves ("I'll send...", "will do")
- "none": newsletters, ads, notifications, FYIs, thanks, greetings, pure answers
{addressee}
"kind" is "task" when someone actually has to do, send, answer or decide something
concrete (even casually worded: "pls complete it today", "apply your leave early"), or
"chitchat" for jokes, banter, sarcasm, reactions and rhetorical questions ("lol", "you serious?").
"what" is a short imperative for the person who has to act, e.g. "Send the Q4 deck".
"deadline" copies the words that say when it is due, exactly as written
("tomorrow", "before thursday", "by Nov 10"), or "" if none.
"""

ADDRESSEE = """"addressee" is who the request or promise is for:
- "{me}": {me} by name, or "you" in reply to {me}
- "everyone": the whole group, or nobody in particular
- "someone else": another named person
"""

ACTS = ["request", "promise", "none"]


def schema(with_addressee, me):
    props = {
        "act": {"type": "string", "enum": ACTS},
        "kind": {"type": "string", "enum": ["task", "chitchat"]},
        "what": {"type": "string"},
        "deadline": {"type": "string"},
    }
    if with_addressee:
        props["addressee"] = {"type": "string", "enum": [me, "everyone", "someone else"]}
    return {"type": "object", "properties": props, "required": list(props)}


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
        d = dt.date(today.year, MONTHS.index(mon[:3]) + 1, int(day))
        return (d if d >= today else d.replace(year=today.year + 1)), True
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


def counterpart(item):
    """The other side of the commitment."""
    if not item["sent_by_me"]:
        return item["from"]
    if item["source"] == "email":
        return item["to"].split(", ")[0] or item["cc"].split(", ")[0]
    return ", ".join(item["mentions"]) or item["space"]


def classify(item, me):
    """One commitment dict ({direction, who, what, due, ...}) or None."""
    if item["audience"] == OTHERS:
        return None
    ask_addressee = item["audience"] == GROUP
    if item["source"] == "email":
        text = f"From: {item['from']}\nTo: {item['to']}\nCc: {item['cc']}\nSubject: {item['subject']}\n\n{item['text']}"
        context = ""
    else:
        text = f"{item['from']}: {item['text']}"
        context = "" if item["dm"] else f' in the group space "{item["space"]}"'
    reader = "the recipient" if item["sent_by_me"] or ask_addressee else me
    prompt = PROMPT.format(
        kind="Email" if item["source"] == "email" else "Chat",
        context=context,
        text=text,
        reader=reader,
        addressee=ADDRESSEE.format(me=me) if ask_addressee else "",
    )
    body = {
        "model": os.environ.get("MODEL", "qwen2.5:3b"),
        "messages": [{"role": "user", "content": prompt}],
        "format": schema(ask_addressee, me),
        "stream": False,
        "options": {"temperature": 0, "num_ctx": 8192},
    }
    url = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434") + "/api/chat"
    reply = json.loads(request("POST", url, body=body, timeout=600)["message"]["content"])
    act = reply["act"]
    if act == "none" or reply["kind"] != "task" or not reply["what"].strip():
        return None
    if ask_addressee and (reply["addressee"] == "someone else" or act == "promise"):
        return None  # aimed at another person, or a promise to the room rather than to me
    # Their request / my promise: I owe. Their promise / my request: owed to me.
    i_owe = (act == "request") != item["sent_by_me"]
    return {"direction": "i_owe" if i_owe else "owed_to_me", "who": counterpart(item), "what": reply["what"], "deadline": reply["deadline"]}


def extract(items, me, tz):
    today = dt.datetime.now(ZoneInfo(tz)).date()
    found = []
    for n, item in enumerate(items, 1):
        if n % 20 == 0:
            log(f"classified {n}/{len(items)}")
        c = classify(item, me)
        if not c:
            continue
        # Something I owe defaults to the next working day; a follow-up waits longer.
        # The model often leaves "deadline" empty; the message text is the fallback.
        default = 1 if c["direction"] == "i_owe" else FOLLOW_UP_DAYS
        phrase = c.pop("deadline")
        due, explicit = resolve_due(phrase, today, default)
        if not explicit:
            due, explicit = resolve_due(item["text"], today, default)
        found.append({**c, "due": due.isoformat(), "due_explicit": explicit, "item": item})
    return found


# ---------------------------------------------------------------- sinks


def title(c):
    if c["direction"] == "i_owe":
        return f"Owe {c['who']}: {c['what']}"
    return f"Follow up with {c['who']}: {c['what']}"


def origin(item):
    return item["subject"] if item["source"] == "email" else f"{item['from']} in {item['space']}"


def create_event(token, calendar, c, tz):
    """Dated commitment: a 15-minute event on the Commitments calendar with a popup."""
    item = c["item"]
    start = dt.datetime.fromisoformat(c["due"] + "T09:00")
    end = start + dt.timedelta(minutes=15)
    body = {
        "summary": title(c),
        "description": f'From {item["source"]}: <a href="{item["link"]}">{origin(item)}</a>\n\n{item["text"][:500]}',
        # Calendar shows this as a link chip on the event.
        "source": {"title": origin(item)[:200] or item["source"], "url": item["link"]},
        "start": {"dateTime": start.isoformat(), "timeZone": tz},
        "end": {"dateTime": end.isoformat(), "timeZone": tz},
        "transparency": "transparent",  # reminder, not busy time
        "reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": 0}]},
    }
    url = f"https://www.googleapis.com/calendar/v3/calendars/{urllib.parse.quote(calendar)}/events"
    return request("POST", url, token, body)["htmlLink"]


def create_task(token, tasklist, c):
    """Undated commitment: a task on the Commitments list. Follow-ups on others get a
    due date so they resurface; my own loose items stay undated."""
    item = c["item"]
    body = {
        "title": title(c),
        # Tasks' `links` field is read-only in the API; the notes carry the link instead.
        "notes": f"{origin(item)}\n{item['link']}\n\n{item['text'][:500]}",
    }
    if c["direction"] == "owed_to_me":
        body["due"] = c["due"] + "T00:00:00.000Z"  # Tasks keeps the date only
    url = f"https://tasks.googleapis.com/tasks/v1/lists/{urllib.parse.quote(tasklist)}/tasks"
    return request("POST", url, token, body)["id"]


# ---------------------------------------------------------------- triage queue
#
# queue.json maps item id -> {id, source, title, link, text, repo, status, msg, snooze_until}.
# status: new (not yet on Telegram), sent (waiting on kuro), snoozed, do (dispatched), skip.
# Writers (scan, watch, bot) take an flock on queue.lock around read-modify-write.


def state_dir():
    return Path(os.environ.get("STATE_DIRECTORY", "."))


@contextlib.contextmanager
def queue():
    path = state_dir() / "queue.json"
    with open(state_dir() / "queue.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        q = json.loads(path.read_text()) if path.exists() else {}
        yield q
        if not DRY_RUN:
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(q, indent=1))
            tmp.replace(path)


def enqueue(items):
    """items: dicts with id, source, title, link, text and optionally repo. Known ids are kept."""
    with queue() as q:
        for it in items:
            key = hashlib.sha1(it["id"].encode()).hexdigest()[:10]  # short: Telegram callback_data <= 64 bytes
            if key in q:
                continue
            log(f"{'would queue' if DRY_RUN else 'queued'}:", it["title"], it["link"])
            q[key] = {"key": key, "repo": None, **it, "status": "new", "msg": None, "snooze_until": None}


# ---------------------------------------------------------------- meetings (Gemini notes)


def fetch_meeting_notes(token, since, my_names):
    """Action items for kuro in "Notes by Gemini" docs created since `since`.
    The docs end with a "Suggested next steps" list of "<Name> will ..." lines; those naming
    kuro are his. Needs the drive.readonly scope."""
    q = f"name contains 'Notes by Gemini' and mimeType = 'application/vnd.google-apps.document' and createdTime > '{since.strftime('%Y-%m-%dT%H:%M:%S')}' and trashed = false"
    items = []
    for f in paged(token, "https://www.googleapis.com/drive/v3/files", "files", {"q": q, "fields": "nextPageToken,files(id,name,webViewLink,createdTime)"}):
        url = f"https://www.googleapis.com/drive/v3/files/{f['id']}/export"
        req = urllib.request.Request(url + "?mimeType=text/plain", headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=60) as r:
            text = r.read().decode("utf-8-sig")
        steps = re.split(r"(?im)^\s*suggested next steps\s*$", text)
        if len(steps) < 2:
            log("no next steps in", f["name"])
            continue
        meeting = f["name"].split(" - Notes by Gemini")[0]
        for n, line in enumerate(steps[-1].splitlines()):
            line = line.strip(" \t*-•")
            if line and any(re.search(rf"\b{re.escape(w)}\b", line, re.I) for w in my_names):
                items.append({"id": f"meet:{f['id']}:{n}", "source": "meeting", "title": f"{meeting}: {line[:200]}", "link": f["webViewLink"], "text": line})
    return items


# ---------------------------------------------------------------- GitHub

GH_ORG = "groundup-ai"


def gh_token():
    return subprocess.run([os.environ.get("GH", "gh"), "auth", "token"], capture_output=True, text=True, check=True).stdout.strip()


def fetch_github(since):
    """Notifications in groundup-ai repos that wait on kuro: review requests, assignments,
    mentions, failing CI, and changes requested on his own PRs. Polled: kuro has no admin on
    these repos, so no webhooks."""
    token = gh_token()
    api = "https://api.github.com"

    def get(url, params=None):
        if params:
            url += "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read() or b"null")

    items = []
    page = 1
    while True:
        batch = get(f"{api}/notifications", {"all": "false", "since": since.strftime("%Y-%m-%dT%H:%M:%SZ"), "per_page": 50, "page": page})
        for n in batch:
            repo = n["repository"]
            if repo["owner"]["login"] != GH_ORG:
                continue
            reason, subject = n["reason"], n["subject"]
            if reason == "author" and subject["type"] == "PullRequest" and subject.get("url"):
                reviews = get(subject["url"] + "/reviews", {"per_page": 100})
                if not reviews or reviews[-1]["state"] != "CHANGES_REQUESTED":
                    continue
                reason = "changes requested"
            elif reason not in ("review_requested", "assign", "mention", "team_mention", "ci_activity"):
                continue
            link = f"https://github.com/{repo['full_name']}"
            if subject.get("url"):
                link = subject["url"].replace("api.github.com/repos", "github.com").replace("/pulls/", "/pull/")
            items.append(
                {
                    # A thread comes back when it changes; each update is new work.
                    "id": f"gh:{n['id']}:{n['updated_at']}",
                    "source": "github",
                    "title": f"{repo['name']}: {reason.replace('_', ' ')}: {subject['title']}",
                    "link": link,
                    "text": subject["title"],
                    "repo": repo["name"],
                }
            )
        if len(batch) < 50:
            return items
        page += 1


# ---------------------------------------------------------------- Telegram triage


def telegram(method, **params):
    token = Path(os.environ["TELEGRAM_TOKEN_FILE"]).read_text().strip()
    return request("POST", f"https://api.telegram.org/bot{token}/{method}", body=params, timeout=70)["result"]


def buttons(rows):
    return {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in rows]}


def triage_keyboard(it):
    return buttons([[("Do", f"do:{it['key']}"), ("Skip", f"skip:{it['key']}"), ("Snooze 1d", f"snooze:{it['key']}")]])


def repo_keyboard(key, repos):
    rows = [[(r, f"r:{key}:{r}") for r in repos[i : i + 2]] for i in range(0, len(repos), 2)]
    return buttons(rows + [[("Cancel", f"back:{key}")]])


def send_pending(chat):
    now = dt.datetime.now(UTC).isoformat()
    with queue() as q:
        for it in q.values():
            due = it["status"] == "new" or (it["status"] == "snoozed" and it["snooze_until"] <= now)
            if not due:
                continue
            repo = f"\nrepo: {it['repo']}" if it["repo"] else ""
            text = f"[{it['source']}] {it['title']}{repo}\n{it['link']}"
            it["msg"] = telegram("sendMessage", chat_id=chat, text=text, disable_web_page_preview=True, reply_markup=triage_keyboard(it))["message_id"]
            it["status"] = "sent"


def gh_repos():
    """groundup-ai repos kuro can work on, for the repo picker."""
    out = subprocess.run(
        [os.environ.get("GH", "gh"), "api", "--paginate", "user/repos?affiliation=collaborator,organization_member&per_page=100", "--jq", f'.[] | select(.owner.login == "{GH_ORG}") | .name'],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return sorted(out.split(), key=str.lower)


def on_callback(cb, chat, repos):
    if str(cb["from"]["id"]) != chat:
        return telegram("answerCallbackQuery", callback_query_id=cb["id"], text="not yours")
    action, _, rest = cb["data"].partition(":")
    key, _, repo = rest.partition(":")
    note = ""
    with queue() as q:
        it = q.get(key)
        if not it or it["status"] != "sent":
            return telegram("answerCallbackQuery", callback_query_id=cb["id"], text="already handled")
        edit = {"chat_id": chat, "message_id": it["msg"]}
        if action == "do" and not it["repo"]:
            telegram("editMessageReplyMarkup", **edit, reply_markup=repo_keyboard(key, repos))
        elif action == "back":
            telegram("editMessageReplyMarkup", **edit, reply_markup=triage_keyboard(it))
        elif action == "skip":
            it["status"] = "skip"
            note = "skipped"
        elif action == "snooze":
            it["status"] = "snoozed"
            it["snooze_until"] = (dt.datetime.now(UTC) + dt.timedelta(days=1)).isoformat()
            note = "snoozed 1d"
        elif action in ("do", "r"):
            it["repo"] = repo or it["repo"]
            try:
                note = dispatch(it)
                it["status"] = "do"
            except Exception as e:  # report, leave the buttons for a retry
                note = None
                telegram("sendMessage", chat_id=chat, text=f"dispatch failed: {e}"[:4000])
        if note:
            telegram("editMessageReplyMarkup", **edit, reply_markup={"inline_keyboard": []})
            telegram("sendMessage", chat_id=chat, text=note, reply_to_message_id=it["msg"])
    telegram("answerCallbackQuery", callback_query_id=cb["id"])


def bot():
    """Long-polls the bot (the only getUpdates consumer; omp's telegram tool only sends) and
    pushes new queue items to kuro's chat."""
    chat = os.environ["TELEGRAM_CHAT_ID"]
    repos = gh_repos()
    offset = None
    while True:
        try:
            send_pending(chat)
            for u in telegram("getUpdates", timeout=50, offset=offset, allowed_updates=["callback_query"]):
                offset = u["update_id"] + 1
                if "callback_query" in u:
                    on_callback(u["callback_query"], chat, repos)
        except Exception as e:  # network blips: keep the bot alive
            log("bot:", e)
            time.sleep(10)


# ---------------------------------------------------------------- dispatch to orchestrators

ORCH_BRIEF = """You are the orchestrator for the {repo} repo ({path}). Read skill://orchestrator and follow it: \
state in ~/.local/state/omp-orchestrator/{repo}/. Tasks arrive from kuro's triage as tern-msg TASK messages; \
for each, plan and brief owners per the skill and ask kuro (spec-cycle) before code changes."""


def tern(*args):
    return subprocess.run(["tern", *args], capture_output=True, text=True, check=True).stdout


def find_orchestrator(repo, path):
    """Block id of tab orch-<repo>, else of an omp pane whose cwd is the repo."""
    tabs = [t for s in json.loads(tern("ls", "--json"))["sessions"] for t in s["tabs"]]
    for t in tabs:
        if t.get("name") == f"orch-{repo}":
            return t["blocks"][0]["id"]
    for t in tabs:
        for b in t["blocks"]:
            if b.get("live") and b.get("program") == "omp" and b.get("cwd", "").rstrip("/") == str(path):
                return b["id"]
    return None


def spawn_orchestrator(repo, path):
    """New tab orch-<repo> in the `orchestrators` session running omp; returns its block once
    omp's inbox socket is up (tern-msg delivers through it)."""
    sessions = {s["name"] for s in json.loads(tern("ls", "--json"))["sessions"]}
    launch = ["--cwd", str(path), "--keep-open", "--", "omp"]
    if "orchestrators" in sessions:
        out = tern("new", "tab", "orchestrators", "--json", *launch)
    else:
        out = tern("new", "session", "orchestrators", "--json", *launch)
    block = str(json.loads(out)["block"])
    tern("rename", block, f"orch-{repo}")
    for _ in range(60):
        p = json.loads(tern("process", block, "--json"))
        sock = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "omp-inbox" / f"{p['foreground']['pid']}.sock"
        if p["foreground"]["name"] == "omp" and sock.exists():
            return block, True
        time.sleep(2)
    raise RuntimeError(f"omp in orch-{repo} never opened its inbox")


def dispatch(it):
    repo = it["repo"]
    path = Path(os.environ.get("REPO_ROOT", Path.home() / "code/work/groundup")) / repo
    if not path.exists():
        subprocess.run([os.environ.get("GH", "gh"), "repo", "clone", f"{GH_ORG}/{repo}", str(path)], check=True, capture_output=True)
    block, fresh = find_orchestrator(repo, path), False
    if block is None:
        block, fresh = spawn_orchestrator(repo, path)
    if fresh:
        subprocess.run(["tern-msg", str(block), "INFO", ORCH_BRIEF.format(repo=repo, path=path)], check=True, capture_output=True)
    task = f"from kuro's triage ({it['source']}): {it['title']} {it['link']}\n{it['text'][:1500]}"
    subprocess.run(["tern-msg", str(block), "TASK", task], check=True, capture_output=True)
    return f"sent to {'new ' if fresh else ''}orch-{repo} (block {block})"


# ---------------------------------------------------------------- modes


def identity(token, claims):
    """(display name, words of kuro's names) for audience and action-item matching."""
    # The id token carries no name claims for this client; People API has them.
    person = request("GET", "https://people.googleapis.com/v1/people/me", token, params={"personFields": "names"})
    name = (person.get("names") or [{}])[0]
    me = name.get("displayName") or claims["email"]
    # Directory names look like "[Chea] VuThearith": match each bracket-free word.
    my_names = {w for n in (name.get("givenName"), name.get("displayName")) if n for w in re.findall(r"[^\s\[\]]{3,}", n)}
    return me, my_names


def scan():
    """Gmail + Chat: reminders on the Commitments calendar/list, and what kuro owes into the queue."""
    # authorized-user JSON plus calendarId / taskListId of the Commitments calendar and list.
    creds = json.loads(Path(os.environ["CREDENTIALS"]).read_text())
    state_file = state_dir() / "state.json"
    state = json.loads(state_file.read_text()) if state_file.exists() else {}

    now = dt.datetime.now(UTC)
    since = dt.datetime.fromisoformat(state["last_run"]) if "last_run" in state else now - FIRST_RUN_LOOKBACK
    token, claims = access_token(creds)
    me, my_names = identity(token, claims)
    tz = request("GET", "https://www.googleapis.com/calendar/v3/users/me/settings/timezone", token)["value"]

    items = fetch_gmail(token, since, my_names) + fetch_chat(token, since, claims["sub"], my_names)
    seen = set(state.get("seen", []))
    items = sorted((i for i in items if i["id"] not in seen), key=lambda i: i["time"])[:MAX_ITEMS]
    log(f"{len(items)} new messages since {since.isoformat()}")

    found = extract(items, me, tz)
    for c in found:
        sink = "calendar" if c["due_explicit"] else "tasks"
        log(f"{'would add' if DRY_RUN else 'adding'} ({sink}):", title(c), c["due"], c["item"]["link"])
        if not DRY_RUN:
            if sink == "calendar":
                create_event(token, creds["calendarId"], c, tz)
            else:
                create_task(token, creds["taskListId"], c)
    log(f"{len(found)} commitments")
    # Only what kuro owes is work an agent could take; follow-ups stay reminders.
    enqueue({"id": c["item"]["id"], "source": c["item"]["source"], "title": title(c), "link": c["item"]["link"], "text": c["item"]["text"]} for c in found if c["direction"] == "i_owe")

    if not DRY_RUN:
        # Last run = newest message handled, so a capped run continues where it stopped.
        last = items[-1]["time"] if len(items) == MAX_ITEMS else now.isoformat()
        state = {
            "last_run": dt.datetime.fromisoformat(last.replace("Z", "+00:00")).isoformat(),
            "seen": [i["id"] for i in items][-2000:],
        }
        tmp = state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=1))
        tmp.replace(state_file)


def watch():
    """Every 10 min: new Gemini meeting notes and GitHub notifications into the queue."""
    state_file = state_dir() / "watch.json"
    state = json.loads(state_file.read_text()) if state_file.exists() else {}
    now = dt.datetime.now(UTC)
    since = {k: dt.datetime.fromisoformat(state[k]) if k in state else now - FIRST_RUN_LOOKBACK for k in ("meetings", "github")}
    # Each source fails alone: an expired Google token must not stop GitHub, and vice versa.
    try:
        creds = json.loads(Path(os.environ["CREDENTIALS"]).read_text())
        token, claims = access_token(creds)
        enqueue(fetch_meeting_notes(token, since["meetings"], identity(token, claims)[1]))
        state["meetings"] = now.isoformat()
    except Exception as e:
        log("meetings:", e)
    try:
        enqueue(fetch_github(since["github"]))
        state["github"] = now.isoformat()
    except Exception as e:
        log("github:", e)
    if not DRY_RUN:
        state_file.write_text(json.dumps(state))


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "scan"
    if mode == "run":  # on demand, from any host: ssh server commitments run
        subprocess.run(["systemctl", "--user", "start", "--no-block", "commitments.service"], check=True)
        return log("commitments scan started; journalctl --user -fu commitments")
    {"scan": scan, "watch": watch, "bot": bot}[mode]()


if __name__ == "__main__":
    main()
