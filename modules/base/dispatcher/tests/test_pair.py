"""`dispatch pair`: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_pair.py'"""

import json
import os
import pty
import shutil
import subprocess
import sys
import time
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
SCRIPT = HERE.parent / "dispatcher.py"
BASH = shutil.which("bash")
GH = f"""#!{BASH}
if [[ "$1 $2" == "pr list" ]]; then cat "{THROWAWAY}/prs.json"; fi
"""
# saves a session as omp does and stays open
OMP = f"""#!{BASH}
printf '%s\\n' "$OMP_PROFILE" "$PWD" "$@" >"{THROWAWAY}/omp.new"
echo x >>"$2/one.jsonl"
mv "{THROWAWAY}/omp.new" "{THROWAWAY}/omp.started"
exec sleep 300
"""


class FakeWorkers:
    """Like the dispatcher's own, but fails when an agent is put beside an open `pair` session."""

    def __init__(self):
        self.jobs = {}
        self.started = []

    def start(self, worker, prompt, review, strong, events):
        card = worker.rpartition("-")[0]
        if dispatcher.pair_lock(card).held():
            raise AssertionError(f"{worker} started while the session is open")
        self.jobs[worker] = worker
        self.started.append((card, review))

    def wake(self, worker, message, events):
        raise AssertionError(f"{worker} was woken")

    def stop(self, worker):
        self.jobs.pop(worker)

    def own_job(self, worker):
        return False


def bd(*argv):
    return dispatcher.bd("repo", *argv).strip()


def show(issue):
    return dispatcher.bd_json("repo", "show", issue)[0]


def field(issue, name):
    return (show(issue).get("metadata") or {}).get(name)


def card(key):
    return next(c for c in cards.board()["cards"] if c["id"] == key)


def children(epic):
    return dispatcher.bd_json("repo", "list", "--all", "--parent", epic, "--limit", "0")


class Pair(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        remote = THROWAWAY / "remote.git"
        dispatcher.sh("git", "init", "-q", "--bare", "-b", "main", str(remote))
        dispatcher.sh("git", "init", "-q", "-b", "main", str(REPO))
        dispatcher.git(REPO, "commit", "-q", "--allow-empty", "-m", "start")
        dispatcher.sh("bd", "create", "first", "-s", "todo", "--silent", cwd=REPO)
        (LIST / "source").write_text(f"{dispatcher.OWNER}/repo\n")
        (LIST / "settings.json").write_text(json.dumps({"ending": "merge"}))
        dispatcher.git(REPO, "remote", "add", "origin", str(remote))
        dispatcher.git(REPO, "push", "-q", "-u", "origin", "main")
        dispatcher.git(REPO, "remote", "set-head", "origin", "main")
        for name, text in {"gh": GH, "omp": OMP}.items():
            (THROWAWAY / "bin" / name).write_text(text)
            (THROWAWAY / "bin" / name).chmod(0o755)

    def setUp(self):
        self.pull_request("OPEN")
        for profile in dispatcher.PROFILES:
            (dispatcher.RUNTIME / profile).mkdir(parents=True, exist_ok=True)
        self.sessions = []
        self.addCleanup(self.end_all)
        self.new_loop()
        self.epic = bd("create", self.id().rsplit(".", 1)[-1], "-t", "epic", "-s", "planned", "--silent")
        self.addCleanup(bd, "update", self.epic, "-s", "closed", "--force")
        self.task = bd("create", "first task", "--parent", self.epic, "-s", "planned", "--silent")

    def new_loop(self):
        self.workers = FakeWorkers()
        self.loop = dispatcher.Dispatcher(self.workers)
        self.assertTrue(self.loop.waiting.take())
        self.addCleanup(self.loop.waiting.free)

    def end_all(self):
        for process, terminal in self.sessions:
            if process.poll() is None:
                process.terminate()
                process.wait(20)
            if terminal is not None:
                os.close(terminal)

    def pull_request(self, state):
        (THROWAWAY / "prs.json").write_text(json.dumps([{"number": 12, "state": state, "isDraft": True, "baseRefName": "main", "author": {"login": dispatcher.OWNER}}]))

    def in_review(self, finish="review"):
        """The feature as the dispatcher leaves it, with its worktree."""
        dispatcher.go(self.epic, finish)
        self.loop.round()
        self.folder = Path(field(self.epic, "worktree"))
        self.commit("work of a worker")
        self.end(self.task, "done")
        self.reviewed()

    def commit(self, text):
        dispatcher.git(self.folder, "commit", "-q", "--allow-empty", "-m", text)

    def end(self, issue, word):
        self.loop.ended[field(issue, "worker")] = f"{word} {issue}"
        self.loop.workers.jobs.pop(field(issue, "worker"), None)
        self.loop.round()

    def reviewed(self):
        self.assertEqual(self.workers.started[-1], (self.epic, True))
        self.end(self.epic, "pass")
        self.settle()
        self.assertEqual(show(self.epic)["status"], "in_review")

    def settle(self):
        self.loop.finisher.submit(lambda: None).result()

    def pair(self, pane="here:7"):
        """An open session; returns what omp was started with."""
        started = THROWAWAY / "omp.started"
        started.unlink(missing_ok=True)
        terminal, inside = pty.openpty()
        process = subprocess.Popen(["setsid", "--ctty", sys.executable, SCRIPT, "pair", self.epic, pane], stdin=inside, stdout=inside, stderr=inside)
        os.close(inside)
        self.sessions.append((process, terminal))
        until = time.monotonic() + 30
        while not started.exists():
            if process.poll() is not None or time.monotonic() > until:
                self.fail(f"omp did not start: {os.read(terminal, 9999).decode()}")
            time.sleep(0.05)
        profile, folder, *args = started.read_text().splitlines()
        self.assertEqual((profile, folder), ("default", str(self.folder)))
        return args

    def close_pane(self):
        process, terminal = self.sessions.pop()
        os.close(terminal)
        process.wait(20)

    def dispatch(self, *argv, stdin=""):
        done = subprocess.run([sys.executable, SCRIPT, *argv], input=stdin, text=True, capture_output=True)
        self.assertNotIn("Traceback", done.stderr)
        return done

    def refused(self, words, *argv, stdin=""):
        done = self.dispatch(*argv, stdin=stdin)
        self.assertEqual(done.returncode, 1)
        self.assertIn(words, done.stderr)

    def pair_refused(self, words):
        """In a terminal, as `pair` runs."""
        terminal, inside = pty.openpty()
        done = subprocess.run([sys.executable, SCRIPT, "pair", self.epic, "-"], stdin=inside, text=True, capture_output=True, timeout=30)
        os.close(inside)
        os.close(terminal)
        self.assertEqual(done.returncode, 1)
        self.assertIn(words, done.stderr)
        self.assertNotIn("Traceback", done.stderr)

    def nothing_starts(self):
        before = list(self.workers.started)
        self.loop.round()
        self.assertEqual(self.workers.started, before)

    def test_start(self):
        self.in_review(finish="review")
        bd("update", self.epic, "--set-metadata", "finish=merge", "--set-metadata", "go=merge")
        args = self.pair()
        self.assertEqual(args[2:4], ["--model", "@task"])
        self.assertTrue(args[4].startswith(f"/skill:pair Card: {self.epic} "))
        self.assertIn(str(self.folder), args[4])
        shown = card(self.epic)
        self.assertEqual((shown["column"], shown["red"], shown["wait"], shown["pair_pane"]), ("in_progress", None, None, "here:7"))
        self.assertEqual((shown["agent"]["name"], shown["agent"]["state"], shown["agent"]["active"]), ("you + worker", "together", True))
        self.assertTrue(Path(shown["agent"]["transcript"]).exists())
        issue = show(self.epic)
        self.assertEqual((issue["status"], issue["metadata"]["state"]), ("in_progress", "together"))
        self.assertEqual((issue["metadata"]["go"], issue["metadata"]["finish"]), ("review", "review"))
        self.assertIn(f"Changed together, {dispatcher.today()}", issue["notes"])
        self.nothing_starts()
        self.assertEqual(self.loop.active(), [])
        self.assertNotIn(self.epic, self.loop.still)
        self.pair_refused("in the pane here:7")

    def test_done(self):
        self.in_review()
        bd("update", self.epic, "--set-metadata", "finish=merge", "--set-metadata", "go=merge")
        self.pair()
        process, _ = self.sessions[-1]
        (self.folder / "new.txt").write_text("x")
        text = "A new file\n\nHe wanted 'it' \"so\"."
        self.refused("not committed", "pair", self.epic, "--done", stdin=text)
        dispatcher.git(self.folder, "add", "-A")
        self.commit("add a file")
        left = bd("create", "left", "--parent", self.epic, "-s", "open", "--silent")
        self.refused(left, "pair", self.epic, "--done", stdin=text)
        self.nothing_starts()
        bd("close", left)

        done = self.dispatch("pair", self.epic, "--done", stdin=text)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.nothing_starts()  # the session is still open
        process.wait(20)
        self.assertEqual(len(children(self.epic)), 2)
        self.loop.round()
        self.loop.round()
        noted = next(c for c in children(self.epic) if c["title"] == "A new file")
        self.assertEqual(noted["status"], "closed")
        self.assertIn("He wanted 'it' \"so\".", noted["description"])
        self.assertIn("add a file", noted["description"])
        head = dispatcher.git(self.folder, "rev-parse", "HEAD")
        self.assertEqual(dispatcher.git(REPO, "ls-remote", "origin", field(self.epic, "branch")).split()[0], head)
        self.assertEqual((field(self.epic, "state"), field(self.epic, "pair_pane")), ("running", None))
        self.pair_refused("an agent is working on")
        self.reviewed()
        self.assertEqual(card(self.epic)["red"], "Look at the result")
        self.assertIsNone(card(self.epic)["auto"])

    def approve_new_plan(self, auto, go):
        """A card in review gets a new plan. What it shows before the approval is what the approval does."""
        task = bd("create", "more", "--parent", self.epic, "-s", "planned", "--silent")
        for status in ("in_review", "planning", "planned"):
            bd("update", self.epic, "-s", status)
            shown = card(self.epic)
            self.assertEqual((shown["column"], shown["auto"]), (status, auto))
            if status == "in_review":
                self.assertEqual("without asking you again" in shown["go"], auto is not None)
        dispatcher.move(self.epic, "open", [])
        self.assertEqual((field(self.epic, "go"), card(self.epic)["auto"], show(task)["status"]), (go, auto, "open"))

    def test_new_plan_after_pair(self):
        self.in_review()
        bd("update", self.epic, "--set-metadata", "finish=merge", "--set-metadata", "go=merge")
        self.pair()
        process, _ = self.sessions[-1]
        self.commit("changed together")
        self.assertEqual(self.dispatch("pair", self.epic, "--done", stdin="a change").returncode, 0)
        process.wait(20)
        self.loop.round()
        self.loop.round()
        self.reviewed()
        self.approve_new_plan(None, "review")

    def test_new_plan_with_an_old_go(self):
        merge = {"steps": ["merge"], "hosts": []}
        self.in_review()
        for go, finish, auto in (("merge", "review", None), ("review", "merge", merge)):
            with self.subTest(go=go, finish=finish):
                bd("update", self.epic, "-s", "in_review", "--set-metadata", f"finish={finish}", "--set-metadata", f"go={go}")
                self.approve_new_plan(auto, finish)

    def test_done_without_a_change(self):
        self.in_review()
        self.pair()
        process, _ = self.sessions[-1]
        self.assertEqual(self.dispatch("pair", self.epic, "--done", stdin="nothing").returncode, 0)
        process.wait(20)
        self.nothing_starts()
        self.assertEqual((show(self.epic)["status"], field(self.epic, "state")), ("in_review", None))
        self.assertEqual(len(children(self.epic)), 1)

    def test_change_after_done_is_not_lost(self):
        self.in_review()
        self.pair()
        process, _ = self.sessions[-1]
        self.commit("a change")
        self.assertEqual(self.dispatch("pair", self.epic, "--done", stdin="a change").returncode, 0)
        (self.folder / "late.txt").write_text("x")
        process.wait(20)
        self.nothing_starts()
        self.assertEqual(card(self.epic)["wait"], "you were working on this")
        self.assertTrue((self.folder / "late.txt").exists())

    def test_closed_pane_and_continue(self):
        self.in_review()
        self.pair()
        (self.folder / "half.txt").write_text("half done")
        self.close_pane()
        shown = card(self.epic)
        self.assertEqual((shown["column"], shown["red"], shown["wait"]), ("in_progress", None, "you were working on this"))
        self.nothing_starts()

        self.loop.waiting.free()  # a restart of the dispatcher
        self.new_loop()
        self.loop.go_on()
        self.nothing_starts()
        self.assertEqual((self.folder / "half.txt").read_text(), "half done")
        self.assertIn("half.txt", dispatcher.git(self.folder, "status", "--porcelain"))

        transcript = shown["agent"]["transcript"]
        self.assertEqual(self.pair("here:8")[2:], ["--restore", transcript])
        self.assertEqual(Path(transcript).read_text(), "x\nx\n")
        shown = card(self.epic)
        self.assertEqual((shown["wait"], shown["pair_pane"]), (None, "here:8"))
        self.assertEqual(show(self.epic)["notes"].count("Changed together"), 1)

    def test_card_put_away_and_back(self):
        self.in_review()
        self.pair()
        self.close_pane()
        (self.folder / "half.txt").write_text("x")
        self.dispatch("move", self.epic, "deferred")
        self.nothing_starts()
        self.pair_refused("is in Deferred")
        self.dispatch("undo", self.epic)
        self.nothing_starts()
        self.assertEqual((show(self.epic)["status"], field(self.epic, "state")), ("in_progress", "together"))
        self.assertIn("half.txt", dispatcher.git(self.folder, "status", "--porcelain"))
        self.assertEqual(self.pair()[2], "--restore")

    def test_refused(self):
        self.pair_refused("is in Planned")
        dispatcher.go(self.epic, "review")
        self.loop.round()
        self.assertEqual(field(self.task, "state"), "running")
        self.pair_refused("an agent is working on")
        self.assertEqual(field(self.epic, "state"), None)
        self.folder = Path(field(self.epic, "worktree"))
        self.commit("work")
        self.end(self.task, "done")
        self.assertEqual(self.workers.started[-1], (self.epic, True))
        self.pair_refused("an agent is working on")
        self.reviewed()
        self.refused("needs a terminal", "pair", self.epic, "-")
        self.refused("nobody works on", "pair", self.epic, "--done", stdin="x")
        self.pull_request("MERGED")
        self.pair_refused("is merged already")
        self.assertEqual(show(self.epic)["status"], "in_review")


if __name__ == "__main__":
    unittest.main()
