"""What planners do, on their cards and in `dispatch follow`:
python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_planner.py'"""

import json
import os
import select
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path

from isolate import isolate

HERE = Path(__file__).resolve().parent
isolate()
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True
import cards  # noqa: E402
import dispatcher  # noqa: E402

THROWAWAY = Path(os.environ["THROWAWAY"])
REPO = Path(os.environ["HOME"]) / "repo"
HOST = os.uname().nodename
PANES, ASKED = THROWAWAY / "panes.json", THROWAWAY / "tern.log"


def bd(*argv):
    return dispatcher.sh("bd", *argv, cwd=REPO).strip()


def message(role, *content, **more):
    return {"type": "message", "message": {"role": role, "content": list(content), **more}}


def says(text):
    return message("assistant", {"type": "text", "text": text})


def calls(name, key, **arguments):
    return message("assistant", {"type": "toolCall", "id": key, "name": name, "arguments": arguments})


def result(key):
    return message("toolResult", {"type": "text", "text": "ok"}, toolCallId=key)


class Planner(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        hooks = Path(os.environ["XDG_CONFIG_HOME"]) / "beads/hooks"
        hooks.mkdir(parents=True)
        script = (HERE.parent / "changed.sh").read_text().replace("@profiles@", os.environ["DISPATCHER_PROFILES"])
        for name in ("on_create", "on_update", "on_close"):
            (hooks / name).write_text(f"#!{shutil.which('bash')}\n{script}")
            (hooks / name).chmod(0o755)
        tern = THROWAWAY / "bin/tern"
        tern.write_text(f'#!{shutil.which("bash")}\necho "$*" >>{ASKED}\nexec cat {PANES}\n')
        tern.chmod(0o755)
        dispatcher.sh("git", "init", "-q", "-b", "main", str(REPO))

    def setUp(self):
        self.path = THROWAWAY / f"{self.id()}.jsonl"
        self.write({"type": "session"}, message("user", {"type": "text", "text": "pin a dashboard"}, attribution="user"))
        self.panes((7, True))
        ASKED.unlink(missing_ok=True)

    def write(self, *lines):
        with self.path.open("a") as file:
            file.writelines(json.dumps(line, separators=(",", ":")) + "\n" for line in lines)
        os.utime(self.path, (time.time() - 10,) * 2)

    def panes(self, *panes):
        """The number of each pane with omp and whether Tern calls it working; pane 1 has only a shell."""
        found = [{"pane": pane, "working": working, "omp_session_file": str(self.path)} for pane, working in panes]
        new = PANES.with_suffix(".new")
        new.write_text(json.dumps({"panes": [{"pane": 1, "working": False, "omp_session_file": None}, *found]}))
        new.replace(PANES)

    def card(self, pane, place="planning"):
        key = bd("create", "a feature", "-t", "epic", "-s", place, "--metadata", json.dumps({"planner_pane": pane}), "--silent")
        self.addCleanup(bd, "update", key, "-s", "closed", "--force")
        return key

    def shown(self, *keys):
        found = {card["id"]: card for card in cards.board()["cards"]}
        return [found[key] for key in keys]

    def state(self, key):
        planner = self.shown(key)[0]["planner"]
        return planner and planner["state"]

    def run_dispatch(self, *argv):
        child = subprocess.Popen([sys.executable, HERE.parent / "dispatcher.py", *argv], stdout=subprocess.PIPE, bufsize=0)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        self.addCleanup(child.stdout.close)
        return child

    def line(self, child, seconds):
        self.assertTrue(select.select([child.stdout], [], [], seconds)[0], f"no line within {seconds} s")
        return json.loads(child.stdout.readline())

    def test_works_and_waits(self):
        key = self.card(f"{HOST}:7")
        [card] = self.shown(key)
        self.assertEqual((card["planner"], card["red"]), ({"host": HOST, "state": "working"}, None))
        self.write(says("Per user?"))
        self.panes((7, False))
        [card] = self.shown(key)
        self.assertEqual((card["planner"], card["red"]), ({"host": HOST, "state": "waiting"}, "Answer the planner"))

    def test_a_question_open_in_omp_waits_though_tern_calls_it_working(self):
        key = self.card(f"{HOST}:7")
        self.write(calls("bash", "1", command="ls"))
        self.assertEqual(self.state(key), "working")
        self.write(result("1"), calls("ask", "2"))
        self.assertEqual(self.state(key), "waiting")
        self.write(result("2"))
        self.assertEqual(self.state(key), "working")

    def test_between_two_steps_it_works(self):
        key = self.card(f"{HOST}:7")
        self.write(calls("bash", "1", command="ls"), result("1"))
        self.panes((7, False))
        os.utime(self.path)
        self.assertEqual(self.state(key), "working")
        os.utime(self.path, (time.time() - 10,) * 2)  # stopped by the user
        self.assertEqual(self.state(key), "waiting")

    def test_on_another_host(self):
        [card] = self.shown(self.card("elsewhere:7"))
        self.assertEqual((card["planner"], card["red"]), ({"host": "elsewhere", "state": None}, None))
        self.assertFalse(ASKED.exists())

    def test_closed_pane_shell_and_card_that_is_planned(self):
        gone, shell, planned = self.card(f"{HOST}:9"), self.card(f"{HOST}:1"), self.card(f"{HOST}:7", "planned")
        self.assertEqual([card["planner"] for card in self.shown(gone, shell, planned)], [None] * 3)

    def test_without_tern(self):
        key = self.card(f"{HOST}:7")
        PANES.unlink()
        self.assertIsNone(self.state(key))

    def test_tern_is_asked_once_and_only_for_a_planner_here(self):
        self.card(f"{HOST}:7", "planned")
        cards.board()
        self.assertFalse(ASKED.exists())
        both = self.shown(self.card(f"{HOST}:7"), self.card(f"{HOST}:7"))
        self.assertEqual([card["planner"]["state"] for card in both], ["working"] * 2)
        self.assertEqual(ASKED.read_text(), "inspect --json\n")

    def test_watch_tells_a_change_within_three_seconds(self):
        key = self.card(f"{HOST}:7")
        child = self.run_dispatch("watch")
        planner = lambda: next(c for c in self.line(child, 3)["cards"] if c["id"] == key)["planner"]  # noqa: E731
        self.assertEqual(self.line(child, 10)["cards"][0]["planner"]["state"], "working")
        self.write(says("Per user?"))
        self.panes((7, False))
        self.assertEqual(planner()["state"], "waiting")
        self.panes()
        self.assertIsNone(planner())
        self.assertFalse(select.select([child.stdout], [], [], 3)[0], "a line without a change")

    def test_follow(self):
        self.write(calls("bash", "1", command="ls"), result("1"), says("Per user?"))
        child = self.run_dispatch("follow", self.card(f"{HOST}:7"))
        head = {"worker": "planner", "state": "working", "waiting": [], "new": True}
        lines = [{"who": "you", "text": "pin a dashboard"}, {"who": "tool", "text": "bash  ls"}, {"who": "worker", "text": "Per user?"}]
        self.assertEqual([self.line(child, 10) for _ in range(4)], [head, *lines])
        self.write(says("Or for all?"))
        self.assertEqual(self.line(child, 2), {"who": "worker", "text": "Or for all?"})
        self.panes((7, False))
        self.assertEqual(self.line(child, 3), head | {"state": "waiting", "new": False})
        self.panes()
        self.assertEqual(self.line(child, 3), {"worker": None, "state": None, "waiting": [], "new": True})

    def test_follow_shows_a_worker_before_the_planner(self):
        key = self.card(f"{HOST}:7")
        bd("update", key, "--set-metadata", "worker=someone-1", "--set-metadata", "state=running", "--set-metadata", "since=1")
        self.assertEqual(self.line(self.run_dispatch("follow", key), 10)["worker"], "someone-1")

    def test_no_telegram_message(self):
        self.write(says("Per user?"))
        self.panes((7, False))
        red = dispatcher.RedCards()
        red.look()
        key = self.card(f"{HOST}:7")
        self.assertEqual(self.state(key), "waiting")
        red.look()
        self.assertIsNone(red.due)


if __name__ == "__main__":
    unittest.main()
