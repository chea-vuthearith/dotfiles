"""`dispatch follow`: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_follow.py'"""

import json
import os
import select
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if "THROWAWAY" not in os.environ:
    throwaway = str(HERE.parents[1] / "beads/throwaway.sh")
    os.execv(throwaway, [throwaway, sys.executable, *sys.orig_argv[1:]])
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True
import dispatcher  # noqa: E402

REPO = Path(os.environ["HOME"]) / "repo"


def bd(*argv):
    return dispatcher.sh("bd", *argv, cwd=REPO).strip()


def message(role, *content, **more):
    return {"type": "message", "message": {"role": role, "content": list(content), **more}}


def says(text):
    return message("assistant", {"type": "thinking", "thinking": "a secret thought"}, {"type": "text", "text": text})


def calls(name, **arguments):
    return message("assistant", {"type": "toolCall", "id": "1", "name": name, "arguments": arguments})


def told(text):
    """As omp keeps a message to a subagent."""
    details = {"id": "1", "from": "Main", "message": text}
    return {"type": "custom_message", "customType": "irc:incoming", "content": f"<irc>\n{text}\n</irc>", "details": details}


def told_while_running(text):
    """As omp keeps a message that reached a subagent in the middle of its turn."""
    content = f'[Wait interrupted by message]\n<irc from="parent" agent="Main">\n{text}\n</irc>'
    return {"type": "message", "message": {"role": "user", "content": content, "parentIrc": {"from": "Main", "body": text}, "attribution": "agent"}}


class Follow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        hooks = Path(os.environ["XDG_CONFIG_HOME"]) / "beads/hooks"
        hooks.mkdir(parents=True)
        script = (HERE.parent / "changed.sh").read_text().replace("@profiles@", os.environ["DISPATCHER_PROFILES"])
        for name in ("on_create", "on_update", "on_close"):
            (hooks / name).write_text(f"#!{shutil.which('bash')}\n{script}")
            (hooks / name).chmod(0o755)
        dispatcher.sh("git", "init", "-q", "-b", "main", str(REPO))

    def setUp(self):
        self.epic = bd("create", "a feature", "-t", "epic", "-s", "in_progress", "--silent")
        self.task = bd("create", "a task", "--parent", self.epic, "-s", "in_progress", "--silent")

    def transcript(self, since, *lines, profile="default", issue=None):
        folder = dispatcher.STATES / profile / "sessions/one"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{(issue or self.task).replace('.', '-')}-{since}.jsonl"
        self.write(path, {"type": "session"}, *lines)
        return path

    def write(self, path, *lines):
        with path.open("a") as file:
            file.writelines(json.dumps(line, separators=(",", ":")) + "\n" for line in lines)

    def work(self, path, state="running", **fields):
        fields = {"worker": path.stem, "state": state, "since": path.stem.rsplit("-", 1)[1], **fields}
        bd("update", self.task, *[word for key, value in fields.items() for word in ("--set-metadata", f"{key}={value}")])

    def follow(self, card=None):
        child = subprocess.Popen([sys.executable, HERE.parent / "dispatcher.py", "follow", card or self.epic], stdout=subprocess.PIPE, bufsize=0)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        self.addCleanup(child.stdout.close)
        return child

    def line(self, child, seconds=2):
        self.assertTrue(select.select([child.stdout], [], [], seconds)[0], f"no line within {seconds} s")
        return json.loads(child.stdout.readline())

    def silent(self, child, seconds=1):
        self.assertFalse(select.select([child.stdout], [], [], seconds)[0], "a line too many")

    def test_texts_and_one_line_per_tool_call(self):
        home = Path.home()
        path = self.transcript(
            100,
            message("user", {"type": "text", "text": "Task: do it"}, attribution="agent"),
            says("I start"),
            calls("bash", command=f"cd {home}/work; ls\n{home}/x", timeout=5),
            message("toolResult", {"type": "text", "text": 'raw output "role":"assistant"'}),
            calls("edit", input="@@:open /a/b.py\n@@:find\nx"),
            calls("eval", language="py", code="x" * 500),
            calls("wait"),
        )
        self.work(path)
        child = self.follow()
        self.assertEqual(self.line(child, 10), {"worker": path.stem, "state": "running", "waiting": [], "new": True})
        self.assertEqual(self.line(child), {"who": "worker", "text": "I start"})
        self.assertEqual(self.line(child), {"who": "tool", "text": "bash  ls ~/x"})
        self.assertEqual(self.line(child), {"who": "tool", "text": "edit  /a/b.py @@:find x"})
        self.assertEqual(self.line(child), {"who": "tool", "text": f"eval  {'x' * 159}…"})
        self.assertEqual(self.line(child), {"who": "tool", "text": "wait"})
        self.silent(child)

    def test_new_lines_within_two_seconds_also_when_written_in_parts(self):
        path = self.transcript(100)
        self.work(path)
        child = self.follow(self.task)  # by the task too
        self.line(child, 10)
        self.write(path, says("first"))
        self.assertEqual(self.line(child)["text"], "first")
        text = json.dumps(says("second"), separators=(",", ":")) + "\n"
        with path.open("a") as file:
            file.write(text[:60])
            file.flush()
            self.silent(child)
            file.write(text[60:])
        self.assertEqual(self.line(child)["text"], "second")

    def test_only_the_last_200(self):
        self.work(self.transcript(100, *[says(f"text {i}") for i in range(500)]))
        child = self.follow()
        self.line(child, 10)
        self.assertEqual([self.line(child)["text"] for _ in range(200)], [f"text {i}" for i in range(300, 500)])
        self.silent(child)

    def test_a_replaced_worker(self):
        self.work(self.transcript(100, says("the old one")))
        child = self.follow()
        self.line(child, 10)
        self.line(child)
        new = f"{self.task.replace('.', '-')}-200"
        self.work(Path(f"{new}.jsonl"))  # the dispatcher writes this before the transcript exists
        self.assertEqual(self.line(child, 5), {"worker": new, "state": "running", "waiting": [], "new": True})
        self.transcript(200, says("the new one"), profile="personal")
        self.assertEqual((self.line(child)["worker"], self.line(child)["text"]), (new, "the new one"))

    def test_a_session_that_omp_wrote_again(self):
        path = self.transcript(100, says("before"))
        self.work(path)
        child = self.follow()
        self.line(child, 10)
        self.line(child)
        other = path.with_suffix(".tmp")
        self.write(other, says("after"))
        other.replace(path)
        self.assertEqual((self.line(child)["new"], self.line(child)["text"]), (True, "after"))

    def test_a_finished_worker_stays_readable(self):
        path = self.transcript(100, says("old"))
        os.utime(path, (1, 1))
        path = self.transcript(200, says("done"))
        self.work(path)
        child = self.follow()
        self.line(child, 10)
        self.line(child)
        bd("update", self.task, *(word for key in ("worker", "state", "since") for word in ("--unset-metadata", key)))
        end = {"worker": path.stem, "state": "finished", "waiting": []}
        self.assertEqual(self.line(child, 5), end | {"new": False})
        self.silent(child)
        later = self.follow()
        self.assertEqual(self.line(later, 10), end | {"new": True})
        self.assertEqual(self.line(later)["text"], "done")

    def test_a_card_without_a_worker_gets_one(self):
        self.transcript(100, says("of another card"), issue=f"{self.epic}.17")
        child = self.follow()
        self.assertEqual(self.line(child, 10), {"worker": None, "state": None, "waiting": [], "new": True})
        self.silent(child)
        path = self.transcript(100, says("hello"))
        self.work(path)
        self.assertEqual((self.line(child, 5)["worker"], self.line(child)["text"]), (path.stem, "hello"))

    def test_what_the_user_wrote(self):
        path = self.transcript(100)
        self.work(path, state="parked")
        child = self.follow()
        self.line(child, 10)
        texts = ["Use blue", "Use blue\n\nand not green", 'It says "no"?']
        for text in texts:
            bd("comments", "add", self.epic, text)
        said = "\n\n".join(dispatcher.by_user(self.epic, text) for text in texts)
        self.work(path, state="parked", said=said)
        until = time.monotonic() + 10
        while (head := self.line(child, 5))["waiting"] != texts and time.monotonic() < until:
            pass
        self.assertEqual(head, {"worker": path.stem, "state": "parked", "waiting": texts, "new": False})
        self.write(path, told(f"{said}\n\nYou can go on.\nSend no message to anyone."), told("Only from the dispatcher"))
        self.assertEqual([self.line(child) for _ in texts], [{"who": "you", "text": text} for text in texts])
        self.write(path, told_while_running(f"{dispatcher.by_user(self.epic, texts[0])}\nSend no message to anyone."))
        self.assertEqual(self.line(child), {"who": "you", "text": texts[0]})
        self.silent(child)

    def test_a_session_with_the_user(self):
        folder = dispatcher.pair_sessions(self.epic, 300)
        folder.mkdir(parents=True)
        opening = message("user", {"type": "text", "text": "/skill:pair Card: x"}, attribution="user")
        self.write(folder / "one.jsonl", opening, message("user", {"type": "text", "text": "Make it blue"}, attribution="user"), says("It is"))
        bd("update", self.epic, "--set-metadata", "state=together", "--set-metadata", "since=300")
        child = self.follow()
        head = self.line(child, 10)
        self.assertEqual((head["worker"], head["state"]), ("you + worker", "together"))
        self.assertEqual(self.line(child), {"who": "you", "text": "Make it blue"})
        self.assertEqual(self.line(child), {"who": "worker", "text": "It is"})
        bd("update", self.epic, "--unset-metadata", "state", "--unset-metadata", "since")
        self.assertEqual(self.line(child, 5), {"worker": "you + worker", "state": "finished", "waiting": [], "new": False})

    def test_ends_with_its_reader(self):
        child = self.follow()
        self.line(child, 10)
        child.stdout.close()
        self.assertEqual(child.wait(2), 0)

    def test_unknown_card(self):
        child = self.follow(f"{self.epic}9.9")
        self.assertEqual(child.wait(10), 1)


if __name__ == "__main__":
    unittest.main()
