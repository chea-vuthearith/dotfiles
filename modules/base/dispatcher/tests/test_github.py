"""Cards in review follow GitHub: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_github.py'"""

import json
import os
import shutil
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if "THROWAWAY" not in os.environ:
    throwaway = str(HERE.parents[1] / "beads/throwaway.sh")
    os.execv(throwaway, [throwaway, sys.executable, *sys.orig_argv[1:]])
os.environ["DISPATCHER_PROFILE"] = "default"
os.environ["DISPATCHER_MIN_FREE_MB"] = "0"
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True
import cards  # noqa: E402
import dispatcher  # noqa: E402

THROWAWAY = Path(os.environ["THROWAWAY"])
REPO = Path(os.environ["HOME"]) / "repo"
LIST = Path(os.environ["XDG_DATA_HOME"]) / "beads/lists/repo"
PRS = THROWAWAY / "prs.json"  # number -> pull request; without the file GitHub is down
ASKED = THROWAWAY / "asked.log"
QA = {"pass": "Tested - Pass", "fail": "Tested - Fail"}
# Like the real one it fails when it could not read all of them, and still prints the others.
GH = f"""#!{sys.executable}
import json, re, sys
from pathlib import Path
assert sys.argv[1:4] == ["api", "graphql", "-f"], sys.argv
with open({str(ASKED)!r}, "a") as log:
    log.write(sys.argv[4].replace("\\n", " ") + "\\n")
if not Path({str(PRS)!r}).exists():
    sys.exit("error connecting to api.github.com")
prs = json.loads(Path({str(PRS)!r}).read_text())
data = {{at: {{"pullRequest": prs.get(number)}} for at, number in re.findall(r"(c\\d+): repository.*?number: (\\d+)", sys.argv[4], re.S)}}
print(json.dumps({{"data": data}}))
sys.exit(any(found["pullRequest"] is None for found in data.values()))
"""


class FakeWorkers:
    jobs = {}


def bd(*argv):
    return dispatcher.bd("repo", *argv).strip()


def show(issue):
    return dispatcher.bd_json("repo", "show", issue)[0]


def who(login, kind="User"):
    return {"login": login, "__typename": kind}


def review(state, login="coworker", kind="User", at="2026-12-25T10:00:00Z"):
    return {"state": state, "submittedAt": at, "author": who(login, kind)}


def pull_request(number=12, state="OPEN", draft=False, decision=None, labels=(), reviews=(), comments=(), again=(), head=""):
    return {
        "number": number,
        "state": state,
        "isDraft": draft,
        "reviewDecision": decision,
        "headRefOid": head,
        "labels": {"nodes": [{"name": name} for name in labels]},
        "latestOpinionatedReviews": {"nodes": [r for r in reviews if r["state"] != "COMMENTED"]},
        "reviewRequests": {"nodes": [{"requestedReviewer": {"login": login}} for login in again]},
        "reviews": {"nodes": list(reviews)},
        "comments": {"nodes": [{"createdAt": at, "author": author} for author, at in comments]},
        "timelineItems": {"nodes": [{"createdAt": "2026-12-25T12:00:00Z", "actor": who("tester"), "label": {"name": name}} for name in labels]},
    }


class GitHub(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stub = THROWAWAY / "bin/gh"
        stub.write_text(GH)
        stub.chmod(0o755)
        assert shutil.which("gh") == str(stub), "the real gh would run"
        remote = THROWAWAY / "remote.git"
        dispatcher.sh("git", "init", "-q", "--bare", "-b", "main", str(remote))
        dispatcher.sh("git", "init", "-q", "-b", "main", str(REPO))
        dispatcher.git(REPO, "commit", "-q", "--allow-empty", "-m", "start")
        dispatcher.git(REPO, "remote", "add", "origin", str(remote))
        dispatcher.git(REPO, "push", "-q", "-u", "origin", "main")
        dispatcher.git(REPO, "remote", "set-head", "origin", "main")
        dispatcher.sh("bd", "create", "first", "-s", "todo", "--silent", cwd=REPO)
        (LIST / "source").write_text("made-up/repo\n")

    def setUp(self):
        for profile in dispatcher.PROFILES:
            (dispatcher.RUNTIME / profile).mkdir(parents=True, exist_ok=True)
        ASKED.write_text("")
        self.settings()
        self.loop = dispatcher.Dispatcher(FakeWorkers())
        self.loop.waiting.take()
        self.addCleanup(self.loop.waiting.free)

    def settings(self, **found):
        (LIST / "settings.json").write_text(json.dumps(found))

    def card(self, *argv, status="in_review", pr=12, **fields):
        made = bd("create", self.id().rsplit(".", 1)[-1], "-s", status, "--silent", *argv)
        self.addCleanup(bd, "update", made, "--status", "closed", "--force")
        bd("update", made, *(f"--set-metadata={key}={value}" for key, value in ({"pr": pr} | fields).items()))
        return made

    def look(self, *prs):
        """A round of the dispatcher five minutes later. No `prs`: GitHub is down."""
        PRS.unlink(missing_ok=True)
        if prs:
            PRS.write_text(json.dumps({pr["number"]: pr for pr in prs}))
        self.loop.poll_at = 0
        self.loop.round()

    def shown(self, card):
        found = next(c for c in cards.board()["cards"] if c["id"] == card)
        return found["column"], found["review"], found["red"]

    def asked(self):
        return ASKED.read_text().splitlines()

    def seen(self, card):
        return show(card)["metadata"].get("seen")

    # ------------------------------------------------ what a card waits for

    def assert_waits_for(self, label, *prs, **fields):
        card = self.card(**fields)
        self.look(*prs)
        self.assertEqual(self.shown(card), ("in_review", label, None if label else "Look at the result"))
        bd("update", card, "--status", "closed", "--force")

    def test_your_look(self):
        self.assert_waits_for(None, pull_request(draft=True))
        self.assert_waits_for(None, pull_request(draft=True), review="'coworker review'")

    def test_your_look_at_changes_to_one_that_is_no_draft(self):
        self.assert_waits_for(None, pull_request(decision="APPROVED"), look=1)

    def test_your_look_where_your_go_merges(self):
        self.settings(ending="merge")
        self.assert_waits_for(None, pull_request(reviews=[review("APPROVED")]))

    def test_coworker_review(self):
        self.assert_waits_for("coworker review", pull_request())
        self.assert_waits_for("coworker review", pull_request(decision="REVIEW_REQUIRED", reviews=[review("APPROVED")]))
        self.assert_waits_for("coworker review", pull_request(reviews=[review("COMMENTED")]))

    def test_changes_asked(self):
        asked = [review("CHANGES_REQUESTED")]
        self.assert_waits_for("changes asked", pull_request(decision="CHANGES_REQUESTED", reviews=asked))
        self.assert_waits_for("changes asked", pull_request(reviews=[*asked, review("APPROVED", "other")]))
        self.assert_waits_for("coworker review", pull_request(decision="CHANGES_REQUESTED", reviews=asked, again=["coworker"]))

    def test_qa(self):
        self.settings(qa=QA)
        self.assert_waits_for("QA", pull_request(decision="APPROVED"))
        self.assert_waits_for("changes asked", pull_request(decision="APPROVED", labels=[QA["fail"]]))
        self.assert_waits_for("QA", pull_request(state="MERGED"))
        self.assert_waits_for("changes asked", pull_request(state="MERGED", labels=[QA["fail"]]))

    def test_ready_to_merge(self):
        self.assert_waits_for("ready to merge", pull_request(decision="APPROVED"))
        self.assert_waits_for("ready to merge", pull_request(reviews=[review("APPROVED")]))
        self.settings(qa=QA)
        self.assert_waits_for("ready to merge", pull_request(decision="APPROVED", labels=[QA["pass"]]))

    def test_closed_without_a_merge(self):
        card = self.card()
        self.look(pull_request(state="CLOSED"))
        self.assertEqual(self.shown(card), ("in_review", None, "Closed on GitHub, drop it?"))
        self.look(pull_request())
        self.assertEqual(self.shown(card), ("in_review", "coworker review", None))

    def test_one_that_a_drop_closed(self):
        self.assert_waits_for(None, pull_request(state="CLOSED"), closed_pr=12)

    # ------------------------------------------------ merged

    def test_merged(self):
        card = self.card()
        self.look(pull_request(state="MERGED"))
        self.assertEqual(show(card)["status"], "closed")

    def test_merged_and_qa_passed(self):
        self.settings(qa=QA)
        card = self.card()
        self.look(pull_request(state="MERGED"))
        self.assertEqual(show(card)["status"], "in_review")
        self.look(pull_request(state="MERGED", labels=[QA["pass"]]))
        self.assertEqual(show(card)["status"], "closed")

    def test_merged_with_tasks_left(self):
        card = self.card("-t", "epic")
        self.addCleanup(bd, "update", bd("create", "new", "--parent", card, "-s", "planned", "--silent"), "--status", "closed")
        self.look(pull_request(state="MERGED"))
        self.assertEqual(self.shown(card), ("in_review", None, "Look at the result"))

    def built(self, name):
        """A card whose branch has one commit, which is also on GitHub."""
        dispatcher.sh("wt", "-C", str(REPO), "switch", "--create", name, "--base", "main", "--no-cd", "--yes")
        folder = next(line[9:] for line in dispatcher.git(REPO, "worktree", "list", "--porcelain").split("\n") if line.endswith(name) and line.startswith("worktree"))
        (Path(folder) / name).write_text(name)
        dispatcher.git(folder, "add", ".")
        dispatcher.git(folder, "commit", "-q", "-m", name)
        dispatcher.git(folder, "push", "-q", "--force", "origin", "HEAD:refs/pull/12/head")
        return folder, self.card(worktree=folder, branch=name, base="main"), dispatcher.git(folder, "rev-parse", "HEAD")

    def test_merged_removes_the_worktree(self):
        folder, card, head = self.built("all-merged")
        self.look(pull_request(state="MERGED", head=head))
        self.assertEqual((show(card)["status"], Path(folder).exists()), ("closed", False))

    def test_merged_without_the_last_work(self):
        folder, card, head = self.built("some-merged")
        (Path(folder) / "more").write_text("more")
        for commit in (False, True):
            with self.subTest(commit=commit):
                if commit:
                    dispatcher.git(folder, "add", ".")
                    dispatcher.git(folder, "commit", "-q", "-m", "more")
                self.look(pull_request(state="MERGED", head=head))
                self.assertEqual(self.shown(card), ("in_review", None, cards.ON_GITHUB["unmerged"]))
                self.assertTrue((Path(folder) / "more").exists())

    # ------------------------------------------------ when it asks

    def test_no_request_without_cards_in_review(self):
        self.card(status="todo")
        bd("update", self.card(), "--unset-metadata", "pr")
        self.card(profile="personal")
        self.look(pull_request())
        self.assertEqual(self.asked(), [])

    def test_one_request_for_all_every_five_minutes(self):
        found = [self.card(pr=number) for number in (12, 13)]
        self.look(pull_request(12), pull_request(13, decision="APPROVED"))
        self.assertEqual([self.shown(card)[1] for card in found], ["coworker review", "ready to merge"])
        self.loop.round()
        self.assertEqual(len(self.asked()), 1)
        self.assertLessEqual(self.loop.clock, self.loop.poll_at)
        self.loop.poll_at -= dispatcher.POLL
        self.loop.round()
        self.assertEqual(len(self.asked()), 2)

    def test_the_same_answer_changes_nothing(self):
        card = self.card()
        same = pull_request(reviews=[review("CHANGES_REQUESTED")])
        self.look(same)
        before = show(card)
        self.look(same)
        self.assertEqual((show(card), len(self.asked())), (before, 2))

    def test_github_down(self):
        card = self.card()
        self.look(pull_request(decision="APPROVED"))
        before = show(card)
        self.look()
        self.assertEqual(show(card), before)
        self.assertGreater(self.loop.clock, 0)
        self.look(pull_request(state="CLOSED"))
        self.assertEqual(self.shown(card)[2], "Closed on GitHub, drop it?")

    def test_one_that_github_does_not_show(self):
        gone, card = self.card(pr=99, review="QA"), self.card()
        self.look(pull_request())
        self.assertEqual((self.shown(gone)[1], self.shown(card)[1]), ("QA", "coworker review"))

    def test_a_card_the_user_moved_meanwhile(self):
        card = self.card()
        self.look(pull_request())
        old = self.loop.in_review[0] | {"metadata": {"pr": 12}}
        import github

        bd("update", card, "--status", "deferred")
        self.loop.follow_pull_request(old, github.Found("merged", None, None, pull_request(state="MERGED")))
        self.assertEqual(show(card)["status"], "deferred")

    # ------------------------------------------------ what was seen

    def test_only_news_from_somebody_else_counts(self):
        self.settings(people=["helper"])
        card = self.card()
        own = (who(dispatcher.OWNER), "2026-12-25T11:00:00Z")
        bot = (who("robot", "Bot"), "2026-12-25T11:30:00Z")
        self.look(pull_request(comments=[own, bot]))
        self.assertIsNone(self.seen(card))
        self.look(pull_request(comments=[own, bot], reviews=[review("COMMENTED")]))
        self.assertEqual(self.seen(card), "12 2026-12-25T10:00:00Z")
        self.look(pull_request(comments=[(who("helper", "Bot"), "2026-12-25T12:00:00Z")]))
        self.assertEqual(self.seen(card), "12 2026-12-25T12:00:00Z")
        self.look(pull_request(comments=[own]))  # the newest was deleted
        self.assertEqual(self.seen(card), "12 2026-12-25T12:00:00Z")

    def test_a_failed_qa_is_news(self):
        self.settings(qa=QA)
        card = self.card()
        self.look(pull_request(labels=["other"]))
        self.assertIsNone(self.seen(card))
        self.look(pull_request(labels=[QA["fail"]]))
        self.assertEqual(self.seen(card), "12 2026-12-25T12:00:00Z")


if __name__ == "__main__":
    unittest.main()
