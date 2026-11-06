"""Digest recent Gmail + Google Chat, find what kuro owes people, remind him.

Runs on a timer (commitments.nix). Each run:
  1. reads mail and Chat messages newer than the last run,
  2. asks an LLM (omp, no tools) which ones contain a commitment of the user,
  3. creates a Google Calendar event with a popup reminder per new commitment,
  4. posts one digest message to a Chat space through an incoming webhook.

Inputs (environment):
  CREDENTIALS   authorized-user JSON (client_id, client_secret, refresh_token),
                as written by `gcloud auth application-default login`.
  WEBHOOK_FILE  file holding the Chat incoming-webhook URL of the digest space.
  STATE_DIRECTORY  systemd StateDirectory; keeps state.json.
  MODEL         omp model pattern (default: sonnet).
  DRY_RUN=1     print what would be created/posted, change nothing.
"""

import base64
import datetime as dt
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

UTC = dt.timezone.utc
FIRST_RUN_LOOKBACK = dt.timedelta(days=3)
MAX_BODY = 3000  # chars per message handed to the LLM
MAX_ITEMS = 300  # messages per run; the rest wait for the next run
KEEP_CREATED = dt.timedelta(days=60)
DRY_RUN = os.environ.get("DRY_RUN") == "1"


def log(*a):
    print(*a, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- HTTP / auth


def request(method, url, token=None, body=None, params=None):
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
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{method} {url}: HTTP {e.code} {e.read().decode()[:500]}") from None
    return json.loads(raw) if raw else {}


def access_token(creds):
    """Returns (access_token, google_user_id). The id token's `sub` is the
    Google account id, which is also the Chat `users/{id}` of the user."""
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
    sub = None
    if "id_token" in tok:
        payload = tok["id_token"].split(".")[1]
        payload += "=" * (-len(payload) % 4)
        sub = json.loads(base64.urlsafe_b64decode(payload))["sub"]
    return tok["access_token"], sub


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


def fetch_gmail(token, since):
    base = "https://gmail.googleapis.com/gmail/v1/users/me"
    me = request("GET", f"{base}/profile", token)["emailAddress"]
    # Sent mail is where promises are made; inbox is where asks arrive.
    q = f"after:{int(since.timestamp())} -category:promotions -category:social -category:updates -category:forums -in:spam -in:trash"
    items = []
    for ref in paged(token, f"{base}/messages", "messages", {"q": q, "maxResults": 100}):
        m = request("GET", f"{base}/messages/{ref['id']}", token, params={"format": "full"})
        h = {x["name"].lower(): x["value"] for x in m["payload"].get("headers", [])}
        items.append(
            {
                "id": f"gmail:{m['id']}",
                "source": "email",
                "time": dt.datetime.fromtimestamp(int(m["internalDate"]) / 1000, UTC).isoformat(),
                "from": h.get("from", ""),
                "to": h.get("to", ""),
                "subject": h.get("subject", ""),
                "sent_by_me": "SENT" in m.get("labelIds", []),
                "text": strip_quotes(gmail_text(m["payload"]))[:MAX_BODY],
                "link": f"https://mail.google.com/mail/u/{me}/#all/{m['threadId']}",
            }
        )
    return me, items


def fetch_chat(token, since, my_id, skip_space):
    base = "https://chat.googleapis.com/v1"
    stamp = since.strftime("%Y-%m-%dT%H:%M:%SZ")
    items = []
    for space in paged(token, f"{base}/spaces", "spaces", {"pageSize": 1000}):
        if space["name"] == skip_space:
            continue  # the digest space itself
        if space.get("lastActiveTime", "9") < stamp:
            continue
        title = space.get("displayName") or ("DM" if space.get("spaceType") == "DIRECT_MESSAGE" else "group chat")
        msgs = paged(
            token,
            f"{base}/{space['name']}/messages",
            "messages",
            {"filter": f'createTime > "{stamp}"', "pageSize": 1000},
        )
        for m in msgs:
            sender = m.get("sender", {})
            text = m.get("text", "")
            if not text:
                continue
            items.append(
                {
                    "id": f"chat:{m['name']}",
                    "source": "chat",
                    "time": m["createTime"],
                    "space": title,
                    "thread": m.get("thread", {}).get("name", ""),
                    "from": sender.get("displayName") or sender.get("name", ""),
                    "sent_by_me": my_id is not None and sender.get("name") == f"users/{my_id}",
                    "text": text[:MAX_BODY],
                    "link": f"https://chat.google.com/{space['name'].replace('spaces/', 'room/')}",
                }
            )
    return items


# ---------------------------------------------------------------- LLM

PROMPT = """You extract commitments that the user OWES other people.

The user is {me}. Messages below are JSON objects; "sent_by_me": true means the user wrote it.
Today is {today} ({tz}).

A commitment is something the user must still do for someone:
- the user promised it ("I'll send the deck tomorrow", "will review by Friday"), or
- someone asked the user for something and the user has not clearly done or declined it
  in the messages shown (a direct question awaiting the user's answer counts).
Ignore: newsletters, automated mail, FYIs, things others owe the user, things already done
later in the messages, vague pleasantries ("let's catch up sometime").

Already tracked (do not repeat these, even if reworded):
{open}

Reply with ONLY a JSON array, no prose, no code fence. Each element:
{{"who": "person owed", "what": "short imperative action", "due": "YYYY-MM-DD or YYYY-MM-DDTHH:MM",
  "due_explicit": true|false, "source_id": "id of the message it came from"}}
If no due date is stated, pick a sensible one (next working day for questions, +3 days otherwise)
and set due_explicit false. Return [] when there is nothing.

Messages:
{messages}
"""


def extract(items, me, tz, open_items):
    prompt = PROMPT.format(
        me=me,
        today=dt.datetime.now(ZoneInfo(tz)).strftime("%A %Y-%m-%d"),
        tz=tz,
        open="\n".join(f"- {o['who']}: {o['what']} (due {o['due']})" for o in open_items) or "(none)",
        messages="\n".join(json.dumps({k: v for k, v in i.items() if k != "link"}, ensure_ascii=False) for i in items),
    )
    model = os.environ.get("MODEL", "sonnet")
    out = subprocess.run(
        ["omp", "-p", "--no-tools", "--no-lsp", "--model", model],
        input=prompt,
        capture_output=True,
        text=True,
        timeout=900,
        check=True,
    ).stdout
    m = re.search(r"\[.*\]", out, re.S)
    if not m:
        raise RuntimeError(f"LLM reply has no JSON array: {out[:500]}")
    return json.loads(m.group(0))


# ---------------------------------------------------------------- sinks


def create_event(token, c, link, tz):
    due = c["due"]
    if "T" in due:
        start = dt.datetime.fromisoformat(due)
    else:
        start = dt.datetime.fromisoformat(due + "T09:00")
    end = start + dt.timedelta(minutes=15)
    body = {
        "summary": f"Owe {c['who']}: {c['what']}",
        "description": f"{link}\n\nAdded by commitments ({'stated' if c.get('due_explicit') else 'guessed'} due date).",
        "start": {"dateTime": start.isoformat(), "timeZone": tz},
        "end": {"dateTime": end.isoformat(), "timeZone": tz},
        "transparency": "transparent",  # reminder, not busy time
        "reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": 0}]},
    }
    ev = request("POST", "https://www.googleapis.com/calendar/v3/calendars/primary/events", token, body)
    return ev["htmlLink"]


def post_digest(webhook, lines):
    text = "*You owe:*\n" + "\n".join(lines)
    request("POST", webhook, body={"text": text})


# ---------------------------------------------------------------- main


def main():
    creds = json.loads(Path(os.environ["CREDENTIALS"]).read_text())
    webhook = Path(os.environ["WEBHOOK_FILE"]).read_text().strip()
    # https://chat.googleapis.com/v1/spaces/AAA/messages?key=...
    digest_space = re.search(r"/v1/(spaces/[^/]+)/", webhook).group(1)
    state_file = Path(os.environ.get("STATE_DIRECTORY", ".")) / "state.json"
    state = json.loads(state_file.read_text()) if state_file.exists() else {}

    now = dt.datetime.now(UTC)
    since = dt.datetime.fromisoformat(state["last_run"]) if "last_run" in state else now - FIRST_RUN_LOOKBACK
    token, my_id = access_token(creds)
    tz = request("GET", "https://www.googleapis.com/calendar/v3/users/me/settings/timezone", token)["value"]

    me, items = fetch_gmail(token, since)
    items += fetch_chat(token, since, my_id, digest_space)
    seen = set(state.get("seen", []))
    items = sorted((i for i in items if i["id"] not in seen), key=lambda i: i["time"])[:MAX_ITEMS]
    log(f"{len(items)} new messages since {since.isoformat()}")

    created = [c for c in state.get("created", []) if dt.datetime.fromisoformat(c["at"]) > now - KEEP_CREATED]
    found = extract(items, me, tz, created) if items else []
    by_id = {i["id"]: i for i in items}

    lines = []
    for c in found:
        src = by_id.get(c.get("source_id"), {})
        link = src.get("link", "")
        if DRY_RUN:
            log("would add:", json.dumps(c, ensure_ascii=False), link)
            ev = ""
        else:
            ev = create_event(token, c, link, tz)
        created.append({"who": c["who"], "what": c["what"], "due": c["due"], "at": now.isoformat()})
        when = c["due"].replace("T", " ") + ("" if c.get("due_explicit") else " (guessed)")
        lines.append(f"• *{c['who']}*: {c['what']} — {when} <{link}|source>" + (f" · <{ev}|event>" if ev else ""))

    if lines and not DRY_RUN:
        post_digest(webhook, lines)
    log(f"{len(lines)} commitments")

    if not DRY_RUN:
        # Last run = newest message handled, so a capped run continues where it stopped.
        last = items[-1]["time"] if len(items) == MAX_ITEMS else now.isoformat()
        state = {
            "last_run": dt.datetime.fromisoformat(last.replace("Z", "+00:00")).isoformat(),
            "seen": [i["id"] for i in items][-2000:],
            "created": created,
        }
        tmp = state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=1))
        tmp.replace(state_file)


if __name__ == "__main__":
    main()
