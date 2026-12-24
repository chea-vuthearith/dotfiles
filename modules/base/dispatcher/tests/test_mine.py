"""What only the user can do has the status `mine`: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_mine.py'"""

import json
import os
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
import dispatcher  # noqa: E402

REPO = Path(os.environ["HOME"]) / "repo"


class FakeWorkers:
    def __init__(self):
        self.jobs = {}
        self.started = []
        self.woken = []

    def start(self, worker, prompt, review, strong, events):
        self.jobs[worker] = worker
        self.started.append(worker.rpartition("-")[0])

    def wake(self, worker, message, events):
        self.woken.append(worker.rpartition("-")[0])
        return True

    def own_job(self, worker):
        return False


def bd(*argv):
    return dispatcher.sh("bd", *argv, cwd=REPO).strip()


def status(issue):
    return json.loads(bd("show", issue, "--json"))[0]["status"]


class Mine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        dispatcher.sh("git", "init", "-q", "-b", "main", str(REPO))
        dispatcher.git(REPO, "commit", "-q", "--allow-empty", "-m", "start")

    def setUp(self):
        self.workers = FakeWorkers()
        self.loop = dispatcher.Dispatcher(self.workers)
        (dispatcher.RUNTIME / "default").mkdir(parents=True, exist_ok=True)
        self.loop.waiting.take()
        self.addCleanup(self.loop.waiting.free)
        self.epic = bd("create", self.id(), "-t", "epic", "-s", "planned", "--silent")
        self.addCleanup(bd, "update", self.epic, "-s", "deferred")

    def task(self, title, status, *argv):
        return bd("create", title, "--parent", self.epic, "-s", status, "--silent", *argv)

    def go(self):
        dispatcher.go(self.epic, None)

    def answer(self, task, word):
        """The worker's turn ends with this answer."""
        worker = json.loads(bd("show", task, "--json"))[0]["metadata"]["worker"]
        self.loop.ended[worker] = f"{word} {task}"
        self.loop.round()

    def test_go_opens_only_planned(self):
        tasks = {s: self.task(s, s) for s in ("planned", "mine", "deferred", "todo", "dropped")}
        self.go()
        self.assertEqual(status(self.epic), "open")
        self.assertEqual({s: status(i) for s, i in tasks.items()}, {s: "open" if s == "planned" else s for s in tasks})

    def test_go_refuses_a_deferred_feature(self):
        self.task("task", "planned")
        bd("update", self.epic, "-s", "deferred")
        with self.assertRaises(SystemExit):
            self.go()
        self.assertEqual(status(self.epic), "deferred")

    def test_question_and_answer(self):
        task = self.task("task", "planned")
        self.go()
        self.loop.round()
        name = task.replace(".", "-")
        self.assertEqual(self.workers.started, [name])
        question = self.task("question", "mine")
        bd("dep", "add", task, question)
        self.answer(task, "blocked")
        self.loop.round()
        self.assertEqual((status(task), status(question)), ("blocked", "mine"))
        self.assertEqual((self.workers.started, self.workers.woken), ([name], []))
        bd("close", question)
        self.loop.round()
        self.assertEqual((self.workers.started, self.workers.woken), ([name], [name]))
        self.assertEqual(status(task), "in_progress")

    def test_a_mine_card_is_neither_started_nor_woken(self):
        self.task("step", "mine")
        task = self.task("task", "planned")
        self.go()
        self.loop.round()
        self.answer(task, "blocked")
        bd("update", task, "-s", "mine")
        self.loop.round()
        self.assertEqual((self.workers.started, self.workers.woken), ([task.replace(".", "-")], []))
        self.assertEqual(self.loop.still, {})  # waiting for the user is not stuck

    def test_a_review_does_not_pass_over_a_question(self):
        bd("close", self.task("task", "planned"))
        self.task("question", "mine")
        self.go()
        epic = json.loads(bd("show", self.epic, "--json"))[0] | {"list": "repo", "repo": dispatcher.lists()["repo"]}
        self.loop.reviewed(epic, "pass", lambda *argv: dispatcher.bd_json("repo", *argv, "--limit", "0"))
        self.assertIn("needs all tasks closed", json.loads(bd("show", self.epic, "--json"))[0]["metadata"]["question"])

    def test_a_stuck_feature_asks_the_user_once(self):
        self.task("after", "planned", "--deps", self.task("blocker", "dropped"))
        self.go()
        self.loop.round()
        facts, _ = self.loop.still[self.epic]
        self.loop.still[self.epic] = (facts, 0)
        self.loop.round()
        self.loop.round()
        asked = json.loads(bd("list", "--parent", self.epic, "-s", "mine", "--json"))
        self.assertEqual(len(asked), 1)
        self.assertEqual(self.loop.still, {})
        self.assertEqual(self.workers.started, [])


if __name__ == "__main__":
    unittest.main()
