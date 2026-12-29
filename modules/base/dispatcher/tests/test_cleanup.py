"""`dispatch cleanup`: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_cleanup.py'"""

import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from isolate import isolate

HERE = Path(__file__).resolve().parent
isolate()
os.environ["DISPATCHER_PROFILE"] = "default"
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True
import dispatcher  # noqa: E402

REPO = Path(os.environ["HOME"]) / "repo"


def bd(*argv):
    return dispatcher.bd("repo", *argv).strip()


def git(*argv):
    return dispatcher.git(REPO, *argv)


def branches():
    return git("for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads").split()


class Cleanup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        dispatcher.sh("git", "init", "-q", "-b", "main", str(REPO))
        (REPO / ".gitignore").write_text("*.log\nbuild/\n")
        (REPO / "file").write_text("old\n")
        git("add", "-A")
        git("commit", "-q", "-m", "start")
        dispatcher.sh("bd", "create", "first", "-s", "dropped", "--silent", cwd=REPO)

    def setUp(self):
        self.name = self.id().rsplit(".", 1)[-1].replace("_", "-")
        self.cards = []
        self.addCleanup(lambda: [bd("update", c, "-s", "closed", "--force", "--unset-metadata", "worktree") for c in self.cards])

    def card(self, status="dropped", *more, name=None, folder=None):
        """A card with a worktree on a branch of its own."""
        branch = f"feat/{name or self.name}"
        if folder is None:
            folder = Path(os.environ["HOME"]) / "trees" / (name or self.name)
            git("worktree", "add", "-q", "-b", branch, str(folder))
        card = bd("create", name or self.name, "-s", status, "--silent", *(more or ("-t", "epic")))
        bd("update", card, "--set-metadata", f"worktree={folder}", "--set-metadata", f"branch={branch}", "--set-metadata", "base=main")
        self.cards.append(card)
        return card, folder, branch

    def cleanup(self):
        """How it ended, and what it wrote to the log."""
        with mock.patch.object(dispatcher, "log") as log, mock.patch("builtins.print"):
            code = dispatcher.cleanup()
        return code, "\n".join(call.args[0] for call in log.call_args_list)

    def test_leftover_work_is_on_the_branch_and_ignored_files_are_in_the_log(self):
        card, folder, branch = self.card()
        (folder / "file").write_text("new\n")
        (folder / "staged").write_text("staged\n")
        dispatcher.git(folder, "add", "staged")
        (folder / "dir").mkdir()
        (folder / "dir/ünträcked file").write_text("untracked\n")
        (folder / "secret.log").write_text("x")
        (folder / "build").mkdir()
        (folder / "build/out").write_text("x")
        code, log = self.cleanup()
        self.assertEqual(code, 0, log)
        self.assertFalse(folder.exists())
        for path, text in {"file": "new", "staged": "staged", "dir/ünträcked file": "untracked"}.items():
            self.assertEqual(git("show", f"{branch}:{path}"), text)
        self.assertIn(f"{card}: ignored, so not on {branch}: secret.log", log)
        self.assertIn(f"{card}: ignored, so not on {branch}: build/", log)
        self.assertNotIn("cked file", log)

    def test_a_branch_without_anything_new_stays(self):
        _, folder, branch = self.card()
        self.assertEqual(self.cleanup()[0], 0)
        self.assertFalse(folder.exists())
        self.assertIn(branch, branches())
        self.assertEqual(self.cleanup(), (0, ""))

    def test_a_failed_commit_keeps_the_worktree_and_the_others_go_on(self):
        _, folder, branch = self.card()
        _, other, _ = self.card(name="after-the-failed-one")
        (folder / "new").write_text("work\n")
        hook = REPO / ".git/hooks/prepare-commit-msg"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\necho no commit today >&2\nexit 1\n")
        hook.chmod(0o755)
        self.addCleanup(hook.unlink, missing_ok=True)
        code, log = self.cleanup()
        self.assertEqual(code, 1)
        self.assertIn("no commit today", log)
        self.assertEqual((folder / "new").read_text(), "work\n")
        self.assertFalse(other.exists())
        hook.unlink()
        self.assertEqual(self.cleanup()[0], 0)
        self.assertEqual(git("show", f"{branch}:new"), "work")

    def test_cards_that_are_not_dropped_keep_theirs(self):
        folders = [self.card(status, name=f"kept-{status}")[1] for status in ("open", "deferred", "in_review", "closed")]
        self.assertEqual(self.cleanup(), (0, ""))
        self.assertTrue(all(folder.is_dir() for folder in folders))

    def test_a_card_he_takes_back_meanwhile_is_left_alone(self):
        card, folder, _ = self.card()
        (folder / "new").write_text("work\n")
        moving = dispatcher.moving

        def taken_back(card_id):
            bd("update", card, "-s", "in_review")
            return moving(card_id)

        with mock.patch.object(dispatcher, "moving", taken_back):
            self.assertEqual(self.cleanup(), (0, ""))
        self.assertIn("new", dispatcher.git(folder, "status", "--porcelain"))

    def test_a_card_that_comes_back_gets_its_worktree_again_in_the_same_place(self):
        card, folder, _ = self.card()
        (folder / "new").write_text("work\n")
        self.cleanup()
        self.assertFalse(folder.exists())
        issue = dispatcher.bd_json("repo", "show", card)[0]
        self.assertEqual(dispatcher.worktree_of(issue, dispatcher.lists()["repo"]), str(folder))
        self.assertEqual((folder / "new").read_text(), "work\n")

    def test_a_running_agent_keeps_it(self):
        card, folder, _ = self.card()
        task = bd("create", "task", "--parent", card, "-s", "in_progress", "--silent")
        bd("update", task, "--set-metadata", "state=running")
        self.assertIn("an agent still has it", self.cleanup()[1])
        self.assertTrue(folder.is_dir())
        bd("update", task, "--set-metadata", "state=parked")
        self.cleanup()
        self.assertFalse(folder.exists())

    def test_the_worktree_of_a_parallel_task_goes_too(self):
        card, folder, _ = self.card()
        _, own, branch = self.card("open", "--parent", card, name="parallel-task")
        (own / "new").write_text("work\n")
        self.assertEqual(self.cleanup()[0], 0)
        self.assertFalse(folder.exists() or own.exists())
        self.assertEqual(git("show", f"{branch}:new"), "work")

    def test_one_that_another_card_uses_stays(self):
        _, folder, _ = self.card()
        self.card("in_review", folder=folder)
        self.assertIn("another card uses it", self.cleanup()[1])
        self.assertTrue(folder.is_dir())

    def test_one_on_another_branch_stays_untouched(self):
        _, folder, _ = self.card()
        dispatcher.git(folder, "switch", "-q", "-c", "something-else")
        (folder / "new").write_text("work\n")
        self.assertIn("it is on something-else", self.cleanup()[1])
        self.assertIn("new", dispatcher.git(folder, "status", "--porcelain"))

    def test_a_repo_inside_it_keeps_it(self):
        _, folder, _ = self.card()
        dispatcher.sh("git", "init", "-q", str(folder / "inner"))
        dispatcher.git(folder / "inner", "commit", "-q", "--allow-empty", "-m", "only here")
        self.assertIn("other git repos in it: inner/", self.cleanup()[1])
        self.assertTrue((folder / "inner/.git").is_dir())

    def test_the_command(self):
        _, folder, _ = self.card()
        done = subprocess.run([sys.executable, HERE.parent / "dispatcher.py", "cleanup"], text=True, capture_output=True)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn(f"removed {folder}", done.stdout)


if __name__ == "__main__":
    unittest.main()
