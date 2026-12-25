"""`dispatch cards` and `dispatch watch`: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_cards.py'"""

import fcntl
import json
import os
import select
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
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True
import cards  # noqa: E402
import dispatcher  # noqa: E402

HOME = Path(os.environ["HOME"])
LISTS = Path(os.environ["XDG_DATA_HOME"]) / "beads/lists"
ROW = {"source": "someone/repo", "checkout": "", "profile": "default"}
GO = {"go": "review"}


def issue(key, status, parent=None, needs=(), type="task", **fields):
    links = [{"type": "blocks", "depends_on_id": n} for n in needs]
    if parent:
        links.append({"type": "parent-child", "depends_on_id": parent})
    base = {"id": key, "title": key.upper(), "status": status, "issue_type": type, "priority": 2, "created_at": "2026-01-01T00:00:00Z"}
    return base | {"dependencies": links} | fields


def epic(status, metadata=None, **fields):
    return issue("e", status, type="epic", metadata=metadata or {}, **fields)


def made(*issues, row=ROW):
    return {card["id"]: card for card in cards.cards("repo", row, list(issues))}


class Table(unittest.TestCase):
    def column(self, *issues):
        return made(*issues)[issues[0]["id"]]["column"]

    def colour(self, *issues):
        card = made(*issues)[issues[0]["id"]]
        return card["red"], card["wait"]

    def test_the_status_is_the_column(self):
        for status in ("todo", "mine", "planning", "planned", "in_progress", "blocked", "deferred", "in_review", "closed", "dropped"):
            with self.subTest(status):
                self.assertEqual(self.column(issue("t", status)), status)
                self.assertEqual(self.column(epic(status, GO), issue("a", "in_progress", "e")), status)

    def test_planned(self):
        self.assertEqual(self.column(epic("open"), issue("a", "open", "e")), "planned")

    def test_open(self):
        self.assertEqual(self.column(issue("t", "open")), "open")
        self.assertEqual(self.column(epic("open", GO), issue("a", "open", "e"), issue("q", "mine", "e")), "open")

    def test_in_progress(self):
        for task in (
            issue("a", "in_progress", "e"),
            issue("a", "blocked", "e"),
            issue("a", "closed", "e", started_at="2026-01-01T00:00:00Z"),
        ):
            with self.subTest(task["status"]):
                self.assertEqual(self.column(epic("open", GO), task, issue("b", "open", "e")), "in_progress")

    def test_a_status_without_a_column_is_shown_with_a_note(self):
        self.assertEqual(self.column(issue("t", "pinned")), "todo")
        self.assertIn("pinned", self.colour(issue("t", "pinned"))[1])

    def test_red_plan_only_from_feedback(self):
        self.assertEqual(self.colour(epic("planned"), issue("a", "planned", "e")), (None, None))
        self.assertTrue(self.colour(epic("planned", labels=["feedback 1"]))[0])

    def test_red_question(self):
        asked = issue("q", "mine", "e")
        self.assertEqual(self.colour(epic("open", GO), asked)[0], "Q")
        self.assertIsNone(self.colour(epic("planned"), asked)[0])
        self.assertIsNone(self.colour(epic("deferred", GO), asked)[0])
        later = issue("q", "mine", "e", needs=["a"])
        self.assertIsNone(self.colour(epic("open", GO), later, issue("a", "open", "e"))[0])
        self.assertEqual(self.colour(epic("open", GO), later, issue("a", "closed", "e"))[0], "Q")

    def test_red_review_only_when_it_waits_for_him(self):
        self.assertTrue(self.colour(epic("in_review", GO))[0])
        self.assertEqual(self.colour(epic("in_review", GO | {"review": "QA"})), (None, None))
        unreviewed = epic("in_review", GO | {"unreviewed": 1})
        self.assertIn("agent review was not finished", self.colour(unreviewed)[0])
        self.assertEqual(self.colour(unreviewed, issue("a", "blocked", "e", notes="no device")), ("See why it is not done: no device", None))

    def test_yellow_dependency(self):
        other = issue("o", "open")
        self.assertEqual(self.colour(epic("open", GO, dependencies=[{"type": "blocks", "depends_on_id": "o"}]), other), (None, "waits for O"))
        self.assertEqual(self.colour(epic("open", GO), issue("a", "open", "e", needs=["o"]), other), (None, "waits for O"))
        self.assertEqual(self.colour(epic("open", GO), issue("a", "open", "e", needs=["o"]), other | {"status": "closed"}), (None, None))
        self.assertEqual(self.colour(epic("open", GO), issue("a", "open", "e", needs=["b"]), issue("b", "open", "e")), (None, None))

    def test_the_cards_it_waits_for(self):
        other, held = issue("o", "open", type="epic"), issue("n", "planned", "o")
        links = [{"id": "o", "title": "O"}]

        def shown(*issues):
            card = made(*issues)["e"]
            return card["red"] or card["wait"], card["waits_for"]

        for needing in (
            [epic("open", GO, dependencies=[{"type": "blocks", "depends_on_id": "o"}])],
            [epic("open", GO), issue("a", "open", "e", needs=["n"])],
            [epic("open", GO), issue("a", "open", "e", needs=["n", "o"]), issue("b", "open", "e", needs=["o"])],
        ):
            self.assertEqual(shown(*needing, other, held), ("waits for O", links))
        two = issue("a", "open", "e", needs=["n", "p"]), issue("p", "open")
        self.assertEqual(shown(epic("open", GO), *two, other, held), ("waits for O, P", [*links, {"id": "p", "title": "P"}]))
        inside = issue("a", "open", "e", needs=["b"]), issue("b", "open", "e")
        self.assertEqual(shown(epic("open", GO), *inside), (None, []))
        dropped = "Waits for what was dropped: {}. Drop this too or remove the dependency".format
        needing = epic("open", GO), issue("a", "open", "e", needs=["n"])
        self.assertEqual(shown(*needing, other | {"status": "dropped"}, held), (dropped("O"), links))
        self.assertEqual(shown(*needing, other, held | {"status": "dropped"}), (dropped("N (O)"), links))
        own = issue("a", "open", "e", needs=["b"]), issue("b", "dropped", "e")
        self.assertEqual(shown(epic("open", GO), *own), (dropped("B"), []))

    def test_the_worker_is_active_only_while_something_works(self):
        def active(state):
            metadata = {"worker": "a-1", "since": 1} | ({"state": state} if state else {})
            return made(epic("open", GO), issue("a", "in_progress", "e", metadata=metadata))["e"]["agent"]["active"]

        self.assertTrue(active("running"))
        for state in ("waiting", "parked", "paused", None):
            self.assertFalse(active(state), state)

    def test_red_when_what_it_needs_was_dropped(self):
        def red(*names):
            return f"Waits for what was dropped: {', '.join(names)}. Drop this too or remove the dependency"

        plan = {"planned": {}, "open": GO, "in_progress": GO}
        for place, metadata in plan.items():
            for other in ("dropped", "deferred"):
                with self.subTest(place=place, other=other):
                    other_card = issue("o", other, type="epic")
                    tasks = issue("n", "planned", "o"), issue("m", "planned", "o"), issue("deep", "planned", "n")
                    needing = issue("a", "planned", "e", needs=["n", "m"]), issue("b", "planned", "e", needs=["deep"])
                    self.assertEqual(self.colour(epic(place, metadata), *needing, other_card, *tasks)[0], red("O") if other == "dropped" else None)
        self.assertEqual(self.colour(epic("open", GO), issue("a", "open", "e", needs=["d"]), issue("d", "dropped", "e"))[0], red("D"))
        done = issue("n", "closed", "o")
        self.assertIsNone(self.colour(epic("open", GO), issue("a", "open", "e", needs=["n"]), done, issue("o", "dropped", type="epic"))[0])

    def test_a_task_in_todo_colours_its_card_only_when_something_needs_it(self):
        dropped = "Waits for what was dropped: {}. Drop this too or remove the dependency".format
        gone = issue("d", "dropped", "e")
        card = issue("o", "dropped", type="epic")
        other = issue("w", "todo")
        goes_on = issue("c", "open", "e")
        for need, *others in ((gone,), (card,), (issue("n", "planned", "o"), card), (other,)):
            later = issue("a", "todo", "e", needs=[need["id"]])
            title = (others or [need])[0]["title"]
            coloured = (None, "waits for W") if need is other else (dropped(title), mock.ANY)
            with self.subTest(need["id"]):
                for place in ("planned", "open", "in_progress"):
                    self.assertEqual(self.colour(epic(place, GO), later, goes_on, need, *others), (None, None))
                for status in ("open", "planned", "in_progress", "blocked", "deferred"):
                    self.assertEqual(self.colour(epic("open", GO), later | {"status": status}, goes_on, need, *others), coloured)
                between = issue("b", "todo", "e", needs=["a"])
                self.assertEqual(self.colour(epic("open", GO), later, between, need, *others), (None, None))
                self.assertEqual(self.colour(epic("open", GO), later, between, issue("c", "open", "e", needs=["b"]), need, *others), coloured)
                self.assertEqual(self.colour(epic("todo"), later, need, *others), coloured)
                self.assertEqual(self.colour(issue("t", "todo", needs=[need["id"]]), need, *others), coloured)

    def test_yellow_blocked(self):
        self.assertEqual(self.colour(issue("t", "blocked", notes="tried\nthe sensor is not here")), (None, "the sensor is not here"))
        self.assertEqual(self.colour(epic("open", GO), issue("a", "blocked", "e", notes="no device")), (None, "A: no device"))
        self.assertTrue(self.colour(epic("blocked", GO))[1])

    def test_no_colour(self):
        for status in ("todo", "mine", "planning", "open", "in_progress", "deferred", "closed", "dropped"):
            with self.subTest(status):
                self.assertEqual(self.colour(issue("t", status)), (None, None))

    def test_order(self):
        found = made(
            issue("yellow", "todo", needs=["none"], priority=0),
            issue("none", "todo", priority=3),
            issue("young", "todo", created_at="2026-02-01T00:00:00Z"),
            issue("old", "todo"),
            issue("red", "planned", labels=["feedback 2"], priority=4),
        )
        self.assertEqual(list(found), ["red", "old", "young", "none", "yellow"])

    def test_moves(self):
        def to(place, before=None, tasks=()):
            return {move["to"] for move in cards.moves({"column": place, "from": before, "tasks": tasks})}

        away = {"deferred", "dropped"}
        for place in ("todo", "planning", "open", "in_review"):
            self.assertEqual(to(place), away, place)
        self.assertEqual(to("mine"), away | {"closed"})
        self.assertEqual(to("planned"), away | {"open"})
        self.assertEqual(to("in_progress"), away | {"blocked"})
        self.assertEqual(to("blocked"), away | {"in_progress"})
        self.assertEqual(to("closed"), set())
        self.assertEqual(to("deferred", "in_progress"), {"open", "dropped"})
        self.assertEqual(to("deferred", "in_review"), {"in_review", "dropped"})
        self.assertEqual(to("dropped", "mine"), {"mine"})
        self.assertEqual(to("deferred"), {"todo", "dropped"})
        self.assertEqual(to("deferred", None, ["task"]), {"planned", "dropped"})

    def test_what_a_card_holds(self):
        found = made(
            epic("open", GO | {"pr": 7}, labels=["quick", "nice"], comments=[{"author": "user", "created_at": "now", "text": "a\nb"}]),
            issue("a", "in_progress", "e", metadata={"worker": "a-1", "state": "running", "since": 1}),
            issue("deep", "open", "a"),
            issue("q", "mine", "e", description="1 or 2?"),
            issue("f", "planned", "e", labels=["feedback"], metadata={"from": "tester", "verdict": "fix"}),
        )
        self.assertEqual(list(found), ["e"])
        card = found["e"]
        self.assertEqual(card["pr"], {"number": 7, "url": "https://github.com/someone/repo/pull/7"})
        self.assertEqual(card["tags"], ["nice"])
        self.assertEqual({t["id"]: t["state"] for t in card["tasks"]}, {"a": "in_progress", "deep": "open", "q": "mine"})
        self.assertEqual([(i["id"], i["from"], i["says"], i["verdict"]) for i in card["items"]], [("q", None, "Q\n\n1 or 2?", None), ("f", "tester", "F", "fix")])
        self.assertEqual(card["agent"], {"name": "a-1", "state": "running", "active": True, "transcript": None})
        self.assertEqual(card["comments"], [{"who": "user", "when": "now", "text": "a\nb"}])

    def test_which_questions_take_an_answer(self):
        card = made(epic("planned"), issue("q", "mine", "e"), issue("f", "planned", "e", labels=["feedback"]))["e"]
        self.assertEqual({i["id"]: i["open"] for i in card["items"]}, {"q": True, "f": False})

    def test_machines_only_where_main_can_be_deployed(self):
        def machines(place, source="chea-vuthearith/dotfiles", ending="merge"):
            with mock.patch.object(dispatcher, "settings_of", lambda _: {"ending": ending}):
                return list(made(epic(place), row=ROW | {"source": source})["e"]["machines"])

        for place in ("planning", "planned", "in_review"):
            self.assertEqual(machines(place), list(dispatcher.HOSTS), place)
        self.assertEqual(machines("todo"), [])
        self.assertEqual(machines("in_review", source="someone/repo"), [])
        self.assertEqual(machines("in_review", ending=None), [])

    def test_only_a_feature_of_a_project_has_a_choice_of_profiles(self):
        self.assertEqual(made(epic("planned"))["e"]["profiles"], dispatcher.PROFILES)
        self.assertEqual(made(issue("t", "todo"))["t"]["profiles"], [])

    def test_profile(self):
        def profile(row, **metadata):
            return made(issue("t", "open", metadata=metadata), row=ROW | {"profile": row})["t"]["profile"]

        self.assertEqual(profile("personal"), {"name": "personal", "override": False})
        self.assertEqual(profile("personal", profile="default"), {"name": "default", "override": True})
        self.assertEqual(profile("personal", profile="personal"), {"name": "personal", "override": False})


class Live(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        hooks = Path(os.environ["XDG_CONFIG_HOME"]) / "beads/hooks"
        hooks.mkdir(parents=True)
        script = (HERE.parent / "changed.sh").read_text().replace("@profiles@", os.environ["DISPATCHER_PROFILES"])
        for name in ("on_create", "on_update", "on_close"):
            (hooks / name).write_text(f"#!{shutil.which('bash')}\n{script}")
            (hooks / name).chmod(0o755)
        for profile in dispatcher.PROFILES:
            (dispatcher.RUNTIME / profile).mkdir(parents=True)
        cls.ids = {}
        for name in ("one", "two"):
            dispatcher.sh("git", "init", "-q", "-b", "main", str(HOME / name))
            cls.ids[name] = cls.create(name, "first")
        (LISTS / "two/settings.json").write_text('{"profile": "personal"}')
        cls.ids["personal"] = dispatcher.bd("personal", "create", "milk", "-s", "mine", "--silent").strip()

    @staticmethod
    def create(name, title):
        return dispatcher.sh("bd", "create", title, "--silent", cwd=HOME / name).strip()

    def dispatcher_runs(self, profile):
        file = (dispatcher.RUNTIME / profile / "waiting").open("a+")
        self.addCleanup(file.close)
        fcntl.flock(file, fcntl.LOCK_EX)
        return file

    def watch(self):
        child = subprocess.Popen([sys.executable, HERE.parent / "dispatcher.py", "watch"], stdout=subprocess.PIPE)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        self.addCleanup(child.stdout.close)
        return child

    def line(self, child, seconds):
        self.assertTrue(select.select([child.stdout], [], [], seconds)[0], f"no line within {seconds} s")
        return json.loads(child.stdout.readline())

    def test_all_lists_of_all_profiles(self):
        self.dispatcher_runs("default")
        self.dispatcher_runs("personal")
        out = json.loads(dispatcher.sh(sys.executable, str(HERE.parent / "dispatcher.py"), "cards"))
        self.assertEqual((out["errors"], out["stopped"]), ([], []))
        found = [(c["id"], c["list"], c["profile"]["name"]) for c in out["cards"] if c["id"] in self.ids.values()]
        self.assertCountEqual(found, [(self.ids["one"], "one", "default"), (self.ids["two"], "two", "personal"), (self.ids["personal"], "personal", "default")])

    def test_watch_shows_a_change_within_two_seconds(self):
        child = self.watch()
        self.line(child, 20)
        # as the dispatcher does it: its own changes count too
        dispatcher.sh("env", "DISPATCHER=default", "bd", "@one", "update", self.ids["one"], "--title", "renamed")
        card = next(c for c in self.line(child, 2)["cards"] if c["id"] == self.ids["one"])
        self.assertEqual(card["title"], "renamed")
        dispatcher.bd("two", "comment", self.ids["two"], "hello")
        card = next(c for c in self.line(child, 2)["cards"] if c["id"] == self.ids["two"])
        self.assertEqual([c["text"] for c in card["comments"]], ["hello"])

    def test_watch_names_a_stopped_dispatcher(self):
        self.dispatcher_runs("default")
        personal = self.dispatcher_runs("personal")
        child = self.watch()
        self.assertEqual(self.line(child, 20)["stopped"], [])
        personal.close()
        line = self.line(child, 2)
        self.assertEqual(line["stopped"], ["personal"])
        self.assertIn(self.ids["two"], [c["id"] for c in line["cards"]])

    def test_watch_ends_with_its_reader(self):
        child = self.watch()
        self.line(child, 20)
        child.stdout.close()
        self.assertEqual(child.wait(2), 0)

    def test_a_list_that_cannot_be_read(self):
        broken = LISTS / "broken"
        shutil.copytree(LISTS / "one", broken, symlinks=True)
        self.addCleanup(shutil.rmtree, broken)
        settings = broken / ".beads/metadata.json"
        settings.write_text(json.dumps(json.loads(settings.read_text()) | {"dolt_database": "gone"}))
        line = self.line(self.watch(), 20)
        self.assertEqual([e["list"] for e in line["errors"]], ["broken"])
        self.assertTrue(line["errors"][0]["error"])
        self.assertLessEqual(set(self.ids.values()), {c["id"] for c in line["cards"]})


if __name__ == "__main__":
    unittest.main()
