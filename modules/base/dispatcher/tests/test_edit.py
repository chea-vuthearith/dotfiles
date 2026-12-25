"""When `dispatch edit` refuses: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_edit.py'"""

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if "THROWAWAY" not in os.environ:
    throwaway = str(HERE.parents[1] / "beads/throwaway.sh")
    os.execv(throwaway, [throwaway, sys.executable, *sys.orig_argv[1:]])
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True
import cards  # noqa: E402
import dispatcher  # noqa: E402

THROWAWAY = Path(os.environ["THROWAWAY"])
REPO = Path(os.environ["HOME"]) / "edits"
SCRIPT = HERE.parent / "dispatcher.py"
BD = shutil.which("bd")


def bd(*argv):
    return dispatcher.bd("edits", *argv).strip()


def text(key):
    return dispatcher.bd_json("edits", "show", key)[0]["description"]


class Edit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        dispatcher.sh("git", "init", "-q", "-b", "main", str(REPO))
        dispatcher.git(REPO, "remote", "add", "origin", "https://github.com/someone/edits")
        dispatcher.sh("bd", "create", "first", "-s", "todo", "--silent", cwd=REPO)

    def feature(self, status="open", released=True):
        """A card with a task in each state, all with the text `before`."""
        epic = bd("create", "card", "-t", "epic", "-s", status, "-d", "before", "--silent")
        if released:
            bd("update", epic, "--set-metadata", "go=review")
        new = lambda title: bd("create", title, "--parent", epic, "-s", "open", "-d", "before", "--silent")  # noqa: E731
        return epic, new("one"), new("two")

    def edit(self, key, script='echo mine >"$1"'):
        """What the editor `script` led to; it leaves the file `ran`."""
        self.ran = THROWAWAY / "ran"
        self.ran.unlink(missing_ok=True)
        path = THROWAWAY / "edit-it"
        path.write_text(f"#!{shutil.which('bash')}\ntouch {self.ran}\n{script}\n")
        path.chmod(0o755)
        done = subprocess.run([sys.executable, SCRIPT, "edit", key], stdin=subprocess.DEVNULL, text=True, capture_output=True, env=os.environ | {"EDITOR": str(path)})
        self.assertNotIn("Traceback", done.stderr)
        return done

    def assertSaved(self, key):
        done = self.edit(key)
        self.assertIn("description saved", done.stdout, done.stderr)
        self.assertEqual(text(key), "mine")

    def assertRefused(self, key, card):
        done = self.edit(key)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stderr, f"dispatch: {cards.NO_EDIT}; write to it with: dispatch comment {card}\n")
        self.assertFalse(self.ran.exists(), "the editor was opened")
        self.assertEqual(text(key), "before")

    def assertKept(self, key, why, script):
        done = self.edit(key, script)
        self.assertEqual(done.returncode, 1)
        self.assertIn(why, done.stderr)
        path = Path(done.stderr.partition("your text is in ")[2].partition(" on ")[0])
        self.assertEqual(path.read_text(), "mine\n")
        path.unlink()

    def shown(self, key):
        return dispatcher.find_card(key).card["no_edit"]

    def test_a_card_that_runs_is_closed_and_its_next_task_is_not(self):
        epic, one, two = self.feature()
        self.assertIsNone(self.shown(epic))
        bd("update", one, "--set-metadata", "state=running")
        self.assertEqual(self.shown(epic), cards.NO_EDIT)
        self.assertRefused(epic, epic)
        self.assertRefused(one, epic)
        self.assertSaved(two)

    def test_a_task_that_had_a_worker_stays_closed(self):
        epic, one, two = self.feature()
        bd("update", one, "-s", "in_progress")
        bd("update", one, "-s", "blocked")
        self.assertRefused(one, epic)
        self.assertSaved(two)

    def test_a_blocked_card(self):
        epic, one, _ = self.feature(status="blocked")
        self.assertRefused(epic, epic)
        self.assertSaved(one)

    def test_before_the_start(self):
        for status, released in (("todo", False), ("planning", False), ("open", False), ("open", True)):
            with self.subTest(status, released=released):
                epic, one, _ = self.feature(status, released)
                self.assertSaved(epic)
                self.assertSaved(one)

    def test_the_work_starts_while_he_edits(self):
        epic, one, _ = self.feature()
        for key in (one, epic):
            with self.subTest(key):
                bd("update", one, "--unset-metadata", "state")
                self.assertKept(key, cards.NO_EDIT, f'echo mine >"$1"; {BD} @edits update {one} --set-metadata state=running >/dev/null')
                self.assertEqual(text(key), "before")

    def test_it_goes_away_while_he_edits(self):
        _, one, _ = self.feature()
        self.assertKept(one, f"there is no {one}", f'echo mine >"$1"; {BD} @edits delete {one} --force >/dev/null')


if __name__ == "__main__":
    unittest.main()
