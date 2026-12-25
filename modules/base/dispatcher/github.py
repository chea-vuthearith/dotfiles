"""What GitHub says about the user's own pull requests whose cards are in In review."""

import json
from typing import NamedTuple

from dispatcher import OWNER, CommandError, merges, meta, settings_of, sh

PULL_REQUEST = """
  number state isDraft reviewDecision headRefOid
  labels(first: 50) { nodes { name } }
  latestOpinionatedReviews(first: 50) { nodes { state author { login __typename } } }
  reviewRequests(first: 50) { nodes { requestedReviewer { ... on User { login } } } }
  reviews(last: 20) { nodes { submittedAt author { login __typename } } }
  comments(last: 20) { nodes { createdAt author { login __typename } } }
  timelineItems(last: 20, itemTypes: LABELED_EVENT) { nodes { ... on LabeledEvent { createdAt actor { login __typename } label { name } } } }
"""


class Found(NamedTuple):
    state: str  # `merged` (and QA passed), `closed` or `open`
    label: str | None  # what the card waits for; None: the user's look
    seen: str | None  # `NUMBER TIME`: the newest review, comment or failed QA of somebody else
    pr: dict


def poll(cards):
    """Asks for the pull requests of all cards in one request: id of the card -> Found. One that GitHub does not show is
    left out."""
    if not cards:
        return {}
    asked = []
    for at, card in enumerate(cards):
        owner, name = card["repo"]["source"].split("/")
        asked.append(
            f"c{at}: repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) {{ pullRequest(number: {int(meta(card)['pr'])}) {{ {PULL_REQUEST} }} }}"
        )
    problem = "no answer"
    try:
        out = sh("gh", "api", "graphql", "-f", f"query=query {{ {' '.join(asked)} }}", timeout=30)
    except CommandError as error:  # gh also fails when only some of them could not be read
        out, problem = error.out, str(error)[-500:]
    try:
        data = json.loads(out)["data"]
        prs = {card["id"]: (data[f"c{at}"] or {}).get("pullRequest") for at, card in enumerate(cards)}
    except (ValueError, KeyError, TypeError) as error:
        raise CommandError(f"GitHub: {problem}") from error
    return {card["id"]: read(card, prs[card["id"]]) for card in cards if prs[card["id"]]}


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
        by_drop = str(meta(card).get("closed_pr")) == str(pr["number"])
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
