"""Telegram when a card turns red: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_notify.py'"""

import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from isolate import isolate

HERE = Path(__file__).resolve().parent
isolate()
os.environ.setdefault("DISPATCHER_PROFILE", "default")
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True
import dispatcher  # noqa: E402

THROWAWAY = Path(os.environ["THROWAWAY"])
REPO = Path(os.environ["HOME"]) / "repo"
SENT = THROWAWAY / "sent"  # what the stub got, each message ended by a line with ---
BROKEN = THROWAWAY / "no-network"
STATE = dispatcher.STATES / "red.json"


def bd(*argv):
    return dispatcher.bd("repo", *argv).strip()


def told(*red):
    """The message for these cards, each (title, what he must do)."""
    return "\n\n".join(f"🔴 repo\n{title}\n{must}" for title, must in red)


class Notify(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stub = THROWAWAY / "bin/telegram-send"
        stub.write_text(f"#!{shutil.which('bash')}\n[[ -e $THROWAWAY/no-network ]] && exit 1\n{{ cat; echo; echo ---; }} >>$THROWAWAY/sent\n")
        assert shutil.which("telegram-send") == str(stub), "the real telegram-send would run"
        dispatcher.sh("git", "init", "-q", "-b", "main", str(REPO))
        dispatcher.sh("bd", "create", "first", "-s", "dropped", "--silent", cwd=REPO)

    def setUp(self):
        SENT.write_text("")
        for path in (STATE, BROKEN, dispatcher.PAUSED):
            path.unlink(missing_ok=True)
        for profile in dispatcher.PROFILES:
            (dispatcher.RUNTIME / profile).mkdir(parents=True, exist_ok=True)
        self.now = 1000.0
        self.restart()
        self.look()  # the first look after the deploy

    def restart(self):
        self.reds = dispatcher.RedCards()

    def look(self, later=0):
        self.now += later
        with mock.patch.object(dispatcher.time, "monotonic", lambda: self.now), mock.patch.object(dispatcher, "sh", self.sh):
            return self.reds.look()

    @staticmethod
    def sh(*argv, cwd=None, timeout=300, stdin=None):  # without the faked clock
        done = subprocess.run(argv, cwd=cwd, input=stdin, text=True, capture_output=True)
        if done.returncode:
            raise dispatcher.CommandError(done.stderr)
        return done.stdout

    def pass_a_minute(self):
        self.look()
        self.look(60)

    def sent(self):
        return SENT.read_text().split("\n---\n")[:-1]

    def card(self, title, place="in_review", *argv):
        key = bd("create", title, "-s", place, "--silent", *argv)
        self.addCleanup(bd, "update", key, "-s", "closed", "--force")
        return key

    def move(self, key, place):
        bd("update", key, "-s", place)

    def test_project_title_and_what_to_do(self):
        epic = self.card("A feature", "open", "-t", "epic")
        bd("update", epic, "--set-metadata", "go=review")
        self.pass_a_minute()
        self.assertEqual(self.sent(), [])
        self.card("1 or 2?", "mine", "--parent", epic)
        self.pass_a_minute()
        self.assertEqual(self.sent(), [told(("A feature", "1 or 2?"))])

    def test_red_within_a_minute_shares_a_message(self):
        self.card("One")
        self.look()
        self.card("Two")
        self.look(59)
        self.assertEqual(self.sent(), [])
        self.look(1)
        message, = self.sent()
        look = "Look at the result"
        self.assertEqual(sorted(message.split("\n\n")), [told(("One", look)), told(("Two", look))])
        self.card("Three")
        self.pass_a_minute()
        self.assertEqual(self.sent()[1:], [told(("Three", look))])

    def test_once_while_it_stays_red(self):
        epic = self.card("Stays", "open", "-t", "epic")
        bd("update", epic, "--set-metadata", "go=review")
        self.card("first question", "mine", "--parent", epic)
        self.pass_a_minute()
        self.card("second question", "mine", "--parent", epic)
        self.pass_a_minute()
        self.assertEqual(len(self.sent()), 1)

    def test_once_for_something_dropped(self):
        gone = self.card("Gone", "planned", "-t", "epic")
        needed = bd("create", "needed", "--parent", gone, "-s", "planned", "--silent")
        epic = self.card("Waits", "planned", "-t", "epic")
        bd("create", "task", "--parent", epic, "-s", "planned", "--deps", needed, "--silent")
        self.move(gone, "dropped")
        self.pass_a_minute()
        must = "Waits for what was dropped: Gone. Drop this too or remove the dependency"
        self.assertEqual(self.sent(), [told(("Waits", must))])
        dispatcher.go(epic, "review")
        self.pass_a_minute()
        self.pass_a_minute()
        self.assertEqual(len(self.sent()), 1)

    def test_nothing_for_a_task_in_todo_that_needs_something_dropped(self):
        gone = self.card("Gone", "dropped")
        epic = self.card("Goes on", "open", "-t", "epic")
        bd("update", epic, "--set-metadata", "go=review")
        bd("create", "goes on", "--parent", epic, "-s", "open", "--silent")
        later = bd("create", "later", "--parent", epic, "-s", "todo", "--deps", gone, "--silent")
        self.pass_a_minute()
        self.assertEqual(self.sent(), [])
        self.move(later, "open")
        self.pass_a_minute()
        self.assertEqual(self.sent(), [told(("Goes on", "Waits for what was dropped: Gone. Drop this too or remove the dependency"))])

    def test_again_after_it_was_not_red(self):
        key = self.card("Back")
        self.pass_a_minute()
        self.move(key, "in_progress")
        self.look()
        self.move(key, "in_review")
        self.pass_a_minute()
        self.assertEqual(len(self.sent()), 2)

    def test_not_again_after_a_restart(self):
        self.card("Known")
        self.pass_a_minute()
        self.restart()
        self.pass_a_minute()
        self.assertEqual(len(self.sent()), 1)

    def test_a_restart_within_the_minute_loses_nothing(self):
        self.card("Waiting")
        self.look()
        self.restart()
        self.pass_a_minute()
        self.assertEqual(len(self.sent()), 1)

    def test_no_message_for_what_was_red_at_the_first_deploy(self):
        STATE.unlink()
        self.card("Old")
        self.restart()
        self.pass_a_minute()
        self.assertEqual(self.sent(), [])
        self.card("New")
        self.pass_a_minute()
        self.assertEqual(self.sent(), [told(("New", "Look at the result"))])

    def test_a_list_that_cannot_be_read(self):
        import cards

        def broken(name):
            raise dispatcher.CommandError("no server")

        old = self.card("Old")
        STATE.unlink()
        self.restart()
        with mock.patch.object(cards, "read_issues", broken):
            self.assertFalse(self.look())
        self.pass_a_minute()
        self.assertEqual(self.sent(), [])
        with mock.patch.object(cards, "read_issues", broken):
            self.look()
        self.pass_a_minute()
        self.assertEqual(self.sent(), [])
        self.assertIn(old, json.loads(STATE.read_text())["repo"])

    def test_what_github_asks_of_him(self):
        key = self.card("On GitHub")
        bd("update", key, "--set-metadata", "review=coworker review")
        self.pass_a_minute()
        self.assertEqual(self.sent(), [])
        asked = told(("On GitHub", "Changes asked on GitHub: plan the fixes"))
        ready = told(("On GitHub", "Merge it on GitHub"))
        for label, sent in {"changes asked": [asked], "ready to merge": [asked, ready]}.items():
            bd("update", key, "--set-metadata", f"review={label}")
            self.pass_a_minute()
            self.pass_a_minute()
            self.assertEqual(self.sent(), sent)

    def test_nothing_for_a_card_he_put_there_himself(self):
        key = self.card("His", "mine")
        self.pass_a_minute()
        self.assertEqual(self.sent(), [])
        self.move(key, "in_review")
        self.pass_a_minute()
        self.assertEqual(self.sent(), [told(("His", "Look at the result"))])

    def test_plans(self):
        self.card("My plan", "planned", "-t", "epic")
        self.pass_a_minute()
        self.assertEqual(self.sent(), [])
        self.card("My plan after comments", "planned", "-t", "epic", "--labels", "feedback 1")
        self.pass_a_minute()
        self.assertEqual(self.sent(), [])
        self.card("From comments", "planned", "-t", "epic", "--labels", "feedback 1", "--metadata", '{"feedback": 1}')
        self.pass_a_minute()
        self.assertEqual(self.sent(), [told(("From comments", "Approve the plan for the feedback"))])

    def test_a_task_that_was_not_done_says_why(self):
        epic = self.card("Quick", "in_review", "-t", "epic")
        self.move(bd("create", "task", "--parent", epic, "--notes", "tried\nwhich file?", "--silent"), "blocked")
        self.pass_a_minute()
        self.assertEqual(self.sent(), [told(("Quick", "See why it is not done: which file?"))])

    def test_nothing_during_a_pause(self):
        self.card("Paused")
        self.look()
        dispatcher.PAUSED.touch()
        self.look(60)
        self.look(60)
        self.assertEqual(self.sent(), [])
        dispatcher.PAUSED.unlink()
        self.pass_a_minute()
        self.assertEqual(len(self.sent()), 1)

    def test_a_message_that_failed_is_sent_later(self):
        self.card("Offline")
        BROKEN.touch()
        self.look()
        with self.assertRaises(dispatcher.CommandError):
            self.look(60)
        BROKEN.unlink()
        self.look(60)
        self.look(60)
        self.assertEqual(len(self.sent()), 1)

    def test_one_dispatcher_tells(self):
        """Two processes run the real loop, with a clock that makes a minute 6 seconds; the second goes on after the first."""
        def start():
            child = subprocess.Popen([sys.executable, __file__, "run"])
            self.addCleanup(child.wait)
            self.addCleanup(child.kill)
            return child

        def wait_for(count):
            end = time.monotonic() + 40
            while len(self.sent()) < count and time.monotonic() < end:
                time.sleep(0.2)
            time.sleep(4)
            self.assertEqual(len(self.sent()), count)

        first = start()
        while not dispatcher.Lock("telling").held():
            time.sleep(0.05)
        start()
        # the hook that touches `changed` is not in a throwaway HOME
        self.card("One")
        (dispatcher.RUNTIME / "changed").touch()
        wait_for(1)
        first.kill()
        first.wait()
        self.card("Two")
        (dispatcher.RUNTIME / "changed").touch()
        wait_for(2)


def run_fast():
    clock, sleep = time.monotonic, time.sleep
    dispatcher.sh = Notify.sh
    dispatcher.time.monotonic = lambda: clock() * 10
    dispatcher.time.sleep = lambda seconds: sleep(seconds / 10)
    dispatcher.RedCards().run()


if __name__ == "__main__" and sys.argv[1:] == ["run"]:
    run_fast()
