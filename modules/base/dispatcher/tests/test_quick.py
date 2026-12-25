"""`dispatch quick`: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_quick.py'"""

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
import dispatcher  # noqa: E402

HOME = Path(os.environ["HOME"])
SCRIPT = HERE.parent / "dispatcher.py"
SOURCES = {"quick-tool": dispatcher.DEPLOY_REPO, "quick-shop": f"{dispatcher.OWNER}/quick-shop", "quick-work": "someone/quick-work"}


class Quick(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for name, source in SOURCES.items():
            dispatcher.sh("git", "init", "-q", "-b", "main", str(HOME / name))
            dispatcher.git(HOME / name, "remote", "add", "origin", f"https://github.com/{source}")
            dispatcher.git(HOME / name, "commit", "-q", "--allow-empty", "-m", "start")
            dispatcher.sh("bd", "create", "first", "-s", "todo", "--silent", cwd=HOME / name)

    def quick(self, *argv, stdin="", cwd=HOME, **env):
        done = subprocess.run([sys.executable, SCRIPT, "quick", *argv], input=stdin, text=True, capture_output=True, env=os.environ | env, cwd=cwd)
        self.assertNotIn("Traceback", done.stderr)
        return done

    def made(self, *argv, **options):
        """What was printed, the list, the epic and its task."""
        done = self.quick(*argv, **options)
        self.assertRegex(done.stdout, r"^\S+ in \S+, then ", done.stderr)
        key = done.stdout.split()[0]
        name = dispatcher.find_list(key)
        epic = dispatcher.bd_json(name, "show", key)[0]
        task = next(i for i in dispatcher.bd_json(name, "list", "--all", "--limit", "0") if i.get("parent") == key)
        return done.stdout, name, epic, task

    def refused(self, *argv, **options):
        done = self.quick(*argv, **options)
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        return done.stderr

    def test_list_wins_over_the_text_and_the_folder(self):
        text = "-fix quick-tool and quick-work $(x)\n\nit's \"here\""
        _, name, epic, task = self.made("review", "--list", "quick-shop", stdin=text, cwd=HOME / "quick-tool")
        self.assertEqual((name, epic["title"]), ("quick-shop", "-fix quick-tool and quick-work $(x)"))
        self.assertTrue(task["description"].startswith(f"{text}\n"))
        self.assertEqual((epic["status"], epic["metadata"]["go"]), ("open", "review"))

    def test_without_list(self):
        self.assertEqual(self.made("review", "fix", "the", "quick-shop")[1], "quick-shop")
        self.assertEqual(self.made("review", "fix it", cwd=HOME / "quick-work")[1], "quick-work")
        self.assertEqual(self.made("review", stdin="fix it", cwd=HOME / "quick-work")[1], "quick-work")
        self.assertIn("several repos", self.refused("review", "quick-shop and quick-tool"))
        self.assertIn("no text", self.refused("review"))
        self.assertIn("usage", self.refused("later", "x"))

    def test_how_far_it_goes(self):
        for name, allowed in (("quick-tool", "deploy"), ("quick-shop", "merge"), ("quick-work", "review")):
            with self.subTest(name):
                said, _, epic, _ = self.made("deploy", "--list", name, "x")
                self.assertEqual(epic["metadata"]["finish"], allowed)
                self.assertIn(f"then {allowed}", said)
                self.assertEqual("(not deploy" in said, allowed != "deploy")

    def test_options_in_any_order(self):
        for options in (("--list", "quick-shop", "--profile", "personal"), ("--profile", "personal", "--list", "quick-shop")):
            _, name, epic, _ = self.made("merge", *options, "say", "--list", "twice")
            self.assertEqual((name, epic["title"], epic["metadata"]["profile"]), ("quick-shop", "say --list twice", "personal"))

    def test_a_list_without_workers_is_refused(self):
        for name in ("nowhere", "personal", ""):
            self.assertIn("there is no list", self.refused("review", "--list", name, "x"))

    def test_only_with_a_list_it_runs_on_the_server(self):
        bin = Path(os.environ["THROWAWAY"]) / "bin"
        (bin / "ssh").write_text(f'#!{shutil.which("bash")}\nprintf "%s\\n" "$@"\n')
        (bin / "ssh").chmod(0o755)
        self.addCleanup((bin / "ssh").unlink)
        far = {"DISPATCHER_HOST": "elsewhere"}
        self.assertEqual(self.quick("review", "--list", "quick-shop", stdin="x", **far).stdout.splitlines()[1:], ["elsewhere", "dispatch quick review --list quick-shop"])
        self.assertRegex(self.quick("review", "quick-shop", "--list", **far).stdout, r"\nquick-shop-\S+ in ")


if __name__ == "__main__":
    unittest.main()
