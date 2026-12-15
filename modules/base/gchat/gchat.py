"""gchat: read-only Google Chat CLI (GET requests only).

Credentials: JSON with client_id, client_secret, refresh_token at
~/.config/commitments/google.json (override with $GCHAT_CREDENTIALS).
Needs scopes chat.spaces.readonly and chat.messages.readonly.

  gchat spaces [--json]
  gchat messages SPACE [--since DATE] [--until DATE] [--thread THREAD] [--json]
  gchat search REGEX [--spaces all|SPACE...] [--since DATE] [--json]
  gchat thread URL|SPACE/THREAD [--json]
  gchat attachment spaces/S/messages/M/attachments/A -o FILE

SPACE is "AAAA..." or "spaces/AAAA...". DATE is ISO 8601 (2026-12-01 or
2026-12-01T09:00:00Z).
"""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

API = "https://chat.googleapis.com/v1/"
_token = None


def die(msg):
    sys.exit(f"gchat: {msg}")


def token():
    global _token
    if _token:
        return _token
    path = os.environ.get(
        "GCHAT_CREDENTIALS", os.path.expanduser("~/.config/commitments/google.json")
    )
    try:
        c = json.load(open(path))
    except OSError as e:
        die(f"cannot read credentials {path}: {e}")
    body = urllib.parse.urlencode(
        {
            "client_id": c["client_id"],
            "client_secret": c["client_secret"],
            "refresh_token": c["refresh_token"],
            "grant_type": "refresh_token",
        }
    ).encode()
    try:
        _token = json.load(
            urllib.request.urlopen("https://oauth2.googleapis.com/token", body, timeout=20)
        )["access_token"]
    except urllib.error.HTTPError as e:
        die(f"token refresh failed ({e.code}): {e.read().decode(errors='replace')}")
    return _token


def get(url, raw=False):
    if not url.startswith("http"):
        url = API + url
    req = urllib.request.Request(
        url, method="GET", headers={"Authorization": "Bearer " + token()}
    )
    try:
        r = urllib.request.urlopen(req, timeout=60)
    except urllib.error.HTTPError as e:
        text = e.read().decode(errors="replace")
        if e.code == 403 and ("SCOPE" in text or "scope" in text):
            die(f"token lacks a required OAuth scope for {url.split('?')[0]}: {text}")
        die(f"HTTP {e.code} for {url.split('?')[0]}: {text}")
    return r if raw else json.load(r)


def paged(path, key, **q):
    pt = None
    while True:
        params = {k: v for k, v in q.items() if v is not None}
        if pt:
            params["pageToken"] = pt
        j = get(path + "?" + urllib.parse.urlencode(params))
        yield from j.get(key, [])
        pt = j.get("nextPageToken")
        if not pt:
            return


def space_name(s):
    return s if s.startswith("spaces/") else "spaces/" + s


def ts(d):
    return d if "T" in d else d + "T00:00:00Z"


def list_spaces():
    return list(paged("spaces", "spaces", pageSize=1000))


def messages(space, since=None, until=None, thread=None):
    f = []
    if since:
        f.append(f'createTime > "{ts(since)}"')
    if until:
        f.append(f'createTime < "{ts(until)}"')
    if thread:
        if "/" not in thread:
            thread = f"{space_name(space)}/threads/{thread}"
        f.append(f'thread.name = "{thread}"')
    return paged(
        space_name(space) + "/messages",
        "messages",
        pageSize=1000,
        orderBy="createTime asc",
        filter=" AND ".join(f) or None,
        showDeleted="false",
    )


def fmt(m):
    sender = m.get("sender", {})
    who = sender.get("displayName") or sender.get("name", "?")
    thread = m.get("thread", {}).get("name", "").rsplit("/", 1)[-1]
    text = m.get("text", "").replace("\n", "\n    ")
    line = f"{m.get('createTime', '')} | {who} | {thread} | {text}"
    for a in m.get("attachment", []):
        line += f"\n    [attachment] {a.get('contentName', '')} ({a.get('name', '')})"
    return line


def emit(msgs, as_json):
    if as_json:
        print(json.dumps(list(msgs), indent=1))
    else:
        for m in msgs:
            print(fmt(m))


def cmd_spaces(a):
    sp = list_spaces()
    if a.json:
        print(json.dumps(sp, indent=1))
        return
    print("name\tdisplayName\ttype\tlastActiveTime")
    for s in sp:
        print(
            "\t".join(
                [s["name"], s.get("displayName", ""), s.get("spaceType", ""), s.get("lastActiveTime", "")]
            )
        )


def cmd_messages(a):
    emit(messages(a.space, a.since, a.until, a.thread), a.json)


def cmd_search(a):
    rx = re.compile(a.regex, re.I)
    if a.spaces == ["all"]:
        spaces = [(s["name"], s.get("displayName") or s.get("spaceType", "")) for s in list_spaces()]
    else:
        spaces = [(space_name(s), "") for s in a.spaces]
    hits = []
    for name, label in spaces:
        for m in messages(name, since=a.since):
            if rx.search(m.get("text", "")) or any(
                rx.search(x.get("contentName", "")) for x in m.get("attachment", [])
            ):
                if a.json:
                    hits.append(m)
                else:
                    print(f"{name} {label} | {fmt(m)}")
    if a.json:
        print(json.dumps(hits, indent=1))


def cmd_thread(a):
    t = a.ref
    m = re.search(r"/chat/([^/?#]+)/topic/([^/?#]+)", t) or re.match(
        r"(?:spaces/)?([^/]+)/(?:threads/)?([^/]+)$", t
    )
    if not m:
        die(f"cannot parse thread reference: {t}")
    emit(messages(m.group(1), thread=m.group(2)), a.json)


def cmd_attachment(a):
    m = re.match(r"(spaces/[^/]+/messages/[^/]+)/attachments/", a.name)
    if not m:
        die("expected spaces/S/messages/M/attachments/A")
    msg = get(m.group(1))
    att = next((x for x in msg.get("attachment", []) if x.get("name") == a.name), None)
    if not att:
        die(f"attachment not found on message: {a.name}")
    ref = att.get("attachmentDataRef", {}).get("resourceName")
    if not ref:
        die(f"no downloadable data (source {att.get('source')}): {att.get('driveDataRef') or att.get('downloadUri')}")
    r = get("media/" + urllib.parse.quote(ref, safe="") + "?alt=media", raw=True)
    with open(a.output, "wb") as f:
        while chunk := r.read(1 << 16):
            f.write(chunk)
    print(f"wrote {a.output}", file=sys.stderr)


def main():
    p = argparse.ArgumentParser(prog="gchat", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("spaces")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_spaces)
    s = sub.add_parser("messages")
    s.add_argument("space")
    s.add_argument("--since")
    s.add_argument("--until")
    s.add_argument("--thread")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_messages)
    s = sub.add_parser("search")
    s.add_argument("regex")
    s.add_argument("--spaces", nargs="+", default=["all"])
    s.add_argument("--since")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_search)
    s = sub.add_parser("thread")
    s.add_argument("ref")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_thread)
    s = sub.add_parser("attachment")
    s.add_argument("name")
    s.add_argument("-o", "--output", required=True)
    s.set_defaults(fn=cmd_attachment)
    a = p.parse_args()
    try:
        a.fn(a)
    except BrokenPipeError:
        pass


if __name__ == "__main__":
    main()
