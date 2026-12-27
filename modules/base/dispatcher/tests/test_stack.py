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

    def start(self, worker, prompt, review, strong, events):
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
        dispatcher.sh("bd", "create", "first", "-s", "todo", "--silent", cwd=folder)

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

    def test_a_card_in_another_repo_starts_when_the_first_is_closed(self):
        self.repo(OTHER)
        self.addCleanup(shutil.rmtree, LIST.parent / "other")
        other = bd("create", "other repo", "-t", "epic", "-s", "open", "--silent", name="other")
        task = bd("create", "other task", "--parent", other, "--silent", name="other")
        bd("update", other, "--set-metadata", "go=review", name="other")
        bd("dep", "add", other, self.first, name="other")
        self.to_review(self.first)
        self.round()
        self.assertNotIn("worker", dispatcher.meta(show(task, "other")))
        self.assertIn("waits for first", self.shown(other)["wait"])
        self.dispatch("go", self.first, "--yes")
        self.round()
        self.assertEqual(show(self.first)["status"], "closed")
        self.assertEqual(dispatcher.meta(show(task, "other"))["state"], "running")
        self.assertNotIn("below", dispatcher.meta(show(other, "other")))

    # ------------------------------------------------ a card that has started

    def begun(self, *texts, **options):
        """A card with a branch and a pull request, one task done and one left that does not run yet."""
        second, [one, two] = self.card("second", tasks=2, **options)
        bd("dep", "add", two, one)
        bd("dep", "add", two, self.first)
        self.build(second, *(texts or ("begun\n", "begun.txt")))
        self.assertEqual((show(one)["status"], self.running(second), field(second, "base")), ("closed", [], "main"))
        self.assertIn("waits for first", self.shown(second)["wait"])
        return second, two

    def head(self, epic):
        return dispatcher.git(REPO, "rev-parse", field(epic, "branch"))

    def test_a_started_card_takes_in_the_first(self):
        second, two = self.begun()
        self.to_review(self.first)
        self.round()
        branch = field(self.first, "branch")
        self.assertEqual(self.running(second), [two])
        self.assertEqual((field(second, "below"), field(second, "base"), field(second, "below_at")), (self.first, branch, self.head(self.first)))
        self.assertTrue((Path(field(second, "worktree")) / f"{self.first}.txt").exists())
        self.assertEqual(self.pull_request(second)["baseRefName"], branch)
        self.assertEqual(dispatcher.git(REMOTE, "rev-parse", field(second, "branch")), self.head(second))
        self.assertIn(f"gh pr create --base {branch}", self.workers.prompts[field(two, "worker")])
        self.assertIsNone(self.shown(second)["wait"])
        self.assertEqual(self.titled(second, "Update to"), [])

    def test_a_started_card_is_merged_after_the_first(self):
        second, two = self.begun("merged\n", "merged.txt", finish="merge")
        self.to_review(self.first)
        self.round()
        self.end(two, "done")
        self.review(second)
        self.assertEqual((self.merges(), show(second)["status"]), ([], "open"))
        branches = [field(self.first, "branch"), field(second, "branch")]
        self.dispatch("go", self.first, "--yes")
        self.round()
        self.assertEqual(self.merges(), branches)
        self.assertEqual((show(second)["status"], self.text(name="merged.txt")), ("closed", "merged"))

    def on_main(self, **files):
        """Someone else's commit on main; None deletes the file."""
        dispatcher.git(REPO, "pull", "-q", "--ff-only")
        for name, text in files.items():
            path = REPO / f"{name}.txt"
            path.unlink() if text is None else path.write_text(text)
            dispatcher.git(REPO, "add", path.name)
        dispatcher.git(REPO, "commit", "-q", "-m", "work of someone else")
        dispatcher.git(REPO, "push", "-q", "origin", "main")

    def test_what_main_took_back_stays_gone(self):
        self.on_main(line="old\n")
        self.first, _ = self.card("first")
        self.build(self.first, "first\n")
        self.on_main(gone="gone\n", line="new\n")
        second, two = self.begun("second\n", "kept.txt", finish="merge")
        self.assertTrue((Path(field(second, "worktree")) / "gone.txt").exists())
        self.to_review(self.first)
        self.round()
        self.end(two, "done")
        self.review(second)
        self.on_main(gone=None, line="old\n")
        self.dispatch("go", self.first, "--yes")
        self.round()
        self.assertEqual((show(self.first)["status"], show(second)["status"]), ("closed", "closed"))
        self.assertEqual(self.titled(second, "Update"), [])
        self.assertEqual((self.text(name="line.txt"), self.text(name="kept.txt")), ("old", "second"))
        self.assertNotIn("gone.txt", dispatcher.git(REMOTE, "ls-tree", "--name-only", "main").split())

    def test_a_dependency_removed_after_a_newer_main_names_only_its_own_work(self):
        self.on_main(newer="newer\n")
        second, two = self.begun("second\n", "own.txt")
        self.to_review(self.first)
        self.round()
        self.end(two, "done")
        self.to_review(second)
        for issue in (second, two):
            bd("dep", "remove", issue, self.first)
        self.round()
        [task] = self.titled(second, "Take the work of first")
        command = show(task)["description"].partition("git rev-list ")[2].partition(" prints")[0]
        own = dispatcher.git(field(second, "worktree"), "rev-list", *command.split()).split()
        self.assertEqual([dispatcher.git(REPO, "log", "-1", "--format=%s", commit) for commit in own], ["second"])

    def test_a_conflict_with_a_newer_main_becomes_a_task(self):
        self.on_main(both="start\n")
        second, two = self.begun("changed by the second\n", "both.txt", finish="merge")
        self.to_review(self.first)
        self.round()
        self.end(two, "done")
        self.review(second)
        self.on_main(both="changed by main\n")
        self.dispatch("go", self.first, "--yes")
        self.round()
        [task] = self.titled(second, "Update the branch to main")
        self.assertEqual((self.running(second), self.text(name="both.txt")), ([task], "changed by main"))

    def test_a_first_card_that_does_not_fit_the_newer_main_becomes_a_task(self):
        self.on_main(**{self.first: "changed by main\n"})
        second, _ = self.begun()
        self.to_review(self.first)
        self.round()
        [update] = self.titled(second, "Update to the new version of first")
        folder = field(second, "worktree")
        dispatcher.git(folder, "merge", "-q", "-X", "ours", field(self.first, "branch"))
        self.end(update, "done")
        self.end(self.running(second)[0], "done")
        self.to_review(second)
        self.commit(self.first, "changed by main\n")
        dispatcher.git(field(self.first, "worktree"), "push", "-q", "origin", field(self.first, "branch"))
        self.dispatch("go", self.first, "--yes")
        self.round()
        self.assertEqual(show(self.first)["status"], "closed")
        self.assertEqual(len(self.titled(second, "Update the branch to main")), 1)

    def test_a_started_card_without_a_pull_request(self):
        second, two = self.begun()
        PRS.write_text(json.dumps([pr for pr in json.loads(PRS.read_text()) if pr["branch"] != field(second, "branch")]))
        self.to_review(self.first)
        self.round()
        self.assertEqual((self.running(second), field(second, "below")), ([two], self.first))

    def test_a_conflict_with_the_first_becomes_a_task(self):
        second, two = self.begun("changed by the second\n", None)
        self.to_review(self.first)
        self.round()
        [update] = self.titled(second, "Update to the new version of first")
        self.assertEqual(self.running(second), [update])
        self.assertEqual((field(second, "below"), field(second, "base")), (self.first, field(self.first, "branch")))
        folder = field(second, "worktree")
        self.assertEqual(dispatcher.git(folder, "status", "--porcelain"), "")
        dispatcher.git(folder, "merge", "-q", "-X", "ours", field(self.first, "branch"))
        self.end(update, "done")
        self.round()
        self.assertEqual(self.running(second), [two])
        self.assertEqual(field(second, "below_at"), self.head(self.first))
        self.assertEqual(len(self.titled(second, "Update to")), 1)

    def half_taken_in(self, **options):
        """A started card that has the first in its branch, while its pull request could not be changed."""
        second, two = self.begun("own\n", f"{self.first}-own.txt", **options)
        NO_EDIT.touch()
        self.addCleanup(NO_EDIT.unlink, missing_ok=True)
        self.to_review(self.first)
        self.round()
        self.assertTrue((Path(field(second, "worktree")) / f"{self.first}.txt").exists())
        self.assertEqual((self.running(second), field(second, "base"), self.pull_request(second)["baseRefName"]), ([], "main", "main"))
        return second, two

    def retry(self):
        self.loop.failed = {key: (tries, 0) for key, (tries, _) in self.loop.failed.items()}
        self.round()

    def taken_out(self, second, two):
        """The work of the first is taken out before the other task, and main never gets it."""
        [task] = self.titled(second, "Take the work of first")
        self.assertEqual((self.running(second), field(second, "base"), field(second, "below")), ([task], "main", None))
        command = show(task)["description"].partition("git rev-list ")[2].partition(" prints")[0]
        folder = field(second, "worktree")
        own = dispatcher.git(folder, "rev-list", *command.split()).split()
        self.assertEqual([dispatcher.git(folder, "log", "-1", "--format=%s", commit) for commit in own], ["own"])
        dispatcher.git(folder, "reset", "-q", "--hard", "origin/main")
        dispatcher.git(folder, "cherry-pick", *own)
        dispatcher.git(folder, "push", "-q", "--force", "origin", field(second, "branch"))
        self.end(task, "done")
        self.assertEqual(self.running(second), [two])
        self.end(two, "done")
        self.review(second)
        self.assertEqual((show(second)["status"], self.text(name=f"{self.first}-own.txt")), ("closed", "own"))
        self.assertNotIn(f"{self.first}.txt", dispatcher.git(REMOTE, "ls-tree", "--name-only", "main").splitlines())

    def test_the_first_is_dropped_after_it_was_half_taken_in(self):
        second, two = self.half_taken_in(finish="merge")
        self.dispatch("move", self.first, "dropped")
        bd("dep", "remove", two, self.first)
        NO_EDIT.unlink()
        self.retry()
        self.taken_out(second, two)

    def test_the_answer_to_a_first_that_was_half_taken_in_is_to_not_depend_on_it(self):
        second, two = self.half_taken_in(finish="merge")
        for _ in range(3):
            self.retry()
        [question] = self.titled(second, "Could not follow first")
        bd("dep", "remove", two, self.first)
        NO_EDIT.unlink()
        self.dispatch("answer", question, "it does not need it")
        self.retry()
        self.taken_out(second, two)

    def test_a_first_that_was_half_taken_in_is_tried_again(self):
        second, two = self.half_taken_in()
        self.retry()
        self.assertEqual(self.running(second), [])
        NO_EDIT.unlink()
        self.retry()
        branch = field(self.first, "branch")
        self.assertEqual((field(second, "below"), field(second, "base"), field(second, "below_at")), (self.first, branch, self.head(self.first)))
        self.assertEqual((self.pull_request(second)["baseRefName"], self.running(second)), (branch, [two]))

    def test_a_parked_worker_goes_on_on_top_of_two_cards(self):
        third, [task] = self.card("third")
        self.round()
        self.commit(third, "third\n", "third.txt")
        second, _ = self.stacked()
        self.build(second, "begun\n", "begun.txt")
        bd("dep", "add", task, self.first)
        bd("dep", "add", task, second)
        self.end(task, "blocked")
        self.assertIsNone(field(third, "below"))  # its worker keeps the worktree
        bd("update", task, "--set-metadata", "state=parked")
        self.round()
        self.assertEqual((self.running(third), field(third, "below")), ([], None))  # the first alone does not help it
        self.to_review(second)
        self.round()
        self.assertEqual((field(third, "below"), self.running(third)), (second, [task]))
        self.assertIn(f"gh pr create --base {field(second, 'branch')}", self.workers.prompts[field(task, "worker")])
        for card in (self.first, second):
            self.assertTrue(dispatcher.has_commit(field(third, "worktree"), "HEAD", self.head(card)))

    def test_the_first_is_taken_in_between_the_turns_of_the_workers(self):
        second, tasks = self.card("second", tasks=2)
        self.round()
        [busy] = self.running(second)
        [left] = set(tasks) - {busy}
        bd("dep", "add", left, self.first)
        before = self.head(second)
        self.to_review(self.first)
        self.round()
        self.assertEqual((self.running(second), field(second, "below"), self.head(second)), ([busy], None, before))
        self.end(busy, "done")
        self.round()
        self.assertEqual((self.running(second), field(second, "below")), ([left], self.first))

    def test_one_on_top_of_the_first_waits_until_another_can_be_taken_in(self):
        second, tasks = self.stacked(tasks=2)
        [busy] = self.running(second)
        [left] = set(tasks) - {busy}
        other, _ = self.card("other")
        self.build(other, "other one\n", "other-one.txt")
        self.to_review(other)
        bd("dep", "add", left, other)
        self.end(busy, "done")
        self.round()
        self.assertEqual((self.running(second), field(second, "below")), ([], self.first))
        self.assertIn("waits for other", self.shown(second)["wait"])
        self.dispatch("go", other, "--yes")
        self.round()
        self.assertEqual((show(other)["status"], self.running(second)), ("closed", [left]))

    def test_a_started_card_needs_a_closed_task_of_the_first(self):
        second, tasks = self.card("second", tasks=2)
        self.round()
        [busy] = self.running(second)
        [left] = set(tasks) - {busy}
        self.to_review(self.first)
        bd("dep", "add", left, self.tasks(self.first)[0]["id"])
        self.end(busy, "done")
        self.round()
        self.assertEqual((self.running(second), field(second, "below")), ([left], self.first))

    def test_the_first_needs_closed_tasks_of_cards_built_on_it(self):
        second, [on_first] = self.stacked()
        self.build(second, "second\n", "second.txt")
        self.to_review(second)
        third, [on_second] = self.card("third", second)
        self.build(third, "third\n", "third.txt")
        self.to_review(third)
        self.assertEqual((field(second, "below"), field(third, "below")), (self.first, second))
        for need in (on_first, on_second):
            with self.subTest(need=show(need)["title"]):
                new = bd("create", "new", "--parent", self.first, "--silent")
                bd("dep", "add", new, need)
                bd("update", self.first, "-s", "open")
                self.round()
                self.assertEqual((self.running(self.first), field(self.first, "below")), ([new], None))
                self.assertIsNone(self.shown(self.first)["wait"])
                self.build(self.first, f"{new}\n")
                self.to_review(self.first)

    def test_the_first_is_deferred_or_dropped_after_it_was_taken_in(self):
        second, two = self.begun()
        self.to_review(self.first)
        self.round()
        last = bd("create", "last", "--parent", second, "--silent")
        self.dispatch("move", self.first, "deferred")
        self.end(two, "done")
        self.round()
        self.assertEqual((self.running(second), self.shown(second)["red"]), ([], None))
        self.dispatch("undo", self.first)
        self.round()
        self.assertEqual(self.running(second), [last])
        self.dispatch("move", self.first, "dropped")
        self.assertIn("Waits for what was dropped: first", self.shown(second)["red"])

    def test_a_started_card_in_another_list_waits_for_the_merge(self):
        self.repo(OTHER)
        self.addCleanup(shutil.rmtree, OTHER)
        self.addCleanup(shutil.rmtree, LIST.parent / "other")
        other = bd("create", "other repo", "-t", "epic", "-s", "open", "--silent", name="other")
        one, two = (bd("create", f"other task {n}", "--parent", other, "--silent", name="other") for n in range(2))
        bd("update", other, "--set-metadata", "go=review", name="other")
        bd("dep", "add", two, one, name="other")
        bd("dep", "add", two, self.first, name="other")
        self.round()
        worker = dispatcher.meta(show(one, "other"))["worker"]
        self.loop.ended[worker] = f"done {one}"
        self.workers.jobs.pop(worker)
        self.to_review(self.first)
        self.round()
        self.assertEqual(show(one, "other")["status"], "closed")
        self.assertNotIn("worker", dispatcher.meta(show(two, "other")))
        self.assertNotIn("below", dispatcher.meta(show(other, "other")))
        self.assertIn("waits for first", self.shown(other)["wait"])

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
