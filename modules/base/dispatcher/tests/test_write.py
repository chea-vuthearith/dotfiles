"""`dispatch answer`, `comment`, `edit`, `todo`, `auto` and `tag`: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_write.py'"""

import json
import os
import shutil
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from isolate import isolate

HERE = Path(__file__).resolve().parent
isolate()
os.environ["DISPATCHER_PROFILE"] = "default"
os.environ["DISPATCHER_MIN_FREE_MB"] = "0"
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True
import cards  # noqa: E402
import dispatcher  # noqa: E402
import follow  # noqa: E402

THROWAWAY = Path(os.environ["THROWAWAY"])
REPO = Path(os.environ["HOME"]) / "repo"
LIST = Path(os.environ["XDG_DATA_HOME"]) / "beads/lists/repo"
SCRIPT = HERE.parent / "dispatcher.py"
NASTY = """it's "quoted" $(touch pwned) `x` \\n $HOME; *

  second line, é
-- end"""


class FakeWorkers:
    def __init__(self):
        self.jobs = {}
        self.prompts = []
        self.woken = []
        self.said = []

    def start(self, worker, prompt, review, strong, events):
        self.jobs[worker] = worker
        self.prompts.append(prompt)

    def wake(self, worker, message, events):
        self.jobs[worker] = worker
        self.woken.append(message)
        return True

    def say(self, worker, message, events):
        if worker not in self.jobs:
            return False
        self.said.append(message)
        return True

    def stop(self, worker):
        self.jobs.pop(worker)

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


class Write(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for key, value in {"user.name": "user", "user.email": "user@localhost"}.items():
            dispatcher.sh("git", "config", "--global", key, value)
        dispatcher.sh("git", "init", "-q", "-b", "main", str(REPO))
        dispatcher.git(REPO, "commit", "-q", "--allow-empty", "-m", "start")
        dispatcher.sh("bd", "create", "first", "-s", "todo", "--silent", cwd=REPO)

    def setUp(self):
        self.workers = FakeWorkers()
        for profile in dispatcher.PROFILES:
            (dispatcher.RUNTIME / profile).mkdir(parents=True, exist_ok=True)
        self.loop = dispatcher.Dispatcher(self.workers)
        self.loop.waiting.take()
        self.addCleanup(self.loop.waiting.free)
        self.made = []
        self.addCleanup(self.close_all)
        self.project()

    def close_all(self):
        for key in self.made:
            bd("update", key, "-s", "closed", "--force")

    def project(self, source=dispatcher.DEPLOY_REPO, ending="merge"):
        (LIST / "source").write_text(f"{source}\n")
        (LIST / "settings.json").write_text(json.dumps({"ending": ending}))

    def new(self, place, *argv):
        self.made.append(bd("create", self.id().rsplit(".", 1)[-1], "-s", place, "--silent", *argv))
        return self.made[-1]

    def epic(self, *tasks, place="planned"):
        epic = self.new(place, "-t", "epic")
        return epic, *(bd("create", f"task {n}", "--parent", epic, "-s", s, "--silent") for n, s in enumerate(tasks))

    def running(self):
        """A released feature with a worker on its task."""
        epic, task = self.epic("planned")
        self.project(str(REPO))  # the worktree needs no remote
        dispatcher.go(epic, "review")
        self.loop.round()
        self.assertEqual(field(task, "state"), "running")
        return epic, task

    def end(self, task, word):
        self.loop.ended[field(task, "worker")] = f"{word} {task}"
        self.loop.round()

    def dispatch(self, *argv, stdin="", **env):
        done = subprocess.run([sys.executable, SCRIPT, *argv], input=stdin, text=True, capture_output=True, env=os.environ | env)
        self.assertNotIn("Traceback", done.stderr)
        return done

    def ok(self, *argv, stdin="", **env):
        done = self.dispatch(*argv, stdin=stdin, **env)
        # 1: done, but no dispatcher answered the ring; none runs in most tests
        self.assertTrue(done.returncode == 0 or "it is rung until it does" in done.stderr, done.stderr)
        return done.stdout

    def refused(self, *argv, stdin="", **env):
        done = self.dispatch(*argv, stdin=stdin, **env)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertRegex(done.stderr, r"^dispatch: ")
        self.assertNotIn("it is rung until it does", done.stderr)
        return done.stderr

    def served(self, *argv, **options):
        """The command while the dispatcher answers its socket."""
        self.loop.listen()
        found = []
        thread = threading.Thread(target=lambda: found.append(self.dispatch(*argv, **options)))
        thread.start()
        while thread.is_alive() or not self.loop.events.empty():
            try:
                event = self.loop.events.get(timeout=0.1)
            except dispatcher.queue.Empty:
                continue
            if isinstance(event, dispatcher.Request):
                event.answer(self.loop.do(event.asked))
        thread.join()
        (dispatcher.RUNTIME / dispatcher.PROFILE / "ring").unlink()
        return found[0]

    # ------------------------------------------------ comment

    def test_comment_to_a_running_worker(self):
        epic, task = self.running()
        done = self.served("comment", epic, stdin=NASTY)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(len(self.workers.said), 1)
        self.assertIn(NASTY, self.workers.said[0])
        self.assertEqual(card(epic)["comments"][0]["text"], NASTY)
        self.assertIsNone(field(task, "said"))

    def test_comment_to_a_worker_whose_turn_ended(self):
        for state in ("waiting", "parked", "paused"):
            with self.subTest(state):
                self.workers = self.loop.workers = FakeWorkers()
                epic, task = self.running()
                if state == "paused":
                    # its answer is not one of the words: it is asked again in the next round
                    issue = show(task) | {"list": "repo", "repo": dispatcher.lists()["repo"]}
                    self.loop.no_answer(issue, "the question")
                else:
                    question = bd("create", "question", "--parent", epic, "-s", "mine", "--silent")
                    bd("dep", "add", task, question)
                    self.end(task, "blocked")
                    if state == "parked":
                        bd("update", task, "--set-metadata", "since=0")
                        self.loop.round()
                self.assertEqual(field(task, "state"), state)
                for text in (NASTY, "and more"):
                    self.assertEqual(self.served("comment", epic, text).returncode, 0)
                self.assertEqual((self.workers.said, self.workers.woken), ([], []))
                if state != "paused":
                    self.ok("answer", question, "yes")
                self.loop.round()
                self.assertEqual(len(self.workers.woken), 1)
                message = self.workers.woken[0]
                self.assertTrue(message.startswith(f"The user wrote on the card {epic}:\n{NASTY}\n\n"), message)
                self.assertLess(message.index("and more"), message.index("the question" if state == "paused" else "You can go on"))
                self.assertIsNone(field(task, "said"))
                self.close_all()

    def test_comment_while_the_dispatcher_is_stopped(self):
        epic, task = self.running()
        self.assertIn("is stopped", self.dispatch("comment", epic, NASTY).stderr)
        self.assertIn(NASTY, field(task, "said"))
        self.workers = FakeWorkers()
        self.loop = dispatcher.Dispatcher(self.workers)
        self.loop.wake_interrupted()
        self.assertTrue(self.workers.woken[0].startswith(f"The user wrote on the card {epic}:\n{NASTY}\n\n"))
        self.assertIsNone(field(task, "said"))

    def test_comment_without_a_worker_is_in_the_first_message(self):
        epic, task = self.epic("planned")
        self.ok("comment", epic, NASTY)
        self.ok("comment", task, "from its task")
        self.assertEqual([c["text"] for c in card(epic)["comments"]], [NASTY, "from its task"])
        self.project(str(REPO))
        dispatcher.go(epic, "review")
        self.loop.round()
        prompt = self.workers.prompts[0]
        self.assertTrue(prompt.startswith("Worktree: "))
        self.assertLess(prompt.index(NASTY), prompt.index("from its task"))
        self.assertTrue(prompt.endswith(f"and {task}."))

    def commented_task(self):
        """A planned task without an epic, and its comments as the board shows them."""
        task = self.new("planned", "-d", "its text", "-l", "blue")
        self.ok("comment", task, NASTY)
        bd("comments", "add", task, "--author", "somebody else", "between")
        self.ok("comment", task, "and more")
        comments = card(task)["comments"]
        self.assertEqual([c["text"] for c in comments], [NASTY, "between", "and more"])
        self.assertEqual(comments[1]["who"], "somebody else")
        self.project(str(REPO))
        return task, comments

    def check_comments_moved(self, task, comments):
        epic = show(task)["parent"]
        self.made.append(epic)
        made = card(epic)
        self.assertEqual((made["column"], made["comments"]), ("open", comments))
        self.assertEqual((made["title"], made["desc"], made["tags"]), (show(task)["title"], "its text", ["blue"]))
        self.loop.round()
        prompt = self.workers.prompts[0]
        places = [prompt.index(f"{c['who']}, {c['when'][:10]}:\n{c['text']}") for c in comments]
        self.assertEqual(places, sorted(places))
        self.assertEqual([prompt.count(c["text"]) for c in comments], [1, 1, 1])
        self.assertEqual(self.served("comment", epic, "while it works").returncode, 0)
        for text in (NASTY, "while it works"):
            self.assertEqual(follow.written(dispatcher.by_user(epic, text), card(epic)), [text])

    def test_comments_of_a_loose_task_stay_on_the_card_after_the_move(self):
        task, comments = self.commented_task()
        self.ok("move", task, "open")
        self.check_comments_moved(task, comments)

    def test_comments_of_a_loose_task_stay_on_the_card_after_auto_approve(self):
        task, comments = self.commented_task()
        self.ok("auto", task, "approve")
        self.loop.approve_plans(self.known())
        self.check_comments_moved(task, comments)

    def test_comment_of_another_profile_reaches_its_own_dispatcher(self):
        epic, _ = self.running()
        bd("update", epic, "--set-metadata", "runs_on=personal")
        self.assertIn("personal", self.dispatch("comment", epic, "x").stderr)
        self.assertIn("personal", self.loop.do({"do": "comment", "id": epic, "text": "x"}))
        self.assertEqual(self.workers.said, [])

    def test_comment_needs_a_text_and_a_card(self):
        self.assertIn("no text", self.refused("comment", self.new("todo"), stdin=" \n"))
        self.refused("comment", "repo-none", "x")

    def test_the_socket(self):
        self.assertEqual(self.served("ring").stderr.count("does not answer"), len(dispatcher.PROFILES) - 1)
        for asked in ({"do": "dance"}, {"do": "comment", "id": 1}, ["ring"]):
            self.assertIn("does not know", self.loop.do(asked))
        self.assertNotEqual(self.loop.do({"do": "comment", "id": "nothing", "text": "x"}), "ok")

    # ------------------------------------------------ workers in omp

    def test_say(self):
        def workers(outcome):
            class Tool:
                async def write(self, path, content):
                    sent.append((path, content))
                    if outcome == "woken":
                        jobs.append("w-1-2")
                    return {"text": "", "hasError": outcome == "failed", "details": {"message": {"receipts": [{"outcome": outcome}]}}}

            def wait(names, timeout=None):
                if names[0] not in jobs:
                    raise RuntimeError("unknown agent handle")
                return ["done"]

            sent, jobs = [], ["w-1"]
            made = dispatcher.Workers(None, wait, None, Tool())
            made.jobs["w-1"] = "w-1"
            return made, sent

        events = dispatcher.queue.Queue()
        for outcome, reached, job in (("injected", True, "w-1"), ("woken", True, "w-1-2"), ("failed", False, "w-1")):
            with self.subTest(outcome):
                made, sent = workers(outcome)
                self.assertEqual(made.say("w-1", NASTY, events), reached)
                self.assertEqual(sent, [("agent://w-1", NASTY)])
                self.assertEqual(made.jobs["w-1"], job)
        self.assertEqual(events.get(timeout=5), ("w-1", "w-1-2", "done"))

    # ------------------------------------------------ answer

    def test_answer(self):
        epic, task = self.running()
        question = bd("create", "question", "--parent", epic, "-s", "mine", "--silent")
        bd("dep", "add", task, question)
        self.end(task, "blocked")
        self.ok("answer", question, stdin=NASTY)
        now = show(question)
        self.assertEqual(now["status"], "closed")
        self.assertTrue(now["notes"].endswith(f":\n{NASTY}"), now["notes"])
        self.loop.round()
        self.assertEqual(len(self.workers.woken), 1)
        self.refused("answer", question, "again")

    def test_answer_skip(self):
        question = self.new("mine")
        self.refused("answer", question)
        self.ok("answer", question, "--skip")
        self.assertEqual(show(question)["status"], "closed")
        self.assertIn("Skipped by the user", show(question)["notes"])

    # ------------------------------------------------ edit

    def editor(self, script):
        path = THROWAWAY / "editor"
        path.write_text(f"#!{shutil.which('bash')}\n{script}\n")
        path.chmod(0o755)
        return f"{path} --wait"  # $1 is the option, $2 the file

    def test_edit(self):
        (THROWAWAY / "text").write_text(NASTY + "\n")
        key = self.new("todo", "-d", "before")
        self.assertIn("not changed", self.ok("edit", key, EDITOR=self.editor('echo >>"$2"')))
        self.ok("edit", key, EDITOR=self.editor(f'[[ $(<"$2") == before ]] && cp {THROWAWAY}/text "$2"'))
        self.assertEqual(show(key)["description"], NASTY)
        self.ok("edit", key, EDITOR=self.editor(': >"$2"'))
        self.assertEqual(show(key).get("description", ""), "")
        self.assertEqual(list((dispatcher.STATES / "edits").iterdir()), [])

    def test_edit_does_not_wait_for_a_dispatcher(self):
        key = self.new("todo", "-d", "before")
        pending = [dispatcher.RUNTIME / profile / "pending" for profile in dispatcher.PROFILES]
        for path in pending:
            path.unlink(missing_ok=True)
        self.loop.listen()  # it takes the ring and never answers
        try:
            done = self.dispatch("edit", key, EDITOR=self.editor('echo new >"$2"'))
        finally:
            (dispatcher.RUNTIME / dispatcher.PROFILE / "ring").unlink()
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(show(key)["description"], "new")
        self.assertTrue(self.loop.events.empty(), "it asked the dispatcher and waited")
        self.assertTrue(all(path.exists() for path in pending), "a dispatcher is not rung later")

    def test_edit_keeps_the_text_when_it_cannot_save(self):
        key = self.new("todo", "-d", "before")
        meanwhile = f'{shutil.which("bd", path=THROWAWAY / "bin")} @repo update {key} -d "from a planner" >/dev/null'
        for script in (f'echo mine >"$2"; {meanwhile}', 'echo mine >"$2"; exit 1'):
            with self.subTest(script):
                before = show(key)["description"]
                text = self.refused("edit", key, EDITOR=self.editor(script))
                kept = Path(next(word for word in text.split() if word.endswith(".md")))
                self.assertEqual(kept.read_text(), "mine\n")
                kept.unlink()
                self.assertEqual(show(key)["description"], before if "exit" in script else "from a planner")

    # ------------------------------------------------ todo

    def test_todo_and_mine(self):
        long = "x" * 200
        for text, title, desc in (("- a $(x) 'b'", "- a $(x) 'b'", ""), (f"title\n\n{NASTY}\n", "title", NASTY), (long, long[:120], long)):
            for status in ("todo", "mine"):
                with self.subTest(title, status=status):
                    key = self.ok(status, "repo", stdin=text).strip()
                    self.made.append(key)
                    made = card(key)
                    self.assertEqual((made["column"], made["title"], made["desc"]), (status, title, desc))
        self.assertEqual([m["to"] for m in card(self.made[1])["moves"]][:1], ["closed"])
        self.assertTrue(self.ok("todo", "personal", "buy", "milk").startswith("personal-"))
        self.assertIn("no list nowhere", self.refused("todo", "nowhere", "x"))
        self.refused("todo", "repo")
        self.assertIn("no list nowhere", self.refused("mine", "nowhere", "x"))

    # ------------------------------------------------ tag

    def test_tag(self):
        key = self.new("todo", "-l", "quick,feedback 2,old")
        self.assertEqual(self.ok("tag", key), "old\n")
        self.assertEqual(self.ok("tag", key, "+new one", "+b", "-old").splitlines(), ["b", "new one"])
        self.assertEqual(sorted(card(key)["tags"]), ["b", "new one"])
        self.assertEqual(sorted(show(key)["labels"]), ["b", "feedback 2", "new one", "quick"])
        for wrong in ("+parallel", "-quick", "+feedback", "+feedback 3", "+now", "name", "+", "+a,b"):
            with self.subTest(wrong):
                self.refused("tag", key, "+c", wrong)
        self.assertNotIn("c", show(key)["labels"])

    # ------------------------------------------------ auto

    def test_auto_approve_waits_for_the_plan_and_works_once(self):
        epic, _ = self.epic("planned", place="planning")
        question = bd("create", "question", "--parent", epic, "-s", "mine", "--silent")
        self.ok("auto", epic, "approve")
        self.assertEqual(card(epic)["auto"], {"steps": ["approve"], "hosts": []})
        self.assertIn(f"Permission, {dispatcher.today()}: auto approve", show(epic)["notes"])
        self.loop.approve_plans(self.known())
        self.assertEqual(card(epic)["column"], "planning")
        bd("update", epic, "-s", "planned")
        self.loop.approve_plans(self.known())
        self.assertEqual((card(epic)["column"], card(epic)["red"]), ("planned", "question"))
        self.ok("answer", question, "yes")
        self.loop.approve_plans(self.known())
        made = card(epic)
        self.assertEqual((made["column"], made["auto"], field(epic, "go")), ("open", None, "review"))
        self.assertIn("moved to Open by itself", show(epic)["notes"])
        self.ok("undo", epic)
        self.loop.approve_plans(self.known())
        self.assertEqual(card(epic)["column"], "planned")

    def known(self):
        row = dispatcher.lists()["repo"]
        return {i["id"]: i | {"list": "repo", "repo": row} for i in dispatcher.bd_json("repo", "list", "--all", "--limit", "0")}

    def test_auto_approve_of_a_loose_task_and_of_another_profile(self):
        task, other = self.new("planned"), self.new("planned")
        self.ok("auto", task, "merge")
        self.ok("auto", other, "approve")
        bd("update", other, "--set-metadata", "profile=personal")
        self.loop.approve_plans(self.known())
        epic = show(task)["parent"]
        self.made.append(epic)
        self.assertEqual((card(epic)["column"], card(epic)["auto"]["steps"], field(epic, "go")), ("open", ["merge"], "merge"))
        self.assertEqual(card(other)["column"], "planned")

    def test_auto_without_tasks_stays(self):
        epic, *_ = self.epic()
        self.ok("auto", epic, "approve")
        self.loop.approve_plans(self.known())
        self.assertEqual(card(epic)["column"], "planned")

    def test_auto_merge_and_deploy_on_a_released_card(self):
        epic, _ = self.epic("planned")
        dispatcher.go(epic, "review")
        self.assertEqual(card(epic)["steps"], ["merge", "deploy"])
        self.assertIn("approved already", self.refused("auto", epic, "approve"))
        self.ok("auto", epic, "merge")
        self.assertEqual((field(epic, "go"), field(epic, "finish")), ("merge", "merge"))
        self.ok("auto", epic, "deploy", "server", "laptop")
        self.assertEqual(self.ok("auto", epic), "merge deploy server laptop\n")
        self.assertEqual(card(epic)["auto"], {"steps": ["merge", "deploy"], "hosts": ["server", "laptop"]})
        self.assertEqual(field(epic, "go"), "deploy")
        self.ok("auto", epic, "off")
        self.assertEqual((field(epic, "go"), field(epic, "finish"), field(epic, "auto")), ("review", "review", None))
        self.assertIn("Permission taken back", show(epic)["notes"].splitlines()[-1])
        self.assertEqual(self.ok("auto", epic), "off\n")

    def test_auto_kept_when_the_user_approves_himself(self):
        epic, _ = self.epic("planned")
        self.ok("auto", epic, "deploy", "all")
        self.ok("move", epic, "open")
        self.assertEqual((field(epic, "auto"), field(epic, "go")), ("merge deploy server laptop desktop", "deploy"))
        epic, _ = self.epic("planned")
        self.ok("auto", epic, "merge")
        self.ok("go", epic, "review")
        self.assertEqual((field(epic, "auto"), field(epic, "go")), (None, "review"))

    def test_auto_shows_how_a_released_card_ends(self):
        for ending, hosts in (("merge", []), ("deploy", ["server", "laptop"])):
            with self.subTest(ending):
                epic, _ = self.epic("planned")
                dispatcher.go(epic, ending)
                allowed = {"steps": ["merge", "deploy"][: 1 + bool(hosts)], "hosts": hosts}
                self.assertEqual((card(epic)["auto"], card(epic)["steps"]), (allowed, ["merge", "deploy"]))
                self.assertEqual(self.ok("auto", epic), " ".join([*allowed["steps"], *hosts]) + "\n")
                self.ok("auto", epic, "off")
                self.assertEqual((card(epic)["auto"], field(epic, "go")), (None, "review"))

    def test_auto_shows_how_a_planned_card_will_end(self):
        for project in ({}, {"ending": "review"}):
            with self.subTest(project):
                self.project(**project)
                epic, _ = self.epic("planned")
                bd("update", epic, "--set-metadata", "finish=merge")
                self.assertEqual(card(epic)["auto"], {"steps": ["merge"], "hosts": []})
                self.assertEqual(card(epic)["steps"][:2], ["approve", "merge"])
                self.loop.approve_plans(self.known())
                self.assertEqual(card(epic)["column"], "planned")
                self.ok("go", epic)
                self.assertEqual(card(epic)["auto"], {"steps": ["merge"], "hosts": []})
                self.ok("auto", epic, "off")
                self.assertEqual((card(epic)["auto"], field(epic, "go")), (None, "review"))

    def test_auto_follows_a_finish_that_was_changed_later(self):
        epic, _ = self.epic("planned")
        self.ok("auto", epic, "deploy", "server")
        bd("update", epic, "--set-metadata", "finish=review")
        self.assertEqual(card(epic)["auto"], {"steps": ["approve"], "hosts": []})

    def test_auto_can_only_be_turned_off_where_nothing_can_be_allowed(self):
        for place in ("blocked", "deferred", "in_review"):
            with self.subTest(place):
                epic, _ = self.epic("planned")
                dispatcher.go(epic, "merge")
                bd("update", epic, "-s", place)
                self.assertEqual((card(epic)["auto"], card(epic)["steps"]), ({"steps": ["merge"], "hosts": []}, ["off"]))
                self.assertIn("is in", self.refused("auto", epic, "merge"))
                self.ok("auto", epic, "off")
                self.assertEqual((card(epic)["auto"], card(epic)["steps"], field(epic, "go")), (None, [], "review"))

    def test_auto_is_not_offered_on_a_card_that_ended(self):
        epic, _ = self.epic("planned")
        dispatcher.go(epic, "merge")
        bd("update", epic, "--set-metadata", "merged=1")
        self.assertEqual(card(epic)["steps"], [])
        bd("update", epic, "-s", "dropped", "--unset-metadata", "merged")
        self.assertEqual((card(epic)["auto"], card(epic)["steps"]), (None, []))

    def test_auto_refused(self):
        epic, _ = self.epic("planned")
        self.assertIn("machines", self.refused("auto", epic, "deploy"))
        self.assertIn("machines", self.refused("auto", epic, "deploy", "server", "toaster"))
        self.assertIn("only deploy", self.refused("auto", epic, "merge", "server"))
        self.assertIn("not one of", self.refused("auto", epic, "fly"))
        self.assertIn("is in Todo", self.refused("auto", self.new("todo"), "approve"))
        self.assertIn("is in In review", self.refused("auto", self.new("in_review"), "merge"))
        self.project(f"{dispatcher.OWNER}/other")
        self.assertIn("can be deployed", self.refused("auto", epic, "deploy", "server"))
        self.project(ending="review")
        self.assertIn("without a merge", self.refused("auto", epic, "merge"))
        self.assertIsNone(field(epic, "auto"))
        dispatcher.go(epic, None)
        bd("update", epic, "--set-metadata", "merged=1")
        for step in ("merge", "off"):
            self.assertIn("is merged", self.refused("auto", epic, step))
        personal = self.ok("todo", "personal", "x").strip()
        dispatcher.bd("personal", "update", personal, "-s", "planned")
        self.assertIn("personal", self.refused("auto", personal, "approve"))

    def test_off_during_the_finish_does_not_merge(self):
        epic, _ = self.epic("planned")
        dispatcher.go(epic, "merge")
        issue = show(epic) | {"list": "repo", "repo": dispatcher.lists()["repo"]}
        self.ok("auto", epic, "off")
        self.assertFalse(self.loop.to_review(issue))
        self.assertEqual(show(epic)["status"], "open")

    # ------------------------------------------------ from another host

    def test_a_text_arrives_unchanged_through_ssh(self):
        """The stub does what sshd does: it gives the words, joined by spaces, to a shell."""
        bash = shutil.which("bash")
        bin = THROWAWAY / "bin"
        (bin / "ssh").write_text(f'#!{bash}\nexport DISPATCHER_HOST={os.uname().nodename}\nshift 2\nexec {bash} -c "$*"\n')
        (bin / "dispatch").write_text(f'#!{bash}\nexec {sys.executable} {SCRIPT} "$@"\n')
        for stub in ("ssh", "dispatch"):
            (bin / stub).chmod(0o755)
            self.addCleanup((bin / stub).unlink)
        epic, question = self.epic("mine")
        far = {"DISPATCHER_HOST": "elsewhere"}
        self.ok("comment", epic, NASTY, **far)
        self.ok("comment", epic, stdin=NASTY, **far)
        self.assertEqual([c["text"] for c in card(epic)["comments"]], [NASTY, NASTY])
        self.ok("answer", question, NASTY, **far)
        self.assertTrue(show(question)["notes"].endswith(NASTY))
        key = self.ok("todo", "repo", f"title\n{NASTY}", **far).strip()
        self.made.append(key)
        self.assertEqual(card(key)["desc"], NASTY)
        key = self.ok("mine", "repo", f"title\n{NASTY}", **far).strip()
        self.made.append(key)
        self.assertEqual((card(key)["column"], card(key)["desc"]), ("mine", NASTY))
        self.ok("tag", key, "+it's $(x)", **far)
        self.assertEqual(card(key)["tags"], ["it's $(x)"])
        self.ok("auto", epic, "approve", **far)
        self.assertEqual(field(epic, "auto"), "approve")
        self.ok("edit", key, EDITOR=self.editor('echo new >"$2"'), **far)
        self.assertEqual(card(key)["desc"], "new")


if __name__ == "__main__":
    unittest.main()
