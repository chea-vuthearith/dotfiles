"""`dispatch workers`: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_workers.py'"""

import json
import os
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
if "THROWAWAY" not in os.environ:
    throwaway = str(HERE.parents[1] / "beads/throwaway.sh")
    os.execv(throwaway, [throwaway, sys.executable, *sys.orig_argv[1:]])
os.environ["DISPATCHER_MAX_SESSION_MB"] = "1000000"
sys.path.insert(0, str(HERE))
from test_pause import LIST, REPO, THROWAWAY, TURNS, FakeWorkers, alive, bd, cards, dispatcher, field, show  # noqa: E402


class Workers(unittest.TestCase):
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

    def setUp(self):
        TURNS.write_text("")
        dispatcher.WORKERS.unlink(missing_ok=True)

    def feature(self, *argv, profile="default"):
        """A released feature and its one task."""
        epic = bd("create", self.id().rsplit(".", 1)[-1], "-t", "epic", "-s", "planned", "--silent")
        task = bd("create", "task", "--parent", epic, "-s", "planned", "--silent", *argv)
        for issue in (epic, task):
            self.addCleanup(bd, "update", issue, "-s", "closed", "--force", "--unset-metadata", "state", "--unset-metadata", "worker")
        bd("update", epic, "--set-metadata", f"profile={profile}")
        self.dispatch("go", epic)
        return task

    def dispatch(self, *argv):
        done = subprocess.run([sys.executable, HERE.parent / "dispatcher.py", *argv], stdin=subprocess.DEVNULL, text=True, capture_output=True)
        self.assertNotIn("Traceback", done.stderr)
        return done

    def workers(self):
        return cards.board()["workers"]

    def until(self, what, seconds):
        end = time.monotonic() + seconds
        while not (found := what()):
            self.assertLess(time.monotonic(), end, "it did not happen in time")
            time.sleep(0.1)
        return found

    # ------------------------------------------------ two services

    def serve(self, profile):
        child = subprocess.Popen([sys.executable, HERE / "test_pause.py", "serve"], env=os.environ | {"DISPATCHER_PROFILE": profile})

        def end():
            child.kill()
            child.wait()

        self.addCleanup(end)
        self.until(lambda: dispatcher.ring(profile, 5), 30)
        return end

    def end_turns(self):
        for _, _, pid in self.turns():
            if alive(pid):
                os.killpg(int(pid), signal.SIGKILL)

    def turns(self):
        return [line.split() for line in TURNS.read_text().splitlines()]

    def test_two_profiles(self):
        self.addCleanup(self.end_turns)
        self.assertEqual(self.dispatch("workers", "1").stdout, "at most 1 worker\n")
        ends = [self.serve(profile) for profile in dispatcher.PROFILES]
        self.feature()
        self.until(lambda: len(self.turns()) == 1, 10)
        self.feature(profile="personal")
        self.until(lambda: self.workers()["waits"] == "place", 10)
        self.assertEqual(len(self.turns()), 1)
        self.assertEqual(self.dispatch("workers").stdout, "1 of 1 workers run, work waits for a free place\n")

        done = self.dispatch("workers", "2")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.until(lambda: len(self.turns()) == 2, 10)
        self.until(lambda: self.workers() == {"running": 2, "limit": 2, "most": 10, "waits": None}, 10)

        self.dispatch("workers", "1")
        third = self.feature()
        self.until(lambda: self.workers()["waits"] == "place", 10)
        self.assertEqual(len(self.turns()), 2)
        self.assertTrue(all(alive(pid) for _, _, pid in self.turns()))
        self.assertEqual(self.workers()["running"], 2)

        for end in ends:
            end()
        self.end_turns()
        for profile in dispatcher.PROFILES:
            self.serve(profile)
        self.until(lambda: self.workers()["waits"] == "place", 10)
        self.assertEqual(self.workers()["limit"], 1)
        self.assertEqual([kind for kind, _, _ in self.turns()].count("start"), 2)
        self.assertNotIn("worker", show(third).get("metadata") or {})

    # ------------------------------------------------ one round at a time

    def loop(self):
        loop = dispatcher.Dispatcher(FakeWorkers())
        loop.waiting.take()
        self.addCleanup(loop.waiting.free)
        return loop

    def test_what_is_refused(self):
        self.dispatch("workers", "4")
        for number in ("0", "11", "-1", "03", "many", "", "2.5"):
            done = self.dispatch("workers", number)
            self.assertEqual((done.returncode, done.stdout), (1, ""), number)
            self.assertIn("dispatch pause" if number == "0" else "1 to 10", done.stderr)
        self.assertEqual(self.workers()["limit"], 4)

    def test_three_without_a_good_file(self):
        self.assertEqual(self.workers()["limit"], 3)
        for text in (b"", b"many", b"0", b"11", b"\xff"):
            dispatcher.WORKERS.write_bytes(text)
            self.assertEqual(self.workers()["limit"], 3, text)

    def test_low_memory_wins(self):
        task = self.feature()
        self.dispatch("workers", "10")
        loop = self.loop()
        with mock.patch.object(dispatcher, "MIN_FREE_MB", 10**9):
            loop.round()
        self.assertEqual(loop.workers.turns, [])
        self.assertEqual(self.workers()["waits"], "memory")
        self.assertIn("work waits for memory", self.dispatch("workers").stdout)
        loop.round()
        self.assertEqual(field(task, "state"), "running")
        self.assertIsNone(self.workers()["waits"])

    def test_now_makes_room_below_a_lowered_number(self):
        tasks = [self.feature() for _ in range(3)]
        loop = self.loop()
        loop.round()
        for number, task in enumerate(tasks):
            self.assertEqual(field(task, "state"), "running")
            bd("update", task, "--set-metadata", f"since={1000 + number}")
        self.dispatch("workers", "2")
        urgent = self.feature("-l", "now")
        loop.round()
        self.assertEqual([field(task, "state") for task in (*tasks, urgent)], ["running", "parked", "parked", "running"])

    def test_now_stops_nobody_for_nothing(self):
        urgent, normal = self.feature("-l", "now"), self.feature()
        loop = self.loop()
        loop.round()
        self.dispatch("workers", "1")
        self.feature("-l", "now")
        loop.round()
        self.assertEqual([field(task, "state") for task in (urgent, normal)], ["running", "running"])

    def test_watch_tells_a_new_number(self):
        watch = subprocess.Popen([sys.executable, HERE.parent / "dispatcher.py", "watch"], text=True, stdout=subprocess.PIPE)
        self.addCleanup(watch.stdout.close)
        self.addCleanup(watch.wait)
        self.addCleanup(watch.kill)
        self.assertEqual(json.loads(watch.stdout.readline())["workers"]["limit"], 3)
        begin = time.monotonic()
        self.dispatch("workers", "2")
        self.assertEqual(json.loads(watch.stdout.readline())["workers"]["limit"], 2)
        self.assertLess(time.monotonic() - begin, 10)
