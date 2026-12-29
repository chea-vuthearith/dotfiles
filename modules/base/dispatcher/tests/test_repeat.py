"""`dispatch at CARD every ...`: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_repeat.py'"""

import json
import os
import subprocess
import sys
import time
import unittest
from datetime import datetime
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
import when  # noqa: E402

REPO = Path(os.environ["HOME"]) / "repo"
DAY = 24 * 3600
NOW = datetime(2026, 12, 29, 8, 20, 30)  # a Tuesday
RULES = {
    "every Monday 9:00": ("every Monday 09:00", "Mon 4 January 2027 09:00"),
    "Every tue at 8am": ("every Tuesday 08:00", "Tue 5 January 2027 08:00"),
    "every tue 8:21": ("every Tuesday 08:21", "Tue 29 December 2026 08:21"),
    "every day 8:00": ("every day 08:00", "Wed 30 December 2026 08:00"),
    "9:00 every day": ("every day 09:00", "Tue 29 December 2026 09:00"),
    "every month on the 1st 9:00": ("every month on the 1st 09:00", "Fri 1 January 2027 09:00"),
    "every month on the 29th, 8:00": ("every month on the 29th 08:00", "Fri 29 January 2027 08:00"),
}
UNCLEAR = ("every", "every Monday", "every 9:00", "every week 9:00", "every day 25:00", "every month 9:00", "every month on the 32nd 9:00", "every other day 9:00")


class Rules(unittest.TestCase):
    def test_a_clear_rule_which_also_reads_itself(self):
        for text, (rule, at) in RULES.items():
            with self.subTest(text):
                for written in (text, rule):
                    found = when.every(written, NOW)
                    self.assertEqual((found[0], when.full(found[1])), (rule, at))

    def test_an_unclear_rule(self):
        for text in UNCLEAR:
            with self.subTest(text), self.assertRaisesRegex(when.Unclear, "every Monday 9:00"):
                when.every(text, NOW)

    def test_a_shorter_month_has_the_round_on_its_last_day(self):
        at = datetime(2027, 1, 31, 9, 0)
        found = []
        for _ in range(3):
            at = when.every("every month on the 31st 9:00", at)[1]
            found.append((at.month, at.day))
        self.assertEqual(found, [(2, 28), (3, 31), (4, 30)])


class FakeWorkers:
    def __init__(self):
        self.jobs = {}
        self.started = []
        self.stopped = []

    def start(self, worker, prompt, role, strong, events):
        self.jobs[worker] = worker
        self.started.append(worker.rpartition("-")[0])

    def wake(self, worker, message, events):
        self.start(worker, message, None, None, events)
        return True

    def stop(self, worker):
        self.stopped.append(self.jobs.pop(worker).rpartition("-")[0])

    def own_job(self, worker):
        return False


def bd(*argv):
    return dispatcher.bd("repo", *argv).strip()


def show(issue):
    return dispatcher.bd_json("repo", "show", issue)[0]


def every_issue():
    return dispatcher.bd_json("repo", "list", "--all", "--limit", "0")


def card(key):
    return next(c for c in cards.board()["cards"] if c["id"] == key)


def command(*argv):
    """Whether `dispatch` took it, and what it printed. It also ends with 1 because no dispatcher answers its ring."""
    done = subprocess.run([sys.executable, HERE.parent / "dispatcher.py", *argv], input="", text=True, capture_output=True)
    return bool(done.stdout), done.stdout + done.stderr


def name(task):
    return task.replace(".", "-")


class Repeat(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        dispatcher.sh("git", "init", "-q", "-b", "main", str(REPO))
        dispatcher.git(REPO, "commit", "-q", "--allow-empty", "-m", "start")
        dispatcher.sh("bd", "create", "first", "-s", "dropped", "--silent", cwd=REPO)

    def setUp(self):
        self.workers = FakeWorkers()
        self.loop = dispatcher.Dispatcher(self.workers)
        for profile in dispatcher.PROFILES:
            (dispatcher.RUNTIME / profile).mkdir(parents=True, exist_ok=True)
        self.loop.waiting.take()
        self.addCleanup(self.loop.waiting.free)
        self.addCleanup(self.close_all)

    def close_all(self):
        for issue in every_issue():
            if issue["status"] != "closed":
                bd("update", issue["id"], "-s", "closed", "--force", *dispatcher.metadata(issue, dict.fromkeys(dispatcher.meta(issue))))

    def epic(self, *tasks, place="planned"):
        epic = bd("create", self.id().rsplit(".", 1)[-1], "-s", place, "-t", "epic", "--silent")
        return epic, *(bd("create", f"task {n}", "--parent", epic, "-s", s, "--silent") for n, s in enumerate(tasks))

    def at(self, key, *words):
        taken, out = command("at", key, *words)
        self.assertTrue(taken, out)
        return out

    def due(self, key, ago=60):
        bd("update", key, "--set-metadata", f"start_at={int(time.time()) - ago}")

    def rounds(self):
        """The loop looks twice, as a copy starts in the round after it was made."""
        self.loop.round()
        self.loop.round()

    def copies(self, key):
        found = [i for i in every_issue() if dispatcher.meta(i).get("copy_of") == key]
        return [i["id"] for i in sorted(found, key=lambda i: i["metadata"]["round_at"])]

    def waits(self, key):
        """In Open with its label and no colour, for a round that is still to come."""
        now = card(key)
        self.assertEqual((now["column"], now["red"], now["wait"]), ("open", None, None))
        self.assertTrue(now["start_at"]["label"].startswith("repeats, next "))
        self.assertGreater(now["start_at"]["at"], time.time())

    # ------------------------------------------------ a round

    def test_a_round_is_a_copy_with_the_open_tasks(self):
        epic, first, second, done, ask, _ = self.epic("planned", "planned", "planned", "mine", "todo")
        bd("update", epic, "--append-notes", "He allows a merge.", "--set-metadata", "finish=merge", "--add-label", "chore")
        bd("comments", "add", epic, "look at the log too")
        bd("update", second, "--set-metadata", "check=true", "--append-notes", "a hint", "--acceptance", "it works", "-d", "what to do", "-p", "1")
        bd("dep", "add", second, first)
        bd("dep", "add", second, done)
        bd("dep", "add", ask, second)
        self.assertIn("repeats every Monday 09:00, first Mon ", self.at(epic, "every Monday 9:00"))
        bd("close", done, "--force")
        self.rounds()
        self.assertEqual((self.workers.started, self.copies(epic)), ([], []))
        self.waits(epic)
        self.assertEqual(card(epic)["repeat"], "every Monday 09:00")

        self.due(epic)
        self.rounds()
        (copy,) = self.copies(epic)
        self.assertEqual(self.workers.started, [name(f"{copy}.1")])
        self.waits(epic)
        self.assertEqual({show(t)["status"] for t in (first, second)}, {"open"})
        made = show(copy)
        m = made["metadata"]
        self.assertEqual((m["go"], m["finish"], made["labels"]), ("merge", "merge", ["chore"]))
        self.assertFalse({"repeat", "dated", "making", "start_at"} & m.keys())
        self.assertIn("He allows a merge.", made["notes"])
        self.assertIn(f"of {epic}, which the user set to repeat every Monday 09:00", made["notes"])
        self.assertEqual([c["text"] for c in card(copy)["comments"]], ["look at the log too"])
        issues = {i["id"]: i for i in cards.read_issues("repo")}
        self.assertIn((epic, "related"), [(d["depends_on_id"], d["type"]) for d in issues[copy]["dependencies"]])
        self.assertEqual([(t["title"], t["state"]) for t in card(copy)["tasks"]], [("task 1", "open"), ("task 0", "in_progress"), ("task 3", "mine")])
        task = issues[f"{copy}.2"]
        self.assertEqual((task["description"], task["acceptance_criteria"], task["notes"], task["priority"]), ("what to do", "it works", "a hint", 1))
        self.assertEqual(task["metadata"], {"check": True})
        self.assertEqual(set(dispatcher.blockers(task)), {f"{copy}.1", done})
        self.assertEqual(dispatcher.blockers(issues[f"{copy}.3"]), [f"{copy}.2"])

    def test_a_round_is_skipped_until_the_last_copy_is_closed_or_dropped(self):
        epic, _ = self.epic("planned")
        self.at(epic, "every day 8:00")
        self.due(epic, ago=3 * DAY)
        self.rounds()
        (first,) = self.copies(epic)
        for place in ("in_progress", "in_review", "deferred", "blocked"):
            bd("update", first, "-s", place)
            self.due(epic, ago=2 * DAY)
            self.loop.round()
            self.assertEqual(self.copies(epic), [first])
            self.assertIn(f"{first} is still in {cards.NAMES[place]}", show(epic)["notes"].splitlines()[-1])
            self.waits(epic)
        bd("update", first, "-s", "dropped")
        self.due(epic, ago=DAY)
        self.loop.round()
        _, second = self.copies(epic)
        self.assertNotIn("skipped", show(second)["notes"])
        bd("close", second, "--force")
        self.due(epic)
        self.loop.round()
        self.assertEqual(len(self.copies(epic)), 3)

    def test_a_server_that_was_off_over_two_rounds_makes_one_copy(self):
        epic, _ = self.epic("planned")
        self.at(epic, "every Monday 9:00")
        self.due(epic, ago=15 * DAY)
        self.loop.waiting.free()
        self.loop = dispatcher.Dispatcher(self.workers)
        self.loop.waiting.take()
        self.addCleanup(self.loop.waiting.free)
        self.loop.go_on()
        self.rounds()
        self.loop.round()
        self.assertEqual(len(self.copies(epic)), 1)
        self.assertEqual(len(self.workers.started), 1)
        self.waits(epic)

    def test_a_copy_is_first_in_line(self):
        busy, first = self.epic("planned")
        command("go", busy)
        with mock.patch.object(dispatcher, "max_workers", return_value=1):
            self.loop.round()
            urgent, task = self.epic("planned")
            bd("update", task, "-p", "0")
            command("go", urgent)
            epic, _ = self.epic("planned")
            self.at(epic, "every day 8:00")
            self.due(epic)
            self.rounds()
            self.assertEqual(self.workers.started, [name(first)])
            command("move", busy, "deferred")
            self.rounds()
        (copy,) = self.copies(epic)
        self.assertEqual(self.workers.started, [name(first), name(f"{copy}.1")])

    def test_a_crash_while_a_copy_is_made(self):
        epic, *_ = self.epic("planned", "planned")
        self.at(epic, "every day 8:00")
        self.due(epic)
        real = dispatcher.bd

        def stop_at(word):
            def bd_that_stops(name, *argv, stdin=None):
                if word in argv:
                    raise KeyboardInterrupt
                return real(name, *argv, stdin=stdin)

            return mock.patch.object(dispatcher, "bd", bd_that_stops)

        for word in ("import", "making"):  # before the tasks are there, and before it is released
            with stop_at(word), self.assertRaises(KeyboardInterrupt):
                self.loop.round()
            self.assertEqual(card(self.copies(epic)[0])["column"], "planning")
        with mock.patch.object(self.loop, "update", side_effect=lambda issue, *a, **f: None if issue["id"] == epic else dispatcher.Dispatcher.update(self.loop, issue, *a, **f)):
            self.loop.round()  # released, but the card does not know its next round
        self.rounds()
        (copy,) = self.copies(epic)
        self.assertEqual(len(card(copy)["tasks"]), 2)
        self.assertNotIn("skipped", show(epic).get("notes", ""))
        self.waits(epic)

    def test_a_card_without_open_tasks_skips(self):
        epic, task = self.epic("planned")
        self.at(epic, "every day 8:00")
        bd("close", task, "--force")
        self.due(epic)
        self.loop.round()
        self.assertEqual(self.copies(epic), [])
        self.assertIn("no open tasks", show(epic)["notes"])
        self.waits(epic)

    def test_another_profile_makes_no_copy(self):
        epic, _ = self.epic("planned")
        bd("update", epic, "--set-metadata", "runs_on=personal", "--set-metadata", "profile=personal")
        self.at(epic, "every day 8:00")
        self.due(epic)
        self.rounds()
        self.assertEqual(self.copies(epic), [])
        with mock.patch.object(dispatcher, "PROFILE", "personal"):
            self.loop.round()
        self.assertEqual(show(*self.copies(epic))["metadata"]["runs_on"], "personal")

    # ------------------------------------------------ set and stopped

    def test_stopping_leaves_a_running_copy_alone(self):
        epic, task = self.epic("planned")
        self.at(epic, "every day 8:00")
        self.due(epic)
        self.rounds()
        (copy,) = self.copies(epic)
        before = show(f"{copy}.1")
        self.at(epic)
        now = card(epic)
        self.assertEqual((now["column"], now["start_at"], now["repeat"], show(task)["status"]), ("planned", None, None, "planned"))
        self.assertIn("Permission taken back", show(epic)["notes"])
        self.rounds()
        self.assertEqual((self.workers.stopped, card(copy)["column"]), ([], "in_progress"))
        self.assertEqual(show(f"{copy}.1")["metadata"], before["metadata"])
        self.assertEqual(self.copies(epic), [copy])

    def test_stopped_goes_to_planned_from_every_column(self):
        released, _ = self.epic("planned")
        self.at(released, "in 2 hours")
        put_off, _ = self.epic("planned")
        command("move", put_off, "deferred")
        loose = bd("create", "loose", "-s", "deferred", "--silent")
        for key in (released, put_off, loose):
            self.at(key, "every day 8:00")
            home = show(key).get("parent", key)
            self.waits(home)
            self.at(home, "")
            now = card(home)
            self.assertEqual((now["column"], now["repeat"], now["start_at"]), ("planned", None, None))

    def test_one_time_instead(self):
        epic, task = self.epic("planned")
        self.at(epic, "every day 8:00")
        self.at(epic, "in 2 hours")
        self.assertIsNone(card(epic)["repeat"])
        self.due(epic)
        self.loop.round()
        self.assertEqual((self.workers.started, self.copies(epic)), ([name(task)], []))

    def test_go_starts_the_card_itself_and_ends_the_repeat(self):
        epic, task = self.epic("planned")
        self.at(epic, "every day 8:00")
        command("go", epic)
        self.loop.round()
        self.assertEqual((self.workers.started, card(epic)["repeat"]), ([name(task)], None))

    def test_put_away_makes_no_copies(self):
        epic, _ = self.epic("planned")
        self.at(epic, "every day 8:00")
        command("move", epic, "deferred")
        self.due(epic)
        self.rounds()
        self.assertEqual(self.copies(epic), [])
        command("undo", epic)
        self.rounds()
        self.assertEqual(len(self.copies(epic)), 1)

    def test_refused_where_it_can_not_repeat(self):
        begun, _ = self.epic("planned")
        command("go", begun)
        self.loop.round()
        command("move", begun, "deferred")
        self.loop.round()
        planned, _ = self.epic("planned")
        for key, text in ((begun, "every day 8:00"), (bd("create", "ask", "-s", "mine", "--silent"), "every day 8:00"), (planned, "every 8:00")):
            before = show(key)
            taken, out = command("at", key, text)
            self.assertFalse(taken, out)
            self.assertEqual(show(key), before)


if __name__ == "__main__":
    unittest.main()
