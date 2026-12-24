"""`dispatch pause` and `resume`: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_pause.py'"""

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if "THROWAWAY" not in os.environ:
    throwaway = str(HERE.parents[1] / "beads/throwaway.sh")
    os.execv(throwaway, [throwaway, sys.executable, *sys.orig_argv[1:]])
os.environ.setdefault("DISPATCHER_PROFILE", "default")
os.environ["DISPATCHER_MIN_FREE_MB"] = "0"
os.environ["DISPATCHER_MAX_SESSION_MB"] = "1000000"  # a worker runs this inside a session that may be near the limit
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True
import cards  # noqa: E402
import dispatcher  # noqa: E402

THROWAWAY = Path(os.environ["THROWAWAY"])
REPO = Path(os.environ["HOME"]) / "repo"
LIST = Path(os.environ["XDG_DATA_HOME"]) / "beads/lists/repo"
TURNS = THROWAWAY / "turns.log"  # one line per turn of a worker: start or wake, worker, pid
GH = THROWAWAY / "gh.log"
WORKER = """
echo changed >>tracked.txt
echo new >>"untracked-$1.txt"
until [[ -e $THROWAWAY/finish-$1 ]]; do sleep 0.1; done
git add -A
git commit -qm "$1"
echo "done $1"
"""


def omp():
    """What omp gives the service, with a real process for each turn of a worker."""
    turns = {}

    def turn(kind, worker, job, folder, task):
        turns[job] = subprocess.Popen(["bash", "-c", WORKER, "worker", task], cwd=folder, text=True, stdout=subprocess.PIPE, start_new_session=True)
        with TURNS.open("a") as file:
            file.write(f"{kind} {worker} {turns[job].pid}\n")

    def agent(prompt, agent, label, **_):
        folder, task = (line.split(": ")[1] for line in prompt.splitlines()[:2])
        (THROWAWAY / f"{label}.session").write_text(json.dumps([folder, task]))
        turn("start", label, label, folder, task)
        return type("Handle", (), {"id": label})

    def wait(jobs, timeout=None):
        if jobs[0] not in turns:
            raise RuntimeError("unknown agent handle")
        child = turns[jobs[0]]
        try:
            child.wait(timeout)
        except subprocess.TimeoutExpired as error:
            raise TimeoutError from error
        if child.returncode:
            raise RuntimeError("cancelled")
        return [child.stdout.read()]

    def write(path, _):
        os.killpg(turns[path.removeprefix("proc://").removesuffix("/kill")].pid, signal.SIGKILL)

    class Tool:
        async def write(self, path, content):
            worker = path.removeprefix("agent://")
            session = THROWAWAY / f"{worker}.session"
            if not session.exists():
                return {"text": "no such agent", "hasError": True}
            job, number = worker, 2
            while job in turns:
                job, number = f"{worker}-{number}", number + 1
            turn("wake", worker, job, *json.loads(session.read_text()))
            return {"text": "", "details": {"message": {"receipts": [{"to": worker, "outcome": "woken"}]}}}

    return agent, wait, write, Tool()


class FakeWorkers:
    def __init__(self):
        self.jobs = {}
        self.turns = []

    def start(self, worker, prompt, review, strong, events):
        self.jobs[worker] = worker
        self.turns.append(("start", worker))

    def wake(self, worker, message, events):
        self.jobs[worker] = worker
        self.turns.append(("wake", worker))
        return True

    def stop(self, worker):
        self.jobs.pop(worker, None)

    def stop_running(self):
        self.jobs.clear()

    def own_job(self, worker):
        return False


def bd(*argv):
    return dispatcher.bd("repo", *argv).strip()


def show(issue):
    return dispatcher.bd_json("repo", "show", issue)[0]


def field(issue, name):
    return (show(issue).get("metadata") or {}).get(name)


def card(key):
    return next(c for c in cards.board()["cards"] if c["id"] == key)


def alive(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except FileNotFoundError:
        return False


class Pause(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for key, value in {"user.name": "test", "user.email": "test@localhost"}.items():
            dispatcher.sh("git", "config", "--global", key, value)
        gh = THROWAWAY / "bin/gh"
        gh.write_text(f"""#!{shutil.which('bash')}
echo "$*" >>"$THROWAWAY/gh.log"
if [[ "$1 $2" == "pr list" ]]; then
  echo '[{{"number": 12, "state": "OPEN", "isDraft": true, "author": {{"login": "chea-vuthearith"}}}}]'
elif [[ "$1 $2" == "pr checks" && -e $THROWAWAY/pause-in-checks ]]; then
  touch "$DISPATCHER_STATE/paused"
elif [[ "$1 $2" == "pr merge" && -e $THROWAWAY/pause-in-merge ]]; then
  touch "$DISPATCHER_STATE/paused"
fi
""")
        remote = THROWAWAY / "remote.git"
        dispatcher.sh("git", "init", "-q", "--bare", "-b", "main", str(remote))
        dispatcher.sh("git", "init", "-q", "-b", "main", str(REPO))
        (REPO / "tracked.txt").write_text("start\n")
        dispatcher.git(REPO, "add", ".")
        dispatcher.git(REPO, "commit", "-q", "-m", "start")
        dispatcher.sh("bd", "create", "first", "-s", "todo", "--silent", cwd=REPO)
        dispatcher.git(REPO, "remote", "add", "origin", str(remote))
        dispatcher.git(REPO, "push", "-q", "-u", "origin", "main")
        dispatcher.git(REPO, "remote", "set-head", "origin", "main")

    def setUp(self):
        for profile in dispatcher.PROFILES:
            (dispatcher.RUNTIME / profile).mkdir(parents=True, exist_ok=True)
        (LIST / "source").write_text(f"{REPO}\n")
        (LIST / "settings.json").write_text(json.dumps({"ending": "merge"}))
        for path in (GH, TURNS, THROWAWAY / "telegram-send.log"):
            path.write_text("")
        for path in (dispatcher.PAUSED, THROWAWAY / "pause-in-checks", THROWAWAY / "pause-in-merge"):
            path.unlink(missing_ok=True)

    def epic(self, *argv, tasks=1):
        epic = bd("create", self.id().rsplit(".", 1)[-1], "-t", "epic", "-s", "planned", "--silent", *argv)
        made = [bd("create", f"task {n}", "--parent", epic, "-s", "planned", "--silent", *argv) for n in range(tasks)]
        for issue in (epic, *made):
            self.addCleanup(bd, "update", issue, "-s", "closed", "--force", "--unset-metadata", "state", "--unset-metadata", "worker")
        return epic, *made

    def dispatch(self, *argv):
        done = subprocess.run([sys.executable, HERE.parent / "dispatcher.py", *argv], stdin=subprocess.DEVNULL, text=True, capture_output=True)
        self.assertNotIn("Traceback", done.stderr)
        return done

    def until(self, what, seconds=30):
        end = time.monotonic() + seconds
        while not (found := what()):
            self.assertLess(time.monotonic(), end, "it did not happen in time")
            time.sleep(0.1)
        return found

    def fake_loop(self):
        loop = dispatcher.Dispatcher(FakeWorkers())
        loop.waiting.take()
        self.addCleanup(loop.waiting.free)
        return loop

    # ------------------------------------------------ two services

    def serve(self, profile):
        child = subprocess.Popen([sys.executable, __file__, "serve"], env=os.environ | {"DISPATCHER_PROFILE": profile})

        def end():
            child.kill()
            child.wait()

        self.addCleanup(end)
        self.until(lambda: dispatcher.ring(profile, 5))
        return end

    def end_turns(self):
        for _, _, pid in self.turns():
            if alive(pid):
                os.killpg(int(pid), signal.SIGKILL)

    def turns(self):
        return [line.split() for line in TURNS.read_text().splitlines()]

    def test_two_profiles(self):
        self.addCleanup(self.end_turns)
        ends = [self.serve(profile) for profile in dispatcher.PROFILES]
        one, task_one = self.epic()
        two, task_two = self.epic()
        bd("update", two, "--set-metadata", "profile=personal")
        for epic in (one, two):
            self.assertEqual(self.dispatch("go", epic).returncode, 0)
        self.until(lambda: len(self.turns()) == 2)
        folders = {task: Path(field(epic, "worktree")) for epic, task in ((one, task_one), (two, task_two))}
        self.until(lambda: all((folder / f"untracked-{task}.txt").exists() for task, folder in folders.items()))
        self.assertEqual([field(epic, "runs_on") for epic in (one, two)], ["default", "personal"])
        workers = {task: field(task, "worker") for task in folders}

        began = time.monotonic()
        done = self.dispatch("pause")
        self.assertLess(time.monotonic() - began, 10)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("paused since", done.stdout)
        self.assertFalse([pid for _, _, pid in self.turns() if alive(pid)])
        for task, folder in folders.items():
            self.assertEqual(dispatcher.git(folder, "status", "--porcelain"), "")
            self.assertEqual(dispatcher.git(folder, "show", "HEAD:tracked.txt"), "start\nchanged")
            self.assertEqual(dispatcher.git(folder, "show", f"HEAD:untracked-{task}.txt"), "new")
            self.assertEqual(field(task, "state"), "paused")
        self.assertEqual([card(epic)["column"] for epic in (one, two)], ["in_progress"] * 2)
        self.assertRegex(cards.board()["paused"], r"^paused since \d+ \w+ \d\d:\d\d$")
        self.assertIn("paused since", self.dispatch("status").stdout.splitlines()[0])

        three, _ = self.epic("-p", "0")
        self.assertIn("after dispatch resume", self.dispatch("go", three).stdout)
        for end in ends:
            end()
        for profile in dispatcher.PROFILES:
            self.serve(profile)
        self.assertEqual(self.dispatch("ring").returncode, 0)
        time.sleep(3)
        self.assertEqual(len(self.turns()), 2)
        self.assertEqual(card(three)["column"], "open")

        done = self.dispatch("resume")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.until(lambda: len(self.turns()) == 5)
        time.sleep(1)
        later = self.turns()[2:]
        self.assertEqual({worker for kind, worker, _ in later if kind == "wake"}, set(workers.values()))
        self.assertEqual([kind for kind, _, _ in later].count("start"), 1)
        self.assertTrue(all(alive(pid) for _, _, pid in later))
        self.assertEqual({task: field(task, "worker") for task in folders}, workers)
        self.assertIsNone(cards.board()["paused"])
        for task in folders:
            self.assertIsNone(field(task, "halted"))
            (THROWAWAY / f"finish-{task}").touch()
        self.until(lambda: all(show(task)["status"] == "closed" for task in folders))
        self.assertEqual((THROWAWAY / "telegram-send.log").read_text(), "")

    # ------------------------------------------------ one round at a time

    def test_the_time_of_a_pause_stays(self):
        self.dispatch("pause")
        os.utime(dispatcher.PAUSED, (0, 0))
        self.dispatch("pause")
        self.assertEqual(dispatcher.PAUSED.stat().st_mtime, 0)
        self.assertIn("nothing is paused", self.dispatch("resume").stderr + self.dispatch("resume").stderr)

    def test_a_resume_before_the_loop_has_seen_the_pause(self):
        epic, task = self.epic()
        dispatcher.go(epic, "review")
        loop = self.fake_loop()
        loop.round()
        worker = field(task, "worker")
        # what the socket's thread does
        loop.halting = True
        loop.workers.stop_running()
        loop.round()
        self.assertEqual(loop.workers.turns, [("start", worker), ("wake", worker)])

    def test_a_start_during_the_pause_and_the_restart(self):
        epic, task = self.epic()
        dispatcher.go(epic, "review")
        first = self.fake_loop()
        first.round()
        first.waiting.free()
        dispatcher.PAUSED.touch()
        loop = self.fake_loop()
        loop.go_on()
        dispatcher.PAUSED.unlink()
        loop.round()
        self.assertEqual(loop.workers.turns, [("wake", field(task, "worker"))])

    def test_stopped_workers_go_on_first_and_in_their_old_order(self):
        old = [self.epic("-p", priority) for priority in ("3", "2")]
        loop = self.fake_loop()
        for number, (epic, task) in enumerate(old):
            dispatcher.go(epic, "review")
            loop.round()
            bd("update", task, "--set-metadata", f"since={1000 + number}")
        dispatcher.PAUSED.touch()
        for _ in range(2):
            epic, _ = self.epic("-p", "0")
            dispatcher.go(epic, "review")
        loop.round()
        before = len(loop.workers.turns)
        self.assertEqual(json.loads(loop.waiting.path.read_text())[1], 1000)
        dispatcher.PAUSED.unlink()
        loop.round()
        after = loop.workers.turns[before:]
        self.assertEqual(after[:2], [("wake", field(task, "worker")) for _, task in old])
        self.assertEqual([kind for kind, _ in after[2:]], ["start"])

    def test_work_that_is_not_saved_is_tried_again(self):
        epic, task = self.epic()
        dispatcher.go(epic, "review")
        loop = self.fake_loop()
        loop.round()
        folder = Path(field(epic, "worktree"))
        (folder / "new.txt").write_text("new")
        lock = Path(dispatcher.git(folder, "rev-parse", "--absolute-git-dir")) / "index.lock"
        lock.touch()
        dispatcher.PAUSED.touch()
        self.assertIn("index.lock", loop.do({"do": "pause"}))
        self.assertEqual(loop.workers.jobs, {})
        loop.round()
        self.assertIsNotNone(loop.clock)
        lock.unlink()
        loop.round()
        self.assertEqual(field(task, "state"), "paused")
        self.assertEqual(dispatcher.git(folder, "show", "HEAD:new.txt"), "new")

    def test_an_answer_given_just_before_the_pause_counts_after_it(self):
        epic, task = self.epic()
        dispatcher.go(epic, "review")
        loop = self.fake_loop()
        loop.round()
        loop.ended[field(task, "worker")] = f"done {task}"
        dispatcher.PAUSED.touch()
        loop.round()
        self.assertEqual(show(task)["status"], "in_progress")
        dispatcher.PAUSED.unlink()
        loop.round()
        self.assertEqual(show(task)["status"], "closed")

    def test_nothing_is_stuck_during_the_pause(self):
        epic, task = self.epic()
        dispatcher.go(epic, "review")
        bd("update", task, "-s", "pinned")
        loop = self.fake_loop()
        loop.round()
        self.assertIn(epic, loop.still)
        loop.still[epic] = (loop.still[epic][0], 0)
        dispatcher.PAUSED.touch()
        loop.round()
        dispatcher.PAUSED.unlink()
        loop.round()
        self.assertEqual((THROWAWAY / "telegram-send.log").read_text(), "")
        self.assertFalse([i for i in dispatcher.bd_json("repo", "list", "--all", "--parent", epic, "--limit", "0") if i["status"] == "mine"])

    # ------------------------------------------------ merge and deploy

    def merging(self, finish):
        """A finished and reviewed feature, one look away from its merge."""
        (LIST / "source").write_text(f"{dispatcher.DEPLOY_REPO}\n")
        epic, task = self.epic()
        loop = self.fake_loop()
        folder = Path(loop.folder(show(epic) | {"list": "repo", "repo": dispatcher.lists()["repo"]}))
        (folder / f"{epic}.txt").write_text("work")
        dispatcher.git(folder, "add", ".")
        dispatcher.git(folder, "commit", "-q", "-m", "work")
        head = dispatcher.git(folder, "rev-parse", "HEAD")
        dispatcher.go(epic, finish)
        bd("update", task, "-s", "closed")
        bd("update", epic, "--set-metadata", f"reviewed={head}")
        return epic, loop

    def look(self, loop):
        loop.round()
        loop.finisher.submit(lambda: None).result()

    def merges(self):
        return GH.read_text().count("pr merge")

    def test_no_merge_starts(self):
        epic, loop = self.merging("merge")
        dispatcher.PAUSED.touch()
        self.look(loop)
        loop.finish(show(epic) | {"list": "repo", "repo": dispatcher.lists()["repo"]}, None, [])  # it waited for another merge
        self.assertEqual(GH.read_text(), "")
        dispatcher.PAUSED.unlink()
        self.look(loop)
        self.assertEqual((self.merges(), show(epic)["status"]), (1, "closed"))

    def test_a_pause_during_the_checks(self):
        epic, loop = self.merging("merge")
        (THROWAWAY / "pause-in-checks").touch()
        self.look(loop)
        self.assertEqual((self.merges(), show(epic)["status"]), (0, "open"))
        (THROWAWAY / "pause-in-checks").unlink()
        dispatcher.PAUSED.unlink()
        self.look(loop)
        self.assertEqual((self.merges(), show(epic)["status"]), (1, "closed"))

    def test_a_pause_during_the_merge_holds_the_deploy(self):
        epic, loop = self.merging("deploy")
        deployed = []
        loop.deploy = lambda epic: deployed.append(epic["id"])
        (THROWAWAY / "pause-in-merge").touch()
        self.look(loop)
        self.assertEqual((self.merges(), field(epic, "merged"), deployed), (1, 1, []))
        self.look(loop)
        self.assertEqual(deployed, [])
        dispatcher.PAUSED.unlink()
        self.look(loop)
        self.assertEqual((self.merges(), deployed, show(epic)["status"]), (1, [epic], "closed"))


if __name__ == "__main__" and sys.argv[1:] == ["serve"]:
    dispatcher.serve(*omp())
