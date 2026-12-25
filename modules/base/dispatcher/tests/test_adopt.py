"""The user's own pull requests get a card: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_adopt.py'"""

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if "THROWAWAY" not in os.environ:
    throwaway = str(HERE.parents[1] / "beads/throwaway.sh")
    os.execv(throwaway, [throwaway, sys.executable, *sys.orig_argv[1:]])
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
elif sys.argv[1:3] in (["pr", "close"], ["pr", "reopen"], ["pr", "ready"]):
    pr = next(pr for pr in prs if pr["number"] == int(sys.argv[3]))
    pr.update({{"close": {{"state": "CLOSED"}}, "reopen": {{"state": "OPEN"}}, "ready": {{"isDraft": False}}}}[sys.argv[2]])
    path.write_text(json.dumps(prs))
else:
    sys.exit(f"unexpected: {{sys.argv}}")
"""


class FakeWorkers:
    jobs = {}


def bd(*argv):
    return dispatcher.bd("repo", *argv).strip()


def pull_request(number, base="main", draft=False, author=dispatcher.OWNER, repo="Made-Up/Repo", fork=False, head=None, state="OPEN"):
    return {
        "number": number, "state": state, "isDraft": draft, "reviewDecision": None, "headRefOid": "", "title": f"Change {number}",
        "url": f"https://github.com/{repo}/pull/{number}", "baseRefName": base, "headRefName": head or f"b{number}",
        "isCrossRepository": fork, "author": {"login": author}, "repository": {"nameWithOwner": repo, "defaultBranchRef": {"name": "main"}},
        **{key: {"nodes": []} for key in ("labels", "latestOpinionatedReviews", "reviewRequests", "reviews", "comments", "timelineItems", "commits")},
    }


class Adopt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stub = THROWAWAY / "bin/gh"
        stub.write_text(GH)
        stub.chmod(0o755)
        assert shutil.which("gh") == str(stub), "the real gh would run"
        dispatcher.sh("git", "init", "-q", "-b", "main", str(REPO))
        dispatcher.sh("bd", "create", "first", "-s", "todo", "--silent", cwd=REPO)
        (LIST / "source").write_text("made-up/repo\n")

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


if __name__ == "__main__":
    unittest.main()
