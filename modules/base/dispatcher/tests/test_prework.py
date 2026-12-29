"""Briefs on ideas: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_prework.py'"""

import contextlib
import io
import json
import os
import subprocess
import sys
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from isolate import isolate

HERE = Path(__file__).resolve().parent
isolate()
os.environ.setdefault("DISPATCHER_PROFILE", "default")
os.environ["DISPATCHER_MIN_FREE_MB"] = "0"
sys.path[:0] = [str(HERE.parent), str(HERE)]
sys.dont_write_bytecode = True
import cards  # noqa: E402
import dispatcher  # noqa: E402
from test_preparer import CALL, OMP, REPO, FakeWorkers, bd, field, name_of, show  # noqa: E402

BRIEF = "## What exists\n\nNothing yet."


class Workers(FakeWorkers):
    def stop_running(self):
        pass


class Prework(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        dispatcher.sh("git", "init", "-q", "-b", "main", str(REPO))
        dispatcher.git(REPO, "commit", "-q", "--allow-empty", "-m", "start")

    def setUp(self):
        for profile in dispatcher.PROFILES:
            (dispatcher.RUNTIME / profile).mkdir(parents=True, exist_ok=True)
        dispatcher.PREWORKED.unlink(missing_ok=True)
        dispatcher.WORKERS.write_text("3")
        self.service()

    def service(self):
        """A dispatcher that has just started."""
        if hasattr(self, "loop"):
            self.loop.waiting.free()
        self.workers = Workers()
        self.loop = dispatcher.Dispatcher(self.workers)
        self.loop.waiting.take()
        self.addCleanup(self.loop.waiting.free)

    def round(self):
        """Rounds until nothing asks for another one, as run() does."""
        for _ in range(10):
            while not self.loop.events.empty():
                self.loop.events.get()
            self.loop.round()
            if self.loop.events.empty():
                return
        self.fail("the rounds do not end")

    def create(self, *argv):
        issue = bd("create", self.id().rsplit(".", 1)[-1], "--silent", *argv)
        clear = [word for key in ("job", "state", "worker") for word in ("--unset-metadata", key)]
        self.addCleanup(bd, "update", issue, "-s", "closed", "--force", *clear)
        return issue

    def idea(self, *argv):
        return self.create("-s", "todo", *argv)

    def feature(self, *argv):
        """A released feature and its one task."""
        epic = self.create("-t", "epic", "-s", "planned")
        task = self.create("--parent", epic, "-s", "planned", *argv)
        dispatcher.go(epic, None)
        return epic, task

    def end(self, issue, line, brief=None):
        if brief:
            bd("update", issue, "--metadata", json.dumps({"brief": brief}))
        self.loop.ended[field(issue, "worker")] = line
        self.workers.jobs.pop(field(issue, "worker"), None)
        self.round()

    def ideas_started(self):
        return [issue for issue, _ in self.workers.started]

    def test_writes_one_brief_until_the_text_changes(self):
        idea = self.idea("-d", "the first text", "-l", "mine-too")
        self.round()
        self.assertEqual(self.workers.started, [(idea, "preparer")])
        self.assertIn(f"Worktree: {REPO}\nCard: {idea}\nThis card is an idea", self.workers.prompts[field(idea, "worker")])
        self.end(idea, f"done {idea}", BRIEF)
        card = dispatcher.find_card(idea).card
        self.assertEqual((card["column"], card["brief"], card["red"]), ("todo", BRIEF, None))
        self.assertEqual(sorted(card["tags"]), ["mine-too", "preworked"])
        self.assertEqual([field(idea, key) for key in ("job", "worker", "state", "studies")], [None] * 4)
        bd("update", idea, "-p", "1", "--append-notes", "a note is not the text")
        self.service()
        self.round()
        self.assertEqual(self.workers.started, [])
        bd("update", idea, "-d", "another text")
        self.round()
        self.assertEqual(self.workers.started, [(idea, "preparer")])
        self.assertEqual((field(idea, "brief"), show(idea)["labels"]), (None, ["mine-too"]))  # that one was about the old text

    def test_a_change_meanwhile_counts(self):
        idea = self.idea()
        self.round()
        bd("update", idea, "-d", "changed while it was studied")
        self.end(idea, f"done {idea}", BRIEF)
        self.assertEqual(self.ideas_started(), [idea, idea])

    def test_one_at_a_time(self):
        later, first = self.idea("-p", "3"), self.idea("-p", "1")
        self.round()
        self.assertEqual(self.ideas_started(), [first])
        self.end(first, f"done {first}", BRIEF)
        self.assertEqual(self.ideas_started(), [first, later])

    def test_one_at_a_time_over_all_profiles(self):
        other = self.idea()
        fields = ("job=prework", "profile=personal", "runs_on=personal", "worker=other-1", "state=running", "since=1")
        bd("update", other, *(f"--set-metadata={f}" for f in fields))
        idea = self.idea()
        self.round()
        self.assertEqual((self.workers.started, self.workers.stopped, field(other, "state")), ([], [], "running"))
        bd("update", other, "-s", "closed", "--unset-metadata", "job", "--unset-metadata", "state")
        self.round()
        self.assertEqual(self.ideas_started(), [idea])

    def test_three_a_day_also_after_a_restart(self):
        for _ in range(5):
            self.idea()
        for n in range(1, 4):
            self.service()
            self.round()
            self.assertEqual(len(self.workers.started), 1, n)
            idea = self.workers.started[0][0]
            self.end(idea, f"done {idea}", BRIEF)
            self.assertLessEqual(len(self.workers.started), 2)
            if len(self.workers.started) == 2:  # stopped with the service, so it goes on and is not counted again
                self.workers.jobs.clear()
                running = self.workers.started[1][0]
                bd("update", running, "--unset-metadata", "worker", "--unset-metadata", "state")
        self.service()
        self.round()
        self.assertEqual(self.workers.started, [])
        self.assertEqual(dispatcher.preworks_today(), 3)
        midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        self.assertEqual(self.loop.clock, midnight.timestamp())
        dispatcher.PREWORKED.write_text(f"{datetime.now() - timedelta(days=1):%Y-%m-%d} 3")
        self.round()
        self.assertEqual(len(self.workers.started), 1)

    def test_never_on_the_personal_list(self):
        idea = dispatcher.sh("bd", "@personal", "create", "Water the plants", "-s", "todo", "--silent").strip()
        self.addCleanup(dispatcher.sh, "bd", "@personal", "close", idea, "--force")
        self.round()
        self.assertEqual(self.workers.started, [])
        self.assertNotIn("job", dispatcher.meta(dispatcher.bd_json("personal", "show", idea)[0]))

    def test_nothing_while_a_card_is_in_open(self):
        idea = self.idea()
        need = self.create("-s", "deferred")
        epic, _ = self.feature("--deps", need)
        bd("update", epic, "--set-metadata", "profile=personal", "--set-metadata", "runs_on=personal")
        self.assertEqual(dispatcher.find_card(epic).card["column"], "open")
        self.round()
        self.assertEqual(self.workers.started, [])
        bd("update", epic, "--set-metadata", f"start_at={int(time.time()) + 3600}")  # not work for now
        self.round()
        self.assertEqual(self.ideas_started(), [idea])

    def test_nothing_while_a_worker_runs_elsewhere(self):
        self.idea()
        epic, task = self.feature()
        bd("update", epic, "--set-metadata", "profile=personal", "--set-metadata", "runs_on=personal")
        bd("update", task, "-s", "in_progress", *(f"--set-metadata={f}" for f in ("worker=other-1", "state=running", "since=1")))
        self.round()
        self.assertEqual(self.workers.started, [])

    def test_approved_work_stops_it(self):
        idea = self.idea("-p", "0")
        self.round()
        epic, task = self.feature("-p", "4")
        self.round()
        self.assertEqual(self.workers.stopped, [idea])  # although there are free places
        self.assertEqual(self.workers.started, [(idea, "preparer"), (name_of(task), "worker")])
        self.assertEqual((field(idea, "state"), show(idea)["status"]), ("parked", "todo"))
        self.round()
        self.assertEqual(self.workers.woken, [])
        bd("update", epic, "-s", "deferred")
        self.round()
        self.assertEqual((self.workers.woken, dispatcher.preworks_today()), ([idea], 1))

    def test_work_of_another_profile_stops_it(self):
        idea = self.idea()
        self.round()
        epic, _ = self.feature()
        bd("update", epic, "--set-metadata", "profile=personal", "--set-metadata", "runs_on=personal")
        self.round()
        self.assertEqual((self.workers.stopped, field(idea, "state")), ([idea], "parked"))

    def test_the_user_takes_the_idea(self):
        dropped, planned = self.idea("-p", "0"), self.idea("-p", "1")
        self.round()
        bd("update", dropped, "-s", "dropped")
        self.round()
        self.assertEqual((self.workers.stopped, field(dropped, "job")), ([dropped], None))
        self.assertEqual(self.ideas_started(), [dropped, planned])
        with contextlib.redirect_stdout(io.StringIO()):
            dispatcher.plan(planned, "-", False)
        self.round()
        self.assertEqual(self.workers.stopped, [dropped, planned])
        self.assertEqual((show(planned)["status"], field(planned, "job"), field(planned, "worker")), ("planning", None, None))

    def test_a_restart_wakes_it(self):
        idea = self.idea()
        self.round()
        self.service()
        self.loop.wake_interrupted()
        self.round()
        self.assertEqual((self.workers.woken, self.workers.started, dispatcher.preworks_today()), ([idea], [], 1))

    def test_a_failure_is_no_question_and_not_repeated(self):
        failed, silent = self.idea("-p", "0"), self.idea("-p", "1")
        self.round()
        self.end(failed, f"failed {failed}")
        self.assertEqual(self.ideas_started(), [failed, silent])
        self.end(silent, f"done {silent}")  # without a brief
        self.assertEqual(self.workers.woken, [silent])
        self.end(silent, "I am finished")
        self.assertEqual(len(self.workers.started), 2)
        for idea in (failed, silent):
            self.assertEqual((show(idea).get("labels"), field(idea, "job"), field(idea, "state")), (None, None, None))
            self.assertEqual(json.loads(bd("list", "--all", "--parent", idea, "--json") or "[]"), [])

    def test_a_failed_start_is_tried_again_and_counts_once(self):
        idea = self.idea()
        with mock.patch.object(self.workers, "start", side_effect=RuntimeError("no session")):
            self.round()
            self.round()
        self.assertEqual((field(idea, "job"), field(idea, "state"), dispatcher.preworks_today()), ("prework", None, 1))
        self.round()
        self.assertEqual((self.ideas_started(), dispatcher.preworks_today()), ([idea], 1))

    def test_nothing_during_a_pause_or_a_limit(self):
        idea = self.idea()
        self.addCleanup(dispatcher.PAUSED.unlink, missing_ok=True)
        self.addCleanup(dispatcher.set_limit, "default", None)
        dispatcher.PAUSED.touch()
        self.round()
        dispatcher.PAUSED.unlink()
        dispatcher.set_limit("default", int(time.time()) + 3600)
        self.round()
        self.assertEqual((self.workers.started, dispatcher.preworks_today()), ([], 0))
        dispatcher.set_limit("default", None)
        self.round()
        self.assertEqual(self.ideas_started(), [idea])
        dispatcher.PAUSED.touch()
        self.round()
        self.assertEqual((self.workers.stopped, field(idea, "state")), ([idea], "paused"))
        dispatcher.PAUSED.unlink()
        self.round()
        self.assertEqual((self.workers.woken, dispatcher.preworks_today()), ([idea], 1))

    def test_the_tool_writes_the_brief_only_on_its_card(self):
        idea, other = self.idea(), self.idea()

        def call(**given):
            argv = [str(OMP / "extensions/preparer.ts"), "preparer", f"Worktree: {REPO}\nCard: {idea}\n", "card", json.dumps({"action": "brief"} | given)]
            return json.loads(subprocess.run(["bun", "-e", CALL, *argv], text=True, capture_output=True, check=True).stdout)

        for text in (BRIEF, "1.20"):
            self.assertIn("ran", call(text=text))
            self.assertEqual(field(idea, "brief"), text)
        self.assertIn("needs `text`", call(text=" ")["failed"])
        self.assertIn("only on your card", call(id=other, text=BRIEF)["failed"])
        self.assertIsNone(field(other, "brief"))

    def test_a_card_without_a_brief(self):
        idea = self.idea()
        self.assertIsNone(next(c for c in cards.board()["cards"] if c["id"] == idea)["brief"])


if __name__ == "__main__":
    unittest.main()
