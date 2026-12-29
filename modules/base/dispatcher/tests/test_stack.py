"""Cards on top of other cards: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_stack.py'"""

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from isolate import isolate

HERE = Path(__file__).resolve().parent
isolate()
os.environ["DISPATCHER_PROFILE"] = "default"
os.environ["DISPATCHER_MIN_FREE_MB"] = "0"
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True
import cards  # noqa: E402
import dispatcher  # noqa: E402

THROWAWAY = Path(os.environ["THROWAWAY"])
CALLS = THROWAWAY / "calls.log"
PRS = THROWAWAY / "prs.json"
REMOTE = THROWAWAY / "remote.git"
NO_EDIT = THROWAWAY / "no-edit"
REPO = Path(os.environ["HOME"]) / "repo"
OTHER = Path(os.environ["HOME"]) / "other"
LIST = Path(os.environ["XDG_DATA_HOME"]) / "beads/lists/repo"
# Pull requests that squash into the bare remote, like GitHub.
GH = f"""#!{sys.executable}
import json, subprocess, sys
from pathlib import Path
def git(*argv):
    return subprocess.run(["git", "-C", {str(REMOTE)!r}, *argv], check=True, text=True, capture_output=True).stdout.strip()
argv = sys.argv[1:]
with open({str(CALLS)!r}, "a") as log:
    log.write(" ".join(argv) + "\\n")
path = Path({str(PRS)!r})
prs = json.loads(path.read_text())
for pr in prs:
    if pr["state"] == "OPEN":
        pr["headRefOid"] = git("rev-parse", pr["branch"])
match argv[:2]:
    case ["pr", "list"]:
        print(json.dumps([pr for pr in prs if pr["branch"] == argv[argv.index("--head") + 1]]))
    case ["pr", "edit"]:
        if Path({str(NO_EDIT)!r}).exists():
            sys.exit("GitHub is down")
        next(pr for pr in prs if str(pr["number"]) == argv[2])["baseRefName"] = argv[argv.index("--base") + 1]
    case ["pr", "merge"]:
        pr = next(pr for pr in prs if pr["branch"] == argv[2])
        base, head = pr["baseRefName"], pr["headRefOid"]
        assert head == argv[argv.index("--match-head-commit") + 1]
        tree = git("merge-tree", "--write-tree", base, head)
        git("update-ref", f"refs/heads/{{base}}", git("commit-tree", tree, "-p", base, "-m", "squashed"))
        git("update-ref", f"refs/pull/{{pr['number']}}/head", head)
        pr["state"] = "MERGED"
    case ["api", _]:
        print(json.dumps({{"data": {{}}}}))
path.write_text(json.dumps(prs))
"""


class FakeWorkers:
    def __init__(self):
        self.jobs = {}
        self.prompts = {}

    def start(self, worker, prompt, role, strong, events):
        self.jobs[worker] = 1
        self.prompts[worker] = prompt

    def wake(self, worker, message, events):
        self.start(worker, message, False, False, events)
        return True

    def stop(self, worker):
        self.jobs.pop(worker, None)

    def stop_running(self):
        self.jobs.clear()

    def own_job(self, worker):
        return False


def bd(*argv, name="repo"):
    return dispatcher.bd(name, *argv).strip()


def show(issue, name="repo"):
    return dispatcher.bd_json(name, "show", issue)[0]


def field(issue, key):
    return (show(issue).get("metadata") or {}).get(key)


class Stack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stub = THROWAWAY / "bin/gh"
        stub.write_text(GH)
        stub.chmod(0o755)
        assert shutil.which("gh") == str(stub), "the real gh would run"
        dispatcher.sh("git", "init", "-q", "--bare", "-b", "main", str(REMOTE))
        cls.repo(REPO)
        dispatcher.git(REPO, "remote", "add", "origin", str(REMOTE))
        dispatcher.git(REPO, "push", "-q", "-u", "origin", "main")
        dispatcher.git(REPO, "remote", "set-head", "origin", "main")
        (LIST / "source").write_text("made-up/repo\n")
        (LIST / "settings.json").write_text(json.dumps({"ending": "merge"}))

    @staticmethod
    def repo(folder):
        dispatcher.sh("git", "init", "-q", "-b", "main", str(folder))
        dispatcher.git(folder, "commit", "-q", "--allow-empty", "-m", "start")
        dispatcher.sh("bd", "create", "first", "-s", "dropped", "--silent", cwd=folder)

    def setUp(self):
        for profile in dispatcher.PROFILES:
            (dispatcher.RUNTIME / profile).mkdir(parents=True, exist_ok=True)
        CALLS.write_text("")
        PRS.write_text("[]")
        self.workers = FakeWorkers()
        self.loop = dispatcher.Dispatcher(self.workers)
        self.loop.waiting.take()
        self.addCleanup(self.loop.waiting.free)
        self.first, _ = self.card("first")
        self.build(self.first, "first\n")

    # ------------------------------------------------ what the user and the agents do

    def card(self, title, *needs, finish="review", tasks=1):
        """A released card with its tasks; it depends on `needs`."""
        epic = bd("create", f"{title} {self.id().rsplit('.', 1)[-1]}", "-t", "epic", "-s", "open", "--silent")
        self.addCleanup(self.close, epic)
        bd("update", epic, "--set-metadata", f"go={finish}", "--set-metadata", f"finish={finish}")
        for need in needs:
            bd("dep", "add", epic, need)
        return epic, [bd("create", f"{title} task {n}", "--parent", epic, "--silent") for n in range(tasks)]

    def close(self, epic):
        for issue in (*dispatcher.bd_json("repo", "list", "--parent", epic, "--all", "--limit", "0"), show(epic)):
            bd("update", issue["id"], "-s", "closed", "--force", *dispatcher.metadata(issue, dict.fromkeys(dispatcher.meta(issue))))

    def commit(self, epic, text, name=None):
        folder = Path(field(epic, "worktree"))
        (folder / (name or f"{self.first}.txt")).write_text(text)
        dispatcher.git(folder, "add", ".")
        dispatcher.git(folder, "commit", "-q", "-m", text.strip())

    def build(self, epic, text, name=None):
        """Its worker commits, opens the pull request against the base of the card and ends."""
        self.round()
        self.commit(epic, text, name)
        branch, base = field(epic, "branch"), field(epic, "base")
        dispatcher.git(field(epic, "worktree"), "push", "-q", "origin", branch)
        prs = json.loads(PRS.read_text())
        if not any(pr["branch"] == branch for pr in prs):
            prs.append({"number": len(prs) + 1, "branch": branch, "baseRefName": base, "state": "OPEN", "isDraft": True, "author": {"login": dispatcher.OWNER}, "headRefOid": ""})
            PRS.write_text(json.dumps(prs))
        self.end(self.running(epic)[0], "done")

    def end(self, issue, word):
        self.loop.ended[field(issue, "worker")] = f"{word} {issue}"
        self.workers.jobs.pop(field(issue, "worker"))
        self.round()

    def review(self, epic):
        self.assertEqual(self.running(epic), [epic])
        self.end(epic, "pass")
        self.round()

    def to_review(self, epic):
        self.review(epic)
        self.assertEqual(show(epic)["status"], "in_review")

    def round(self):
        """Rounds of the dispatcher until it has nothing more to look at."""
        self.loop.poll_at = 0
        for _ in range(6):
            while not self.loop.events.empty():
                self.loop.events.get()
            self.loop.round()
            self.loop.finisher.submit(lambda: None).result()
            if self.loop.events.empty():
                return
        self.fail("the dispatcher does not come to rest")

    def dispatch(self, *argv):
        done = subprocess.run([sys.executable, HERE.parent / "dispatcher.py", *argv], stdin=subprocess.DEVNULL, text=True, capture_output=True)
        return done.stdout + done.stderr

    # ------------------------------------------------ what is seen

    def tasks(self, epic):
        return dispatcher.bd_json("repo", "list", "--parent", epic, "--all", "--limit", "0")

    def running(self, epic):
        return [i["id"] for i in (show(epic), *self.tasks(epic)) if dispatcher.meta(i).get("state") == "running"]

    def titled(self, epic, start):
        return [i["id"] for i in self.tasks(epic) if i["title"].startswith(start)]

    def shown(self, epic):
        return next(c for c in cards.board()["cards"] if c["id"] == epic)

    def text(self, ref="main", name=None):
        return dispatcher.git(REMOTE, "show", f"{ref}:{name or self.first + '.txt'}")

    def pull_request(self, epic):
        return next(pr for pr in json.loads(PRS.read_text()) if pr["branch"] == field(epic, "branch"))

    def merges(self):
        return [line.split()[2] for line in CALLS.read_text().splitlines() if line.startswith("pr merge")]

    def stacked(self, **options):
        """The second card, started on top of the first."""
        second, tasks = self.card("second", self.first, **options)
        self.to_review(self.first)
        self.round()
        self.assertEqual(field(second, "below"), self.first)
        return second, tasks

    def change_first(self, text):
        """Feedback on the first card is built and reviewed."""
        bd("create", "feedback", "--parent", self.first, "--silent")
        bd("update", self.first, "-s", "open")
        self.build(self.first, text)
        self.review(self.first)

    # ------------------------------------------------ start

    def test_it_starts_on_top_when_the_first_is_in_review(self):
        second, [task] = self.card("second", self.first)
        self.round()
        self.assertEqual(self.running(second), [])
        self.assertIn("waits for first", self.shown(second)["wait"])
        self.to_review(self.first)
        self.round()
        self.assertEqual(self.running(second), [task])
        branch = field(self.first, "branch")
        self.assertEqual(field(second, "base"), branch)
        self.assertTrue((Path(field(second, "worktree")) / f"{self.first}.txt").exists())
        self.assertIn(f"gh pr create --base {branch}", self.workers.prompts[field(task, "worker")])
        self.assertIsNone(self.shown(second)["wait"])

    def test_a_task_that_depends_on_the_first_card(self):
        second, [task] = self.card("second")
        bd("dep", "add", task, self.first)
        self.to_review(self.first)
        self.build(second, "second\n", "second.txt")
        self.assertEqual(show(task)["status"], "closed")
        self.assertEqual(self.pull_request(second)["baseRefName"], field(self.first, "branch"))
        self.to_review(second)

    def test_a_closed_task_of_a_card_that_is_not_merged(self):
        second, [task] = self.card("second")
        bd("dep", "add", task, self.tasks(self.first)[0]["id"])
        self.round()
        self.assertEqual(self.running(second), [])
        self.assertIn("waits for first", self.shown(second)["wait"])
        self.to_review(self.first)
        self.round()
        self.assertEqual(field(second, "base"), field(self.first, "branch"))

    def test_two_cards_that_are_not_on_each_other(self):
        other, _ = self.card("other")
        second, [task] = self.card("second", self.first, other)
        self.build(other, "other\n", "other.txt")
        self.to_review(other)
        self.to_review(self.first)
        self.round()
        self.assertEqual(self.running(second), [])
        self.dispatch("go", other, "--yes")
        self.round()
        self.assertEqual(show(other)["status"], "closed")
        self.assertEqual(self.running(second), [task])
        self.assertEqual(field(second, "below"), self.first)

    def test_a_third_card_goes_on_top_of_the_second(self):
        second, _ = self.stacked()
        self.build(second, "second\n", "second.txt")
        self.to_review(second)
        third, [task] = self.card("third", self.first, second)
        self.round()
        self.assertEqual((field(third, "below"), self.running(third)), (second, [task]))

    def look_later(self):
        """A round, and one more after the minute in which a card may stand still."""
        self.round()
        self.loop.still = {key: (facts, 0) for key, (facts, _) in self.loop.still.items()}
        self.round()

    def only_waits(self, card, name="repo"):
        """The card waits for the first one and the user has nothing to do for it."""
        self.look_later()
        found = dispatcher.bd_json(name, "list", "--parent", card, "--all", "--limit", "0")
        self.assertEqual([i["title"] for i in found if i["status"] == "mine" or "worker" in dispatcher.meta(i)], [])
        shown = self.shown(card)
        self.assertIn("waits for first", shown["wait"])
        self.assertIsNone(shown["red"])

    def test_a_card_waits_while_the_first_has_feedback(self):
        self.to_review(self.first)
        bd("update", self.first, "-s", "planning", "--set-metadata", "feedback=1")
        second, [task] = self.card("second", self.first)
        for status in ("planning", "planned"):
            with self.subTest(status):
                bd("update", self.first, "-s", status)
                self.only_waits(second)
        bd("update", self.first, "-s", "in_review", "--unset-metadata", "feedback")
        self.round()
        self.assertEqual(self.running(second), [task])
        self.assertEqual(field(second, "below"), self.first)

    def test_a_card_that_nothing_moves_becomes_a_question(self):
        self.to_review(self.first)
        bd("update", self.first, "-s", "planned", "--set-metadata", "feedback=1")
        stuck, [task] = self.card("stuck")
        bd("update", task, "-s", "planned")
        behind, _ = self.card("behind", bd("create", "later", "--parent", self.first, "-s", "todo", "--silent"))
        self.look_later()
        for card in (stuck, behind):
            self.assertEqual(len(self.titled(card, "Nothing moves")), 1)
            self.assertIsNotNone(self.shown(card)["red"])

    def test_a_card_in_another_repo_starts_when_the_first_is_closed(self):
        self.repo(OTHER)
        self.addCleanup(shutil.rmtree, LIST.parent / "other")
        other = bd("create", "other repo", "-t", "epic", "-s", "open", "--silent", name="other")
        task = bd("create", "other task", "--parent", other, "--silent", name="other")
        bd("update", other, "--set-metadata", "go=review", name="other")
        bd("dep", "add", other, self.first, name="other")
        self.to_review(self.first)
        self.only_waits(other, "other")
        for status in ("planning", "planned"):
            with self.subTest(status):
                bd("update", self.first, "-s", status, "--set-metadata", "feedback=1")
                self.only_waits(other, "other")
        bd("update", self.first, "-s", "in_review", "--unset-metadata", "feedback")
        self.only_waits(other, "other")
        self.dispatch("go", self.first, "--yes")
        self.round()
        self.assertEqual(show(self.first)["status"], "closed")
        self.assertEqual(dispatcher.meta(show(task, "other"))["state"], "running")
        self.assertNotIn("below", dispatcher.meta(show(other, "other")))

    # ------------------------------------------------ update

    def test_an_update_comes_before_the_other_tasks_and_once(self):
        second, [one, two] = self.stacked(tasks=2)
        self.change_first("first, changed\n")
        self.assertEqual(self.titled(second, "Update to"), [])  # its worker is in the middle of a task
        busy, left = (one, two) if self.running(second) == [one] else (two, one)
        self.end(busy, "done")
        [update] = self.titled(second, "Update to the new version of first")
        self.assertEqual(self.running(second), [update])
        dispatcher.git(field(second, "worktree"), "merge", "-q", field(self.first, "branch"))
        self.end(update, "done")
        self.round()
        self.assertEqual(self.running(second), [left])
        self.assertEqual(len(self.titled(second, "Update to")), 1)
        self.assertEqual(field(second, "below_at"), dispatcher.git(REPO, "rev-parse", field(self.first, "branch")))

    def test_an_update_of_a_card_in_review_comes_back_to_the_user(self):
        second, _ = self.stacked()
        self.build(second, "second\n", "second.txt")
        self.to_review(second)
        self.change_first("first, changed\n")
        self.round()
        [update] = self.titled(second, "Update to the new version of first")
        self.assertEqual(self.running(second), [update])
        dispatcher.git(field(second, "worktree"), "merge", "-q", field(self.first, "branch"))
        self.end(update, "done")
        self.to_review(second)
        self.round()
        self.assertEqual(show(second)["status"], "in_review")

    # ------------------------------------------------ fixes the user has not looked at

    def local_fix(self):
        """The first card is back in review with a fix that only its worktree has."""
        bd("update", self.first, "--set-metadata", "unpushed=look")
        self.commit(self.first, "first, fixed\n")
        bd("update", self.first, "--set-metadata", f"reviewed={self.head()}")

    def head(self):
        return dispatcher.git(REPO, "rev-parse", field(self.first, "branch"))

    def approve_fix(self):
        self.dispatch("go", self.first, "--yes", self.shown(self.first)["go"])
        self.round()
        self.assertEqual((show(self.first)["status"], field(self.first, "unpushed")), ("in_review", None))
        self.assertEqual(self.text(field(self.first, "branch")), "first, fixed")

    def test_local_fixes_do_not_reach_a_second_card_in_review(self):
        second, _ = self.stacked()
        self.build(second, "second\n", "second.txt")
        self.to_review(second)
        self.local_fix()
        self.round()
        self.assertEqual((self.titled(second, "Update to"), show(second)["status"]), ([], "in_review"))
        self.approve_fix()
        [update] = self.titled(second, "Update to the new version of first")
        self.assertEqual(self.running(second), [update])

    def test_an_update_brings_only_the_commit_it_was_made_for(self):
        second, _ = self.stacked()
        self.build(second, "second\n", "second.txt")
        self.to_review(second)
        self.change_first("first, changed\n")
        self.round()
        pushed = self.head()
        [update] = self.titled(second, "Update to the new version of first")
        self.local_fix()
        self.assertIn(f"git merge {pushed}", show(update)["description"])
        dispatcher.git(field(second, "worktree"), "merge", "-q", pushed)
        self.end(update, "done")
        self.to_review(second)
        self.round()
        self.assertEqual(self.titled(second, "Update to"), [update])

    def test_a_second_card_does_not_start_from_local_fixes(self):
        self.to_review(self.first)
        self.local_fix()
        second, [task] = self.card("second", self.first)
        self.round()
        self.loop.still = {key: (facts, 0) for key, (facts, _) in self.loop.still.items()}
        self.round()
        self.assertEqual((self.running(second), field(second, "branch"), self.titled(second, "Nothing moves")), ([], None, []))
        shown = self.shown(second)
        self.assertIn("waits for first", shown["wait"])
        self.assertIsNone(shown["red"])
        self.approve_fix()
        self.assertEqual(self.running(second), [task])
        self.assertEqual(field(second, "below_at"), self.head())

    # ------------------------------------------------ merge order

    def test_the_second_is_merged_after_the_first(self):
        second, _ = self.stacked()
        self.build(second, "first, changed by the second\n")
        self.to_review(second)
        self.assertIn(f"as soon as {self.first}", self.shown(second)["go"])
        self.assertIn(f"merged after {self.first}", self.dispatch("go", second, "--yes", self.shown(second)["go"]))
        self.round()
        self.assertEqual((self.merges(), show(second)["status"]), ([], "open"))
        self.assertIn("waits for first", self.shown(second)["wait"])
        self.dispatch("go", self.first, "--yes")
        branches = [field(self.first, "branch"), field(second, "branch")]
        self.round()
        self.assertEqual(self.merges(), branches)
        self.assertEqual([show(card)["status"] for card in (self.first, second)], ["closed", "closed"])
        self.assertEqual(self.pull_request(second)["baseRefName"], "main")
        self.assertEqual(self.text(), "first, changed by the second")
        self.assertEqual((field(second, "base"), field(second, "below")), ("main", None))

    def test_one_that_merges_by_itself_waits_for_the_first(self):
        second, _ = self.stacked(finish="merge")
        self.build(second, "second\n", "second.txt")
        self.review(second)
        self.assertEqual((self.merges(), show(second)["status"]), ([], "open"))
        self.assertEqual(self.titled(second, "Nothing moves"), [])

    def test_one_in_review_moves_to_main(self):
        second, _ = self.stacked()
        self.build(second, "second\n", "second.txt")
        self.to_review(second)
        self.dispatch("go", self.first, "--yes")
        self.round()
        self.assertEqual((show(second)["status"], field(second, "base")), ("in_review", "main"))
        self.assertEqual(self.pull_request(second)["baseRefName"], "main")
        changed = dispatcher.git(REMOTE, "diff", "--name-only", f"main...{field(second, 'branch')}")
        self.assertEqual(changed, "second.txt")

    def test_a_conflict_after_the_merge_becomes_a_task(self):
        second, _ = self.stacked()
        self.build(second, "changed by the second\n")
        self.to_review(second)
        self.commit(self.first, "changed late\n")
        dispatcher.git(field(self.first, "worktree"), "push", "-q", "origin", field(self.first, "branch"))
        self.dispatch("go", self.first, "--yes")
        self.round()
        [task] = self.titled(second, "Update the branch to main")
        self.assertEqual(self.running(second), [task])
        self.assertEqual((field(second, "base"), field(second, "below")), ("main", None))

    def test_one_closed_without_a_merge_loses_nothing(self):
        second, _ = self.stacked()
        self.build(second, "second\n", "second.txt")
        self.to_review(second)
        bd("update", self.first, "-s", "closed", "--force")
        self.round()
        self.assertEqual(len(self.titled(second, "Update the branch to main")), 1)
        self.assertTrue((Path(field(second, "worktree")) / f"{self.first}.txt").exists())

    def test_a_move_to_main_that_fails_asks_the_user(self):
        second, _ = self.stacked()
        self.build(second, "second\n", "second.txt")
        self.to_review(second)
        NO_EDIT.touch()
        self.addCleanup(NO_EDIT.unlink, missing_ok=True)
        self.dispatch("go", self.first, "--yes")
        for _ in range(4):
            self.round()
            self.loop.failed = {key: (tries, 0) for key, (tries, _) in self.loop.failed.items()}
        [question] = self.titled(second, "Could not follow first")
        self.assertIn("Could not follow", self.shown(second)["red"])
        NO_EDIT.unlink()
        self.dispatch("answer", question, "again")
        self.round()
        self.assertEqual((field(second, "base"), field(second, "below")), ("main", None))

    # ------------------------------------------------ the first is dropped or deferred

    def test_the_first_is_dropped(self):
        second, _ = self.stacked(tasks=2)
        busy = self.running(second)[0]
        self.dispatch("move", self.first, "dropped")
        self.end(busy, "done")
        self.round()
        self.assertEqual(self.running(second), [])
        self.assertIn("Waits for what was dropped: first", self.shown(second)["red"])
        self.assertEqual(self.titled(second, "Nothing moves"), [])
        bd("dep", "remove", second, self.first)
        self.round()
        [task] = self.titled(second, "Take the work of first")
        self.assertEqual(self.running(second), [task])
        self.assertEqual((field(second, "base"), field(second, "below")), ("main", None))
        self.assertIsNone(self.shown(second)["red"])

    def test_the_first_is_dropped_while_the_second_is_in_review(self):
        second, _ = self.stacked()
        self.build(second, "second\n", "second.txt")
        self.to_review(second)
        bd("update", second, "--set-metadata", "review=coworker review")
        self.dispatch("move", self.first, "dropped")
        self.assertIn("Waits for what was dropped: first", self.shown(second)["red"])

    def without_the_first(self):
        """The second card has a fix the user has not looked at, and the work of the first was taken out of it."""
        second, _ = self.stacked()
        self.build(second, "second\n", "second.txt")
        self.to_review(second)
        bd("update", second, "--set-metadata", "unpushed=look")
        self.commit(second, "second, fixed\n", "second.txt")
        self.dispatch("move", self.first, "dropped")
        bd("dep", "remove", second, self.first)
        had, pushed = field(second, "below_at"), self.on_github(second)
        self.round()
        [task] = self.titled(second, "Take the work of first")
        self.assertIn("Do not push", show(task)["description"])
        self.assertNotIn("force", show(task)["description"])
        dispatcher.git(field(second, "worktree"), "rebase", "-q", "--onto", "origin/main", had)
        self.end(task, "done")
        self.to_review(second)
        self.assertEqual((self.on_github(second), field(second, "unpushed")), (pushed, "look"))
        return second

    def on_github(self, epic):
        return dispatcher.git(REMOTE, "rev-parse", field(epic, "branch"))

    def somebody_pushes(self, epic, text, name):
        """A coworker commits on top of what GitHub has."""
        clone = THROWAWAY / "coworker"
        self.addCleanup(shutil.rmtree, clone, ignore_errors=True)
        dispatcher.sh("git", "clone", "-q", "-b", field(epic, "branch"), str(REMOTE), str(clone))
        (clone / name).write_text(text)
        dispatcher.git(clone, "add", ".")
        dispatcher.git(clone, "commit", "-q", "-m", "by a coworker")
        dispatcher.git(clone, "push", "-q", "origin", field(epic, "branch"))
        return dispatcher.git(clone, "rev-parse", "HEAD")

    def go(self, epic):
        self.dispatch("go", epic, "--yes", self.shown(epic)["go"])
        self.round()

    def assert_only_its_own(self, second, *subjects):
        """GitHub has these commits of the second card and nothing of the first."""
        branch = field(second, "branch")
        self.assertEqual((show(second)["status"], field(second, "unpushed"), field(second, "replaced")), ("in_review", None, None))
        self.assertEqual(dispatcher.git(REMOTE, "log", "--reverse", "--format=%s", f"main..{branch}").splitlines(), list(subjects))
        self.assertNotIn(f"{self.first}.txt", dispatcher.git(REMOTE, "ls-tree", "--name-only", branch).splitlines())
        self.assertEqual(self.on_github(second), dispatcher.git(field(second, "worktree"), "rev-parse", "HEAD"))

    def test_approved_fixes_do_not_bring_the_first_back(self):
        second = self.without_the_first()
        self.go(second)
        self.assert_only_its_own(second, "second", "second, fixed")
        self.assertEqual(self.titled(second, "Bring in"), [])

    def test_a_commit_of_somebody_else_is_kept_without_the_first(self):
        second = self.without_the_first()
        self.somebody_pushes(second, "theirs\n", "theirs.txt")
        self.go(second)
        self.assert_only_its_own(second, "second", "second, fixed", "by a coworker")
        self.assertEqual(self.text(field(second, "branch"), "theirs.txt"), "theirs")
        self.assertEqual(self.titled(second, "Bring in"), [])

    def test_a_conflict_with_somebody_else_does_not_bring_the_first_back(self):
        second = self.without_the_first()
        theirs = self.somebody_pushes(second, "second, theirs\n", "second.txt")
        self.go(second)
        [task] = self.titled(second, "Bring in what is new")
        about = show(task)["description"]
        self.assertIn(theirs, about)
        self.assertIn("Do not merge origin/", about)
        self.assertEqual((self.on_github(second), field(second, "unpushed")), (theirs, "look"))
        self.commit(second, "second, fixed and theirs\n", "second.txt")
        self.end(task, "done")
        self.to_review(second)
        self.assertEqual(self.on_github(second), theirs)
        self.go(second)
        self.assert_only_its_own(second, "second", "second, fixed", "second, fixed and theirs")
        self.assertEqual(self.titled(second, "Bring in"), [task])

    def test_the_first_is_deferred(self):
        second, [one, two] = self.stacked(tasks=2)
        busy, left = (one, two) if self.running(second) == [one] else (two, one)
        self.dispatch("move", self.first, "deferred")
        self.end(busy, "done")
        self.loop.still = {key: (facts, 0) for key, (facts, _) in self.loop.still.items()}
        self.round()
        self.assertEqual(self.running(second), [])
        self.assertEqual(self.titled(second, "Nothing moves"), [])
        shown = self.shown(second)
        self.assertIsNone(shown["red"])
        self.assertIn("waits for first", shown["wait"])
        self.dispatch("undo", self.first)
        self.round()
        self.assertEqual(self.running(second), [left])

    def test_the_first_is_deferred_or_dropped_before_the_second_started(self):
        second, _ = self.card("second", self.first)
        self.dispatch("move", self.first, "deferred")
        self.round()
        self.assertEqual((self.running(second), self.shown(second)["red"]), ([], None))
        self.dispatch("move", self.first, "dropped")
        self.round()
        self.assertEqual(self.running(second), [])
        self.assertIn("Waits for what was dropped: first", self.shown(second)["red"])


if __name__ == "__main__":
    unittest.main()
