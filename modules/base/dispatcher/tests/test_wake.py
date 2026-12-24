"""Workers that omp still has are woken, others are replaced: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_wake.py'"""

import os
import queue
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
if "THROWAWAY" not in os.environ:
    throwaway = str(HERE.parents[1] / "beads/throwaway.sh")
    os.execv(throwaway, [throwaway, sys.executable, *sys.orig_argv[1:]])
os.environ["DISPATCHER_PROFILE"] = "default"
os.environ["DISPATCHER_MIN_FREE_MB"] = "0"
os.environ["DISPATCHER_MAX_SESSION_MB"] = "1000000"  # a worker runs this inside a session that may be near the limit
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True
import dispatcher  # noqa: E402

REPO = Path(os.environ["HOME"]) / "repo"
LIST = Path(os.environ["XDG_DATA_HOME"]) / "beads/lists/repo"


class Omp:
    """omp's `agent`, `wait` and `tool`; its workers never end."""

    def __init__(self):
        self.workers = set()
        self.turns = []
        self.sent = []
        self.prompts = []

    def agent(self, prompt, agent, label, **_):
        self.workers.add(label)
        self.prompts.append(prompt)
        self.turns.append(label)
        return type("Handle", (), {"id": label})

    def wait(self, jobs, timeout=None):
        if jobs[0] not in self.turns:
            raise RuntimeError("unknown agent handle")
        if timeout is None:
            queue.Queue().get()
        raise TimeoutError

    async def write(self, path, content):
        worker = path.removeprefix("agent://")
        self.sent.append(path)
        found = worker in self.workers
        if found:
            self.turns.append(f"{worker}-{sum(t.startswith(worker) for t in self.turns) + 1}")
        receipt = {"to": worker, "outcome": "woken" if found else "failed"}
        return {"text": "", "hasError": not found, "details": {"message": {"receipts": [receipt]}}}

    def made(self):
        return dispatcher.Workers(self.agent, self.wait, None, self)


def bd(*argv):
    return dispatcher.bd("repo", *argv).strip()


def meta(issue):
    return dispatcher.bd_json("repo", "show", issue)[0].get("metadata") or {}


class Wake(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for key, value in {"user.name": "test", "user.email": "test@localhost"}.items():
            dispatcher.sh("git", "config", "--global", key, value)
        dispatcher.sh("git", "init", "-q", "-b", "main", str(REPO))
        dispatcher.git(REPO, "commit", "-q", "--allow-empty", "-m", "start")
        dispatcher.sh("bd", "create", "first", "-s", "todo", "--silent", cwd=REPO)
        (LIST / "source").write_text(f"{REPO}\n")
        for profile in dispatcher.PROFILES:
            (dispatcher.RUNTIME / profile).mkdir(parents=True, exist_ok=True)

    def service(self, omp):
        loop = dispatcher.Dispatcher(omp.made())
        loop.waiting.take()
        self.addCleanup(loop.waiting.free)
        return loop

    def running(self, loop):
        """A task with a worker, as the service before this one left it."""
        epic = bd("create", self.id().rsplit(".", 1)[-1], "-t", "epic", "-s", "planned", "--silent")
        task = bd("create", "task", "--parent", epic, "-s", "planned", "--silent")
        self.addCleanup(bd, "update", epic, task, "-s", "closed", "--force", "--unset-metadata", "state", "--unset-metadata", "worker")
        dispatcher.go(epic, "review")
        loop.round()
        self.assertEqual(meta(task)["state"], "running")
        return task

    def test_wake(self):
        omp = Omp()
        omp.workers.add("w-1")
        omp.turns.append("w-1")
        workers = omp.made()
        with patch.object(dispatcher.time, "sleep", side_effect=AssertionError("it waited for a worker that does not exist")):
            self.assertFalse(workers.wake("gone-1", "x", queue.Queue()))
            self.assertTrue(workers.wake("w-1", "x", queue.Queue()))
        self.assertEqual(omp.sent, ["agent://gone-1", "agent://w-1"])
        self.assertEqual(workers.jobs, {"w-1": "w-1-2"})

    def test_a_paused_task_whose_worker_is_gone_gets_a_fresh_one(self):
        self.replaced(paused=True)

    def test_an_interrupted_task_whose_worker_is_gone_gets_a_fresh_one(self):
        self.replaced(paused=False)

    def replaced(self, paused):
        before = self.service(Omp())
        task = self.running(before)
        before.waiting.free()
        gone = meta(task)["worker"]
        omp = Omp()  # a new session, which knows none of the old workers
        loop = self.service(omp)
        if paused:
            bd("update", task, "--set-metadata", "state=paused")
            loop.round()
        else:
            loop.wake_interrupted()
        self.assertEqual(omp.sent, [f"agent://{gone}"])
        self.assertNotIn("worker", meta(task))
        loop.round()
        self.assertEqual(meta(task)["state"], "running")
        self.assertEqual(omp.turns, [meta(task)["worker"]])
        self.assertIn("Another worker started on it and is gone", omp.prompts[0])
