"""`dispatch project`: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_project.py'"""

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from isolate import isolate

HERE = Path(__file__).resolve().parent
isolate()
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True
import dispatcher  # noqa: E402

HOME = Path(os.environ["HOME"])
CODE = HOME / "code"
BIN = Path(os.environ["THROWAWAY"]) / "bin"
GITHUB = Path(os.environ["THROWAWAY"]) / "github"  # the repos `gh repo clone` finds, by OWNER/REPO in lower case
SCRIPT = HERE.parent / "dispatcher.py"
# like GitHub: any case finds a repo, and origin gets its present name, here from the file `renamed`
GH = f"""#!{shutil.which("bash")}
set -e
case "$1 $2" in
  "api user") echo Me ;;
  "repo clone")
    repo={GITHUB}/${{3,,}}
    if [[ -e $repo/broken ]]; then mkdir -p "$4/.git"; echo "connection lost" >&2; exit 1; fi
    git clone -q "$repo" "$4"
    name=$3
    if [[ -e $repo/renamed ]]; then name=$(<"$repo/renamed"); fi
    git -C "$4" remote set-url origin "https://github.com/$name.git"
    ;;
  *) echo "gh $*" >&2; exit 1 ;;
esac
"""


def repo_at(folder, origin=None):
    dispatcher.sh("git", "init", "-q", "-b", "main", str(folder))
    dispatcher.git(folder, "commit", "-q", "--allow-empty", "-m", "start")
    if origin:
        dispatcher.git(folder, "remote", "add", "origin", origin)
    return folder


def on_disk():
    """The projects' folders, also hidden ones."""
    return sorted(str(path.relative_to(CODE)) for path in CODE.glob("*/*"))


class Project(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (BIN / "gh").write_text(GH)
        for name in ("me/mine", "them/theirs", "them/second", "them/third", "them/old", "them/broken", "them/taken", "them/there", "them/no-list"):
            repo_at(GITHUB / name)
        (GITHUB / "them/broken/broken").touch()
        (GITHUB / "them/old/renamed").write_text("Them/New")

    def project(self, *argv, **env):
        done = subprocess.run([sys.executable, SCRIPT, "project", *argv], text=True, capture_output=True, env=os.environ | env, cwd=HOME)
        self.assertNotIn("Traceback", done.stderr)
        return done

    def add(self, *argv):
        done = self.project("add", *argv)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def refused(self, *argv, **env):
        before = on_disk(), dispatcher.lists()
        done = self.project(*argv, **env)
        self.assertEqual((done.returncode, done.stdout), (1, ""), argv)
        self.assertEqual((on_disk(), dispatcher.lists()), before, argv)
        return done.stderr

    def shown(self, name):
        done = subprocess.run([sys.executable, SCRIPT, "cards"], text=True, capture_output=True, check=True)
        board = json.loads(done.stdout)
        self.assertEqual([card for card in board["cards"] if card["list"] == name], [])
        return next(row for row in board["lists"] if row["name"] == name)

    def test_add_and_ending(self):
        self.assertEqual(self.add("https://github.com/Me/Mine/pull/5?a=b", "--profile", "personal"), "mine")
        self.assertEqual(dispatcher.lists()["mine"], {"source": "me/mine", "checkout": str(CODE / "personal/Mine"), "profile": "personal"})
        self.assertEqual(self.shown("mine"), {"name": "mine", "repo": "mine", "works": True, "profile": "personal", "ending": "review"})
        for again in ("me/mine", "git@github.com:ME/mine.git", "https://github.com/me/mine.git"):
            self.assertIn("already the project mine", self.refused("add", again, "--profile", "default"))

        self.assertEqual(self.project("ending", "mine").stdout, "mine  review\n")
        self.assertEqual(self.project("ending", "mine", "merge").stdout, "mine  merge\n")
        self.assertEqual(self.shown("mine")["ending"], "merge")
        for wrong in ("deploy", ""):
            self.assertIn("merge or review", self.refused("ending", "mine", wrong))
        self.assertEqual(dispatcher.settings_of("mine"), {"profile": "personal", "ending": "merge"})
        self.assertEqual(self.project("ending", "mine", "review").stdout, "mine  review\n")
        self.assertEqual(dispatcher.settings_of("mine"), {"profile": "personal"})
        for name in ("nowhere", "personal"):
            self.assertIn("no project", self.refused("ending", name, "merge"))

    def test_other_forms_go_to_work(self):
        for link, name in (("git@github.com:them/theirs.git", "theirs"), ("them/second", "second"), ("https://github.com/them/third.git", "third")):
            self.assertEqual(self.add(link), name)
            self.assertEqual(dispatcher.lists()[name], {"source": f"them/{name}", "checkout": str(CODE / "work" / name), "profile": "default"})

    def test_wrong_links_and_profiles(self):
        for link in ("", "theirs", "them/", "them/..", "them/.git", "../theirs", "-u/x", "a/b/c", "https://gitlab.com/them/theirs", "https://github.com/them", "git@github.com:a/b/c"):
            self.assertIn("not a repo on GitHub", self.refused("add", link))
        for profile in ("nobody", ""):
            self.assertIn("no omp profile", self.refused("add", "them/there", "--profile", profile))

    def test_failed_clone(self):
        for repo in ("missing", "broken"):
            self.assertIn("gh repo clone", self.refused("add", f"them/{repo}"))

    def test_failed_list(self):
        self.assertIn("server is down", self.refused("add", "them/no-list", BEADS_DOLT_SERVER_PORT="1"))

    def test_folder_that_is_there(self):
        taken = CODE / "work/taken"
        taken.mkdir(parents=True)
        self.assertIn("is not a checkout", self.refused("add", "them/taken"))
        (taken / "file").touch()
        self.assertIn("is not a checkout", self.refused("add", "them/taken"))
        repo_at(taken, "https://github.com/other/taken")
        self.assertIn("is not a checkout", self.refused("add", "them/taken"))
        self.assertTrue((taken / "file").exists())

        there = repo_at(CODE / "work/there", "git@github.com:Them/there.git")
        (there / "own work").touch()
        self.refused("add", "them/there", BEADS_DOLT_SERVER_PORT="1")
        self.assertEqual(self.add("them/there"), "there")
        self.assertEqual(dispatcher.lists()["there"]["checkout"], str(there))
        self.assertTrue((there / "own work").exists())

    def test_renamed_on_github(self):
        self.assertEqual(self.add("them/old"), "new")
        shutil.rmtree(CODE / "work/old")
        self.assertIn("already the project new", self.refused("add", "them/old"))

    def test_runs_on_the_server(self):
        (BIN / "ssh").write_text(f'#!{shutil.which("bash")}\nprintf "%s\\n" "$@"\n')
        (BIN / "ssh").chmod(0o755)
        self.addCleanup((BIN / "ssh").unlink)
        self.assertEqual(self.project("add", "a/b", DISPATCHER_HOST="elsewhere").stdout.splitlines()[1:], ["elsewhere", "dispatch project add a/b"])


if __name__ == "__main__":
    unittest.main()
