"""A profile at its usage limit: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_limit.py'"""

import json
import os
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
os.environ["DISPATCHER_MIN_FREE_MB"] = "0"
sys.path[:0] = [str(HERE.parent), str(HERE)]
sys.dont_write_bytecode = True
import cards  # noqa: E402
import dispatcher  # noqa: E402
import test_pause  # noqa: E402
from test_pause import alive, bd, card, field, show  # noqa: E402

DAY = 24 * 3600
REFUSED = {"type": "message", "message": {"role": "assistant", "stopReason": "error", "errorStatus": 429, "errorMessage": "429 retry-after-ms=351391000"}}
WORKED = {"type": "message", "message": {"role": "assistant", "stopReason": "stop"}}
EXTRA = {"id": "anthropic:extra", "label": "Claude Extra Usage", "scope": {"provider": "anthropic", "windowId": "extra"}, "amount": {"used": 646.81, "unit": "usd"}}


class FakeWorkers(test_pause.FakeWorkers):
    def busy(self):
        return list(self.jobs)


def account(*limits, provider="anthropic"):
    """`limits`: the seconds until each used-up one resets; None: it has no time."""
    windows = [{} if left is None else {"resetsAt": int((time.time() + left) * 1000)} for left in limits]
    used = [{"status": "exhausted", "scope": {"shared": True}, "window": window} for window in windows]
    return {"provider": provider, "limits": [EXTRA, {"status": "ok", "scope": {"shared": True}, "window": {}}, *used]}


def report(*accounts):
    return {"reports": list(accounts)}


class Limit(unittest.TestCase):
    setUpClass = classmethod(test_pause.Pause.setUpClass.__func__)
    dispatch = test_pause.Pause.dispatch
    until = test_pause.Pause.until
    epic = test_pause.Pause.epic
    merging = test_pause.Pause.merging
    look = test_pause.Pause.look
    merges = test_pause.Pause.merges

    def setUp(self):
        test_pause.Pause.setUp(self)
        for profile in dispatcher.PROFILES:
            for name in ("limit", "logins"):
                (dispatcher.STATES / profile / name).unlink(missing_ok=True)
        dispatcher.WORKERS.unlink(missing_ok=True)
        self.usage = self.replace("usage", return_value=report(account(3 * DAY)))
        self.logins = self.replace("logins", return_value="one\n")

    def replace(self, name, **how):
        patch = mock.patch.object(dispatcher, name, **how)
        self.addCleanup(patch.stop)
        return patch.start()

    def fake_loop(self, profile="default"):
        self.replace("PROFILE", new=profile)
        loop = dispatcher.Dispatcher(FakeWorkers())
        loop.waiting.take()
        self.addCleanup(loop.waiting.free)
        return loop

    def feature(self, *argv, profile="default", tasks=1):
        epic, *made = self.epic(*argv, tasks=tasks)
        bd("update", epic, "--set-metadata", f"profile={profile}")
        dispatcher.go(epic, "review")
        return epic, *made

    def says(self, issue, *entries):
        """Writes to the transcript of the issue's worker."""
        folder = dispatcher.STATES / "default/sessions/one"
        folder.mkdir(parents=True, exist_ok=True)
        lines = [{"type": "session"}, *entries]
        (folder / f"{field(issue, 'worker')}.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))

    def watch(self, loop):
        loop.watch_limit()
        self.until(lambda: not loop.asking)

    def limited(self, *argv):
        """A running feature whose worker is refused, and the limit is known."""
        epic, task = self.feature(*argv)
        loop = self.fake_loop()
        loop.round()
        self.says(task, REFUSED)
        self.watch(loop)
        return epic, task, loop

    def end(self, profile="default"):
        (dispatcher.STATES / profile / "limit").write_text(str(int(time.time()) - 1))

    # ------------------------------------------------ the pause

    def test_1_saves_and_stops_every_worker(self):
        one, two = self.feature(), self.feature()
        loop = self.fake_loop()
        loop.round()
        (Path(field(one[0], "worktree")) / "new.txt").write_text("new")
        self.says(one[1], REFUSED)
        self.watch(loop)
        self.assertEqual(loop.events.get_nowait(), None)
        turns = list(loop.workers.turns)
        third = self.feature()
        loop.round()
        loop.round()
        self.assertEqual((loop.workers.jobs, loop.workers.turns), ({}, turns))
        self.assertEqual([field(task, "state") for _, task in (one, two)], ["paused"] * 2)
        self.assertEqual(dispatcher.git(field(one[0], "worktree"), "log", "-1", "--format=%s"), "wip: task 0")
        self.assertIsNone(field(third[1], "worker"))
        self.assertEqual(loop.clock, dispatcher.limited("default"))

    def test_1_a_review_too(self):
        epic, first = self.merging("review")
        first.waiting.free()
        bd("update", epic, "--unset-metadata", "reviewed")
        loop = self.fake_loop()
        loop.round()
        self.says(epic, REFUSED)
        self.watch(loop)
        loop.round()
        self.assertEqual((field(epic, "state"), loop.workers.jobs), ("paused", {}))

    def test_1_a_turn_that_ended(self):
        (_, task), (_, done) = self.feature(), self.feature()
        loop = self.fake_loop()
        loop.round()
        dispatcher.set_limit("default", int(time.time()) + DAY)
        loop.ended = {field(task, "worker"): "error: 429", field(done, "worker"): f"done {done}"}
        loop.round()
        self.assertEqual((field(task, "state"), field(task, "nudged")), ("paused", None))
        self.assertEqual(show(done)["status"], "closed")

    def test_2_the_other_profile_gets_the_place(self):
        dispatcher.WORKERS.write_text("1")
        *_, loop = self.limited()
        _, task = self.feature(profile="personal")
        other = self.fake_loop("personal")
        other.round()
        self.assertEqual(other.workers.turns, [])
        with mock.patch.object(dispatcher, "PROFILE", "default"):
            loop.round()
        other.round()
        self.assertEqual(other.workers.turns, [("start", field(task, "worker"))])

    def test_3_a_short_limit_changes_nothing(self):
        self.usage.return_value = report(account(4 * 60))
        _, task, loop = self.limited()
        loop.round()
        self.assertIsNone(dispatcher.limited("default"))
        self.assertEqual(field(task, "state"), "running")

    def test_4_the_last_minutes_of_a_limit(self):
        _, task, loop = self.limited()
        dispatcher.set_limit("default", int(time.time()) + 60)
        loop.round()
        self.assertEqual(field(task, "state"), "paused")
        self.usage.return_value = report(account(50))
        self.logins.return_value = "one\ntwo\n"
        loop.ask_at = 0
        self.watch(loop)
        self.assertIsNotNone(dispatcher.limited("default"))

    def test_5_after_the_reset(self):
        old = [self.feature("-p", priority) for priority in ("3", "2")]
        loop = self.fake_loop()
        loop.round()
        for number, (_, task) in enumerate(old):
            bd("update", task, "--set-metadata", f"since={1000 + number}")
        self.says(old[0][1], REFUSED)
        self.watch(loop)
        self.feature("-p", "0")
        loop.round()
        before = len(loop.workers.turns)
        self.end()
        self.usage.reset_mock()
        loop.round()
        after = loop.workers.turns[before:]
        self.assertEqual(after[:2], [("wake", field(task, "worker")) for _, task in old])
        self.assertEqual([kind for kind, _ in after[2:]], ["start"])
        self.usage.assert_not_called()
        self.assertIsNone(field(old[0][1], "halted"))
        loop.ask_at = 0
        self.watch(loop)
        loop.round()
        self.assertEqual([field(task, "state") for _, task in old], ["paused"] * 2)

    def test_5_the_next_look_is_not_later_than_the_reset(self):
        self.usage.return_value = report(account(6 * 60))
        with mock.patch.object(dispatcher, "LIMIT_POLL", DAY):
            *_, loop = self.limited()
        self.assertEqual(loop.ask_at, dispatcher.limited("default"))

    def test_6_a_restart_wakes_nobody(self):
        _, task, first = self.limited()
        first.waiting.free()
        loop = self.fake_loop()
        loop.go_on()
        loop.round()
        self.assertEqual((loop.workers.turns, field(task, "state")), ([], "paused"))
        self.end()
        loop.round()
        self.assertEqual(loop.workers.turns, [("wake", field(task, "worker"))])

    def test_6_a_restart_just_before_the_reset(self):
        _, task, first = self.limited()
        first.waiting.free()
        loop = self.fake_loop()
        loop.go_on()
        self.end()
        loop.round()
        self.assertEqual((loop.workers.turns, field(task, "state")), ([("wake", field(task, "worker"))], "running"))

    def goes_on(self, loop, task):
        """The save of the task's worker failed; the limit ends now."""
        self.assertEqual((field(task, "state"), loop.workers.jobs), ("running", {}))
        self.assertLessEqual(loop.clock, time.time() + 5)
        self.assertEqual(loop.waiting.path.read_text(), "")
        dispatcher.set_limit("default", None)
        loop.round()
        worker = field(task, "worker")
        self.assertEqual((loop.workers.turns, field(task, "state")), ([("start", worker), ("wake", worker)], "running"))

    def test_a_failed_write_is_made_up_for_after_the_limit(self):
        _, task, loop = self.limited()
        with mock.patch.object(loop, "update", side_effect=dispatcher.CommandError("no server")):
            loop.round()
        self.goes_on(loop, task)

    def test_a_failed_commit_is_made_up_for_after_the_limit(self):
        epic, task, loop = self.limited()
        folder = Path(field(epic, "worktree"))
        (folder / "new.txt").write_text("new")
        lock = Path(dispatcher.git(folder, "rev-parse", "--absolute-git-dir")) / "index.lock"
        lock.touch()
        loop.round()
        lock.unlink()
        self.goes_on(loop, task)
        self.assertEqual(dispatcher.git(folder, "show", "HEAD:new.txt"), "new")

    def test_a_failed_save_holds_up_no_merge(self):
        epic, first = self.merging("merge")
        first.waiting.free()
        *_, loop = self.limited()
        with mock.patch.object(loop, "stop_all", return_value=([], ["not saved"])):
            loop.halting = True
            self.look(loop)
        self.assertEqual((self.merges(), show(epic)["status"]), (1, "closed"))

    def test_7_now_starts_nothing(self):
        dispatcher.WORKERS.write_text("1")
        _, running = self.feature(profile="personal")
        self.fake_loop("personal").round()
        self.feature("-l", "now")
        dispatcher.set_limit("default", int(time.time()) + DAY)
        loop = self.fake_loop()
        loop.round()
        self.assertEqual((loop.workers.turns, field(running, "state"), field(running, "make_room")), ([], "running", None))
        self.assertEqual(loop.waiting.path.read_text(), "")

    def test_a_pause_during_the_limit(self):
        _, task, loop = self.limited()
        dispatcher.PAUSED.touch()
        loop.round()
        self.assertEqual(loop.waiting.path.read_text(), "")
        dispatcher.PAUSED.unlink()
        loop.round()
        self.assertEqual(field(task, "state"), "paused")
        self.end()
        loop.round()
        self.assertEqual(field(task, "state"), "running")

    # ------------------------------------------------ what is asked

    def test_8_nobody_asks_without_a_refused_worker(self):
        _, task = self.feature()
        loop = self.fake_loop()
        loop.round()
        self.watch(loop)
        self.says(task, REFUSED, WORKED)
        self.watch(loop)
        self.usage.assert_not_called()
        self.logins.assert_not_called()

    def test_9_it_is_asked_again(self):
        for answer in ({"side_effect": dispatcher.CommandError("no network")}, {"return_value": report(account())}):
            with self.subTest(answer):
                self.usage.configure_mock(**{"side_effect": None} | answer)
                self.usage.reset_mock()
                _, task, loop = self.limited()
                self.watch(loop)
                self.assertEqual((self.usage.call_count, dispatcher.limited("default")), (1, None))
                self.assertAlmostEqual(loop.ask_at, time.time() + 300, delta=20)
                loop.ask_at = 0
                self.watch(loop)
                self.assertEqual(self.usage.call_count, 2)
                loop.ask_at = 0
                self.says(task, REFUSED, WORKED)
                self.watch(loop)
                self.assertEqual(self.usage.call_count, 2)
                loop.waiting.free()

    def test_10_limit_until(self):
        now = time.time()
        for accounts, left in (
            ([account(DAY), account()], None),
            ([account(3 * DAY, 2 * DAY), account(DAY, 60)], DAY),
            ([account(DAY), account(60, provider="other")], DAY),
            ([account(DAY, None)], None),
            ([account(-60)], None),
            ([account(DAY, provider="other")], None),
            ([], None),
        ):
            with self.subTest(accounts):
                until = dispatcher.limit_until(report(*accounts))
                self.assertEqual(until is None, left is None)
                if left:
                    self.assertAlmostEqual(until, now + left, delta=5)
        own = account(DAY)
        own["limits"][-1]["scope"] = {}  # of one model only
        self.assertIsNone(dispatcher.limit_until(report(own)))

    def test_10_a_used_up_limit_without_a_window(self):
        limits = [{"status": "exhausted", "scope": {"shared": True}}]
        self.assertIsNone(dispatcher.limit_until(report({"provider": "anthropic", "limits": limits})))

    def test_19_a_new_login(self):
        _, task, loop = self.limited()
        loop.round()
        self.assertAlmostEqual(loop.ask_at, time.time() + 300, delta=20)
        self.usage.reset_mock()
        loop.ask_at = 0
        self.watch(loop)
        self.usage.assert_not_called()
        self.logins.return_value = "one\ntwo\n"
        self.usage.return_value = report(account(2 * DAY))
        loop.ask_at = 0
        self.watch(loop)
        self.assertAlmostEqual(dispatcher.limited("default"), time.time() + 2 * DAY, delta=20)
        loop.ask_at = 0
        self.watch(loop)
        self.assertEqual(self.usage.call_count, 1)
        self.logins.return_value = "one\ntwo\nthree\n"
        self.usage.return_value = report(account(DAY), account())
        loop.ask_at = 0
        self.watch(loop)
        loop.round()
        self.assertEqual((dispatcher.limited("default"), field(task, "state")), (None, "running"))

    # ------------------------------------------------ what goes on

    def test_11_merges_and_hand_overs_go_on(self):
        epic, first = self.merging("merge")
        first.waiting.free()
        loop = self.fake_loop()
        dispatcher.set_limit("default", int(time.time()) + DAY)
        self.look(loop)
        self.assertEqual((self.merges(), show(epic)["status"]), (1, "closed"))

        epic, task = self.feature()
        loop.round()
        bd("update", epic, "--set-metadata", "profile=personal")
        loop.round()
        self.assertEqual(field(epic, "runs_on"), "personal")
        other = self.fake_loop("personal")
        other.round()
        self.assertEqual(other.workers.turns, [("start", field(task, "worker"))])

    def test_17_resume_of_one_profile(self):
        self.assertIn("not at its limit", self.dispatch("resume", "personal").stderr)
        self.assertIn("no omp profile", self.dispatch("resume", "nobody").stderr)
        for profile in dispatcher.PROFILES:
            dispatcher.set_limit(profile, int(time.time()) + DAY)
        self.assertIn("personal goes on", self.dispatch("resume", "personal").stdout)
        self.assertIsNone(dispatcher.limited("personal"))
        self.assertIsNotNone(dispatcher.limited("default"))
        _, task = self.feature(profile="personal")
        loop = self.fake_loop("personal")
        loop.round()
        self.assertEqual(field(task, "state"), "running")

    def test_18_what_a_worker_left_running(self):
        def left_by(session, ignore=""):
            child = subprocess.Popen(["bash", "-c", f"{ignore} echo; while :; do sleep 0.2; done"], env=os.environ | {"PI_SESSION_FILE": f"/x/{session}"}, stdout=subprocess.PIPE, start_new_session=True)
            child.stdout.readline()
            self.addCleanup(child.stdout.close)
            self.addCleanup(child.wait)
            self.addCleanup(child.kill)
            return child.pid

        _, task, loop = self.limited()
        worker = field(task, "worker")
        own = [left_by(f"{worker}.jsonl"), left_by(f"{worker}/{worker}.Scout.jsonl"), left_by(f"{worker}.jsonl", "trap '' TERM;")]
        others = [left_by(f"{worker}0.jsonl"), left_by("other.jsonl")]
        loop.round()
        self.assertEqual([alive(pid) for pid in own], [False] * 3)
        self.assertEqual([alive(pid) for pid in others], [True] * 2)

    # ------------------------------------------------ the board

    def test_12_what_the_board_says(self):
        epic, _, loop = self.limited()
        new, _ = self.feature()
        loop.round()
        when = dispatcher.day_and_time(dispatcher.limited("default"))
        text = f"waits for the limit of the profile default, until {when}"
        self.assertEqual([(card(key)["column"], card(key)["wait"]) for key in (epic, new)], [("in_progress", text), ("open", text)])
        line = f"default is at its limit until {when}"
        self.assertEqual(cards.board()["limits"], [{"profile": "default", "text": line}])
        self.assertEqual(self.dispatch("status").stdout.splitlines()[0], line)

    def test_13_open_until_the_first_start(self):
        epic, first, _ = self.feature(tasks=2)
        self.assertEqual(card(epic)["column"], "open")
        loop = self.fake_loop()
        loop.round()
        self.assertEqual(card(epic)["column"], "in_progress")
        bd("update", first, "-s", "closed", "--unset-metadata", "state", "--unset-metadata", "worker")
        self.assertEqual(card(epic)["column"], "in_progress")

    def ask(self, epic, task, loop):
        question = bd("create", "which one?", "-s", "mine", "--parent", epic, "--silent")
        bd("dep", "add", task, question)
        loop.ended[field(task, "worker")] = f"blocked {task}"
        loop.round()
        return question

    def test_14_blocked_until_the_answer(self):
        epic, task = self.feature()
        loop = self.fake_loop()
        loop.round()
        worker = field(task, "worker")
        question = self.ask(epic, task, loop)
        made = card(epic)
        self.assertEqual((made["column"], made["red"], made["wait"]), ("blocked", "which one?", "waits for your answer"))
        self.assertEqual({move["to"] for move in made["moves"]}, {"deferred", "dropped"})
        self.assertEqual(show(epic)["status"], "open")
        self.assertIn("answered", self.dispatch("answer", question, "this one").stdout)
        self.assertEqual(card(epic)["column"], "in_progress")
        loop.round()
        self.assertEqual(loop.workers.turns[-1], ("wake", worker))

    def test_14_put_away_and_back(self):
        epic, task = self.feature()
        loop = self.fake_loop()
        loop.round()
        self.ask(epic, task, loop)
        for back in (("undo", epic), ("move", epic, "open")):
            self.assertIn("-> deferred", self.dispatch("move", epic, "deferred").stdout)
            self.assertEqual(card(epic)["column"], "deferred")
            self.assertIn("deferred ->", self.dispatch(*back).stdout)
            self.assertEqual((show(epic)["status"], card(epic)["column"]), ("open", "blocked"))

    def test_15_a_question_beside_a_task(self):
        epic, task, _ = self.feature(tasks=2)
        loop = self.fake_loop()
        loop.round()
        self.ask(epic, task, loop)
        self.assertEqual((card(epic)["column"], card(epic)["red"]), ("in_progress", "which one?"))

    def test_20_another_task_starts_after_30_minutes(self):
        self.assertEqual(dispatcher.KEEP_WORKTREE, 30 * 60)
        epic, task, other = self.feature(tasks=2)
        loop = self.fake_loop()
        loop.round()
        asker = task if field(task, "worker") else other
        free = other if asker == task else task
        worker = field(asker, "worker")
        (Path(field(epic, "worktree")) / "half.txt").write_text("half")
        question = self.ask(epic, asker, loop)
        self.assertIsNone(field(free, "worker"))
        self.assertAlmostEqual(loop.clock, time.time() + 30 * 60, delta=20)
        bd("update", asker, "--set-metadata", f"since={int(time.time()) - 30 * 60 - 1}")
        loop.round()
        self.assertEqual(loop.workers.turns[-1], ("start", field(free, "worker")))
        self.assertEqual(dispatcher.git(field(epic, "worktree"), "show", "HEAD:half.txt"), "half")
        self.dispatch("answer", question, "this one")
        loop.ended[field(free, "worker")] = f"done {free}"
        loop.round()
        self.assertEqual(loop.workers.turns[-1], ("wake", worker))

    def test_16_what_a_started_card_waits_for(self):
        first, _, _ = self.feature(tasks=2)
        loop = self.fake_loop()
        loop.round()
        done = next(c["id"] for c in dispatcher.bd_json("repo", "list", "--parent", first) if "worker" in (c.get("metadata") or {}))
        dispatcher.WORKERS.write_text("1")
        self.feature("-p", "0")
        with mock.patch.object(loop, "pause"):
            loop.round()
        bd("update", done, "-s", "closed", "--unset-metadata", "state", "--unset-metadata", "worker")
        loop.round()
        loop.round()
        self.assertEqual((card(first)["column"], card(first)["wait"]), ("in_progress", "waits for a free place"))

        left = next(c["id"] for c in dispatcher.bd_json("repo", "list", "--parent", first) if c["status"] == "open")
        other, _ = self.epic()
        bd("dep", "add", left, other)
        loop.round()
        made = card(first)
        self.assertEqual((made["column"], made["wait"]), ("in_progress", f"waits for {show(other)['title']}"))
        bd("update", other, "-s", "dropped")
        self.assertEqual(card(first)["column"], "blocked")


if __name__ == "__main__":
    unittest.main()
