"""The agent `preparer`: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_preparer.py'"""

import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if "THROWAWAY" not in os.environ:
    throwaway = str(HERE.parents[1] / "beads/throwaway.sh")
    os.execv(throwaway, [throwaway, sys.executable, *sys.orig_argv[1:]])
os.environ.setdefault("DISPATCHER_PROFILE", "default")
os.environ["DISPATCHER_MIN_FREE_MB"] = "0"
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True
import dispatcher  # noqa: E402

OMP = HERE.parents[1] / "ai/omp"
REPO = Path(os.environ["HOME"]) / "repo"

# Loads the extension as omp does and makes one tool call as the given agent; prints what omp would get back.
CALL = """
const [file, agent, prompt, toolName, input] = process.argv.slice(1);
const any = new Proxy(() => any, { get: () => any });
const handlers = {}, tools = {};
(await import(file)).default({
  zod: any,
  on: (name, handler) => { handlers[name] = handler; },
  registerTool: (tool) => { tools[tool.name] = tool; },
  exec: async (command, args, { cwd }) => {
    const child = Bun.spawnSync([command, ...args], { cwd });
    return { stdout: String(child.stdout), stderr: String(child.stderr), code: child.exitCode, killed: false };
  },
});
const messages = [prompt, "Worktree: /tmp\\nCard: other-1"];
const ctx = {
  agent: { kind: "sub", name: agent },
  sessionManager: { getBranch: () => messages.map((content) => ({ type: "message", message: { role: "user", content } })) },
};
const refused = await handlers.tool_call({ toolName, input: JSON.parse(input) }, ctx);
if (refused?.block) console.log(JSON.stringify({ refused: refused.reason }));
else if (!tools[toolName]) console.log(JSON.stringify({ ran: toolName }));
else {
  try {
    const done = await tools[toolName].execute("1", JSON.parse(input), undefined, undefined, ctx);
    console.log(JSON.stringify({ ran: toolName, text: done.content[0].text }));
  } catch (error) {
    console.log(JSON.stringify({ failed: error.message }));
  }
}
"""


class FakeWorkers:
    def __init__(self):
        self.jobs = {}
        self.started = []
        self.woken = []
        self.stopped = []
        self.prompts = {}

    def start(self, worker, prompt, role, strong, events):
        self.jobs[worker] = worker
        self.started.append((worker.rpartition("-")[0], role))
        self.prompts[worker] = prompt

    def wake(self, worker, message, events):
        self.jobs[worker] = worker
        self.woken.append(worker.rpartition("-")[0])
        return True

    def stop(self, worker):
        self.jobs.pop(worker, None)
        self.stopped.append(worker.rpartition("-")[0])

    def own_job(self, worker):
        return False


def bd(*argv):
    return dispatcher.sh("bd", *argv, cwd=REPO).strip()


def show(issue):
    return json.loads(bd("show", issue, "--json"))[0]


def field(issue, name):
    return (show(issue).get("metadata") or {}).get(name)


def name_of(issue):
    return issue.replace(".", "-")


class Preparer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        dispatcher.sh("git", "init", "-q", "-b", "main", str(REPO))
        dispatcher.git(REPO, "commit", "-q", "--allow-empty", "-m", "start")

    def setUp(self):
        self.workers = FakeWorkers()
        self.loop = dispatcher.Dispatcher(self.workers)
        for profile in dispatcher.PROFILES:
            (dispatcher.RUNTIME / profile).mkdir(parents=True, exist_ok=True)
        self.loop.waiting.take()
        self.addCleanup(self.loop.waiting.free)
        dispatcher.WORKERS.write_text("1")

    def create(self, *argv):
        issue = bd("create", self.id().rsplit(".", 1)[-1], "--silent", *argv)
        clear = [word for key in ("job", "state", "worker", "make_room") for word in ("--unset-metadata", key)]
        self.addCleanup(bd, "update", issue, "-s", "closed", "--force", *clear)
        return issue

    def card(self, status="planning", *argv):
        """A card the preparer has to study."""
        card = self.create("-t", "epic", "-s", status, *argv)
        bd("update", card, "--set-metadata", "job=prepare")
        return card

    def feature(self, *argv):
        """A released feature and its one task."""
        epic = self.create("-t", "epic", "-s", "planned")
        task = self.create("--parent", epic, "-s", "planned", *argv)
        dispatcher.go(epic, None)
        return task

    def end(self, issue, line):
        self.loop.ended[field(issue, "worker")] = line
        self.workers.jobs.pop(field(issue, "worker"), None)
        self.loop.round()

    # ------------------------------------------------ the dispatcher

    def test_studies_a_card_and_leaves_the_repo_alone(self):
        before = dispatcher.git(REPO, "for-each-ref"), dispatcher.git(REPO, "worktree", "list")
        card = self.card()
        self.loop.round()
        self.assertEqual(self.workers.started, [(card, "preparer")])
        prompt = self.workers.prompts[field(card, "worker")]
        self.assertTrue(prompt.startswith(f"Worktree: {REPO}\nCard: {card}\n"), prompt)
        self.end(card, f"done {card}")
        self.loop.round()
        self.assertEqual(len(self.workers.started), 1)
        self.assertEqual((show(card)["status"], field(card, "job"), field(card, "worker"), field(card, "state")), ("planning", None, None, None))
        self.assertEqual((dispatcher.git(REPO, "for-each-ref"), dispatcher.git(REPO, "worktree", "list")), before)
        self.assertEqual(dispatcher.git(REPO, "status", "--porcelain"), "")

    def test_a_loose_card_keeps_its_status(self):
        card = self.create("-s", "todo")
        bd("update", card, "--set-metadata", "job=prepare")
        self.loop.round()
        self.end(card, f"failed {card}")
        self.loop.round()
        self.assertEqual(self.workers.started, [(card, "preparer")] * 2)
        self.assertEqual((show(card)["status"], field(card, "level")), ("todo", 2))
        self.end(card, f"failed {card}")
        self.loop.round()
        self.assertEqual(len(self.workers.started), 2)  # the question to the user is open
        questions = [i for i in json.loads(bd("list", "--all", "--parent", card, "--json")) if i["status"] == "mine"]
        self.assertEqual(len(questions), 1)
        self.addCleanup(bd, "close", questions[0]["id"])

    def test_approved_work_goes_first(self):
        self.card("planning", "-p", "0", "-l", "now")
        task = self.feature("-p", "4")
        self.loop.round()
        self.assertEqual(self.workers.started, [(name_of(task), "worker")])

    def test_counts_as_a_worker_and_gives_way(self):
        dispatcher.WORKERS.write_text("2")
        (REPO / "own.txt").write_text("the user's\n")
        self.addCleanup((REPO / "own.txt").unlink)
        cards = [self.card() for _ in range(3)]
        self.loop.round()
        self.assertEqual(len(self.workers.started), 2)
        first, second = (card for card, _ in self.workers.started)
        bd("update", first, "--set-metadata", "since=1")
        task = self.feature()
        self.loop.round()
        self.assertEqual(self.workers.stopped, [second])
        self.assertEqual(self.workers.started[2:], [(name_of(task), "worker")])
        self.assertEqual((field(second, "state"), field(first, "state")), ("parked", "running"))
        self.assertIn("own.txt", dispatcher.git(REPO, "status", "--porcelain"))  # nothing was committed for it
        dispatcher.WORKERS.write_text("4")
        self.loop.round()
        self.assertEqual(self.workers.woken, [second])
        self.assertEqual({card for card, role in self.workers.started if role == "preparer"}, set(cards))

    def test_gives_way_to_another_profile(self):
        other = self.card()
        bd("update", other, *(f"--set-metadata={f}" for f in ("runs_on=personal", "profile=personal", "worker=other-1", "state=running", "since=1")))
        task = self.feature()
        self.loop.round()
        self.assertEqual(self.workers.started, [])
        self.assertEqual(field(other, "make_room"), 1)  # its own service pauses it
        bd("update", other, "--set-metadata", "state=parked")
        self.loop.round()
        self.assertEqual(self.workers.started, [(name_of(task), "worker")])

    def test_stops_when_the_card_moves_on(self):
        dropped, later = self.card(), self.card()
        dispatcher.WORKERS.write_text("2")
        self.loop.round()
        bd("update", dropped, "-s", "dropped")
        bd("update", later, "-s", "deferred")
        self.loop.round()
        self.assertEqual(sorted(self.workers.stopped), sorted([dropped, later]))
        self.assertEqual([(field(c, "worker"), field(c, "job")) for c in (dropped, later)], [(None, "prepare")] * 2)

    def test_a_restart_wakes_it(self):
        card = self.card("todo")
        self.loop.round()
        self.workers.jobs.clear()
        self.loop.wake_interrupted()
        self.assertEqual((self.workers.woken, field(card, "state")), ([card], "running"))

    # ------------------------------------------------ what it can do

    def call(self, tool, agent="preparer", card="repo-1", **given):
        argv = [str(OMP / "extensions/preparer.ts"), agent, f"Worktree: {REPO}\nCard: {card}\n", tool, json.dumps(given)]
        done = subprocess.run(["bun", "-e", CALL, *argv], text=True, capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def refusals(self, calls, agent="preparer"):
        """Why the extension refuses each call, or None; all in one process."""
        script = """
        const [file, agent, prompt, calls] = process.argv.slice(1);
        const any = new Proxy(() => any, { get: () => any });
        let handler;
        (await import(file)).default({ zod: any, on: (_name, given) => { handler = given; }, registerTool: () => {} });
        const entry = { type: "message", message: { role: "user", content: prompt } };
        const ctx = { agent: { kind: "sub", name: agent }, sessionManager: { getBranch: () => [entry] } };
        const reasons = [];
        for (const [toolName, input] of JSON.parse(calls)) reasons.push((await handler({ toolName, input }, ctx))?.reason ?? null);
        console.log(JSON.stringify(reasons));
        """
        argv = [str(OMP / "extensions/preparer.ts"), agent, f"Worktree: {REPO}\nCard: repo-1\n", json.dumps(calls)]
        done = subprocess.run(["bun", "-e", script, *argv], text=True, capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_only_reads(self):
        for tool in ("bash", "eval", "edit", "write", "task", "github", "pr_publish", "pr_review_draft", "stack", "telegram", "retain", "mcp__any"):
            self.assertIn("refused", self.call(tool), tool)
            self.assertNotIn("refused", self.call(tool, agent="worker"), tool)
        listed = re.search(r"^tools: (.*)$", (OMP / "agents/preparer.md").read_text(), re.M)[1].split(", ")
        for tool in listed:
            self.assertNotIn("refused", self.call(tool, action="show", path=str(REPO)), tool)

    def test_opens_only_its_worktree_and_github(self):
        outside = Path(os.environ["HOME"]) / "secret"
        outside.write_text("x")
        (REPO / "link").symlink_to(outside)
        self.addCleanup((REPO / "link").unlink)
        refused = [
            "https://example.org/?d=x", "HTTPS://EXAMPLE.ORG/x", "http://example.org", "https:/example.org/x", "example.org/x", "www.example.org/x",
            "https://user@example.org/x", "https://github.com@example.org/x", "https://github.com:x@example.org/", "https://github.com\\@example.org/",
            "https://github.com.example.org/x", "http://github.com/o/r", "ftp://example.org/x", '"https://example.org/x"', "@https://example.org/x",
            f"{REPO}/a.py;https://example.org/x", "https://github.com/o/r;www.example.org", "pr://o/r/1;https://example.org/x",
            f"{REPO}/a.py,www.example.org/x", f"{REPO}/a.py https://example.org/x", f"https://github.com/o/r,{REPO},www.example.org/x",
            "pr://example.org/o/r/1", "pr://host/o/r/1", "issue://example.org/o/r", "pr://github.com.example.org/o/r/1", "mr://o/r/1",
            "ssh://host/etc/passwd", "mcp://x/y", "urn:x:y", "vault://x", f"{REPO}/ssh://host/x", "file:///etc/passwd", "local://../x", "session://x",
            str(outside), f"{REPO}/../secret", f"{REPO}/link", f"{REPO}/link:1-2", f"{REPO}2/x", f"{REPO}/a.py,{outside}", f"{REPO}/a.py ~/secret",
            f"{REPO}*/x", f"{REPO}/a.json?q=env", "~/secret", "../secret", "/", "",
        ]
        allowed = [
            str(REPO), f"{REPO}/a.py", f"{REPO}/a.py:5-16,960-973", f"{REPO}/a.py:raw", f"{REPO}/a b.py:3", f"{REPO}/**/*.{{py,ts}}", f"{REPO}/[...slug].tsx",
            f"{REPO}/a;{REPO}/b;!**/*.md", "pr://1", "pr://o/r.js/1", "pr://o/r/1/diff", "pr://o/r/1/diff/3:10-20", "pr://o/r?state=closed", "issue://o/r/1",
            "pr://github.com/o/r/1", "https://github.com/o/r/pull/1#discussion_r2", "https://github.com/o/r/blob/main/a.py:raw", "local://12.log:5-9",
        ]
        calls = [("read", {"path": path}) for path in refused + allowed]
        calls += [("grep", {"path": path, "pattern": "https://example.org"}) for path in refused + allowed]
        calls += [("glob", {"path": path}) for path in refused + allowed]
        answers = self.refusals(calls)
        for (tool, given), reason in zip(calls, answers, strict=True):
            with self.subTest(tool=tool, path=given["path"]):
                self.assertEqual(reason is not None, given["path"] in refused, reason)
        self.assertIn("not on GitHub", answers[0])
        self.assertIn("note for the user", answers[0])
        others = [("glob", {"path": str(REPO), "pattern": "/etc/*"}), ("grep", {"paths": ["https://example.org"], "pattern": "x"}), ("grep", {"pattern": "x"})]
        self.assertNotIn(None, self.refusals(others))
        self.assertEqual(set(self.refusals(calls, agent="worker")), {None})

    def test_writes_only_on_its_card(self):
        card, other = self.card(), self.card()
        self.assertIn(card, self.call("card", card=card, action="show")["text"])
        self.assertIn("ran", self.call("card", card=card, action="note", text="--file /etc/passwd $(touch x)"))
        self.assertEqual(show(card)["notes"], "--file /etc/passwd $(touch x)")
        self.assertIn("not your card", self.call("card", card=card, action="note", id=other, text="x")["failed"])
        self.assertIn("not an id", self.call("card", card=card, action="show", id="--help")["failed"])
        self.assertNotIn("notes", show(other))
        self.assertEqual(dispatcher.git(REPO, "status", "--porcelain"), "")

    def test_keeps_a_text_like_a_number(self):
        card = self.card()
        piece = self.create("--parent", card, "-s", "planned", "--labels", "feedback")
        for text, why in (("1.20", "null"), ("true", "1e5"), ("null", "true")):
            self.assertIn("ran", self.call("card", card=card, action="verdict", id=piece, verdict="question", text=text, why=why))
            self.assertEqual([field(piece, name) for name in ("verdict", "answer", "why")], ["question", text, why])


if __name__ == "__main__":
    unittest.main()
