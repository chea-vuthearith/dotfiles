"""Cards on top of other cards: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_stack.py'"""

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
STACKS = THROWAWAY / "stacks.json"
NO_STACKS = THROWAWAY / "no-stacks"  # a repo where GitHub has none
NO_LINK = THROWAWAY / "no-link"
NO_RETARGET = THROWAWAY / "no-retarget"
STACK_SH = HERE.parents[1] / "ai/omp/tools/stack.sh"
# Pull requests that squash into the bare remote, and stacks of them, like GitHub.
GH = f"""#!{sys.executable}
import json, subprocess, sys
from pathlib import Path
def git(*argv):
    return subprocess.run(["git", "-C", {str(REMOTE)!r}, *argv], check=True, text=True, capture_output=True).stdout.strip()
argv = sys.argv[1:]
with open({str(CALLS)!r}, "a") as log:
    log.write(" ".join(argv) + "\\n")
path, stacks_path = Path({str(PRS)!r}), Path({str(STACKS)!r})
prs, stacks = json.loads(path.read_text()), json.loads(stacks_path.read_text())
for pr in prs:
    if pr["state"] == "OPEN":
        pr["headRefOid"] = git("rev-parse", pr["branch"])
by_number = {{pr["number"]: pr for pr in prs}}
def flag(name):
    return (Path({str(THROWAWAY)!r}) / name).exists()
def save():
    path.write_text(json.dumps(prs))
    stacks_path.write_text(json.dumps(stacks))
def fail(text, answer=None):
    if answer:
        print(json.dumps(answer))
    sys.exit(text)
def stack_of(number):
    return next((stack for stack in stacks if number in stack["prs"]), None)
def squash(pr):
    base, head = pr["baseRefName"], pr["headRefOid"]
    tree = git("merge-tree", "--write-tree", base, head)
    git("update-ref", f"refs/heads/{{base}}", git("commit-tree", tree, "-p", base, "-m", "squashed"))
    git("update-ref", f"refs/pull/{{pr['number']}}/head", head)
    pr["state"] = "MERGED"
def merge_stack(stack, number):
    line = [by_number[n] for n in stack["prs"]]
    at = stack["prs"].index(number) + 1
    for pr in line[:at]:
        if pr["state"] == "CLOSED":
            fail("closed", {{"status": "failed", "details": {{"message": "a pull request is closed"}}}})
        if pr["state"] == "OPEN":
            pr["baseRefName"] = "main"
            squash(pr)
    under, onto = line[at - 1]["headRefOid"], "main"
    for pr in line[at:]:  # the ones above are rebased, which rewrites their branches
        try:
            tree = git("merge-tree", "--write-tree", f"--merge-base={{git('merge-base', under, pr['branch'])}}", onto, pr["branch"])
        except subprocess.CalledProcessError:
            break
        under = pr["headRefOid"]
        git("update-ref", f"refs/heads/{{pr['branch']}}", git("commit-tree", tree, "-p", onto, "-m", "rebased"))
        onto = pr["branch"]
    if line[at:] and not flag("no-retarget"):
        line[at]["baseRefName"] = "main"
match argv:
    case ["pr", "list", *_]:
        print(json.dumps([pr for pr in prs if pr["branch"] == argv[argv.index("--head") + 1]]))
    case ["pr", "view", number, "--json", "baseRefName,headRefName", *_]:
        print(by_number[int(number)]["baseRefName"], by_number[int(number)]["branch"])
    case ["repo", "view", *_]:
        print("main")
    case ["pr", "edit", number, *_]:
        if flag("no-edit"):
            fail("GitHub is down")
        if stack_of(int(number)):
            fail("the base of a pull request in a stack cannot be changed")
        by_number[int(number)]["baseRefName"] = argv[argv.index("--base") + 1]
    case ["pr", "close" | "reopen", number, *_]:
        by_number[int(number)]["state"] = "CLOSED" if argv[1] == "close" else "OPEN"
    case ["pr", "merge", branch, *_]:
        pr = next(pr for pr in prs if pr["branch"] == branch)
        if stack_of(pr["number"]):
            fail("This pull request is part of a stack and must be merged using the asynchronous merge REST API")
        assert pr["headRefOid"] == argv[argv.index("--match-head-commit") + 1]
        squash(pr)
    case ["stack", "link", *numbers]:
        if flag("no-link"):
            fail("GitHub is down")
        numbers = [int(number) for number in numbers]
        there = next((stack for stack in stacks if stack["number"] == numbers[0]), None)
        if there:
            numbers = [number for number in numbers[1:] if number not in there["prs"]]
        assert all(by_number[number]["state"] == "OPEN" and not stack_of(number) for number in numbers), "not eligible"
        if there:
            there["prs"] += numbers
        else:
            stacks.append({{"number": 1000 + len(prs) + sum(map(len, (s["prs"] for s in stacks))), "prs": numbers}})
    case ["stack", "unstack", number]:
        stack = next(stack for stack in stacks if stack["number"] == int(number))
        stack["prs"] = [n for n in stack["prs"] if by_number[n]["state"] == "MERGED"]
        stacks = [stack for stack in stacks if stack["prs"]]
    case ["api", where] if "/stacks?pull_request=" in where:
        if flag("no-stacks"):
            fail("gh: Not Found (HTTP 404)", {{"message": "Not Found", "status": "404"}})
        stack = stack_of(int(where.partition("=")[2]))
        print(json.dumps([{{"number": stack["number"], "base": {{"ref": "main"}}, "open": True, "pull_requests": [
            {{"number": n, "state": "open" if by_number[n]["state"] == "OPEN" else "closed", "draft": by_number[n]["isDraft"],
              "merged_at": "now" if by_number[n]["state"] == "MERGED" else None, "head": {{"ref": by_number[n]["branch"], "sha": by_number[n]["headRefOid"]}}}}
            for n in stack["prs"]]}}] if stack else []))
    case ["api", "--method", "PUT", where, "-f", "merge_method=squash", "-f", sha] if where.endswith("/merge-async"):
        number, sha = int(where.split("/")[-2]), sha.removeprefix("sha=")
        if by_number[number]["headRefOid"] != sha:
            fail("gh: HTTP 400", {{"status": "failed", "details": {{"message": "the head is another commit"}}}})
        merge_stack(stack_of(number), number)
        print(json.dumps({{"status": "pending", "details": {{"uuid": "made-up", "expected_head_sha": sha}}}}))
    case ["api", where] if where.endswith("/merge-async/made-up"):
        print(json.dumps({{"status": "merged", "details": {{"sha": "made-up"}}}}))
    case ["api", "graphql", *_]:
        print(json.dumps({{"data": {{}}}}))
save()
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


def stub_gh():
    stub = THROWAWAY / "bin/gh"
    stub.write_text(GH)
    stub.chmod(0o755)
    assert shutil.which("gh") == str(stub), "the real gh would run"


class Script(unittest.TestCase):
    """The commands of omp-stack that the dispatcher uses."""

    def setUp(self):
        stub_gh()
        self.addCleanup(shutil.rmtree, REMOTE)
        dispatcher.sh("git", "init", "-q", "--bare", "-b", "main", str(REMOTE))
        tree = subprocess.run(["git", "-C", str(REMOTE), "mktree"], input="", text=True, capture_output=True, check=True).stdout.strip()
        commit, prs = None, []
        for number, branch in enumerate(("main", "one", "two", "three")):
            parent = ["-p", commit] if commit else []
            commit = dispatcher.git(REMOTE, "commit-tree", tree, *parent, "-m", branch)
            dispatcher.git(REMOTE, "update-ref", f"refs/heads/{branch}", commit)
            if number:
                prs.append({"number": number, "branch": branch, "baseRefName": base, "state": "OPEN", "isDraft": False, "headRefOid": commit})
            base = branch
        PRS.write_text(json.dumps(prs))
        STACKS.write_text("[]")
        CALLS.write_text("")
        self.heads = {pr["number"]: pr["headRefOid"] for pr in prs}

    def run_it(self, *argv):
        return subprocess.run(["bash", STACK_SH, THROWAWAY, *map(str, argv)], text=True, capture_output=True)

    def keep(self, *numbers, built=(1, 2, 3)):
        done = self.run_it("keep", *numbers, "--", *built)
        self.assertEqual(done.returncode, 0, done.stderr)
        return [stack["prs"] for stack in json.loads(STACKS.read_text())]

    def test_keep(self):
        for before, after in (([], [[1, 2, 3]]), ([[1, 2]], [[1, 2, 3]]), ([[2, 3]], [[1, 2, 3]]), ([[1, 2, 3]], [[1, 2, 3]])):
            with self.subTest(before=before):
                self.linked(*before)
                self.assertEqual(self.keep(1, 2, 3), after)
        with self.subTest("the top one left"):
            self.assertEqual(self.keep(1, 2), [[1, 2]])

    def test_keep_with_one_of_the_user(self):
        self.linked([1, 2, 3])
        self.assertEqual(self.keep(1, 2, built=(1, 2)), [[1, 2, 3]])
        self.assertEqual((CALLS.read_text().count("unstack"), CALLS.read_text().count("link")), (0, 0))
        with self.subTest("the card below his was not in the stack"):
            self.linked([2, 3])
            self.assertEqual(self.keep(1, 2, built=(1, 2)), [[1, 2, 3]])
        with self.subTest("his is where the next card would go"):
            self.linked([1, 3])
            self.assertIn("#3 on top of #1", self.run_it("keep", 1, 2, "--", 1, 2).stderr)
            self.assertEqual([stack["prs"] for stack in json.loads(STACKS.read_text())], [[1, 3]])
        with self.subTest("his is closed"):
            self.linked([1, 2, 3])
            prs = json.loads(PRS.read_text())
            prs[2]["state"] = "CLOSED"
            PRS.write_text(json.dumps(prs))
            self.assertEqual(self.keep(1, 2, built=(1, 2)), [[1, 2]])

    def linked(self, *stacks):
        STACKS.write_text(json.dumps([{"number": 1000 + n, "prs": prs} for n, prs in enumerate(stacks)]))

    def test_keep_beside_a_merged_one(self):
        self.keep(1, 2)
        self.assertEqual(self.run_it("merge-only", 1, self.heads[1]).returncode, 0)
        self.assertEqual(self.keep(2, 3), [[1, 2, 3]])
        self.assertEqual(self.run_it("unlink", 3).returncode, 0)
        self.assertEqual((STACKS.read_text().count("prs"), self.run_it("stacked", 3).stdout), (1, "false\n"))

    def test_a_wrong_order_takes_nothing_apart(self):
        self.keep(1, 2)
        self.assertIn("PR #3 is based on two, not one", self.run_it("keep", 1, 3, 2).stderr)
        self.assertEqual([stack["prs"] for stack in json.loads(STACKS.read_text())], [[1, 2]])

    def test_merge_only(self):
        self.keep(1, 2, 3)
        self.assertIn("below #3 in its stack is not merged: #1, #2", self.run_it("merge-only", 3, self.heads[3]).stderr)
        self.assertIn("another commit", self.run_it("merge-only", 1, self.heads[2]).stderr)
        self.assertEqual({pr["state"] for pr in json.loads(PRS.read_text())}, {"OPEN"})
        self.assertEqual(self.run_it("merge-only", 1, self.heads[1]).returncode, 0)
        self.assertEqual([pr["state"] for pr in json.loads(PRS.read_text())], ["MERGED", "OPEN", "OPEN"])


class Stack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stub_gh()
        (THROWAWAY / "bin/omp-stack").write_text(f'#!/bin/sh\nexec bash {STACK_SH} "$@"\n')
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
        STACKS.write_text("[]")
        for path in (NO_STACKS, NO_LINK, NO_RETARGET):
            path.unlink(missing_ok=True)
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
        """The branches, in the order in which they were merged, alone or as a part of a stack."""
        branch = {str(pr["number"]): pr["branch"] for pr in json.loads(PRS.read_text())}
        calls = [line.split() for line in CALLS.read_text().splitlines()]
        return [c[2] if c[:2] == ["pr", "merge"] else branch[c[3].split("/")[-2]] for c in calls if c[:2] == ["pr", "merge"] or "PUT" in c]

    def calls(self, start):
        return [line for line in CALLS.read_text().splitlines() if line.startswith(start)]

    def stacks(self):
        """The numbers of the pull requests of each stack that are not merged."""
        merged = {pr["number"] for pr in json.loads(PRS.read_text()) if pr["state"] == "MERGED"}
        return [left for stack in json.loads(STACKS.read_text()) if (left := [n for n in stack["prs"] if n not in merged])]

    def restart(self):
        self.loop.waiting.free()
        self.loop = dispatcher.Dispatcher(self.workers)
        self.loop.waiting.take()
        self.addCleanup(self.loop.waiting.free)

    def retry(self):
        """What waits for its time does not wait any more."""
        self.loop.failed = {key: (tries, 0) for key, (tries, _) in self.loop.failed.items()}
        self.loop.link_at = {}
        self.round()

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
        NO_STACKS.touch()  # in a stack GitHub changes the base
        STACKS.write_text("[]")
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

    # ------------------------------------------------ stacks on GitHub

    def own(self):
        """The file of the second card: main has those of the tests before."""
        return f"{self.first}-second.txt"

    def both(self, **options):
        """Two cards in review, the second on top of the first."""
        second, _ = self.stacked(**options)
        self.build(second, "second\n", self.own())
        if options:
            self.review(second)
        else:
            self.to_review(second)
        self.assertEqual(self.stacks(), [[1, 2]])
        return second

    def test_they_are_linked_as_soon_as_the_pull_request_is_there(self):
        second, _ = self.stacked()
        self.build(second, "second\n", self.own())
        self.assertEqual((self.running(second), self.stacks()), ([second], [[1, 2]]))
        self.to_review(second)
        self.restart()
        self.round()
        self.assertEqual((self.calls("stack"), self.stacks()), (["stack link 1 2"], [[1, 2]]))

    def test_a_third_card_joins_the_stack_and_leaves_it_when_dropped(self):
        second = self.both()
        third, _ = self.card("third", second)
        self.build(third, "third\n", "third.txt")
        self.assertEqual(self.stacks(), [[1, 2, 3]])
        self.assertEqual(len(self.calls("stack unstack")), 0)
        self.dispatch("move", third, "dropped")
        bd("update", third, "--set-metadata", "close_pr_at=0")
        self.round()
        self.assertEqual((self.stacks(), self.pull_request(third)["state"]), ([[1, 2]], "CLOSED"))

    def test_a_third_starts_on_a_finished_second_that_waits_for_the_first(self):
        second, _ = self.stacked(finish="merge")
        third, [task] = self.card("third", second, finish="merge")
        self.build(second, "second\n", self.own())
        self.assertEqual((self.running(second), self.running(third), field(third, "below")), ([second], [], None))
        self.assertIn("waits for second", self.shown(third)["wait"])
        self.review(second)
        self.assertEqual([show(card)["status"] for card in (self.first, second)], ["in_review", "open"])
        self.assertEqual((self.running(third), field(third, "below")), ([task], second))
        self.assertEqual(field(third, "base"), field(second, "branch"))
        self.assertTrue((Path(field(third, "worktree")) / self.own()).exists())
        self.assertIsNone(self.shown(third)["wait"])
        self.build(third, "third\n", f"{self.first}-third.txt")
        self.assertEqual(self.stacks(), [[1, 2, 3]])
        self.review(third)
        self.assertEqual(self.merges(), [])
        branches = [field(card, "branch") for card in (self.first, second, third)]
        self.dispatch("go", self.first, "--yes")
        for _ in range(3):
            self.round()
        self.assertEqual(self.merges(), branches)
        self.assertEqual([show(card)["status"] for card in (self.first, second, third)], ["closed"] * 3)

    def test_nothing_starts_on_a_second_with_a_commit_that_was_not_reviewed(self):
        second = self.both(finish="merge")
        self.commit(second, "more\n", self.own())
        third, _ = self.card("third", second)
        self.round()
        self.assertEqual((self.running(second), self.running(third)), ([second], []))
        self.review(second)
        self.assertEqual((len(self.running(third)), field(third, "below")), (1, second))

    def test_a_third_follows_new_work_of_a_second_that_waits_for_the_first(self):
        second = self.both(finish="merge")
        third, [one, two] = self.card("third", second, tasks=2)
        self.round()
        [busy] = self.running(third)
        bd("create", "feedback", "--parent", second, "--silent")
        self.build(second, "second, changed\n", self.own())
        self.end(busy, "done")
        self.assertEqual(self.titled(third, "Update to"), [])
        [other] = self.running(third)
        self.assertEqual({busy, other}, {one, two})
        self.review(second)
        self.end(other, "done")
        [update] = self.titled(third, "Update to the new version of second")
        self.assertEqual(self.running(third), [update])

    def end_without_a_pull_request(self, epic):
        """Its worker commits and ends, and the review passes."""
        self.round()
        self.commit(epic, "second\n", self.own())
        self.end(self.running(epic)[0], "done")
        self.review(epic)

    def test_a_second_without_a_pull_request_gets_a_task_for_it_before_the_first_is_merged(self):
        second, _ = self.stacked(finish="merge")
        third, [task] = self.card("third", second)
        self.end_without_a_pull_request(second)
        [fix] = self.titled(second, "Open the draft PR")
        self.assertEqual((self.running(second), self.running(third)), ([fix], []))
        self.assertEqual(show(self.first)["status"], "in_review")
        self.build(second, "second, changed\n", self.own())
        self.assertEqual(self.running(third), [])
        self.review(second)
        self.assertEqual((self.running(third), field(third, "below")), ([task], second))
        self.assertEqual(field(third, "base"), field(second, "branch"))
        self.assertEqual(self.titled(second, "Open the draft PR"), [fix])
        self.assertEqual(self.merges(), [])

    def test_a_second_without_a_pull_request_does_not_hold_a_started_third(self):
        second, [done] = self.stacked(finish="merge")
        third, [one, two] = self.card("third", tasks=2)
        self.round()
        [busy] = self.running(third)
        left = two if busy == one else one
        bd("dep", "add", left, done)
        self.end_without_a_pull_request(second)
        self.end(busy, "done")
        self.assertEqual((self.running(third), field(third, "below")), ([left], None))

    def test_a_started_third_takes_in_a_second_that_waits_for_the_first(self):
        second, [done] = self.stacked(finish="merge")
        third, [one, two] = self.card("third", tasks=2)
        self.round()
        [busy] = self.running(third)
        left = two if busy == one else one
        bd("dep", "add", left, done)
        self.build(second, "second\n", self.own())
        self.review(second)
        self.end(busy, "done")
        self.assertEqual((self.running(third), field(third, "below")), ([left], second))
        self.assertTrue((Path(field(third, "worktree")) / self.own()).exists())

    def test_what_a_second_that_waits_for_the_first_ends_without_is_told(self):
        second = self.both(finish="merge")
        later = bd("create", "later", "--parent", second, "-s", "todo", "--silent")
        third, _ = self.card("third", later)
        self.round()
        self.loop.still = {key: (facts, 0) for key, (facts, _) in self.loop.still.items()}
        self.round()
        [question] = self.titled(third, "Nothing moves")
        self.assertIn("ends without it", show(question)["description"])

    def test_an_own_pull_request_on_top_stays(self):
        second = self.both()
        branch = dispatcher.git(REMOTE, "rev-parse", field(second, "branch"))
        dispatcher.git(REMOTE, "update-ref", "refs/heads/own", dispatcher.git(REMOTE, "commit-tree", f"{branch}^{{tree}}", "-p", branch, "-m", "own"))
        self.addCleanup(dispatcher.git, REMOTE, "update-ref", "-d", "refs/heads/own")
        prs = json.loads(PRS.read_text())
        prs.append(prs[1] | {"number": 3, "branch": "own", "baseRefName": field(second, "branch")})
        PRS.write_text(json.dumps(prs))
        [stack] = json.loads(STACKS.read_text())
        STACKS.write_text(json.dumps([stack | {"prs": [1, 2, 3]}]))
        CALLS.write_text("")
        for _ in range(2):
            self.restart()
            self.round()
            self.assertEqual(self.loop.linked["repo"], {("1", "2")})
        self.assertEqual((self.calls("stack"), self.stacks()), ([], [[1, 2, 3]]))

    def test_another_profile_took_the_stack_of_a_dropped_card_apart(self):
        second = self.both()
        third, _ = self.card("third", second)
        self.build(third, "third\n", "third.txt")
        self.assertEqual(self.stacks(), [[1, 2, 3]])
        bd("update", third, "--set-metadata", "runs_on=personal")
        self.dispatch("move", third, "dropped")
        with self.subTest("before that service closes the pull request"):
            self.round()
            self.assertEqual(self.stacks(), [[1, 2]])
        with self.subTest("after it"):
            self.loop.linked["repo"] = {("1", "2", "3")}
            STACKS.write_text("[]")
            self.round()
            self.assertEqual(self.stacks(), [[1, 2]])

    def test_a_started_card_and_a_pair_from_before_are_linked(self):
        second, two = self.begun("second\n", self.own())
        self.assertEqual(self.stacks(), [])
        self.to_review(self.first)
        self.round()
        self.assertEqual(self.stacks(), [[1, 2]])
        STACKS.write_text("[]")
        self.restart()
        self.round()
        self.assertEqual(self.stacks(), [[1, 2]])

    def test_a_link_that_fails_holds_up_nothing_and_is_tried_again(self):
        NO_LINK.touch()
        second, _ = self.stacked()
        self.build(second, "second\n", self.own())
        self.to_review(second)
        self.assertEqual((self.stacks(), len(self.calls("stack link"))), ([], 1))
        NO_LINK.unlink()
        self.retry()
        self.assertEqual(self.stacks(), [[1, 2]])

    def test_only_the_approved_one_is_merged_and_github_moves_the_next(self):
        second = self.both()
        self.dispatch("go", self.first, "--yes")
        self.round()
        self.assertEqual((show(self.first)["status"], self.merges()), ("closed", [field(self.first, "branch")]))
        self.assertEqual([pr["state"] for pr in json.loads(PRS.read_text())], ["MERGED", "OPEN"])
        self.assertEqual((show(second)["status"], field(second, "base"), field(second, "below")), ("in_review", "main", None))
        self.assertEqual((self.pull_request(second)["baseRefName"], self.calls("pr edit")), ("main", []))
        branch = field(second, "branch")
        self.assertEqual(dispatcher.git(REMOTE, "rev-parse", branch), self.head(second))
        self.assertIn("rebased", dispatcher.git(REMOTE, "log", "--format=%s", branch).splitlines())
        self.dispatch("go", second, "--yes")
        self.round()
        self.assertEqual((show(second)["status"], self.text(name=self.own()), self.calls("pr merge")), ("closed", "second", []))

    def test_an_approved_one_waits_for_the_one_below(self):
        second = self.both()
        self.dispatch("go", second, "--yes")
        self.round()
        self.assertEqual((self.merges(), show(self.first)["status"], show(second)["status"]), ([], "in_review", "open"))
        self.dispatch("go", self.first, "--yes")
        self.round()
        self.assertEqual(self.merges(), [field(self.first, "branch"), field(second, "branch")])
        self.assertEqual(self.text(name=self.own()), "second")

    def test_github_does_not_change_the_base(self):
        second = self.both()
        NO_RETARGET.touch()
        self.dispatch("go", self.first, "--yes")
        self.round()
        self.assertEqual((field(second, "below"), self.calls("pr edit")), (self.first, []))
        self.retry()
        self.assertEqual((field(second, "below"), self.pull_request(second)["baseRefName"]), (None, "main"))

    def test_other_work_on_github_becomes_a_task(self):
        second = self.both()
        branch = field(second, "branch")
        clone = THROWAWAY / "someone"
        self.addCleanup(shutil.rmtree, clone)
        dispatcher.sh("git", "clone", "-q", "-b", branch, str(REMOTE), str(clone))
        (clone / "theirs.txt").write_text("theirs")
        dispatcher.git(clone, "add", ".")
        dispatcher.git(clone, "commit", "-q", "-m", "of someone else")
        dispatcher.git(clone, "push", "-q")
        self.dispatch("go", self.first, "--yes")
        self.round()
        [task] = self.titled(second, "Update the branch to main")
        self.assertIn(f"origin/{branch} has commits", show(task)["description"])
        self.assertEqual(self.pull_request(second)["baseRefName"], "main")

    def paired(self):
        """The second is changed with `pair` while the first is merged and GitHub rebases the second."""
        second = self.both()
        head = self.head(second)
        for value in ("state=together", "since=1", f"together={head}", "go=review", "finish=review"):
            bd("update", second, "--set-metadata", value)
        bd("update", second, "-s", "in_progress")
        self.dispatch("go", self.first, "--yes")
        self.round()
        self.assertEqual((self.head(second), field(second, "below")), (head, self.first))
        self.assertNotEqual(dispatcher.git(REMOTE, "rev-parse", field(second, "branch")), head)
        return second

    def pair_done(self, epic):
        return subprocess.run([sys.executable, HERE.parent / "dispatcher.py", "pair", epic, "--done"], input="changed together\n", text=True, capture_output=True)

    def comes_back(self, second, text):
        self.round()
        [task] = self.titled(second, "changed together")
        self.assertNotIn("squashed", show(task)["description"])
        self.to_review(second)
        self.assertEqual((field(second, "base"), field(second, "below")), ("main", None))
        self.assertEqual(self.text(field(second, "branch"), self.own()), text)
        self.dispatch("go", second, "--yes")
        self.round()
        self.assertEqual((show(second)["status"], self.text(name=self.own()), self.text()), ("closed", text, "first"))

    def test_pair_after_a_merge(self):
        second = self.paired()
        self.commit(second, "changed together\n", self.own())
        done = self.pair_done(second)
        self.assertEqual(field(second, "done"), "changed together", done.stderr)
        self.assertEqual(dispatcher.git(REMOTE, "rev-parse", field(second, "branch")), self.head(second))
        self.comes_back(second, "changed together")

    def test_pair_after_a_merge_with_other_work_on_github(self):
        second = self.paired()
        branch, folder = field(second, "branch"), field(second, "worktree")
        clone = THROWAWAY / "someone"
        self.addCleanup(shutil.rmtree, clone)
        dispatcher.sh("git", "clone", "-q", "-b", branch, str(REMOTE), str(clone))
        (clone / self.own()).write_text("of someone else\n")
        dispatcher.git(clone, "commit", "-q", "-am", "of someone else")
        dispatcher.git(clone, "push", "-q")
        theirs = dispatcher.git(REMOTE, "rev-parse", branch)
        self.commit(second, "changed together\n", self.own())
        head = self.head(second)
        refused = self.pair_done(second)
        self.assertEqual(refused.returncode, 1)
        for part in ("GitHub may have rebased", f"Merge origin/{branch}", "never force"):
            self.assertIn(part, refused.stderr)
        self.assertEqual((self.head(second), dispatcher.git(REMOTE, "rev-parse", branch), field(second, "done")), (head, theirs, None))
        with self.assertRaises(dispatcher.CommandError):
            dispatcher.git(folder, "merge", f"origin/{branch}")
        self.commit(second, "both\n", self.own())
        done = self.pair_done(second)
        self.assertEqual(field(second, "done"), "changed together", done.stderr)
        self.assertTrue(dispatcher.has_commit(REMOTE, branch, theirs))
        self.comes_back(second, "both")

    def test_a_rebased_third_that_leaves_the_second(self):
        second = self.both()
        third, _ = self.card("third", second)
        self.build(third, "third\n", "third.txt")
        self.to_review(third)
        bd("update", third, "--set-metadata", "state=together")  # nobody takes the rebased branch in
        self.dispatch("go", self.first, "--yes")
        self.round()
        theirs = dispatcher.git(REMOTE, "rev-parse", field(third, "branch"))
        self.assertNotEqual(theirs, self.head(third))
        bd("dep", "remove", third, second)
        bd("update", third, "--unset-metadata", "state")
        self.round()
        [task] = self.titled(third, "Take the work of second")
        command = show(task)["description"].partition("git rev-list ")[2].partition(" prints")[0]
        folder = field(third, "worktree")
        own = dispatcher.git(folder, "rev-list", *command.split()).split()
        self.assertEqual([dispatcher.git(folder, "log", "-1", "--format=%s", commit) for commit in own], ["third"])
        self.assertEqual((self.pull_request(third)["baseRefName"], field(third, "below")), ("main", None))

    def test_a_rebased_card_takes_in_another(self):
        second = self.both()
        other, _ = self.card("other")
        self.build(other, "other\n", f"{self.first}-other.txt")
        self.to_review(other)
        branch, folder = field(second, "branch"), Path(field(second, "worktree"))
        before = self.head(second)
        self.dispatch("go", self.first, "--yes")
        self.round()
        dispatcher.git(folder, "reset", "-q", "--hard", before)
        epic = show(second) | {"list": "repo", "repo": dispatcher.lists()["repo"]}
        below = show(other) | {"list": "repo", "repo": epic["repo"]}
        self.loop.take_in(epic, self.tasks(second), below)
        self.assertEqual(dispatcher.git(REMOTE, "rev-parse", branch), self.head(second))
        self.assertEqual(self.pull_request(second)["baseRefName"], field(other, "branch"))

    def test_the_first_is_dropped_and_comes_back(self):
        second = self.both()
        self.dispatch("move", self.first, "dropped")
        bd("update", self.first, "--set-metadata", "close_pr_at=0")
        self.round()
        self.assertEqual((self.stacks(), self.pull_request(self.first)["state"], self.pull_request(second)["state"]), ([], "CLOSED", "OPEN"))
        self.dispatch("move", self.first, "in_review")
        self.round()
        self.assertEqual(self.stacks(), [])
        self.dispatch("go", second, "--yes")
        self.dispatch("go", self.first, "--yes")
        self.round()
        self.assertEqual((show(self.first)["status"], show(second)["status"]), ("closed", "closed"))

    def test_one_that_does_not_need_the_first_leaves_the_stack(self):
        second = self.both()
        bd("dep", "remove", second, self.first)
        self.round()
        self.assertEqual((self.stacks(), self.pull_request(second)["baseRefName"], field(second, "below")), ([], "main", None))

    def test_a_repo_without_stacks(self):
        NO_STACKS.touch()
        with mock.patch.object(dispatcher, "log") as log:
            second, _ = self.stacked(finish="merge")
            self.build(second, "second\n", self.own())
            self.review(second)
            self.round()
            asked = self.calls("api repos")
            self.loop.link_at = {}
            self.round()
        self.assertEqual(self.calls("api repos"), asked)
        lines = [call.args[0] for call in log.call_args_list if "#1, #2" in call.args[0]]
        self.assertEqual(lines, [f"{self.first}, {second}: #1, #2 not linked, the repo has no stacks"])
        self.dispatch("go", self.first, "--yes")
        self.round()
        branches = [field(self.first, "branch"), field(second, "branch")]
        self.assertEqual([line.split()[2] for line in self.calls("pr merge")], branches)
        self.assertEqual((self.calls("stack"), self.text(name=self.own())), ([], "second"))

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
