"""The user's own pull requests get a card: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_adopt.py'"""

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from isolate import isolate

HERE = Path(__file__).resolve().parent
isolate()
os.environ["DISPATCHER_PROFILE"] = "default"
os.environ["DISPATCHER_HOST"] = os.uname().nodename
os.environ["DISPATCHER_MIN_FREE_MB"] = "0"
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True
import cards  # noqa: E402
import dispatcher  # noqa: E402

THROWAWAY = Path(os.environ["THROWAWAY"])
REPO = Path(os.environ["HOME"]) / "repo"
LIST = Path(os.environ["XDG_DATA_HOME"]) / "beads/lists/repo"
REMOTE = THROWAWAY / "remote.git"
LAPTOP = THROWAWAY / "laptop"  # where the user makes his branches
PRS = THROWAWAY / "prs.json"  # every pull request on GitHub, whoever made it
CALLS = THROWAWAY / "calls.log"
# Two results per page; like GitHub's search it shows only open ones, but here also those of other people and repos.
GH = f"""#!{sys.executable}
import json, re, sys
from pathlib import Path
path = Path({str(PRS)!r})
prs = json.loads(path.read_text())
with open({str(CALLS)!r}, "a") as log:
    log.write(" ".join(sys.argv[1:3]) + "\\n")
if sys.argv[1:3] == ["api", "graphql"]:
    given = dict(arg.split("=", 1) for arg in sys.argv[4::2])
    if "search" in given:
        assert "author:{dispatcher.OWNER}" in given["search"] and "repo:made-up/repo" in given["search"], given
        shown = [pr for pr in prs if pr["state"] == "OPEN"]
        at = int(given.get("after", 0))
        print(json.dumps({{"data": {{"search": {{"nodes": shown[at:at + 2], "pageInfo": {{"hasNextPage": at + 2 < len(shown), "endCursor": str(at + 2)}}}}}}}}))
    else:
        asked = re.findall(r"(c\\d+): repository.*?number: (\\d+)", given["query"], re.S)
        print(json.dumps({{"data": {{at: {{"pullRequest": next(pr for pr in prs if pr["number"] == int(number))}} for at, number in asked}}}}))
elif sys.argv[1:3] == ["pr", "view"]:
    print(json.dumps(next(pr for pr in prs if pr["number"] == int(sys.argv[3]))))
elif sys.argv[1:3] == ["pr", "list"]:
    print(json.dumps([pr for pr in prs if pr["headRefName"] == sys.argv[sys.argv.index("--head") + 1]]))
elif sys.argv[1:3] == ["pr", "edit"]:
    next(pr for pr in prs if pr["number"] == int(sys.argv[3]))["baseRefName"] = sys.argv[sys.argv.index("--base") + 1]
    path.write_text(json.dumps(prs))
elif sys.argv[1:3] in (["pr", "close"], ["pr", "reopen"], ["pr", "ready"]):
    pr = next(pr for pr in prs if pr["number"] == int(sys.argv[3]))
    pr.update({{"close": {{"state": "CLOSED"}}, "reopen": {{"state": "OPEN"}}, "ready": {{"isDraft": False}}}}[sys.argv[2]])
    path.write_text(json.dumps(prs))
else:
    sys.exit(f"unexpected: {{sys.argv}}")
"""


class FakeWorkers:
    def __init__(self):
        self.jobs = {}
        self.prompts = {}  # id of the issue -> what its last worker was told

    def start(self, worker, prompt, review, strong, events):
        self.jobs[worker] = 1
        self.prompts[prompt.split("\n")[1].split(": ")[1]] = prompt

    def own_job(self, worker):
        return False

    def stop(self, worker):
        self.jobs.pop(worker, None)


def bd(*argv):
    return dispatcher.bd("repo", *argv).strip()


def pull_request(number, base="main", draft=False, author=dispatcher.OWNER, repo="Made-Up/Repo", fork=False, head=None, state="OPEN"):
    return {
        "number": number, "state": state, "isDraft": draft, "reviewDecision": None, "headRefOid": "", "title": f"Change {number}",
        "url": f"https://github.com/{repo}/pull/{number}", "baseRefName": base, "headRefName": head or f"b{number}",
        "isCrossRepository": fork, "author": {"login": author}, "repository": {"nameWithOwner": repo, "defaultBranchRef": {"name": "main"}},
        **{key: {"nodes": []} for key in ("labels", "latestOpinionatedReviews", "reviewRequests", "reviews", "comments", "timelineItems", "commits")},
    }


def setUpModule():
    stub = THROWAWAY / "bin/gh"
    stub.write_text(GH)
    stub.chmod(0o755)
    assert shutil.which("gh") == str(stub), "the real gh would run"
    dispatcher.sh("git", "init", "-q", "-b", "main", str(REPO))
    dispatcher.git(REPO, "commit", "-q", "--allow-empty", "-m", "first")
    dispatcher.sh("bd", "create", "first", "-s", "dropped", "--silent", cwd=REPO)
    (LIST / "source").write_text("made-up/repo\n")
    dispatcher.sh("git", "init", "-q", "--bare", "-b", "main", str(REMOTE))
    dispatcher.git(REPO, "remote", "add", "origin", str(REMOTE))
    dispatcher.git(REPO, "push", "-q", "-u", "origin", "main")
    dispatcher.git(REPO, "remote", "set-head", "origin", "main")
    dispatcher.sh("git", "clone", "-q", str(REMOTE), str(LAPTOP))


class Case(unittest.TestCase):
    def setUp(self):
        for profile in dispatcher.PROFILES:
            (dispatcher.RUNTIME / profile).mkdir(parents=True, exist_ok=True)
        for issue in self.issues():
            bd("delete", issue["id"], "--force")
        (LIST / "settings.json").write_text("{}")
        CALLS.write_text("")
        self.loop = dispatcher.Dispatcher(FakeWorkers())
        self.loop.waiting.take()
        self.addCleanup(self.loop.waiting.free)

    def issues(self):
        return dispatcher.bd_json("repo", "list", "--all", "--limit", "0")

    def github(self, *prs):
        PRS.write_text(json.dumps(prs))

    def adopt(self, *argv):
        env = os.environ | {"PYTHONDONTWRITEBYTECODE": "1"}
        done = subprocess.run([sys.executable, HERE.parent / "dispatcher.py", "adopt", *(argv or ("repo", "--yes"))], env=env, text=True, capture_output=True)
        return done.stdout + done.stderr

    def round(self):
        """A round of the dispatcher five minutes later."""
        self.loop.poll_at = 0
        self.loop.round()

    def found(self):
        """Pull requests of each card -> its column and what it waits for."""
        issues = {issue["id"]: issue for issue in self.issues()}
        made = {}
        for card in cards.board()["cards"]:
            if card["pr"]:
                numbers = (card["pr"]["number"], *map(int, dispatcher.stack_of(issues[card["id"]])))
                self.assertNotIn(numbers, made)
                made[numbers] = (card["column"], card["review"])
        return made

    def card(self):
        [issue] = self.issues()
        return issue["id"]


class Adopt(Case):
    # ------------------------------------------------ the first fill

    def test_only_prints_without_yes(self):
        self.github(pull_request(1), pull_request(2, draft=True))
        said = self.adopt("repo")
        self.assertIn("new card in In review\n  #1 Change 1", said)
        self.assertIn("new card in Deferred\n  #2 (draft) Change 2", said)
        self.assertIn("dispatch adopt repo --yes", said)
        self.assertEqual(self.issues(), [])
        self.round()
        self.assertEqual(self.issues(), [])

    def test_ready_and_draft(self):
        self.github(pull_request(1), pull_request(2, draft=True), pull_request(3))
        self.adopt()
        self.assertEqual(self.found(), {(1,): ("in_review", "coworker review"), (2,): ("deferred", None), (3,): ("in_review", "coworker review")})

    def test_a_long_title_in_khmer(self):
        self.github(pull_request(1) | {"title": "ខ" * 250}, pull_request(2, "b1"))
        self.adopt()
        self.assertEqual(self.found(), {(1, 2): ("in_review", "coworker review")})
        self.assertEqual(self.issues()[0]["title"], "ខ" * 145 + "… (stack of 2)")

    def test_twice(self):
        self.github(pull_request(1), pull_request(2, "b1"), pull_request(3, draft=True))
        self.adopt()
        before = self.issues()
        self.adopt()
        self.round()
        self.assertEqual({i["id"] for i in self.issues()}, {i["id"] for i in before})

    def test_not_after_a_card_is_dropped_or_closed(self):
        self.github(pull_request(1), pull_request(2, "b1"), pull_request(3))
        self.adopt()
        for issue, status in zip(self.issues(), ("dropped", "closed"), strict=True):
            bd("update", issue["id"], "--status", status, "--force")
        self.adopt()
        self.assertEqual(len(self.issues()), 2)

    def test_not_of_a_coworker(self):
        self.github(pull_request(1, author="coworker"), pull_request(2, repo="other/repo"), pull_request(3, "b1"))
        self.adopt()
        self.assertEqual(self.found(), {(3,): ("in_review", "coworker review")})

    def test_not_what_a_card_has_already(self):
        self.github(pull_request(1), pull_request(2), pull_request(3, "b2"))
        bd("create", "by number", "-s", "todo", "--metadata", json.dumps({"pr": 1}))
        bd("create", "its pull request is new", "-t", "epic", "-s", "planned", "--metadata", json.dumps({"branch": "b2"}))
        self.adopt()
        self.assertEqual(self.found(), {(1,): ("todo", None), (3,): ("in_review", "coworker review")})

    def test_wrong_lists(self):
        self.github(pull_request(1))
        self.assertIn("no list nothing", self.adopt("nothing", "--yes"))
        self.assertIn("usage", self.adopt("--yes"))
        self.assertEqual(self.issues(), [])

    # ------------------------------------------------ stacks

    def test_a_stack_is_one_card(self):
        self.github(pull_request(7, "b9", draft=True), pull_request(8, "b7"), pull_request(9), pull_request(10, "b11", draft=True), pull_request(11, draft=True))
        self.adopt()
        self.assertEqual(self.found(), {(9, 7, 8): ("in_review", "coworker review"), (11, 10): ("deferred", None)})

    def test_no_stack(self):
        # a release from the main branch, and a fork whose branch has the same name
        self.github(pull_request(1, "production", head="main"), pull_request(2), pull_request(3, head="b2", fork=True), pull_request(4, "b2"))
        self.adopt()
        self.assertEqual(set(self.found()), {(1,), (2, 4), (3,)})

    def test_the_next_one_when_one_is_merged(self):
        self.github(pull_request(1), pull_request(2, "b1"), pull_request(3, "b2", draft=True))
        self.adopt()
        self.github(pull_request(1, state="MERGED"), pull_request(2), pull_request(3, "b2", draft=True))
        self.round()
        self.assertEqual(self.found(), {(2, 3): ("in_review", "coworker review")})
        self.github(pull_request(1, state="MERGED"), pull_request(2, state="CLOSED"), pull_request(3, draft=True))
        self.round()
        self.round()
        self.assertEqual(self.found(), {(3,): ("in_review", None)})
        self.github(pull_request(3, state="MERGED"))
        self.round()
        self.assertEqual(self.found(), {(3,): ("closed", None)})

    def test_new_ones_join_the_stack(self):
        self.github(pull_request(2, "b1"), pull_request(4, "b2"))
        self.adopt()
        self.github(pull_request(1), pull_request(2, "b1"), pull_request(3, "b2"), pull_request(4, "b3"), pull_request(5, "b4"))
        self.round()
        self.assertEqual(self.found(), {(1, 2, 3, 4, 5): ("in_review", "coworker review")})
        self.assertEqual(len(self.issues()), 1)

    def test_dropped_and_brought_back(self):
        self.github(pull_request(1, draft=True), pull_request(2, "b1", draft=True))
        self.adopt()
        card = self.card()
        dispatcher.move(card, "dropped", [])
        bd("update", card, "--set-metadata", "close_pr_at=1")
        self.round()
        self.assertEqual([pr["state"] for pr in json.loads(PRS.read_text())], ["CLOSED", "CLOSED"])
        dispatcher.move(card, "deferred", [])
        dispatcher.move(card, "in_review", [])
        self.round()
        self.assertEqual(self.found(), {(1, 2): ("in_review", None)})
        dispatcher.go(card, None, yes=True)
        self.assertEqual([(pr["state"], pr["isDraft"]) for pr in json.loads(PRS.read_text())], [("OPEN", False), ("CLOSED", True)])
        self.github(pull_request(1, state="MERGED"), pull_request(2, draft=True, state="CLOSED"))
        self.round()
        self.round()
        self.assertEqual(self.found(), {(2,): ("in_review", None)})

    # ------------------------------------------------ drafts

    def deferred(self, *prs):
        """A card that `dispatch adopt` puts in Deferred."""
        self.github(*prs)
        self.adopt()
        self.assertEqual(list(self.found().values()), [("deferred", None)])
        return self.card()

    def shown(self):
        [card] = [card for card in cards.board()["cards"] if card["pr"]]
        return card

    def test_a_draft_becomes_ready(self):
        card = self.deferred(pull_request(1, draft=True))
        self.github(pull_request(1))
        self.round()
        self.assertEqual(self.found(), {(1,): ("in_review", "coworker review")})
        self.assertFalse({"drafts", "from", "to"} & dispatcher.meta(self.issues()[0]).keys())
        dispatcher.move(card, "deferred", [])
        self.round()
        self.assertEqual(self.found(), {(1,): ("deferred", None)})

    def test_one_above_a_draft_becomes_ready(self):
        self.deferred(pull_request(1, draft=True), pull_request(2, "b1", draft=True))
        self.github(pull_request(1, draft=True), pull_request(2, "b1"))
        self.round()
        self.assertEqual(self.found(), {(1, 2): ("in_review", None)})

    def test_a_ready_one_joins_the_drafts(self):
        self.deferred(pull_request(1, draft=True))
        self.github(pull_request(1, draft=True), pull_request(2, "b1"))
        self.round()  # it joins
        self.round()
        self.assertEqual(self.found(), {(1, 2): ("in_review", None)})

    def test_drafts_are_merged(self):
        self.deferred(pull_request(1, draft=True), pull_request(2, "b1", draft=True))
        self.github(pull_request(1, state="MERGED"), pull_request(2, draft=True))
        self.round()
        self.assertEqual(self.found(), {(2,): ("deferred", None)})
        self.github(pull_request(2, state="MERGED"))
        self.round()
        self.assertEqual(self.found(), {(2,): ("closed", None)})

    def test_all_drafts_are_merged_at_once(self):
        self.deferred(pull_request(1, draft=True), pull_request(2, "b1", draft=True))
        self.github(pull_request(1, state="MERGED"), pull_request(2, "b1", state="MERGED"))
        self.round()
        self.assertEqual([column for column, _ in self.found().values()], ["closed"])

    def test_merged_drafts_wait_for_qa(self):
        self.deferred(pull_request(1, draft=True))
        dispatcher.change_settings("repo", qa={"pass": "ok", "fail": "bad"})
        self.github(pull_request(1, state="MERGED"))
        self.round()
        self.assertEqual(self.found(), {(1,): ("in_review", "QA")})

    def test_merged_drafts_with_an_open_task(self):
        card = self.deferred(pull_request(1, draft=True))
        bd("create", "more", "--parent", card, "-s", "planned")
        self.github(pull_request(1, state="MERGED"))
        self.round()
        self.assertEqual((self.shown()["column"], self.shown()["red"]), ("in_review", cards.ON_GITHUB["unmerged"]))

    def test_drafts_are_closed(self):
        self.deferred(pull_request(1, draft=True), pull_request(2, "b1", draft=True))
        self.github(pull_request(1, draft=True, state="CLOSED"), pull_request(2, "b1", draft=True))
        self.round()
        self.assertEqual(self.found(), {(2,): ("deferred", None)})
        self.github(pull_request(2, "b1", draft=True, state="CLOSED"))
        self.round()
        self.assertEqual((self.shown()["column"], self.shown()["red"]), ("in_review", cards.ON_GITHUB["closed"]))

    def test_one_that_the_user_deferred_stays(self):
        card = self.deferred(pull_request(1, draft=True))
        dispatcher.move(card, "in_review", [])
        dispatcher.move(card, "deferred", [])
        for pr in (pull_request(1), pull_request(1, state="CLOSED"), pull_request(1, state="MERGED")):
            self.github(pr)
            before = self.issues()
            self.round()
            self.assertEqual(self.issues(), before)

    def test_only_drafts_write_nothing(self):
        self.deferred(pull_request(1, draft=True), pull_request(2, "b1", draft=True))
        before = self.issues()
        CALLS.write_text("")
        with mock.patch.object(self.loop, "update") as update:
            for _ in range(3):
                self.round()
        update.assert_not_called()
        self.assertEqual(self.issues(), before)
        self.assertEqual(CALLS.read_text().count("api graphql"), 6)  # each time one for new ones and one for all cards

    # ------------------------------------------------ by itself

    def test_a_new_one_after_the_first_fill(self):
        self.github()
        self.adopt()
        self.github(pull_request(1))
        self.round()
        self.assertEqual(self.found(), {(1,): ("in_review", "coworker review")})

    def test_nothing_is_asked_for_other_lists(self):
        self.github(pull_request(1))
        self.round()
        self.assertEqual((CALLS.read_text(), self.loop.clock), ("", None))

    def test_only_the_service_of_the_project(self):
        other = next(profile for profile in dispatcher.PROFILES if profile != "default")
        (LIST / "settings.json").write_text(json.dumps({"adopt": True, "profile": other}))
        self.github(pull_request(1))
        self.round()
        self.assertEqual(self.issues(), [])

    def test_a_broken_answer_stops_nothing(self):
        self.github(pull_request(1))
        self.adopt()
        PRS.write_text("no JSON")
        self.round()
        self.assertGreater(self.loop.clock, 0)
        self.assertEqual(self.found(), {(1,): ("in_review", "coworker review")})


class Changes(Case):
    """Changes that the user plans on an adopted card and releases."""

    first = 100  # each test has pull requests and branches of its own

    def setUp(self):
        super().setUp()
        Changes.first += 10
        self.one, self.two, self.three = (Changes.first + n for n in range(3))

    def push(self, number, base="main"):
        """A commit on the branch of the pull request, made on another machine."""
        branch = f"b{number}"
        dispatcher.git(LAPTOP, "fetch", "-q", "origin")
        there = dispatcher.git(LAPTOP, "for-each-ref", f"refs/remotes/origin/{branch}")
        dispatcher.git(LAPTOP, "checkout", "-q", "-B", branch, f"origin/{branch if there else base}")
        with (LAPTOP / f"{number}.txt").open("a") as file:
            file.write("more\n")
        dispatcher.git(LAPTOP, "add", ".")
        dispatcher.git(LAPTOP, "commit", "-q", "-m", f"change {number}")
        dispatcher.git(LAPTOP, "push", "-q", "origin", branch)
        return dispatcher.git(LAPTOP, "rev-parse", "HEAD")

    def merge(self, number):
        """Squashes the pull request into its base on GitHub, which keeps the branch."""
        prs = json.loads(PRS.read_text())
        pr = next(pr for pr in prs if pr["number"] == number)
        head, base = (dispatcher.git(REMOTE, "rev-parse", ref) for ref in (pr["headRefName"], pr["baseRefName"]))
        tree = dispatcher.git(REMOTE, "merge-tree", "--write-tree", base, head)
        dispatcher.git(REMOTE, "update-ref", f"refs/heads/{pr['baseRefName']}", dispatcher.git(REMOTE, "commit-tree", tree, "-p", base, "-m", "squashed"))
        dispatcher.git(REMOTE, "update-ref", f"refs/pull/{number}/head", head)
        pr |= {"state": "MERGED", "headRefOid": head}
        PRS.write_text(json.dumps(prs))

    def release(self, card):
        task = bd("create", "A change", "--parent", card, "-s", "planned", "--silent")
        dispatcher.go(card, None, yes=True)
        self.round()
        return task

    def show(self, issue):
        return dispatcher.bd_json("repo", "show", issue)[0]

    def meta(self, issue):
        return dispatcher.meta(self.show(issue))

    def branches(self):
        return set(dispatcher.git(REPO, "for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads").split())

    def worktree(self, branch):
        dispatcher.git(REPO, "fetch", "-q", "origin")
        dispatcher.sh("wt", "-C", str(REPO), "switch", branch, "--no-cd", "--yes")
        return dispatcher.git(REPO, "for-each-ref", "--format=%(worktreepath)", f"refs/heads/{branch}")

    def end(self, card, task):
        """The worker commits, pushes and closes its task, the reviewer has nothing to say, and the card is in review again."""
        folder = self.meta(card)["worktree"]
        (Path(folder) / f"{task}.txt").write_text("done")
        dispatcher.git(folder, "add", ".")
        dispatcher.git(folder, "commit", "-q", "-m", "the change")
        dispatcher.git(folder, "push", "-q")
        self.loop.workers.jobs.clear()
        bd("close", task, "--reason", "done")
        bd("update", task, *dispatcher.metadata(self.show(task), dict.fromkeys(("worker", "state", "since"))))
        bd("update", card, "--set-metadata", f"reviewed={dispatcher.git(folder, 'rev-parse', 'HEAD')}")
        self.round()
        self.loop.finisher.submit(int).result()
        self.assertEqual(self.show(card)["status"], "in_review")
        return folder

    def refused(self, card, reason):
        """No worker starts, and the card says why."""
        before = self.branches()
        task = self.release(card)
        self.assertEqual(self.loop.workers.jobs, {})
        self.assertIn(reason, self.loop.refused[task][1])
        self.assertEqual(self.branches(), before)
        self.assertNotIn("branch", self.meta(card))
        for _ in range(3):  # after three failed starts it counts as stuck
            self.round()
        self.loop.still = {key: (facts, 0) for key, (facts, _) in self.loop.still.items()}
        self.round()
        [question] = [i for i in self.issues() if i["status"] == "mine"]
        self.assertIn(reason, question["description"])

    # ------------------------------------------------ where the work goes

    def test_the_branch_of_the_pull_request(self):
        head = self.push(self.one)
        self.github(pull_request(self.one))
        self.adopt()
        before = self.branches()
        card = self.card()
        task = self.release(card)
        m = self.meta(card)
        self.assertEqual((m["branch"], m["base"], m["pr"]), (f"b{self.one}", "main", self.one))
        self.assertEqual(dispatcher.git(m["worktree"], "rev-parse", "HEAD"), head)
        self.assertEqual(dispatcher.git(m["worktree"], "branch", "--show-current"), f"b{self.one}")
        self.assertEqual(self.branches() - before, {f"b{self.one}"})
        self.assertIn(f"pull request #{self.one}, from the branch b{self.one} into main", self.loop.workers.prompts[task])
        folder = self.end(card, task)
        self.assertEqual(dispatcher.git(REMOTE, "rev-parse", f"b{self.one}"), dispatcher.git(folder, "rev-parse", "HEAD"))
        self.assertEqual(dispatcher.git(REMOTE, "rev-parse", f"b{self.one}~1"), head)
        self.assertEqual(self.found(), {(self.one,): ("in_review", None)})
        self.assertEqual(self.meta(card)["pr"], self.one)

    def test_the_base_follows_the_pull_request(self):
        dispatcher.git(REMOTE, "branch", f"{self.one}.10", "main")
        self.push(self.one)
        self.github(pull_request(self.one, f"{self.one}.10"))
        self.adopt()
        card = self.card()
        task = self.release(card)
        self.assertEqual(self.meta(card)["base"], f"{self.one}.10")
        self.github(pull_request(self.one))  # GitHub does this when the base is merged and deleted
        self.end(card, task)
        self.assertEqual(self.meta(card)["base"], "main")
        self.assertEqual(json.loads(PRS.read_text())[0]["baseRefName"], "main")

    def test_without_a_pull_request(self):
        card = bd("create", f"New thing {self.one}", "-t", "epic", "-s", "planned", "--silent")
        self.release(card)
        m = self.meta(card)
        self.assertEqual((m["branch"], m["base"], "adopted" in m), (f"feat/new-thing-{self.one}", "main", False))
        self.assertEqual(dispatcher.git(m["worktree"], "rev-parse", "HEAD"), dispatcher.git(REPO, "rev-parse", "origin/main"))

    # ------------------------------------------------ stacks

    def stack(self):
        self.push(self.one)
        self.push(self.two, f"b{self.one}")
        self.github(pull_request(self.one), pull_request(self.two, f"b{self.one}"))
        self.adopt()
        return self.card()

    def test_the_lowest_of_a_stack(self):
        card = self.stack()
        task = self.release(card)
        self.end(card, task)
        self.round()
        self.assertEqual(self.found(), {(self.one, self.two): ("in_review", None)})
        self.assertEqual(self.meta(card)["branch"], f"b{self.one}")
        self.github(*json.loads(PRS.read_text()), pull_request(self.three, f"b{self.two}"))
        self.round()
        self.assertEqual(self.found(), {(self.one, self.two, self.three): ("in_review", None)})

    def test_one_below_the_branch_that_is_worked_on(self):
        self.push(self.two)
        self.github(pull_request(self.two, f"b{self.one}"))
        dispatcher.git(REMOTE, "branch", f"b{self.one}", "main")
        self.adopt()
        card = self.card()
        self.end(card, self.release(card))
        self.github(*json.loads(PRS.read_text()), pull_request(self.one))
        self.round()
        self.assertEqual(self.found(), {(self.two, self.one): ("in_review", None)})

    def test_the_next_one_after_the_merge(self):
        card = self.stack()
        folder = self.end(card, self.release(card))
        self.merge(self.one)
        self.round()
        m = self.meta(card)
        self.assertEqual((m["pr"], "stack" in m, "branch" in m, "worktree" in m), (self.two, False, False, False))
        self.assertFalse(Path(folder).exists())
        self.assertEqual(json.loads(PRS.read_text())[1]["baseRefName"], "main")
        self.release(card)
        self.assertEqual((self.meta(card)["branch"], self.meta(card)["base"]), (f"b{self.two}", "main"))

    def test_the_merge_without_the_last_work(self):
        card = self.stack()
        folder = self.end(card, self.release(card))
        (Path(folder) / "left").write_text("left")
        self.merge(self.one)
        self.round()
        self.assertEqual((self.meta(card)["pr"], self.meta(card)["review"]), (self.one, "unmerged"))
        self.assertTrue((Path(folder) / "left").exists())

    def test_a_card_on_top_when_the_next_one_comes(self):
        card = self.stack()
        self.end(card, self.release(card))
        top = bd("create", f"On top {self.one}", "-t", "epic", "-s", "planned", "--deps", card, "--silent")
        self.release(top)
        self.assertEqual((self.meta(top)["below"], self.meta(top)["base"]), (card, f"b{self.one}"))
        [task] = [i["id"] for i in self.issues() if i.get("parent") == top]
        self.loop.workers.jobs.clear()
        bd("update", task, *dispatcher.metadata(self.show(task), dict.fromkeys(("worker", "state", "since"))), "--status", "open", "--assignee", "")
        self.merge(self.one)
        self.loop.poll_at = 0
        self.loop.follow_pull_requests()
        self.assertEqual(self.meta(card)["pr"], self.two)
        self.round()
        m = self.meta(top)
        self.assertEqual((m["base"], "below" in m), ("main", False))
        self.assertTrue((Path(m["worktree"]) / f"{self.one}.txt").exists())

    def test_the_go_that_merges_goes_on_to_the_next(self):
        card = self.stack()
        self.end(card, self.release(card))
        self.merge(self.one)
        head = dispatcher.git(self.meta(card)["worktree"], "rev-parse", "HEAD")
        bd("update", card, "--status", "open", "--set-metadata", "go=merge", "--set-metadata", f"reviewed={head}")
        self.round()
        self.loop.finisher.submit(int).result()
        self.round()
        self.assertEqual((self.show(card)["status"], self.meta(card)["pr"]), ("in_review", self.two))

    def test_a_drop_closes_the_stack(self):
        card = self.stack()
        self.end(card, self.release(card))
        dispatcher.move(card, "dropped", [])
        bd("update", card, "--set-metadata", "close_pr_at=1")
        self.round()
        self.assertEqual([pr["state"] for pr in json.loads(PRS.read_text())], ["CLOSED", "CLOSED"])

    # ------------------------------------------------ the worktree of the user

    def test_a_worktree_that_is_there(self):
        self.push(self.one)
        folder = self.worktree(f"b{self.one}")
        head = self.push(self.one)
        self.github(pull_request(self.one))
        self.adopt()
        card = self.card()
        self.release(card)
        self.assertEqual(self.meta(card)["worktree"], folder)
        self.assertEqual(dispatcher.git(folder, "rev-parse", "HEAD"), head)

    def test_changes_that_are_not_committed(self):
        self.push(self.one)
        folder = Path(self.worktree(f"b{self.one}"))
        (folder / f"{self.one}.txt").write_text("the user's")
        self.github(pull_request(self.one))
        self.adopt()
        self.refused(self.card(), f"{folder} has changes that are not committed")
        self.assertEqual((folder / f"{self.one}.txt").read_text(), "the user's")

    def test_commits_that_are_not_pushed(self):
        self.push(self.one)
        folder = self.worktree(f"b{self.one}")
        dispatcher.git(folder, "commit", "-q", "--allow-empty", "-m", "the user's")
        head = dispatcher.git(folder, "rev-parse", "HEAD")
        self.push(self.one)
        self.github(pull_request(self.one))
        self.adopt()
        self.refused(self.card(), f"{folder} has commits that are not on GitHub")
        self.assertEqual(dispatcher.git(folder, "rev-parse", "HEAD"), head)

    def test_the_main_checkout(self):
        self.push(self.one)
        dispatcher.git(REPO, "fetch", "-q", "origin")
        dispatcher.git(REPO, "checkout", "-q", f"b{self.one}")
        self.addCleanup(dispatcher.git, REPO, "checkout", "-q", "main")
        self.github(pull_request(self.one))
        self.adopt()
        self.refused(self.card(), f"is checked out in {REPO}")

    # ------------------------------------------------ the next round of changes

    def second(self):
        """A card that went through one round and is in In review again, and its worktree."""
        self.push(self.one)
        self.github(pull_request(self.one))
        self.adopt()
        card = self.card()
        return card, Path(self.end(card, self.release(card)))

    def head(self, folder):
        return dispatcher.git(folder, "rev-parse", "HEAD")

    def stops(self, card, reason):
        task = self.release(card)
        self.assertEqual(self.loop.workers.jobs, {})
        self.assertIn(reason, self.loop.refused[task][1])
        return task

    def starts(self, task):
        self.round()
        self.assertEqual((self.meta(task)["state"], len(self.loop.workers.jobs)), ("running", 1))

    def test_again_with_a_commit_from_another_machine(self):
        card, folder = self.second()
        head = self.push(self.one)
        self.starts(self.release(card))
        self.assertEqual(self.head(folder), head)

    def test_again_with_changes_that_are_not_committed(self):
        card, folder = self.second()
        head = self.head(folder)
        (folder / "mine").write_text("the user's")
        task = self.stops(card, f"{folder} has changes that are not committed")
        self.assertEqual(((folder / "mine").read_text(), self.head(folder)), ("the user's", head))
        bd("update", card, "--status", "planned")
        self.round()
        dispatcher.go(card, None, yes=True)
        self.round()
        self.assertEqual((self.loop.workers.jobs, self.head(folder)), ({}, head))
        (folder / "mine").unlink()
        self.starts(task)

    def test_again_with_commits_that_are_not_pushed(self):
        card, folder = self.second()
        dispatcher.git(folder, "commit", "-q", "--allow-empty", "-m", "the user's")
        head = self.head(folder)
        task = self.stops(card, f"{folder} has commits that are not on GitHub")
        self.assertEqual(self.head(folder), head)
        dispatcher.git(folder, "push", "-q")
        self.starts(task)
        self.assertEqual(self.head(folder), head)

    def test_again_with_all_tasks_taken_back(self):
        card, folder = self.second()
        (folder / "mine").write_text("the user's")
        task = self.stops(card, f"{folder} has changes that are not committed")
        bd("update", task, "--status", "dropped")
        self.round()
        self.assertIn("not committed", self.loop.refused[card][1])

    def test_work_of_the_round_does_not_stop_it(self):
        card, folder = self.second()
        first = self.release(card)
        next_one = bd("create", "The next", "--parent", card, "--silent")
        dispatcher.git(folder, "commit", "-q", "--allow-empty", "-m", "a worker's")
        (folder / "half").write_text("a worker's")
        dispatcher.go(card, None, yes=True)  # also when he says once more how it ends
        self.loop.workers.jobs.clear()
        bd("update", first, *dispatcher.metadata(self.show(first), dict.fromkeys(("worker", "state", "since"))), "--status", "open", "--assignee", "")
        self.starts(first)  # a crash: a fresh worker
        self.loop.workers.jobs.clear()
        bd("close", first, "--reason", "done")
        bd("update", first, *dispatcher.metadata(self.show(first), dict.fromkeys(("worker", "state", "since"))))
        self.starts(next_one)
        self.loop.workers.jobs.clear()
        bd("close", next_one, "--reason", "done")
        bd("update", next_one, *dispatcher.metadata(self.show(next_one), dict.fromkeys(("worker", "state", "since"))))
        self.starts(card)  # the review
        self.assertEqual((folder / "half").read_text(), "a worker's")

    def taken_back(self):
        """The user stops a card while its worker has work that is not pushed and not committed."""
        card, folder = self.second()
        task = self.release(card)
        dispatcher.git(folder, "commit", "-q", "--allow-empty", "-m", "a worker's")
        (folder / "half").write_text("a worker's")
        bd("update", card, "--status", "planned")
        return card, folder, task

    def test_taken_back_and_released_again(self):
        card, folder, task = self.taken_back()
        self.round()
        self.assertEqual(self.meta(task)["state"], "parked")
        head = self.head(folder)
        (folder / "mine").write_text("the user's")
        dispatcher.go(card, None, yes=True)
        self.round()
        self.assertIn(f"{folder} has changes that are not committed", self.loop.refused[task][1])
        bd("update", task, "--status", "dropped")
        self.round()
        self.assertEqual((self.head(folder), (folder / "mine").read_text()), (head, "the user's"))
        (folder / "mine").unlink()
        self.round()
        self.assertEqual((self.meta(card)["state"], self.head(folder)), ("running", head))

    def test_released_again_before_the_worker_stopped(self):
        card, folder, _ = self.taken_back()
        dispatcher.go(card, None, yes=True)
        self.round()
        self.assertEqual((self.meta(card)["round"], len(self.loop.workers.jobs)), ("on", 1))
        self.assertTrue((folder / "half").exists())

    # ------------------------------------------------ pull requests that take no changes

    def test_a_fork(self):
        self.github(pull_request(self.one, fork=True))
        self.adopt()
        self.refused(self.card(), f"#{self.one} comes from a fork")

    def ended_meanwhile(self, state):
        self.github(pull_request(self.one))
        self.adopt()
        self.github(pull_request(self.one, state=state))
        self.refused(self.card(), f"#{self.one} is {state.lower()}")

    def test_closed_meanwhile(self):
        self.ended_meanwhile("CLOSED")

    def test_merged_meanwhile(self):
        self.ended_meanwhile("MERGED")

    def test_from_the_main_branch(self):
        self.github(pull_request(self.one, "production", head="main"))
        self.adopt()
        self.refused(self.card(), "the main branch, which no worker may change")

    def test_all_tasks_taken_back(self):
        self.github(pull_request(self.one, fork=True))
        self.adopt()
        card = self.card()
        task = bd("create", "A change", "--parent", card, "-s", "planned", "--silent")
        dispatcher.go(card, None, yes=True)
        bd("update", task, "--status", "dropped")
        self.round()
        self.assertIn("comes from a fork", self.loop.refused[card][1])


if __name__ == "__main__":
    unittest.main()
