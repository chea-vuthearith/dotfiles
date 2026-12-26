"""What GitHub says about the user's own pull requests: what those of cards in In review wait for, and which have no card."""

import json
from typing import NamedTuple

from dispatcher import OWNER, CommandError, bd, bd_json, closed_by_drop, merges, meta, metadata, settings_of, sh, stack_of

PULL_REQUEST = """
  number state isDraft reviewDecision headRefOid baseRefName
  labels(first: 50) { nodes { name } }
  latestOpinionatedReviews(first: 50) { nodes { state author { login __typename } } }
  reviewRequests(first: 50) { nodes { requestedReviewer { ... on User { login } } } }
  reviews(last: 20) { nodes { submittedAt author { login __typename } } }
  comments(last: 20) { nodes { createdAt author { login __typename } } }
  timelineItems(last: 20, itemTypes: LABELED_EVENT) { nodes { ... on LabeledEvent { createdAt actor { login __typename } label { name } } } }
"""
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
    seen: str | None  # `NUMBER TIME`: the newest review, comment or failed QA of somebody else
    pr: dict


def poll(cards):
    """Asks for the pull requests of all cards in one request: id of the card -> what was found of its own one, and for a
    card in Deferred also of the rest of its stack. A card with one that GitHub does not show is left out."""
    if not cards:
        return {}
    wanted = [(card, int(number)) for card in cards for number in (meta(card)["pr"], *(stack_of(card) if card["status"] == "deferred" else ()))]
    asked = []
    for at, (card, number) in enumerate(wanted):
        owner, name = card["repo"]["source"].split("/")
        asked.append(
            f"c{at}: repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) {{ pullRequest(number: {number}) {{ {PULL_REQUEST} }} }}"
        )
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
    return {card["id"]: [read(card, pr) for pr in prs[card["id"]]] for card in cards if all(prs[card["id"]])}


def read(card, pr):
    settings = settings_of(card["list"])
    qa = settings.get("qa") or {}
    people = settings.get("people") or []  # bots that count like a coworker
    names = {label["name"] for label in pr["labels"]["nodes"]}
    passed = not qa or qa["pass"] in names
    failed = not passed and qa["fail"] in names
    state = pr["state"].lower()
    if state == "merged":
        label = None if passed else "changes asked" if failed else "QA"
        state = "merged" if passed else "open"
    elif state == "closed":
        # `dispatch go` opens one again that only a drop closed
        by_drop = str(pr["number"]) in closed_by_drop(card)
        state, label = ("open", None) if by_drop else ("closed", "closed")
    else:
        label = waits_for(card, pr, people, passed, failed)
    return Found(state, label, newest(card, pr, people, qa.get("fail")), pr)


def waits_for(card, pr, people, passed, failed):
    """What an open pull request waits for."""
    if pr["isDraft"] or "look" in meta(card) or "unreviewed" in meta(card):
        return None
    said = {r["author"]["login"]: r["state"] for r in pr["latestOpinionatedReviews"]["nodes"] if by_other(r["author"], people)}
    again = {(request["requestedReviewer"] or {}).get("login") for request in pr["reviewRequests"]["nodes"]}
    refused = {who for who, state in said.items() if state == "CHANGES_REQUESTED"}
    if failed or refused - again:
        return "changes asked"
    if merges(card["list"]):  # his go merges it
        return None
    # without a rule for reviews in the repo GitHub decides nothing
    approved = pr["reviewDecision"] == "APPROVED" if pr["reviewDecision"] else "APPROVED" in said.values() and not refused
    if not approved:
        return "coworker review"
    return "ready to merge" if passed else "QA"


def newest(card, pr, people, fail):
    times = [r["submittedAt"] for r in pr["reviews"]["nodes"] if r["submittedAt"] and by_other(r["author"], people)]
    times += [c["createdAt"] for c in pr["comments"]["nodes"] if by_other(c["author"], people)]
    times += [e["createdAt"] for e in pr["timelineItems"]["nodes"] if e["label"]["name"] == fail and by_other(e["actor"], people)]
    number, _, before = str(meta(card).get("seen", "")).partition(" ")
    if number == str(pr["number"]):
        times.append(before)  # what was newest may be deleted
    return f"{pr['number']} {max(times)}" if times else None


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
        elif label := read({"list": self.list}, self.prs[0]).label:
            fields["review"] = label
        many = f" (stack of {len(self.prs)})" if len(self.prs) > 1 else ""
        desc = "\n".join(f"- {pr['title']}: {pr['url']}" for pr in self.prs)
        bd(
            self.list, "create", f"--title={self.prs[0]['title']}{many}", "--type", "epic", "--status", column,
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
