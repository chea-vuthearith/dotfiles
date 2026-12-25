"""`dispatch move`, `undo` and `go` on a card in review: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_move.py'"""

import json
import os
import shutil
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
os.environ["DISPATCHER_PROFILE"] = "default"
os.environ["DISPATCHER_MIN_FREE_MB"] = "0"
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True
import cards  # noqa: E402
import dispatcher  # noqa: E402

THROWAWAY = Path(os.environ["THROWAWAY"])
REPO = Path(os.environ["HOME"]) / "repo"
LIST = Path(os.environ["XDG_DATA_HOME"]) / "beads/lists/repo"
SOURCE = f"{dispatcher.OWNER}/repo"
GH = f"""#!{shutil.which("bash")}
echo "$*" >>"{THROWAWAY}/gh.log"
case "$1 $2" in
  "pr list") cat "{THROWAWAY}/prs.json" ;;
  "pr view") jq '.[0]' "{THROWAWAY}/prs.json" ;;
esac
"""


class FakeWorkers:
    def __init__(self):
        self.jobs = {}
        self.started = []
        self.woken = []
        self.stopped = []

    def start(self, worker, prompt, review, strong, events):
        self.jobs[worker] = worker
        self.started.append(worker.rpartition("-")[0])

    def wake(self, worker, message, events):
        self.jobs[worker] = worker
        self.woken.append(worker.rpartition("-")[0])
        return True

    def stop(self, worker):
        self.stopped.append(self.jobs.pop(worker).rpartition("-")[0])

    def own_job(self, worker):
        return False


def bd(*argv):
    return dispatcher.bd("repo", *argv).strip()


def show(issue):
    return dispatcher.bd_json("repo", "show", issue)[0]


def status(issue):
    return show(issue)["status"]


def card(key):
    return next(c for c in cards.board()["cards"] if c["id"] == key)


def command(*argv, stdin=""):
    """What `dispatch` prints and whether it worked."""
    done = subprocess.run([sys.executable, HERE.parent / "dispatcher.py", *argv], input=stdin, text=True, capture_output=True)
    return done.returncode, done.stdout + done.stderr


class Move(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        remote = THROWAWAY / "remote.git"
        dispatcher.sh("git", "init", "-q", "--bare", "-b", "main", str(remote))
        dispatcher.sh("git", "init", "-q", "-b", "main", str(REPO))
        dispatcher.git(REPO, "commit", "-q", "--allow-empty", "-m", "start")
        dispatcher.sh("bd", "create", "first", "-s", "todo", "--silent", cwd=REPO)
        (LIST / "source").write_text(f"{SOURCE}\n")
        dispatcher.git(REPO, "remote", "add", "origin", str(remote))
        dispatcher.git(REPO, "push", "-q", "-u", "origin", "main")
        dispatcher.git(REPO, "remote", "set-head", "origin", "main")
        (THROWAWAY / "bin/gh").write_text(GH)

    def setUp(self):
        self.workers = FakeWorkers()
        self.loop = dispatcher.Dispatcher(self.workers)
        for profile in dispatcher.PROFILES:
            (dispatcher.RUNTIME / profile).mkdir(parents=True, exist_ok=True)
        self.loop.waiting.take()
        self.addCleanup(self.loop.waiting.free)
        self.made = []
        self.addCleanup(self.close_all)
        (THROWAWAY / "gh.log").write_text("")
        (THROWAWAY / "telegram-send.log").write_text("")
        (LIST / "settings.json").unlink(missing_ok=True)
        self.pull_requests()

    def close_all(self):
        for key in self.made:
            bd("update", key, "-s", "closed", "--force", "--unset-metadata", "close_pr_at")

    def pull_requests(self, state="OPEN", author=dispatcher.OWNER):
        found = [{"number": 12, "state": state, "isDraft": True, "baseRefName": "main", "author": {"login": author}}]
        (THROWAWAY / "prs.json").write_text(json.dumps(found))

    def gh(self, words):
        return [line for line in (THROWAWAY / "gh.log").read_text().splitlines() if line.startswith(words)]

    def messages(self):
        return len((THROWAWAY / "telegram-send.log").read_text().splitlines())

    def new(self, place, *argv):
        self.made.append(bd("create", self.id().rsplit(".", 1)[-1], "-s", place, "--silent", *argv))
        return self.made[-1]

    def epic(self, *tasks, place="planned"):
        epic = self.new(place, "-t", "epic")
        return epic, *(bd("create", f"task {n}", "--parent", epic, "-s", s, "--silent") for n, s in enumerate(tasks))

    def ok(self, *argv, stdin=""):
        # 1: moved, but no dispatcher answered the ring; none runs in these tests
        _, text = command(*argv, stdin=stdin)
        self.assertNotIn("Traceback", text)
        self.assertIn("does not answer", text, f"{argv} was refused")
        return text

    def refused(self, *argv):
        code, text = command(*argv)
        self.assertEqual(code, 1, text)
        self.assertTrue(text.startswith("dispatch: "), text)
        self.assertNotIn("does not answer", text)
        return text

    def running(self, *others):
        """A released feature with a worker on its first task."""
        epic, *tasks = self.epic("planned", *others)
        dispatcher.go(epic, "review")
        self.loop.round()
        self.assertEqual(show(tasks[0])["metadata"]["state"], "running")
        return epic, *tasks

    def answer(self, task, word):
        self.loop.ended[show(task)["metadata"]["worker"]] = f"{word} {task}"
        self.loop.round()

    def reviewable(self):
        """A finished feature in review, with a commit on its branch."""
        epic, task = self.running()
        folder = Path(show(epic)["metadata"]["worktree"])
        (folder / f"{epic}.txt").write_text("work")
        self.loop.save_work(folder, "work")
        self.answer(task, "done")
        self.assertEqual(self.workers.started[-1], epic)
        self.answer(epic, "pass")
        self.loop.round()
        self.finish()
        self.assertEqual((status(epic), show(epic)["metadata"]["pr"]), ("in_review", 12))
        (THROWAWAY / "gh.log").write_text("")
        return epic, task, folder

    def finish(self):
        self.loop.finisher.submit(lambda: None).result()

    def stuck(self, epic):
        """The second look at a feature that nothing moves, a minute later."""
        self.loop.round()
        facts, _ = self.loop.still[epic]
        self.loop.still[epic] = (facts, 0)
        self.loop.round()

    # ------------------------------------------------ allowed moves

    def test_planned_to_open(self):
        epic, task = self.epic("planned")
        bd("update", epic, "--set-metadata", "finish=merge")
        self.ok("move", epic, "open")
        now = show(epic)
        self.assertEqual((now["status"], status(task), now["metadata"]["go"]), ("open", "open", "merge"))
        self.assertRegex(now["notes"], r"^Permission, \d+ \w+ \d{4}: moved to Open by the user on the board$")
        self.ok("undo", epic)
        now = show(epic)
        self.assertEqual((card(epic)["column"], status(task)), ("planned", "planned"))
        self.assertNotIn("go", now["metadata"])
        self.assertIn("Permission taken back", now["notes"].splitlines()[-1])
        self.refused("undo", epic)

    def test_planned_to_open_without_an_epic(self):
        task = self.new("planned", "-l", "nice,now", "-d", "the plan", "--metadata", '{"profile": "personal"}')
        self.ok("move", task, "open")
        epic = show(task)["parent"]
        self.made.append(epic)
        made = card(epic)
        self.assertEqual((made["column"], made["tags"], made["desc"], made["profile"]["name"]), ("open", ["nice"], "the plan", "personal"))
        self.assertEqual([t["id"] for t in made["tasks"]], [task])
        self.assertEqual((status(task), show(epic)["metadata"]["go"]), ("open", "review"))
        self.ok("undo", task)
        self.assertEqual(card(epic)["column"], "planned")

    def test_mine_to_closed(self):
        key = self.new("mine")
        self.ok("move", key, "closed")
        self.assertEqual(status(key), "closed")
        self.ok("undo", key)
        self.assertEqual(status(key), "mine")

    def test_away_and_back(self):
        for place in ("todo", "mine", "planning", "planned", "open", "in_progress", "blocked", "in_review"):
            for away in ("deferred", "dropped"):
                with self.subTest(place, away=away):
                    key = self.new(place)
                    self.ok("move", key, away)
                    self.assertEqual(status(key), away)
                    self.ok("undo", key)
                    self.assertEqual(status(key), place)
                    self.ok("move", key, away)
                    back = "open" if place in cards.WORKING else place
                    self.ok("move", key, back)
                    self.assertEqual(status(key), back)

    def test_dropped_while_deferred(self):
        key = self.new("in_review")
        self.ok("move", key, "deferred")
        self.ok("move", key, "dropped")
        self.ok("move", key, "deferred")
        self.ok("move", key, "in_review")
        self.assertEqual(status(key), "in_review")

    def test_a_plan_deferred_by_hand_comes_back_with_its_tasks(self):
        epic, task = self.epic("deferred", place="deferred")
        self.ok("move", epic, "planned")
        self.assertEqual((status(epic), status(task)), ("planned", "planned"))

    def test_in_progress_to_blocked_and_back(self):
        epic, task, _ = self.running("planned")
        self.assertIn("REASON", self.refused("move", epic, "blocked"))
        self.answer(task, "blocked")
        self.ok("move", epic, "blocked", stdin="the sensor\nis not here $(x)\n")
        made = card(epic)
        self.assertEqual((made["column"], made["wait"], made["red"]), ("blocked", "the sensor is not here $(x)", None))
        self.workers.started.clear()
        self.loop.round()
        self.assertEqual((self.workers.started, self.workers.woken), ([], []))
        self.assertEqual(show(task)["metadata"]["state"], "parked")
        self.ok("move", epic, "in_progress")
        self.assertEqual((card(epic)["column"], status(task)), ("in_progress", "open"))
        self.loop.round()
        self.assertEqual(self.workers.woken, [task.replace(".", "-")])

    def test_a_blocked_question_stays_blocked(self):
        epic, task = self.running()
        bd("dep", "add", task, bd("create", "question", "--parent", epic, "-s", "mine", "--silent"))
        self.answer(task, "blocked")
        self.ok("move", epic, "blocked", "no", "power")
        self.ok("move", epic, "in_progress")
        self.assertEqual(status(task), "blocked")

    # ------------------------------------------------ refused moves

    def test_review_to_open_names_the_two_ways(self):
        key = self.new("in_review")
        text = self.refused("move", key, "open")
        self.assertIn("Space o plans the change with you, Space w works on it with you", text)
        self.assertEqual(status(key), "in_review")

    def test_one_refused_move_per_column(self):
        wrong = {
            "todo": "open", "mine": "open", "planning": "planned", "planned": "in_progress", "open": "blocked", "in_progress": "in_review",
            "blocked": "closed", "deferred": "closed", "in_review": "closed", "closed": "open", "dropped": "deferred",
        }  # fmt: skip
        self.assertEqual(set(wrong), set(cards.COLUMNS))
        for place, to in wrong.items():
            with self.subTest(place):
                key = self.new(place)
                self.assertIn(cards.NAMES[place], self.refused("move", key, to))
                self.assertEqual(status(key), place)

    def test_other_refusals(self):
        epic, task = self.epic("planned")
        self.assertIn(epic, self.refused("move", task, "dropped"))
        self.assertIn("no column", self.refused("move", epic, "done"))
        self.assertIn("already", self.refused("move", epic, "planned"))
        self.refused("move", "repo-none", "dropped")
        mine = dispatcher.bd("personal", "create", "milk", "-s", "planned", "--silent").strip()
        self.refused("move", mine, "open")
        self.ok("move", mine, "deferred")

    def test_undo_only_of_the_last_move(self):
        key = self.new("todo")
        self.refused("undo", key)
        self.ok("move", key, "deferred")
        bd("update", key, "-s", "in_review")  # somebody else went on with it
        self.refused("undo", key)

    def test_another_host_sends_it_to_the_server(self):
        ssh = THROWAWAY / "bin/ssh"
        ssh.write_text(f'#!{shutil.which("bash")}\nprintf "%s\\n" "$@"\ncat\n')
        ssh.chmod(0o755)
        self.addCleanup(ssh.unlink)
        done = subprocess.run(
            [sys.executable, HERE.parent / "dispatcher.py", "move", "repo-1", "blocked", "it's $(x)"],
            input="more", text=True, capture_output=True, env=os.environ | {"DISPATCHER_HOST": "elsewhere"},
        )  # fmt: skip
        self.assertEqual(done.stdout, "-T\nelsewhere\ndispatch move repo-1 blocked 'it'\"'\"'s $(x)'\nmore")

    # ------------------------------------------------ the dispatcher

    def test_a_running_worker_is_saved_and_stopped(self):
        epic, task = self.running()
        m = show(epic)["metadata"]
        (Path(m["worktree"]) / "new.txt").write_text("half done")
        self.ok("move", epic, "deferred")
        self.loop.round()
        name = task.replace(".", "-")
        self.assertEqual(self.workers.stopped, [name])
        self.assertEqual(dispatcher.git(REPO, "show", f"{m['branch']}:new.txt"), "half done")
        self.loop.round()
        self.assertEqual((self.workers.started, self.workers.woken), ([name], []))
        self.ok("move", epic, "open")
        self.loop.round()
        self.assertEqual((self.workers.started, self.workers.woken), ([name], [name]))
        self.assertEqual(card(epic)["column"], "in_progress")

    def test_a_restart_does_not_wake_a_deferred_card(self):
        epic, task = self.running()
        self.ok("move", epic, "deferred")
        self.workers.jobs.clear()
        self.loop.wake_interrupted()
        self.loop.round()
        self.assertEqual(self.workers.woken, [])
        self.assertEqual(show(task)["metadata"]["state"], "parked")

    def test_a_card_that_waits_only_for_something_outside_is_blocked(self):
        epic, task, after = self.running("planned")
        bd("dep", "add", after, task)
        bd("note", task, "tried\nno device")
        self.answer(task, "blocked")
        self.stuck(epic)
        self.loop.round()
        made = card(epic)
        self.assertEqual((made["column"], made["from"], made["wait"], made["red"]), ("blocked", "in_progress", "task 0: no device", None))
        self.assertEqual((len(made["tasks"]), self.messages()), (2, 1))
        self.ok("move", epic, "in_progress")
        self.loop.round()
        self.assertEqual(self.workers.woken, [task.replace(".", "-")])

    def blocked_card(self):
        """A card the user moved to Blocked while its task ran."""
        epic, task = self.running()
        self.ok("move", epic, "blocked", "no device")
        self.loop.round()
        return epic, task

    def minute_later(self):
        self.loop.round()
        for key, (facts, _) in list(self.loop.still.items()):
            self.loop.still[key] = (facts, 0)
        self.loop.round()

    def assert_waits(self, epic, other):
        """`other`: the card that holds it, or None."""
        made = card(epic)
        links = [{"id": other, "title": show(other)["title"]}] if other else []
        self.assertEqual((made["column"], made["waits_for"], made["red"]), ("in_progress", links, None))
        self.assertEqual(made["wait"], f"waits for {links[0]['title']}" if other else None)
        self.assertEqual(self.messages(), 0)

    def test_a_card_held_by_a_blocked_card_goes_on_by_itself(self):
        other, needed = self.blocked_card()
        epic, first, second = self.running("planned")
        bd("dep", "add", second, needed)
        self.answer(first, "done")
        self.minute_later()
        self.assert_waits(epic, other)
        self.ok("move", other, "in_progress")
        self.minute_later()
        self.assert_waits(epic, other)
        self.answer(needed, "done")
        self.loop.round()
        self.assert_waits(epic, None)
        self.assertEqual(show(second)["metadata"]["state"], "running")

    def test_cards_held_one_after_the_other_go_on_by_themselves(self):
        first, needed = self.blocked_card()
        middle, done, middle_task = self.running("planned")
        bd("dep", "add", middle, first)
        self.answer(done, "done")
        last, done, last_task = self.running("planned")
        bd("dep", "add", last_task, middle_task)
        self.answer(done, "done")
        self.minute_later()
        self.assert_waits(middle, first)
        self.assert_waits(last, middle)
        self.ok("move", first, "in_progress")
        self.loop.round()
        self.answer(needed, "done")
        self.answer(first, "pass")
        self.finish()
        bd("update", first, "-s", "closed", "--force")
        self.minute_later()
        self.assertEqual(show(middle_task)["metadata"]["state"], "running")
        self.answer(middle_task, "done")
        self.minute_later()
        self.assertEqual(show(last_task)["metadata"]["state"], "running")

    def test_a_card_held_from_outside_stays_blocked_when_another_card_goes_on(self):
        for by_user in (True, False):
            with self.subTest(by_user=by_user):
                self.close_all()
                other, needed = self.blocked_card()
                epic, task, after = self.running("planned")
                bd("dep", "add", after, needed)
                bd("note", task, "no power")
                self.answer(task, "blocked")
                if by_user:
                    self.ok("move", epic, "blocked", "no power")
                self.minute_later()
                self.assertEqual(status(epic), "blocked")
                self.assertIn("no power", card(epic)["wait"])
                self.ok("move", other, "in_progress")
                self.loop.round()
                self.answer(needed, "done")
                self.minute_later()
                self.assertEqual((status(epic), status(after)), ("blocked", "open"))

    def test_dependency_dropped_is_red_and_deferred_waits(self):
        other = self.new("todo")
        epic, task = self.epic("planned")
        bd("dep", "add", task, other)
        dispatcher.go(epic, "review")
        self.ok("move", other, "deferred")
        self.loop.round()
        self.assertEqual(self.loop.still, {})
        made = card(epic)
        self.assertEqual((made["red"], len(made["tasks"])), (None, 1))
        self.assertTrue(made["wait"])
        self.ok("undo", other)
        self.ok("move", other, "dropped")
        self.assertIn("dropped", card(epic)["red"])

    def assert_red(self, epic, *names):
        self.assertEqual(card(epic)["red"], f"Waits for what was dropped: {', '.join(names)}. Drop this too or remove the dependency")

    def test_a_task_set_to_todo_no_longer_colours_its_card(self):
        epic, one, two, three = self.epic("planned", "planned", "planned")
        bd("dep", "add", two, one)
        dispatcher.go(epic, "review")
        bd("update", one, "-s", "dropped")
        self.assert_red(epic, "task 0")
        bd("update", two, "-s", "todo")
        self.loop.round()
        self.assertEqual(show(three)["metadata"]["state"], "running")
        self.assert_waits(epic, None)
        self.answer(three, "done")
        self.assertEqual(self.workers.started[-1], epic)
        self.assert_waits(epic, None)

    def test_a_task_that_needs_one_in_todo_keeps_the_card_red(self):
        """The loop asks no question for what waits for something dropped, so the card has to say it."""
        epic, one, two, three = self.epic("planned", "planned", "planned")
        bd("dep", "add", two, one)
        bd("dep", "add", three, two)
        dispatcher.go(epic, "review")
        bd("update", one, "-s", "dropped")
        bd("update", two, "-s", "todo")
        self.minute_later()
        self.assertEqual((self.workers.started, self.questions(epic)), ([], []))
        self.assert_red(epic, "task 0")

    def questions(self, epic):
        return [i["says"] for i in card(epic)["items"]]

    def three_cards(self):
        """`by_task` waits for a task of the dropped card, `by_card` for the card itself, `after` for `by_task`."""
        gone, needed = self.epic("planned")
        by_task, task, later = self.epic("planned", "planned")
        by_card, other = self.epic("planned")
        after, last = self.epic("planned")
        bd("update", gone, "--title", "Gone")
        bd("dep", "add", later, task)
        bd("dep", "add", task, needed)
        bd("dep", "add", by_card, gone)
        bd("dep", "add", last, by_task)
        return gone, needed, by_task, task, by_card, other, after

    def test_a_card_held_by_a_dropped_card_is_red_only_while_that_is_true(self):
        gone, needed, by_task, task, by_card, other, after = self.three_cards()
        self.ok("move", gone, "dropped")
        for key in (by_task, by_card):
            self.assert_red(key, "Gone")
        for key in (by_task, by_card, after):
            self.ok("move", key, "open")
        for _ in range(2):
            self.minute_later()
            for key in (by_task, by_card, after):
                self.assertEqual(self.questions(key), [])
            for key in (by_task, by_card):
                self.assert_red(key, "Gone")
        made = card(after)
        self.assertEqual((made["red"], made["wait"]), (None, f"waits for {show(by_task)['title']}"))
        self.assertEqual((self.workers.started, self.messages()), ([], 0))

        self.ok("undo", gone)
        for key in (by_task, by_card):
            self.assertIsNone(card(key)["red"])
        dispatcher.go(gone, "review")
        self.loop.round()
        self.assertEqual(self.workers.started, [needed.replace(".", "-")])
        self.answer(needed, "done")
        self.answer(gone, "pass")
        self.finish()
        bd("update", gone, "-s", "closed", "--force")
        self.loop.round()
        self.assertEqual(show(task)["metadata"]["state"], "running")

    def test_a_card_goes_on_when_its_dependency_on_a_dropped_one_is_removed(self):
        gone, needed, by_task, task, by_card, other, _ = self.three_cards()
        self.ok("move", gone, "dropped")
        for key in (by_task, by_card):
            self.ok("move", key, "open")
        self.minute_later()
        bd("dep", "remove", task, needed)
        bd("dep", "remove", by_card, gone)
        for key in (by_task, by_card):
            self.assertIsNone(card(key)["red"])
        self.loop.round()
        self.assertEqual({show(key)["metadata"]["state"] for key in (task, other)}, {"running"})

    def test_a_card_held_by_something_dropped_and_something_else_gets_the_question(self):
        gone, needed = self.epic("planned")
        idea = self.new("todo")
        epic, first, second = self.epic("planned", "planned")
        bd("dep", "add", first, needed)
        bd("dep", "add", second, idea)
        self.ok("move", gone, "dropped")
        self.ok("move", epic, "open")
        self.minute_later()
        self.assertEqual(card(epic)["red"], f"Nothing moves: {show(epic)['title']}")

    def waits_for_a_task_in_todo(self, *others):
        """A feature with a task in todo that needs something dropped, and a released one that waits for that task."""
        gone = self.new("dropped")
        first, left, *more = self.epic("todo", *others)
        bd("dep", "add", left, gone)
        epic, task = self.epic("planned")
        bd("dep", "add", task, left)
        dispatcher.go(epic, "review")
        return first, left, more, epic

    def assert_asks_once(self, epic, left):
        reds = dispatcher.RedCards()
        reds.path.unlink(missing_ok=True)
        self.addCleanup(reds.path.unlink, missing_ok=True)
        reds.look()  # what is red before is known
        for _ in range(2):
            self.minute_later()
        title = f"Nothing moves: {show(epic)['title']}"
        (question,) = self.questions(epic)
        self.assertEqual(card(epic)["red"], title)
        self.assertIn(f"It waits for {left} (task 0)", question)
        for _ in range(2):
            reds.look()
            reds.due = reds.due and 0
            reds.look()
        self.assertEqual(self.messages(), 1)
        self.assertIn(epic, json.loads(reds.path.read_text())["repo"])

    def test_a_card_that_waits_for_a_task_a_closed_card_left_gets_one_question(self):
        for state in ("todo", "deferred"):
            with self.subTest(state=state):
                (THROWAWAY / "telegram-send.log").write_text("")
                first, left, _, epic = self.waits_for_a_task_in_todo()
                bd("update", left, "-s", state)
                bd("update", first, "-s", "closed", "--force")
                self.assert_asks_once(epic, left)

    def test_a_card_that_waits_for_a_task_a_card_in_review_left_gets_one_question(self):
        first, left, _, epic = self.waits_for_a_task_in_todo()
        bd("update", first, "-s", "in_review", "--set-metadata", "review=QA")
        self.assertIsNone(card(first)["red"])
        self.assert_asks_once(epic, left)

    def test_a_card_that_waits_for_a_task_in_todo_of_a_red_card_gets_no_question(self):
        first, left, (more,), epic = self.waits_for_a_task_in_todo("planned")
        bd("dep", "add", more, left)
        dispatcher.go(first, "review")
        for _ in range(2):
            self.minute_later()
        self.assertIn("Waits for what was dropped", card(first)["red"])
        self.assertEqual((self.questions(first), self.questions(epic), card(epic)["red"]), ([], [], None))

    # ------------------------------------------------ pull requests

    def dropped(self):
        epic, _, _ = self.reviewable()
        before = time.time()
        self.ok("move", epic, "dropped")
        self.assertAlmostEqual(show(epic)["metadata"]["close_pr_at"], before + 10, delta=5)
        self.loop.round()
        self.assertEqual(self.gh("pr close"), [])
        return epic

    def later(self, epic):
        bd("update", epic, "--set-metadata", "close_pr_at=1")
        self.loop.round()

    def test_drop_closes_the_pull_request(self):
        epic = self.dropped()
        self.assertLessEqual(self.loop.clock, time.time() + 10)
        self.later(epic)
        self.assertEqual(self.gh("pr close"), [f"pr close 12 -R {SOURCE}"])
        self.assertNotIn("close_pr_at", show(epic)["metadata"])
        self.assertTrue(dispatcher.git(REPO, "branch", "--list", show(epic)["metadata"]["branch"]))

    def test_drop_and_undo_closes_nothing(self):
        epic = self.dropped()
        self.ok("undo", epic)
        self.assertEqual(status(epic), "in_review")
        self.assertNotIn("close_pr_at", show(epic)["metadata"])
        self.loop.round()
        self.assertEqual(self.gh("pr close"), [])

    def test_an_undo_while_github_is_asked_closes_nothing(self):
        epic = self.dropped()
        real = dispatcher.own_pull_request

        def undone_meanwhile(*given):
            found = real(*given)
            self.ok("undo", epic)
            return found

        with mock.patch.object(dispatcher, "own_pull_request", undone_meanwhile):
            self.later(epic)
        self.assertEqual(status(epic), "in_review")
        self.assertNotIn("close_pr_at", show(epic)["metadata"])
        self.assertEqual(self.gh("pr close"), [])

    def test_drop_never_closes_one_of_somebody_else(self):
        epic = self.dropped()
        self.pull_requests(author="coworker")
        self.later(epic)
        self.assertEqual(self.gh("pr close"), [])

    def test_go_merges(self):
        (LIST / "settings.json").write_text('{"ending": "merge"}')
        epic, _, folder = self.reviewable()
        self.assertEqual(card(epic)["go"], "Merge #12 into main and close the card?")
        self.assertIn("Merge #12 into main", self.refused("go", epic))
        self.assertEqual(status(epic), "in_review")
        self.ok("go", epic, "--yes")
        self.refused("undo", epic)
        started = list(self.workers.started)
        self.loop.round()
        self.finish()
        self.assertEqual(status(epic), "closed")
        self.assertEqual(len(self.gh("pr merge")), 1)
        self.assertEqual(self.workers.started, started)
        self.assertFalse(folder.exists())

    def test_a_drop_during_the_checks_merges_nothing(self):
        (LIST / "settings.json").write_text('{"ending": "merge"}')
        epic, task, _ = self.reviewable()
        bd("update", task, "--set-metadata", f"check=bd @repo update {epic} -s dropped")
        self.ok("go", epic, "--yes")
        self.loop.round()
        self.finish()
        self.assertEqual((status(epic), self.gh("pr merge")), ("dropped", []))

    def test_go_without_merge_only_takes_it_out_of_draft(self):
        for settings in (None, "{}", '{"ending": "ready"}'):
            with self.subTest(settings):
                (THROWAWAY / "gh.log").write_text("")
                if settings:
                    (LIST / "settings.json").write_text(settings)
                epic, _, _ = self.reviewable()
                self.assertIn("out of draft", self.refused("go", epic))
                self.assertEqual(self.gh("pr ready"), [])
                self.ok("go", epic, "--yes")
                self.loop.round()
                self.finish()
                made = card(epic)
                self.assertEqual((made["column"], made["review"], made["red"]), ("in_review", "coworker review", None))
                self.assertEqual((self.gh("pr ready"), self.gh("pr merge")), ([f"pr ready 12 -R {SOURCE}"], []))
                self.refused("undo", epic)

    def test_go_is_refused_with_an_agent_on_the_card(self):
        epic, _, _ = self.reviewable()
        bd("update", epic, "--set-metadata", "worker=x-1")
        self.assertIn("agent", self.refused("go", epic, "--yes"))
        bd("update", epic, "--unset-metadata", "worker")
        self.pull_requests(author="coworker")
        self.assertIn("no open pull request", self.refused("go", epic, "--yes"))
        self.assertEqual(self.gh("pr ready"), [])

    def test_go_with_new_tasks_releases_it_again(self):
        epic, _, _ = self.reviewable()
        self.ok("go", epic, "--yes")
        bd("create", "change", "--parent", epic, "-s", "planned", "--silent")
        self.ok("go", epic)
        self.assertEqual(status(epic), "open")
        self.assertNotIn("review", show(epic)["metadata"])

    def test_the_question_of_go_is_about_what_go_does(self):
        for ending, end in (("merge", "Merge #12 into main and close the card?"), ("ready", "Take #12 out of draft for coworker review? It is not merged.")):
            for place in ("open", "planned", "in_progress"):
                with self.subTest(ending=ending, place=place):
                    self.close_all()
                    (THROWAWAY / "gh.log").write_text("")
                    (LIST / "settings.json").write_text(json.dumps({"ending": ending}))
                    epic, _, _ = self.reviewable()
                    self.assertEqual((card(epic)["go"], card(epic)["starts"]), (end, 0))
                    change = bd("create", "Bigger map", "--parent", epic, "-s", place, "--silent")
                    ask = "Start 1 new task: Bigger map? Then the card comes back to In review."
                    self.assertEqual((card(epic)["go"], card(epic)["starts"]), (ask, 1))
                    self.assertIn("released", self.ok("go", epic, "--yes", ask))
                    self.assertEqual((status(epic), show(epic)["metadata"]["go"]), ("open", "review"))
                    self.assertEqual(status(change), "in_progress" if place == "in_progress" else "open")
                    self.assertEqual((self.gh("pr ready"), self.gh("pr merge")), ([], []))

    def test_the_question_says_when_new_tasks_are_merged_after(self):
        epic, _, _ = self.reviewable()
        bd("update", epic, "--set-metadata", "finish=merge")
        for title in ("one", "two"):
            bd("create", title, "--parent", epic, "-s", "planned", "--silent")
        self.assertRegex(card(epic)["go"], "^Start 2 new tasks: (one, two|two, one)[?] After them the feature is merged without")

    def test_a_yes_to_another_question_does_nothing(self):
        for ending in ("merge", "ready"):
            with self.subTest(ending):
                self.close_all()
                (THROWAWAY / "gh.log").write_text("")
                (LIST / "settings.json").write_text(json.dumps({"ending": ending}))
                epic, _, _ = self.reviewable()
                end = card(epic)["go"]
                change = bd("create", "change", "--parent", epic, "-s", "planned", "--silent")
                start = card(epic)["go"]
                self.assertIn(start, self.refused("go", epic, "--yes", end))
                self.assertEqual((status(epic), status(change)), ("in_review", "planned"))
                bd("update", change, "-s", "dropped")
                self.assertIn(end, self.refused("go", epic, "--yes", start))
                self.assertEqual((status(epic), self.gh("pr ready"), self.gh("pr merge")), ("in_review", [], []))
                self.ok("go", epic, "--yes", end)
                self.assertIn("changed", self.refused("go", epic, "--yes", start))

    def test_a_task_added_while_the_terminal_asks(self):
        epic, _, _ = self.reviewable()

        def answer(_):
            bd("create", "change", "--parent", epic, "-s", "planned", "--silent")
            return "y"

        with mock.patch("builtins.input", answer), mock.patch("sys.stdin", mock.Mock(isatty=lambda: True)):
            with self.assertRaisesRegex(SystemExit, "changed after the question.*Start 1 new task"):
                dispatcher.go(epic, None)
        self.assertEqual((status(epic), self.gh("pr ready")), ("in_review", []))

    # ------------------------------------------------ a task taken back while its worker does not run

    def held(self, state, *others, work=True):
        """A released feature whose first task has a worker in this state."""
        self.close_all()  # frees the places of the subtest before
        epic, task, *rest = self.running(*others)
        if state == "paused":
            self.answer(task, "nonsense")  # is asked again, and woken in the same round
            bd("update", task, "--set-metadata", "state=paused", "--set-metadata", "question=Go on.")
        else:
            self.answer(task, "blocked")
            bd("update", task, "--set-metadata", f"state={state}")
        folder = Path(show(epic)["metadata"]["worktree"])
        if work:
            (folder / "half.txt").write_text("half")
        self.workers.started.clear()
        self.workers.woken.clear()
        return epic, task, *rest, folder

    def assert_not_stuck(self, epic):
        """Also not after the minute a feature may stand still."""
        for _ in range(2):
            if epic in self.loop.still:
                self.loop.still[epic] = (self.loop.still[epic][0], 0)
            self.loop.round()
        self.assertEqual([i["title"] for i in dispatcher.bd_json("repo", "list", "--all", "--parent", epic) if i["status"] == "mine"], [])
        self.assertEqual(self.loop.refused, {})

    def test_a_task_not_needed_lets_its_worker_go(self):
        for state in ("waiting", "parked", "paused"):
            for to in ("dropped", "todo"):
                with self.subTest(state=state, to=to):
                    epic, task, folder = self.held(state)
                    bd("update", task, "-s", to)
                    self.loop.round()
                    self.assertEqual(dispatcher.git(folder, "show", "HEAD:half.txt"), "half")
                    self.assertNotIn("worker", show(task)["metadata"])
                    self.assertEqual((self.workers.started, self.workers.woken), ([epic], []))
                    self.assert_not_stuck(epic)
                    self.answer(epic, "pass")
                    self.loop.round()
                    self.finish()
                    self.assertEqual((status(epic), status(task)), ("in_review", to))

    def test_the_feature_goes_on_with_its_other_tasks(self):
        epic, task, other, folder = self.held("waiting", "planned")
        bd("update", task, "-s", "dropped")
        self.loop.round()
        self.assertEqual((self.workers.started, self.workers.woken), ([other.replace(".", "-")], []))
        self.assertEqual(dispatcher.git(folder, "status", "--porcelain"), "")
        self.assert_not_stuck(epic)

    def test_changes_of_the_worker_that_runs_now_are_left_alone(self):
        epic, task, other, folder = self.held("parked", "planned", work=False)
        self.loop.round()
        self.assertEqual(self.workers.started, [other.replace(".", "-")])
        (folder / "other.txt").write_text("not ready")
        bd("update", task, "-s", "dropped")
        self.loop.round()
        self.assertIn("other.txt", dispatcher.git(folder, "status", "--porcelain"))
        self.assertNotIn("worker", show(task)["metadata"])

    def test_a_dropped_parallel_task_is_not_merged(self):
        epic, task = self.epic("planned")
        bd("update", task, "--add-label", "parallel")
        dispatcher.go(epic, "review")
        self.loop.round()
        own = Path(show(task)["metadata"]["worktree"])
        (own / "half.txt").write_text("half")
        self.answer(task, "blocked")
        bd("update", task, "-s", "dropped")
        self.loop.round()
        self.assertEqual(dispatcher.git(own, "show", "HEAD:half.txt"), "half")
        self.assertEqual(self.workers.started[-1], epic)
        self.assertFalse((Path(show(epic)["metadata"]["worktree"]) / "half.txt").exists())

    def test_a_task_opened_again_after_the_drop_gets_a_new_worker(self):
        epic, task, _, _ = self.held("waiting", "mine")
        bd("update", task, "-s", "dropped")
        self.loop.round()
        bd("update", task, "-s", "open")
        self.loop.round()
        self.assertEqual((self.workers.started, self.workers.woken), ([task.replace(".", "-")], []))

    def test_a_task_put_off_keeps_its_worker(self):
        for state in ("waiting", "parked", "paused"):
            for to in ("deferred", "planned"):
                with self.subTest(state=state, to=to):
                    epic, task, other, folder = self.held(state, "planned", work=state != "parked")
                    worker = show(task)["metadata"]["worker"]
                    bd("update", task, "-s", to)
                    self.loop.round()
                    self.loop.round()
                    self.assertEqual((self.workers.started, self.workers.woken), ([other.replace(".", "-")], []))
                    self.assertEqual(dispatcher.git(folder, "status", "--porcelain"), "")
                    self.answer(other, "done")
                    bd("update", task, "-s", "open")
                    self.loop.round()
                    self.assertEqual(self.workers.woken, [task.replace(".", "-")])
                    self.assertEqual((status(task), show(task)["metadata"]["worker"]), ("in_progress", worker))

    def test_a_task_blocked_mine_or_closed_keeps_its_worker(self):
        for to, state, woken in (("blocked", "waiting", False), ("blocked", "paused", True), ("mine", "waiting", False), ("mine", "paused", False), ("closed", "waiting", True)):
            with self.subTest(to=to, state=state):
                epic, task, _ = self.held(state)
                bd("update", task, "-s", to)
                self.loop.round()
                self.assertEqual((self.workers.started, self.workers.woken), ([], [task.replace(".", "-")] if woken else []))
                self.assertIn("worker", show(task)["metadata"])

    # ------------------------------------------------ a task taken back while its worker runs

    def test_a_task_taken_back_keeps_its_status_when_its_worker_ends(self):
        for word, places in (("blocked", ("dropped", "todo", "deferred", "planned")), ("failed", ("dropped", "deferred")), ("done", ("dropped", "deferred")), ("nonsense", ("dropped", "deferred"))):
            for to in places:
                with self.subTest(word=word, to=to):
                    self.close_all()
                    epic, task, other = self.running("planned")
                    folder = Path(show(epic)["metadata"]["worktree"])
                    (folder / "half.txt").write_text("half")
                    self.workers.started.clear()
                    bd("update", task, "-s", to)
                    self.loop.round()
                    self.assertEqual((show(task)["metadata"]["state"], self.workers.started), ("running", []))
                    self.answer(task, word)
                    self.assertEqual(status(task), to)
                    self.assertEqual(dispatcher.git(folder, "show", "HEAD:half.txt"), "half")
                    self.assertEqual(show(task)["metadata"].get("state"), "parked" if to in dispatcher.LATER else None)
                    self.assertEqual((self.workers.started, self.workers.woken), ([other.replace(".", "-")], []))
                    self.assert_not_stuck(epic)
                    self.assertEqual(status(task), to)

    def test_a_task_the_user_took_over_stays_his_when_its_worker_ends(self):
        for word in ("blocked", "failed", "done", "nonsense"):
            with self.subTest(word=word):
                self.close_all()
                _, task = self.running()
                bd("update", task, "-s", "mine")
                self.answer(task, word)
                self.assertEqual((status(task), show(task)["metadata"]["state"], self.workers.woken), ("mine", "waiting", []))

    def test_a_task_taken_back_is_not_worked_on_after_a_restart(self):
        for to in ("dropped", "deferred"):
            with self.subTest(to=to):
                self.close_all()
                _, task = self.running()
                bd("update", task, "-s", to)
                self.workers.jobs.clear()
                self.workers.woken.clear()
                self.loop.wake_interrupted()
                self.loop.round()
                self.assertEqual((status(task), self.workers.woken), (to, []))
                self.assertEqual(show(task)["metadata"].get("state"), "parked" if to in dispatcher.LATER else None)


if __name__ == "__main__":
    unittest.main()
