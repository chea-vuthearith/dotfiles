"""`dispatch at`: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_when.py'"""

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

THROWAWAY = Path(os.environ["THROWAWAY"])
REPO = Path(os.environ["HOME"]) / "repo"
NOW = datetime(2026, 12, 29, 8, 20, 30)  # a Tuesday
FORMS = {
    "Mon 9:00": "Mon 4 January 2027 09:00",
    "on friday at 10:30": "Fri 1 January 2027 10:30",
    "9:00 thurs": "Thu 31 December 2026 09:00",
    "tue 9:00": "Tue 29 December 2026 09:00",
    "tue 8:00": "Tue 5 January 2027 08:00",
    "14:00": "Tue 29 December 2026 14:00",
    "today 2pm": "Tue 29 December 2026 14:00",
    "12:15 am tomorrow": "Wed 30 December 2026 00:15",
    "tomorrow 14:00": "Wed 30 December 2026 14:00",
    "in 2 hours": "Tue 29 December 2026 10:20",
    "in 1h30m": "Tue 29 December 2026 09:50",
    "in an hour and 5 min": "Tue 29 December 2026 09:25",
    "in 3 days": "Fri 1 January 2027 08:20",
    "in a week": "Tue 5 January 2027 08:20",
    "4 January 9:00": "Mon 4 January 2027 09:00",
    "Jan 4th, 9am": "Mon 4 January 2027 09:00",
    "2027-01-04T09:00": "Mon 4 January 2027 09:00",
    "Mon 4 January 2027 09:00": "Mon 4 January 2027 09:00",
}
UNCLEAR = ("", "Mon", "9", "soon", "next mon 9:00", "4/1 9:00", "25:00", "13pm", "31 feb 9:00", "9:00 10:00", "in 2", "in 99999999999 days")
PAST = ("7:00", "today 8:20", "25 december 9:00", "2026-01-01 9:00", "in 0 minutes")


class Forms(unittest.TestCase):
    def test_a_clear_time(self):
        for text, expected in FORMS.items():
            with self.subTest(text):
                self.assertEqual(when.full(when.parse(text, NOW)), expected)

    def test_an_unclear_time_is_refused_with_an_example(self):
        for text in UNCLEAR:
            with self.subTest(text), self.assertRaisesRegex(when.Unclear, "not a clear time; .*Mon 9:00"):
                when.parse(text, NOW)

    def test_a_past_time_is_refused_with_an_example(self):
        for text in PAST:
            with self.subTest(text), self.assertRaisesRegex(when.Unclear, "is past; .*Mon 9:00"):
                when.parse(text, NOW)

    def test_a_weekday_that_is_not_that_date(self):
        with self.assertRaisesRegex(when.Unclear, "is not a Tuesday"):
            when.parse("tue 4 jan 9:00", NOW)

    def test_the_label(self):
        for text, expected in {"Mon 9:00": "Mon 09:00", "5 jan 9:00": "5 January 2027 09:00", "tue 8:00": "5 January 2027 08:00"}.items():
            self.assertEqual(when.short(when.parse(text, NOW), NOW), expected)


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


def card(key):
    return next(c for c in cards.board()["cards"] if c["id"] == key)


def command(*argv):
    """Whether `dispatch` took it, and what it printed. It also ends with 1 because no dispatcher answers its ring."""
    done = subprocess.run([sys.executable, HERE.parent / "dispatcher.py", *argv], input="", text=True, capture_output=True)
    return bool(done.stdout), done.stdout + done.stderr


def name(task):
    return task.replace(".", "-")


class At(unittest.TestCase):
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
        for issue in dispatcher.bd_json("repo", "list", "--all", "--limit", "0"):
            if issue["status"] != "closed":
                bd("update", issue["id"], "-s", "closed", "--force", *dispatcher.metadata(issue, dict.fromkeys(dispatcher.meta(issue))))

    def new(self, place, *argv):
        return bd("create", self.id().rsplit(".", 1)[-1], "-s", place, "--silent", *argv)

    def epic(self, *tasks, place="planned"):
        epic = self.new(place, "-t", "epic")
        return epic, *(bd("create", f"task {n}", "--parent", epic, "-s", s, "--silent") for n, s in enumerate(tasks))

    def at(self, key, *words):
        taken, out = command("at", key, *words)
        self.assertTrue(taken, out)
        return out

    def due(self, key, ago=60):
        """The time has come."""
        bd("update", key, "--set-metadata", f"start_at={int(time.time()) - ago}")

    def starts_later(self, key):
        """In Open with a label and no colour, and nothing starts or counts as stuck."""
        now = card(key)
        self.assertEqual((now["column"], now["red"], now["wait"]), ("open", None, None))
        self.assertTrue(now["start_at"]["label"].startswith("starts "))
        self.loop.clock = None
        self.loop.round()
        self.assertEqual((self.workers.started, self.loop.still), ([], {}))
        self.assertAlmostEqual(self.loop.clock, now["start_at"]["at"], delta=1)
        self.assertIn("Permission, ", show(key)["notes"])

    # ------------------------------------------------ each column

    def test_planned(self):
        epic, task = self.epic("planned")
        out = self.at(epic, "tomorrow 14:00")
        self.assertIn(when.full(when.parse("tomorrow 14:00", datetime.now())), out)
        self.starts_later(epic)
        self.due(epic)
        self.loop.round()
        self.assertEqual(self.workers.started, [name(task)])
        self.assertNotIn("start_at", show(epic)["metadata"])
        self.assertEqual(card(epic)["column"], "in_progress")

    def test_planned_one_task(self):
        task = self.new("planned")
        self.at(task, "in", "2", "hours")
        self.starts_later(show(task)["parent"])

    def test_planned_with_auto_approve(self):
        task = self.new("planned", "--metadata", json.dumps({"auto": "approve"}))
        self.at(task, "in 2 hours")
        self.starts_later(show(task)["parent"])

    def test_open(self):
        epic, task = self.epic("planned")
        command("go", epic)
        self.at(epic, "in 2 hours")
        self.starts_later(epic)
        self.assertIn("starts now", self.at(epic))
        self.loop.round()
        self.assertEqual(self.workers.started, [name(task)])

    def test_open_with_a_worker_that_just_started(self):
        epic, task = self.epic("planned")
        command("go", epic)
        found = dispatcher.find_card(epic)
        self.loop.round()
        with mock.patch.object(dispatcher, "find_card", return_value=found):
            dispatcher.at(epic, ["in 2 hours"])
        self.loop.round()
        self.assertEqual(self.workers.stopped, [name(task)])
        self.assertEqual(card(epic)["column"], "open")
        self.due(epic)
        self.loop.round()
        self.assertEqual(self.workers.started, [name(task)] * 2)

    def test_deferred_plan(self):
        epic, _ = self.epic("planned")
        command("move", epic, "deferred")
        self.at(epic, "in 2 hours")
        self.starts_later(epic)
        self.at(epic, "")
        now = card(epic)
        self.assertEqual((now["column"], now["from"], now["start_at"]), ("deferred", "planned", None))
        self.assertNotIn("go", show(epic)["metadata"])
        self.loop.round()
        self.assertEqual(self.workers.started, [])

    def test_deferred_by_hand_with_a_date_of_bd(self):
        epic, task = self.epic("deferred", place="deferred")
        bd("update", epic, "--defer", "+1d")
        self.at(epic, "in 2 hours")
        self.assertIsNone(show(epic).get("defer_until"))
        self.starts_later(epic)
        self.due(epic)
        self.loop.round()
        self.assertEqual(self.workers.started, [name(task)])

    def test_deferred_one_task(self):
        task = self.new("deferred")
        self.at(task, "in 2 hours")
        epic = show(task)["parent"]
        self.starts_later(epic)
        self.due(epic)
        self.loop.round()
        self.assertEqual(self.workers.started, [name(task)])

    def test_deferred_after_it_had_begun(self):
        epic, task = self.epic("planned")
        command("go", epic)
        self.loop.round()
        command("move", epic, "deferred")
        self.loop.round()
        self.workers.started.clear()
        self.at(epic, "in 2 hours")
        self.starts_later(epic)
        self.at(epic)
        self.assertEqual(card(epic)["column"], "deferred")
        self.at(epic, "in 2 hours")
        self.due(epic)
        self.loop.round()
        self.assertEqual(self.workers.started, [name(task)])

    def test_mine(self):
        key = self.new("mine")
        self.assertEqual(card(key)["red"], "Yours to do")
        bd("update", key, "--defer", "+1d")
        bd("update", key, "-s", "mine")
        self.at(key, "in 2 hours")
        now = card(key)
        self.assertEqual((now["column"], now["red"]), ("mine", None))
        self.assertTrue(now["start_at"]["label"].startswith("reminder "))
        self.due(key)
        self.assertEqual(card(key)["red"], "Reminder: yours to do")
        self.at(key)
        self.assertEqual(card(key)["red"], "Yours to do")

    def test_blocked(self):
        epic, _ = self.epic("planned")
        command("go", epic)
        self.loop.round()
        command("move", epic, "blocked", "the supplier")
        self.loop.round()
        self.workers.started.clear()
        self.at(epic, "in 2 hours")
        now = card(epic)
        self.assertEqual((now["column"], now["red"], now["wait"]), ("blocked", None, "the supplier"))
        self.assertTrue(now["start_at"]["label"].startswith("look again "))
        self.due(epic)
        self.loop.round()
        self.assertEqual((card(epic)["red"], card(epic)["column"], self.workers.started), ("Can it go on?", "blocked", []))
        command("move", epic, "in_progress")
        self.assertEqual((card(epic)["red"], card(epic)["start_at"]), (None, None))

    def test_the_reminder_sends_a_message(self):
        key = self.new("mine")
        self.at(key, "in 2 hours")
        red = dispatcher.RedCards()
        red.look()
        self.assertAlmostEqual(red.reminder, card(key)["start_at"]["at"], delta=1)
        self.due(key)
        red.look()
        self.assertIsNotNone(red.due)
        red.due = time.monotonic()
        with mock.patch.object(dispatcher, "sh", wraps=dispatcher.sh) as sh:
            red.look()
        self.assertEqual(sum(call.args[0] == "telegram-send" for call in sh.call_args_list), 1)

    def test_other_columns_and_an_unclear_time_change_nothing(self):
        begun, _ = self.epic("planned")
        command("go", begun)
        self.loop.round()
        empty, *_ = self.epic(place="deferred")
        for key in (self.new("todo"), self.new("planning"), self.new("in_review"), self.new("closed"), begun, empty):
            before = show(key)
            taken, out = command("at", key, "in 2 hours")
            self.assertFalse(taken, out)
            self.assertEqual(show(key), before)
            self.assertIsNone(card(key)["ask_time"])
        epic, _ = self.epic("planned")
        for text in ("soon", "2020-01-01 9:00"):
            taken, out = command("at", epic, text)
            self.assertFalse(taken)
            self.assertIn("Mon 9:00", out)
        self.assertEqual((card(epic)["column"], card(epic)["ask_time"]), ("planned", "When may it start?"))

    # ------------------------------------------------ when it starts

    def test_a_missed_time(self):
        epic, task = self.epic("planned")
        self.at(epic, "in 2 hours")
        self.due(epic, ago=3 * 24 * 3600)
        self.loop.waiting.free()
        self.loop = dispatcher.Dispatcher(self.workers)  # the server is back
        self.loop.waiting.take()
        self.addCleanup(self.loop.waiting.free)
        self.loop.go_on()
        self.loop.round()
        self.assertEqual(self.workers.started, [name(task)])

    def test_first_in_line_and_interrupts_nobody(self):
        busy, first = self.epic("planned")
        command("go", busy)
        with mock.patch.object(dispatcher, "max_workers", return_value=1):
            self.loop.round()
            urgent, _ = self.epic("planned")
            bd("update", show(urgent)["id"], "-p", "0")
            for child in dispatcher.bd_json("repo", "list", "--parent", urgent, "--limit", "0", "--all"):
                bd("update", child["id"], "-p", "0")
            command("go", urgent)
            epic, task = self.epic("planned")
            self.at(epic, "in 2 hours")
            self.due(epic)
            self.loop.round()
            self.assertEqual((self.workers.started, self.workers.stopped), ([name(first)], []))
            self.assertEqual(card(epic)["column"], "open")
            command("move", busy, "deferred")
            self.loop.round()
        self.assertEqual(self.workers.started, [name(first), name(task)])

    def test_dependencies_still_count(self):
        other, _ = self.epic("planned")
        epic, _ = self.epic("planned")
        bd("dep", "add", epic, other)
        self.at(epic, "in 2 hours")
        self.due(epic)
        self.loop.round()
        self.assertEqual(self.workers.started, [])
        self.assertIn("waits for", card(epic)["wait"])

    def test_a_card_that_needs_one_with_a_time_is_not_stuck(self):
        other, _ = self.epic("planned")
        epic, _ = self.epic("planned")
        bd("dep", "add", epic, other)
        self.at(other, "in 2 hours")
        command("go", epic)
        self.loop.round()
        self.assertEqual((self.workers.started, self.loop.still), ([], {}))

    def test_a_date_of_bd_is_not_stuck(self):
        epic, task = self.epic("planned")
        command("go", epic)
        bd("update", task, "--defer", "+1d")
        bd("update", task, "-s", "open")  # bd puts it in deferred
        self.loop.round()
        self.assertEqual((self.workers.started, self.loop.still), ([], {}))
        self.assertAlmostEqual(self.loop.clock, time.time() + 24 * 3600, delta=3700)

    # ------------------------------------------------ taken back

    def test_removed_from_planned(self):
        epic, task = self.epic("planned")
        self.at(epic, "in 2 hours")
        self.at(epic, "in 3 hours")
        self.at(epic)
        now = card(epic)
        self.assertEqual((now["column"], now["start_at"], show(task)["status"]), ("planned", None, "planned"))
        self.assertNotIn("go", show(epic)["metadata"])
        self.assertIn("Permission taken back", show(epic)["notes"])

    def test_undo(self):
        epic, _ = self.epic("planned")
        self.at(epic, "in 2 hours")
        command("undo", epic)
        self.assertEqual(card(epic)["column"], "planned")
        command("move", epic, "deferred")
        self.at(epic, "in 2 hours")
        command("undo", epic)
        self.assertEqual((card(epic)["column"], card(epic)["from"]), ("deferred", "planned"))

    def test_put_away_and_back_keeps_the_time(self):
        epic, _ = self.epic("planned")
        self.at(epic, "in 2 hours")
        command("move", epic, "deferred")
        self.assertIsNone(card(epic)["start_at"])
        command("undo", epic)
        self.starts_later(epic)

    def test_go_starts_it_now(self):
        epic, task = self.epic("planned")
        self.at(epic, "in 2 hours")
        command("go", epic)
        self.loop.round()
        self.assertEqual(self.workers.started, [name(task)])


if __name__ == "__main__":
    unittest.main()
