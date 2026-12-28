"""What GitHub says about the user's own pull requests: what those of cards in In review wait for, what is new on them, and which have no card."""

import json
import time
from datetime import UTC, datetime
from typing import NamedTuple

from dispatcher import OWNER, QUIET, CommandError, bd, bd_json, closed_by_drop, fit, merges, meta, metadata, settings_of, sh, stack_of

PULL_REQUEST = """
  number state isDraft reviewDecision headRefOid baseRefName
  labels(first: 50) { nodes { name } }
  latestOpinionatedReviews(first: 50) { nodes { state submittedAt author { login __typename } } }
  reviewRequests(first: 50) { nodes { requestedReviewer { ... on User { login } } } }
"""
NEWS = """
  url
  reviews(last: 20) { nodes {
    id url state body submittedAt author { login __typename }
    comments(first: 100) { nodes { id fullDatabaseId replyTo { fullDatabaseId } url body path line originalLine } }
  } }
  comments(last: 20) { nodes { id url body createdAt author { login __typename } } }
  timelineItems(last: 20, itemTypes: LABELED_EVENT) { nodes { ... on LabeledEvent { id createdAt actor { login __typename } label { name } } } }
  commits(last: 1) { nodes { commit { statusCheckRollup { contexts(first: 100) { nodes {
    __typename
    ... on CheckRun { id name conclusion startedAt completedAt detailsUrl checkSuite { workflowRun { event workflow { name } } } }
    ... on StatusContext { id context state createdAt targetUrl }
  } } } } } }
"""
FAILED = ("FAILURE", "ERROR", "TIMED_OUT", "STARTUP_FAILURE")
OPEN_ONES = f"""
  query($search: String!, $after: String) {{
    search(type: ISSUE, first: 50, query: $search, after: $after) {{
      pageInfo {{ hasNextPage endCursor }}
      nodes {{ ... on PullRequest {{
        title url headRefName isCrossRepository author {{ login }}
        repository {{ nameWithOwner defaultBranchRef {{ name }} }} {PULL_REQUEST}
      }} }}
    }}
  }}
"""


class Found(NamedTuple):
    state: str  # `merged` (and QA passed), `closed` or `open`
    label: str | None  # what the card waits for; None: the user's look
    news: list  # what the card has not taken up yet, the oldest first
    pr: dict


class News(NamedTuple):
    id: str
    at: str
    who: str  # a login, or the name of a check
    text: str
    url: str
    place: str = ""  # file and line
    reply_to: str = ""  # how reply() answers it: `thread ID`, `quote` or `comment`; nothing for a check


def poll(cards):
    """Asks for the pull requests of all cards in one request: id of the card -> what was found of its own one, and for a
    card in Deferred also of the rest of its stack. A card with one that GitHub does not show is left out."""
    if not cards:
        return {}
    wanted = [(card, int(number)) for card in cards for number in (meta(card)["pr"], *(stack_of(card) if card["status"] == "deferred" else ()))]
    asked = []
    for at, (card, number) in enumerate(wanted):
        owner, name = card["repo"]["source"].split("/")
        fields = PULL_REQUEST if card["status"] == "deferred" else f"{PULL_REQUEST} {NEWS}"
        asked.append(f"c{at}: repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) {{ pullRequest(number: {number}) {{ {fields} }} }}")
    problem = "no answer"
    try:
        out = sh("gh", "api", "graphql", "-f", f"query=query {{ {' '.join(asked)} }}", timeout=30)
    except CommandError as error:  # gh also fails when only some of them could not be read
        out, problem = error.out, str(error)[-500:]
    try:
        data = json.loads(out)["data"]
        prs = {card["id"]: [] for card in cards}
        for at, (card, _) in enumerate(wanted):
            prs[card["id"]].append((data[f"c{at}"] or {}).get("pullRequest"))
    except (ValueError, KeyError, TypeError) as error:
        raise CommandError(f"GitHub: {problem}") from error
    return {card["id"]: [read(card, pr, only_label=card["status"] == "deferred") for pr in prs[card["id"]]] for card in cards if all(prs[card["id"]])}


def read(card, pr, only_label=False):
    settings = settings_of(card["list"])
    qa = settings.get("qa") or {}
    people = settings.get("people") or []  # bots that count like a coworker
    names = {label["name"] for label in pr["labels"]["nodes"]}
    passed = not qa or qa["pass"] in names
    failed = not passed and qa["fail"] in names
    fail = qa["fail"] if failed else None
    if failed and not only_label:
        labeled = [event["createdAt"] for event in pr["timelineItems"]["nodes"] if event["label"]["name"] == fail]
        failed = max(labeled, default="9") > taken_up(card, pr["number"])
    state = pr["state"].lower()
    if state == "merged":
        label = None if passed or "unpushed" in meta(card) else "changes asked" if failed else "QA"
        state = "merged" if passed else "open"
    elif state == "closed":
        # `dispatch go` opens one again that only a drop closed
        by_drop = str(pr["number"]) in closed_by_drop(card)
        state, label = ("open", None) if by_drop else ("closed", "closed")
    else:
        label = waits_for(card, pr, people, passed, failed)
    return Found(state, label, [] if only_label else news(card, pr, people, fail), pr)


def waits_for(card, pr, people, passed, failed):
    """What an open pull request waits for. What a card in review took up was answered: that waits for others."""
    if pr["isDraft"] or {"look", "unreviewed", "unpushed"} & meta(card).keys():
        return None
    reviews = {r["author"]["login"]: r for r in pr["latestOpinionatedReviews"]["nodes"] if by_other(r["author"], people)}
    said = {who: r["state"] for who, r in reviews.items()}
    again = {(request["requestedReviewer"] or {}).get("login") for request in pr["reviewRequests"]["nodes"]}
    refused = {who for who, state in said.items() if state == "CHANGES_REQUESTED"}
    if failed or any(reviews[who]["submittedAt"] > taken_up(card, pr["number"]) for who in refused - again):
        return "changes asked"
    if merges(card["list"]):  # his go merges it
        return None
    # without a rule for reviews in the repo GitHub decides nothing
    approved = pr["reviewDecision"] == "APPROVED" if pr["reviewDecision"] else "APPROVED" in said.values() and not refused
    if not approved:
        return "coworker review"
    return "ready to merge" if passed else "QA"


def taken_up(card, number):
    """The time of the last news that the card took up; empty without any."""
    taken, _, at = str(meta(card).get("seen", "")).partition(" ")
    return at if taken == str(number) else ""


def since(card, number):
    """The same. Before the first: everything counts on a pull request that the card's own workers opened, and on one that was
    there before the card only what came after the dispatcher began to follow it."""
    m = meta(card)
    own = "branch" in m and "adopted" not in m
    return taken_up(card, number) or ("" if own else m.get("watched") or beginning())


def beginning():
    """What is older when a pull request from before its card is followed for the first time is no news."""
    return datetime.fromtimestamp(time.time() - QUIET, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def news(card, pr, people, fail):
    """What others said and what failed. `fail`: the label of a failed QA, if the pull request has it."""
    found = []
    for review in pr["reviews"]["nodes"]:
        if not review["submittedAt"] or not by_other(review["author"], people):
            continue
        # GitHub dates its comments when they were typed, before the review was sent
        at, who, inside = review["submittedAt"], review["author"]["login"], review["comments"]["nodes"]
        if text := review["body"].strip():
            found.append(News(review["id"], at, who, text, review["url"], reply_to="quote"))
        elif review["state"] == "CHANGES_REQUESTED" and not inside:
            found.append(News(review["id"], at, who, "Asked for changes, without a text", review["url"], reply_to="comment"))
        for c in inside:
            line = c["line"] or c["originalLine"]
            first = (c["replyTo"] or c)["fullDatabaseId"]  # GitHub takes replies only to the first comment of a thread
            found.append(News(c["id"], at, who, c["body"], c["url"], f"{c['path']}:{line}" if line else c["path"], f"thread {first}"))
    found += [News(c["id"], c["createdAt"], c["author"]["login"], c["body"], c["url"], reply_to="quote") for c in pr["comments"]["nodes"] if by_other(c["author"], people)]
    labeled = [e for e in pr["timelineItems"]["nodes"] if fail and e["label"]["name"] == fail and by_other(e["actor"], people)]
    found += [News(e["id"], e["createdAt"], e["actor"]["login"], f"QA failed: {fail}", pr["url"], reply_to="comment") for e in labeled[-1:]]
    found += failed_checks(pr)
    return sorted((one for one in found if one.at > since(card, pr["number"])), key=lambda one: one.at)


def failed_checks(pr):
    """Of a check that ran again only the last run counts."""
    commits = pr["commits"]["nodes"]
    rollup = commits[0]["commit"]["statusCheckRollup"] if commits else None
    last = {}
    # a run that waits to start has no time yet
    for check in sorted(rollup["contexts"]["nodes"] if rollup else [], key=lambda c: c.get("startedAt") or "9"):
        if check["__typename"] == "StatusContext":
            name, state, at, url = check["context"], check["state"], check["createdAt"], check["targetUrl"]
            key = name
        else:
            run = (check["checkSuite"] or {}).get("workflowRun")
            name = f"{run['workflow']['name']} / {check['name']}" if run else check["name"]
            state, at, url = check["conclusion"], check["completedAt"], check["detailsUrl"]
            key = (name, run and run["event"])
        last[key] = (state, News(check["id"], at, name, f"The check {name} failed", url or pr["url"]))
    return [one for state, one in last.values() if state in FAILED]


def reply(repo, to, says, text, since, taken, only_find=False):
    """Posts the user's reply and returns its id. `to`: number of the pull request and `reply_to` of the news; `says`: the
    first line of what it answers. One of his with the same text, there since `since`, was posted before a crash,
    unless its id is in `taken`. `only_find`: posts nothing, and returns None when it is not there."""
    number, kind, *thread = to.split()
    path = f"repos/{repo}/{'pulls' if thread else 'issues'}/{number}/comments"
    body = f"> {says}\n\n{text}" if kind == "quote" else text
    for page in json.loads(sh("gh", "api", "--paginate", "--slurp", f"{path}?per_page=100&since={since}", timeout=60)):
        for c in page:
            same = c["body"].split() == body.split() and (not thread or str(c.get("in_reply_to_id")) == thread[0])
            if same and (c["user"] or {}).get("login") == OWNER and c["created_at"] >= since and str(c["id"]) not in taken:
                return str(c["id"])
    if only_find:
        return None
    path = f"{path}/{thread[0]}/replies" if thread else path
    return str(json.loads(sh("gh", "api", "--method", "POST", path, "--input", "-", stdin=json.dumps({"body": body}), timeout=60))["id"])


def by_other(who, people):
    return who is not None and who["login"] != OWNER and (who["__typename"] != "Bot" or who["login"] in people)


# ---------------------------------------------------- pull requests without a card


class Adopted(NamedTuple):
    list: str
    card: dict | None  # the one that gets them; None: a new one
    prs: list  # those without a card, the lowest of the stack first
    fields: dict  # metadata

    def column(self):
        return "deferred" if all(pr["isDraft"] for pr in self.prs) else "in_review"

    def text(self):
        what = f"added to {self.card['id']}" if self.card else f"new card in {self.column().replace('_', ' ').capitalize()}"
        return "\n".join([f"{self.list}: {what}", *(f"  #{pr['number']}{' (draft)' if pr['isDraft'] else ''} {pr['title']}" for pr in self.prs)])

    def save(self):
        if self.card:
            bd(self.list, "update", self.card["id"], *metadata(self.card, self.fields))
            return
        column = self.column()
        fields = {key: value for key, value in self.fields.items() if value is not None}
        if column == "deferred":
            fields |= {"from": "in_review", "drafts": 1}  # `from`: where it goes when he takes it up again
        elif label := read({"list": self.list}, self.prs[0], only_label=True).label:
            fields["review"] = label
        many = f" (stack of {len(self.prs)})" if len(self.prs) > 1 else ""
        desc = "\n".join(f"- {pr['title']}: {pr['url']}" for pr in self.prs)
        bd(
            self.list, "create", f"--title={fit(self.prs[0]['title'], 440)}{many}", "--type", "epic", "--status", column,
            "--metadata", json.dumps(fields), "--body-file", "-", "--silent", stdin=desc,
        )


def without_card(rows):
    """The user's open pull requests in the repos of these lists that have no card. A stack is one card."""
    prs = open_ones(rows)  # before the cards: a worker's card knows its branch before the pull request exists
    return [new for name in rows if prs[name] for new in missing(name, prs[name])]


def open_ones(rows):
    names = {row["source"].lower(): name for name, row in rows.items()}
    found = {name: [] for name in rows}
    search = " ".join(["is:pr is:open", f"author:{OWNER}", *(f"repo:{source}" for source in names)])
    after = []
    while True:
        page = json.loads(sh("gh", "api", "graphql", "-f", f"query={OPEN_ONES}", "-f", f"search={search}", *after, timeout=60))["data"]["search"]
        for pr in page["nodes"]:
            name = names.get(pr["repository"]["nameWithOwner"].lower())
            if name and pr["author"] and pr["author"]["login"] == OWNER:
                found[name].append(pr)
        if not page["pageInfo"]["hasNextPage"]:
            return found
        after = ["-f", f"after={page['pageInfo']['endCursor']}"]


def missing(name, prs):
    numbers, branches, joinable = set(), set(), {}
    for issue in bd_json(name, "list", "--all", "--limit", "0"):
        m = meta(issue)
        own = [str(m["pr"]), *stack_of(issue)] if "pr" in m else []
        numbers.update(own)
        if "branch" in m:
            if issue["status"] != "closed":
                branches.add(m["branch"])
        if ("branch" not in m or "adopted" in m) and issue["status"] not in ("closed", "dropped"):
            joinable |= dict.fromkeys(own, issue)
    new = {str(pr["number"]) for pr in prs if str(pr["number"]) not in numbers and (pr["isCrossRepository"] or pr["headRefName"] not in branches)}
    # one that the dispatcher built is a card of its own and splits the stack
    found = []
    for stack in stacks([pr for pr in prs if str(pr["number"]) in new | joinable.keys()]):
        fresh = [pr for pr, _ in stack if str(pr["number"]) in new]
        if not fresh:
            continue
        card = next((joinable[key] for pr, _ in stack if (key := str(pr["number"])) in joinable), None)
        order = [str(meta(card)["pr"]), *stack_of(card)] if card else []
        for pr, below in stack:
            if (key := str(pr["number"])) in new:
                there = [order.index(str(other["number"])) for other, _ in stack if str(other["number"]) in order]
                lowest = 1 if card and "branch" in meta(card) else 0  # the one that is worked on stays the card's own
                order.insert(order.index(below) + 1 if below in order else max(min(there, default=0), lowest), key)
        found.append(Adopted(name, card, fresh, {"pr": int(order[0]), "stack": " ".join(order[1:]) or None}))
    return found


def stacks(prs):
    """The pull requests that are built on each other, each with the number of the one below it, the lowest first."""
    heads = {pr["headRefName"]: pr for pr in prs if not pr["isCrossRepository"] and pr["headRefName"] != (pr["repository"]["defaultBranchRef"] or {}).get("name")}
    found = {}
    for pr in sorted(prs, key=lambda pr: pr["number"]):
        down = [pr]
        while (below := heads.get(down[-1]["baseRefName"])) and below not in down:
            down.append(below)
        found.setdefault(down[-1]["number"], []).append((len(down), pr, str(down[1]["number"]) if len(down) > 1 else None))
    return [[(pr, below) for _, pr, below in sorted(stack, key=lambda one: one[0])] for stack in found.values()]
