"""What happens after the user approved a round of feedback: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_replies.py'"""

import contextlib
import json
import os
import signal
import subprocess
import sys
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_adopt as stub  # noqa: E402  # runs this file again in the throwaway environment
import test_github  # noqa: E402
from test_adopt import LAPTOP, REMOTE, THROWAWAY, bd  # noqa: E402

import cards  # noqa: E402
import dispatcher  # noqa: E402
import github  # noqa: E402

POSTED = THROWAWAY / "posted.json"  # every comment on GitHub, with where it is
DOWN = THROWAWAY / "down"  # while it exists, nothing can be posted
GH = f"""#!{sys.executable}
import json, os, sys, time
from pathlib import Path
words = sys.argv[1:]
if words[0] != "api" or words[1] == "graphql":
    os.execv({str(THROWAWAY / "bin/gh-prs")!r}, ["gh", *words])
path = Path({str(POSTED)!r})
there = json.loads(path.read_text())
if words[1:3] == ["--paginate", "--slurp"]:
    place = words[3].partition("?")[0]
    found = [c for c in there if c["at"] == place]
    print(json.dumps([found[:1], found[1:]]))
elif Path({str(DOWN)!r}).exists():
    sys.exit("gh: HTTP 502")
else:
    assert words[1:3] == ["--method", "POST"] and words[4:] == ["--input", "-"], words
    place, _, thread = words[3].removesuffix("/replies").partition("/comments")
    made = {{
        "id": 5000 + len(there), "body": json.load(sys.stdin)["body"], "at": place + "/comments", "user": {{"login": {dispatcher.OWNER!r}}},
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "in_reply_to_id": int(thread[1:]) if thread else None,
    }}
    path.write_text(json.dumps([*there, made]))
    print(json.dumps(made))
"""
LINES = "repos/made-up/repo/pulls/{}/comments"
TALK = "repos/made-up/repo/issues/{}/comments"


def setUpModule():
    stub.setUpModule()
    (THROWAWAY / "bin/gh").rename(THROWAWAY / "bin/gh-prs")
    gh = THROWAWAY / "bin/gh"
    gh.write_text(GH)
    gh.chmod(0o755)


class FakeWorkers(stub.FakeWorkers):
    def __init__(self):
        super().__init__()
        self.started = []

    def start(self, worker, prompt, role, strong, events):
        super().start(worker, prompt, role, strong, events)
        self.started.append((worker, role, strong))

    def wake(self, worker, message, events):
        self.prompts["woken"] = message
        return True


def ago(minutes):
    return datetime.fromtimestamp(time.time() - minutes * 60, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class Replies(unittest.TestCase):
    number = 100

    def setUp(self):
        for profile in dispatcher.PROFILES:
            (dispatcher.RUNTIME / profile).mkdir(parents=True, exist_ok=True)
        for issue in dispatcher.bd_json("repo", "list", "--all", "--limit", "0"):
            bd("delete", issue["id"], "--force")
        self.settings()
        POSTED.write_text("[]")
        DOWN.unlink(missing_ok=True)
        Replies.number += 1
        self.pr = Replies.number
        self.branch = f"b{self.pr}"
        dispatcher.git(LAPTOP, "switch", "-q", "-c", self.branch, "origin/main")
        self.theirs("feature")
        self.start_loop()

    def settings(self, **found):
        (stub.LIST / "settings.json").write_text(json.dumps(found))

    def start_loop(self):
        """Also what a restart of the service does."""
        if hasattr(self, "loop"):
            self.loop.waiting.free()
        self.loop = dispatcher.Dispatcher(FakeWorkers())
        self.loop.waiting.take()
        self.addCleanup(self.loop.waiting.free)

    def theirs(self, name, text="theirs"):
        """A commit pushed from another machine."""
        (LAPTOP / name).write_text(text)
        dispatcher.git(LAPTOP, "add", "-A")
        dispatcher.git(LAPTOP, "commit", "-q", "-m", name)
        dispatcher.git(LAPTOP, "push", "-q", "origin", f"HEAD:{self.branch}")

    # ------------------------------------------------ a round, up to the approval

    def round(self):
        self.loop.poll_at = 0
        self.loop.round()
        self.loop.finisher.submit(lambda: None).result()

    def show(self, key):
        return dispatcher.bd_json("repo", "show", key)[0]

    def meta(self, key):
        return dispatcher.meta(self.show(key))

    def shown(self):
        return next(c for c in cards.board()["cards"] if c["id"] == self.card)

    def place(self):
        now = self.shown()
        return now["column"], now["red"], now["review"]

    def on_github(self):
        """The commits of the pull request."""
        return dispatcher.git(REMOTE, "log", "--format=%s", self.branch).splitlines()

    def said(self):
        return [(c["at"].format(), c["in_reply_to_id"], c["body"]) for c in json.loads(POSTED.read_text())]

    def github(self, draft=False, **fields):
        pr = stub.pull_request(self.pr, draft=draft) | {k: v for k, v in test_github.pull_request(self.pr, **fields).items() if isinstance(v, dict)}
        stub.PRS.write_text(json.dumps([pr]))

    def feedback(self, *inside, body="", card=None, minutes=15, **verdicts):
        """A review came in and the preparer studied it; the card is in Planned. A verdict for each text, else `fix`."""
        if card is None:
            card = bd("create", self.id().rsplit(".", 1)[-1], "-t", "epic", "-s", "in_review", "--silent")
            bd("update", card, f"--set-metadata=pr={self.pr}", f"--set-metadata=watched={ago(600)}")
        self.card = card
        self.github(reviews=[test_github.review("CHANGES_REQUESTED", at=ago(minutes), body=body, inside=inside)])
        self.round()
        self.assertEqual(self.shown()["column"], "planning")
        for title, piece in self.pieces().items():
            if piece["status"] == "planned":
                bd("update", piece["id"], f"--set-metadata=verdict={verdicts.get(title, 'fix')}", f"--set-metadata=answer=about {title}")
        bd("update", card, "--unset-metadata", "job", "--unset-metadata", "worker", "--unset-metadata", "state")
        self.loop.workers.jobs.clear()
        self.round()
        self.assertEqual(self.place()[0], "planned")

    def pieces(self):
        return {i["title"]: i for i in dispatcher.bd_json("repo", "list", "--all", "--limit", "0", "--parent", self.card, "--label", "feedback")}

    def end(self, key, line=None):
        worker = self.meta(key)["worker"]
        self.loop.workers.jobs.pop(worker, None)
        self.loop.ended[worker] = line or f"done {key}"
        self.round()

    def build(self, title, reply="Done."):
        """What a worker does with a fix."""
        self.round()
        key = self.pieces()[title]["id"]
        prompt = self.loop.workers.prompts[key]
        folder = self.meta(self.card)["worktree"]
        (Path(folder) / title).write_text(title)
        dispatcher.git(folder, "add", "-A")
        dispatcher.git(folder, "commit", "-q", "-m", f"fix {title}")
        if reply:
            command = "bd @repo" + prompt[prompt.index(f"bd update {key} --metadata") + 2 :].partition('\nEOF\n)"')[0] + '\nEOF\n)"'
            subprocess.run(["bash", "-c", command.replace('"<text>"', json.dumps(reply))], cwd=folder, check=True, stdout=subprocess.DEVNULL)
        bd("close", key, "--force")
        self.end(key)
        return prompt

    def fixed(self, *inside, **more):
        """The fixes are made and passed the reviewer."""
        self.feedback(*inside, **more)
        dispatcher.move(self.card, "open", [])
        prompts = [self.build(title) for title in inside]
        self.round()
        self.end(self.card, f"pass {self.card}")
        self.round()
        return prompts

    def go(self):
        dispatcher.go(self.card, None, yes=True, asked=self.shown()["go"])
        self.round()

    # ------------------------------------------------ the replies he approved

    def test_replies_after_the_approval(self):
        self.feedback("wrong", "why", "later", body="all of it", wrong="disagree", why="question", later="disagree", **{"all of it": "disagree"})
        self.round()
        self.assertEqual(self.said(), [])
        dispatcher.answer(self.pieces()["why"]["id"], ["Because."])
        dispatcher.answer(self.pieces()["later"]["id"], ["--skip"])
        self.round()
        self.assertEqual(self.said(), [])
        dispatcher.move(self.card, "open", [])
        self.assertEqual(self.place()[0], "in_review")
        self.round()
        lines, talk = LINES.format(self.pr), TALK.format(self.pr)
        self.assertCountEqual(self.said(), [(lines, 71, "about wrong"), (lines, 71, "Because."), (talk, None, "> all of it\n\nabout all of it")])
        self.assertEqual(self.place(), ("in_review", None, "coworker review"))
        self.assertEqual((self.loop.workers.jobs, self.shown()["items"]), ({}, []))
        self.start_loop()
        self.round()
        self.assertEqual(len(self.said()), 3)

    def test_a_text_like_a_number_is_posted_as_he_wrote_it(self):
        texts = {"a": "1.20", "b": "true", "c": "null", "d": "1e5"}
        self.feedback(*texts, **dict.fromkeys(texts, "disagree"))
        dispatcher.answer(self.pieces()["c"]["id"], ["--skip"])
        for title, text in texts.items():
            dispatcher.answer(self.pieces()[title]["id"], [text])
        self.assertCountEqual([i["answer"] for i in self.shown()["items"]], texts.values())
        dispatcher.move(self.card, "open", [])
        self.round()
        self.assertCountEqual([body for *_, body in self.said()], texts.values())

    def test_a_reply_to_a_fix_like_a_number_is_posted_as_written(self):
        texts = {"a": "1.20", "b": "true", "c": "null", "d": "Don't: `x` \"$y\"\n3.10"}
        self.feedback(*texts, "e")
        dispatcher.move(self.card, "open", [])
        for title, text in texts.items():
            self.build(title, text)
        self.build("e")
        self.round()
        self.end(self.card, f"pass {self.card}")
        self.round()
        dispatcher.answer(self.pieces()["e"]["id"], ["3.10"])
        texts["e"] = "3.10"
        self.assertCountEqual([i["answer"] for i in self.shown()["items"]], texts.values())
        self.go()
        self.round()
        self.assertCountEqual([body for *_, body in self.said()], texts.values())

    def test_an_answer_without_a_verdict_reaches_the_worker(self):
        self.feedback("a", "b")
        a, b = (self.pieces()[title]["id"] for title in "ab")
        bd("update", a, "--unset-metadata", "verdict", "--unset-metadata", "answer")
        dispatcher.answer(a, ["my words"])
        dispatcher.answer(b, ["--skip"])
        dispatcher.move(self.card, "open", [])
        self.assertIn("The user himself says about it:\nmy words\n", self.build("a"))

    def test_skipped_items_leave_no_trace(self):
        self.feedback("a", "b", a="disagree")
        for piece in self.pieces().values():
            dispatcher.answer(piece["id"], ["--skip"])
        dispatcher.move(self.card, "open", [])
        self.round()
        self.assertEqual((self.said(), self.loop.workers.jobs, self.on_github()[0], self.shown()["column"]), ([], {}, "feature", "in_review"))

    def test_a_check_gets_no_reply(self):
        self.feedback("a", a="disagree")
        bd("update", self.pieces()["a"]["id"], "--unset-metadata", "reply_to")
        dispatcher.move(self.card, "open", [])
        self.round()
        self.assertEqual(self.said(), [])

    def test_not_approved_while_it_is_studied(self):
        self.feedback("a", a="disagree")
        bd("update", self.card, "--status", "planning")
        with self.assertRaises(SystemExit):
            dispatcher.go(self.card, None)
        self.round()
        self.assertEqual(self.said(), [])

    # ------------------------------------------------ once, whatever happens

    def test_killed_between_the_post_and_the_save(self):
        self.feedback("a", "b", a="disagree", b="disagree")
        for piece in self.pieces().values():
            dispatcher.answer(piece["id"], ["The same text."])
        dispatcher.move(self.card, "open", [])
        update = dispatcher.Dispatcher.update

        def killed(loop, issue, *argv, **fields):
            if "posted" in fields:
                raise dispatcher.CommandError("killed")
            return update(loop, issue, *argv, **fields)

        with patch.object(dispatcher.Dispatcher, "update", killed):
            self.round()
        self.assertEqual(len(self.said()), 1)
        self.start_loop()
        self.round()
        self.assertEqual([text for _, _, text in self.said()], ["The same text."] * 2)
        self.assertEqual(len({self.meta(p["id"])["posted"] for p in self.pieces().values()}), 2)
        self.round()
        self.assertEqual(len(self.said()), 2)

    def test_a_long_quote_in_khmer_is_found_after_a_crash(self):
        title = "ខ" * 145 + "…"
        self.feedback(body="ខ" * 250, **{title: "disagree"})
        dispatcher.move(self.card, "open", [])
        update = dispatcher.Dispatcher.update

        def killed(loop, issue, *argv, **fields):
            if "posted" in fields:
                raise dispatcher.CommandError("killed")
            return update(loop, issue, *argv, **fields)

        with patch.object(dispatcher.Dispatcher, "update", killed):
            self.round()
        said = [(TALK.format(self.pr), None, f"> {title}\n\nabout {title}")]
        self.assertEqual(self.said(), said)
        self.start_loop()
        self.round()
        self.assertEqual(self.said(), said)
        self.assertIn("posted", self.meta(self.pieces()[title]["id"]))

    def test_an_older_one_with_the_same_text(self):
        POSTED.write_text(json.dumps([
            {"id": 1, "body": "about a", "at": LINES.format(self.pr), "user": {"login": dispatcher.OWNER}, "created_at": ago(60), "in_reply_to_id": 71},
            {"id": 2, "body": "about a", "at": LINES.format(self.pr), "user": {"login": "coworker"}, "created_at": ago(0), "in_reply_to_id": 71},
            {"id": 3, "body": "about a", "at": LINES.format(self.pr), "user": {"login": dispatcher.OWNER}, "created_at": ago(0), "in_reply_to_id": 72},
        ]))
        self.feedback("a", a="disagree")
        dispatcher.move(self.card, "open", [])
        self.round()
        self.assertEqual(len(self.said()), 4)

    def test_github_is_down(self):
        self.feedback("a", a="disagree")
        DOWN.touch()
        dispatcher.move(self.card, "open", [])
        key = f"{self.pieces()['a']['id']} reply"
        self.round()
        self.assertEqual(self.loop.failed[key][0], 1)
        self.round()
        self.assertEqual(self.loop.failed[key][0], 1)
        DOWN.unlink()
        self.loop.failed[key] = (1, 0)
        self.round()
        self.assertEqual(len(self.said()), 1)

    def test_one_that_cannot_be_posted_is_his(self):
        self.feedback("a", a="disagree")
        DOWN.touch()
        dispatcher.move(self.card, "open", [])
        self.loop.failed[f"{self.pieces()['a']['id']} reply"] = (2, 0)
        self.round()
        DOWN.unlink()
        self.assertEqual(self.place()[1], f"Post a reply to coworker on #{self.pr} yourself")
        self.round()
        self.assertEqual(self.said(), [])

    # ------------------------------------------------ the fixes

    def test_fixes_wait_for_his_second_go(self):
        prompt, _ = self.fixed("a", "b")
        self.assertIn("do not push", prompt)
        self.assertIn("about a", prompt)
        self.assertIn("do not push", self.loop.workers.prompts[self.card])
        now = self.shown()
        self.assertEqual(self.place(), ("in_review", "Look at the fixes", None))
        self.assertEqual([(i["answer"], i["open"]) for i in now["items"]], [("Done.", False)] * 2)
        self.assertTrue(now["unpushed"])
        self.assertEqual((self.on_github()[0], self.said()), ("feature", []))
        dispatcher.answer(self.pieces()["a"]["id"], ["Thanks, renamed."])
        dispatcher.answer(self.pieces()["b"]["id"], ["--skip"])
        self.round()
        self.assertEqual((self.on_github()[0], self.said()), ("feature", []))
        self.go()
        self.round()
        self.assertEqual(self.on_github()[:2], ["fix b", "fix a"])
        self.assertEqual(self.said(), [(LINES.format(self.pr), 71, "Thanks, renamed.")])
        self.assertEqual(self.place(), ("in_review", None, "coworker review"))
        self.assertEqual((self.shown()["unpushed"], self.shown()["items"], "unpushed" in self.meta(self.card)), (False, [], False))

    def test_auto_merge_waits_for_his_look(self):
        self.settings(ending="merge")
        self.feedback("a")
        bd("update", self.card, "--set-metadata=finish=merge")
        dispatcher.move(self.card, "open", [])
        self.build("a")
        self.round()
        self.end(self.card, f"pass {self.card}")
        self.round()
        self.assertEqual((self.place()[:2], self.on_github()[0]), (("in_review", "Look at the fixes"), "feature"))
        self.assertIn("Push the fixes", self.shown()["go"])
        with self.assertRaises(SystemExit):
            dispatcher.approve(dispatcher.find_card(self.card), True, ["server"])
        self.go()
        self.assertEqual((self.place()[:2], self.on_github()[0]), (("in_review", "Look at the result"), "fix a"))
        self.assertIn("Merge #", self.shown()["go"])

    def test_a_fix_needs_a_reply(self):
        self.feedback("a")
        dispatcher.move(self.card, "open", [])
        self.build("a", reply=None)
        self.assertIn("The reply to coworker is missing", self.loop.workers.prompts["woken"])

    def test_the_pull_request_was_merged_meanwhile(self):
        self.fixed("a")
        main = dispatcher.git(LAPTOP, "rev-parse", "origin/main")
        self.addCleanup(dispatcher.git, LAPTOP, "push", "-q", "--force", "origin", f"{main}:main")
        dispatcher.git(LAPTOP, "push", "-q", "origin", f"HEAD:refs/pull/{self.pr}/head", "HEAD:main")
        prs = json.loads(stub.PRS.read_text())
        prs[0] |= {"state": "MERGED", "headRefOid": dispatcher.git(LAPTOP, "rev-parse", "HEAD")}
        stub.PRS.write_text(json.dumps(prs))
        self.go()
        self.assertIn("Open a draft PR for the new commits", [t["title"] for t in self.shown()["tasks"]])
        self.assertEqual((self.said(), self.meta(self.card)["unpushed"]), ([], "go"))

    def test_changes_before_his_go(self):
        self.fixed("a")
        task = bd("create", "more", "--parent", self.card, "-s", "planned", "--silent")
        dispatcher.go(self.card, None, yes=True, asked=self.shown()["go"])
        self.round()
        self.assertEqual(self.meta(task).get("state"), "running", self.loop.refused)
        self.assertIn("do not push", self.loop.workers.prompts[task])
        bd("close", task, "--force")
        self.end(task)
        self.end(self.card, f"pass {self.card}")
        self.round()
        self.assertEqual((self.place()[1], self.on_github()[0], self.said()), ("Look at the fixes", "feature", []))
        self.go()
        self.round()
        self.assertEqual((self.on_github()[0], len(self.said())), ("fix a", 1))

    def test_more_feedback_before_his_go(self):
        self.fixed("a")
        self.feedback("c", card=self.card, minutes=11, c="disagree")
        dispatcher.move(self.card, "open", [])
        self.round()
        self.assertEqual([text for _, _, text in self.said()], ["about c"])
        self.assertEqual((self.place()[1], self.on_github()[0]), ("Look at the fixes", "feature"))
        self.go()
        self.round()
        self.assertEqual([text for _, _, text in self.said()], ["about c", "Done."])

    def test_someone_else_pushed_meanwhile(self):
        self.fixed("a")
        self.theirs("other")
        self.go()
        self.round()
        self.assertTrue({"fix a", "other"} <= set(self.on_github()))
        self.assertEqual(len(self.said()), 1)

    def test_someone_else_pushed_a_conflict(self):
        self.fixed("a")
        self.theirs("a", "something else")
        self.go()
        self.assertEqual((self.on_github()[0], self.said(), self.meta(self.card)["unpushed"]), ("a", [], "look"))
        self.assertIn(f"Bring in what is new on {self.branch}", [t["title"] for t in self.shown()["tasks"]])

    def test_the_diff(self):
        self.fixed("a")
        seen = THROWAWAY / "seen"
        editor = THROWAWAY / "bin/editor"
        editor.write_text(f"#!/bin/sh\ncat \"$2\" > {seen}\n")
        editor.chmod(0o755)
        done = subprocess.run([sys.executable, stub.HERE.parent / "dispatcher.py", "diff", self.card], env=os.environ | {"EDITOR": str(editor)}, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("+++ b/a", seen.read_text())
        self.assertNotIn("feature", seen.read_text())

    # ------------------------------------------------ an approval he takes back

    def took_back(self, **before):
        """After the undo the round is on again, as it was."""
        dispatcher.undo(self.card)
        m = self.meta(self.card)
        self.assertEqual({key: m.get(key) for key in ("feedback", "unpushed", "go", "approved")}, {"feedback": 1, "unpushed": None, "go": None, "approved": None} | before)
        self.assertEqual(self.place()[:2], ("planned", "Approve the plan for the feedback"))
        self.round()

    def skip(self, *titles):
        for title in titles:
            dispatcher.answer(self.pieces()[title]["id"], ["--skip"])
        dispatcher.move(self.card, "open", [])

    def test_an_approval_taken_back(self):
        self.feedback("a", "b", b="disagree")
        dispatcher.move(self.card, "open", [])
        self.took_back()
        self.assertEqual({piece["status"] for piece in self.pieces().values()}, {"planned"})
        self.feedback("c", card=self.card, minutes=11, b="disagree")
        self.assertEqual((self.meta(self.card)["feedback"], sorted(self.pieces())), (1, ["a", "b", "c"]))
        self.skip("a", "c")
        self.round()
        self.assertEqual((self.place(), self.loop.workers.jobs), (("in_review", None, "coworker review"), {}))
        self.assertFalse({"feedback", "unpushed", "undone", "round"} & self.meta(self.card).keys())
        self.assertEqual([text for _, _, text in self.said()], ["about b"])

    def test_taken_back_with_pieces_closed_without_a_reply(self):
        self.feedback("fix", "skipped", "check", "said", "asks nothing", check="disagree", said="disagree")
        ids = {title: piece["id"] for title, piece in self.pieces().items()}
        bd("update", ids["check"], "--unset-metadata", "reply_to")
        bd("update", ids["asks nothing"], "--set-metadata=verdict=nothing", "--status", "closed")
        dispatcher.answer(ids["said"], ["Posted."])
        self.skip("skipped")
        self.round()
        self.assertEqual([text for _, _, text in self.said()], ["Posted."])
        self.took_back()
        self.assertEqual(
            {title: piece["status"] for title, piece in self.pieces().items()},
            {"fix": "planned", "skipped": "planned", "check": "planned", "said": "closed", "asks nothing": "closed"},
        )
        items = {i["id"]: (i["verdict"], i["answer"], i["skip"]) for i in self.shown()["items"]}
        self.assertEqual(items, {ids["fix"]: ("fix", "about fix", False), ids["skipped"]: ("fix", "about skipped", True), ids["check"]: ("disagree", "about check", False)})
        dispatcher.answer(ids["skipped"], ["Do it."])
        self.skip("fix", "check")
        self.assertIn("The user himself says about it:\nDo it.\n", self.build("skipped"))
        self.assertEqual({piece["status"] for piece in self.pieces().values()}, {"closed"})
        self.assertEqual([text for _, _, text in self.said()], ["Posted."])

    def test_taken_back_leaves_what_an_earlier_approval_closed(self):
        self.feedback("a", "old skip", "old reply", **{"old reply": "disagree"})
        DOWN.touch()
        self.skip("old skip")
        self.build("a")
        self.end(self.card, f"pass {self.card}")
        self.round()
        self.feedback("c", "new skip", card=self.card, minutes=11)
        self.skip("new skip")
        self.took_back(feedback=2, unpushed="look")
        self.assertEqual(
            {title: piece["status"] for title, piece in self.pieces().items()},
            {"a": "closed", "old skip": "closed", "old reply": "closed", "c": "planned", "new skip": "planned"},
        )
        DOWN.unlink()
        self.loop.failed.clear()
        self.round()
        self.assertEqual([text for _, _, text in self.said()], ["about old reply"])

    def three_replies(self):
        self.feedback("fix", "one", "two", "three", one="disagree", two="disagree", three="disagree")
        dispatcher.move(self.card, "open", [])

    def approve_again(self, sent):
        """Only the replies that are not on GitHub yet are left, and go there once, with their new text."""
        left = {title: piece for title, piece in self.pieces().items() if title not in ("fix", sent)}
        self.assertEqual({piece["status"] for piece in left.values()}, {"planned"})
        done = self.pieces()[sent]
        self.assertEqual((done["status"], str(dispatcher.meta(done)["posted"])), ("closed", "5000"))
        self.assertNotIn(done["id"], [i["id"] for i in self.shown()["items"]])
        for title, piece in left.items():
            dispatcher.answer(piece["id"], [f"new {title}"])
        self.round()
        self.assertEqual(len(self.said()), 1)
        dispatcher.move(self.card, "open", [])
        self.round()
        self.round()
        self.assertEqual(sorted(text for _, _, text in self.said()), sorted([f"about {sent}", *(f"new {title}" for title in left)]))

    def test_taken_back_while_the_first_reply_is_sent(self):
        self.three_replies()
        reply, sent = github.reply, []

        def interrupted(repo, to, says, *more, **options):
            posted = reply(repo, to, says, *more, **options)
            if not sent:
                sent.append(says)
                dispatcher.undo(self.card)
                with self.assertRaisesRegex(SystemExit, "still being taken back"):
                    dispatcher.move(self.card, "open", [])
            return posted

        with patch.object(github, "reply", interrupted):
            self.round()
        self.assertEqual(len(self.said()), 1)
        self.round()
        self.approve_again(sent[0])

    def test_taken_back_after_a_crash_between_the_post_and_the_save(self):
        self.three_replies()
        update = dispatcher.Dispatcher.update

        def killed(loop, issue, *argv, **fields):
            if "posted" in fields:
                raise dispatcher.CommandError("killed")
            return update(loop, issue, *argv, **fields)

        with patch.object(dispatcher.Dispatcher, "update", killed):
            self.round()
        sent = self.said()[0][2].removeprefix("about ")
        dispatcher.undo(self.card)
        self.start_loop()
        self.round()
        self.approve_again(sent)

    def test_an_undo_that_did_not_see_the_save(self):
        self.three_replies()
        found = dispatcher.find_card(self.card)
        self.round()
        self.assertEqual(len(self.said()), 3)
        with patch.object(dispatcher, "find_card", return_value=found):
            dispatcher.undo(self.card)
        self.round()
        self.assertEqual({title: piece["status"] for title, piece in self.pieces().items()}, {"fix": "planned", "one": "closed", "two": "closed", "three": "closed"})
        self.assertEqual(len(self.said()), 3)

    def test_taken_back_while_github_is_down(self):
        self.three_replies()
        DOWN.touch()
        self.round()
        self.took_back()
        DOWN.unlink()
        self.round()
        self.assertEqual((self.said(), self.loop.failed), ([], {}))
        dispatcher.move(self.card, "open", [])
        self.round()
        self.assertEqual(len(self.said()), 3)

    # ------------------------------------------------ the same for a round without a fix

    def only_replies(self, *titles):
        self.feedback(*titles, **dict.fromkeys(titles, "disagree"))
        dispatcher.move(self.card, "open", [])
        self.assertEqual(self.place()[0], "in_review")

    def open_pieces(self):
        return {title for title, piece in self.pieces().items() if piece["status"] == "planned"}

    def refused(self, why):
        before = self.show(self.card)
        with self.assertRaisesRegex(SystemExit, why):
            dispatcher.undo(self.card)
        self.assertEqual((self.show(self.card)["status"], self.meta(self.card)), (before["status"], dispatcher.meta(before)))

    def test_only_replies_taken_back(self):
        self.feedback("one", "two", "three", "left", one="disagree", two="disagree", three="question")
        dispatcher.answer(self.pieces()["left"]["id"], ["--skip"])
        before, items = self.meta(self.card), self.shown()["items"]
        dispatcher.move(self.card, "open", [])
        self.took_back()
        after = self.meta(self.card)
        self.assertEqual({k: v for k, v in after.items() if k != "from"}, {k: v for k, v in before.items() if k != "from"})
        self.assertCountEqual(self.shown()["items"], items)
        self.assertEqual((self.place()[0], self.said()), ("planned", []))
        dispatcher.answer(self.pieces()["left"]["id"], ["Not now."])
        bd("update", self.pieces()["left"]["id"], "--set-metadata=verdict=disagree")
        self.skip("one")
        self.round()
        self.assertCountEqual([text for _, _, text in self.said()], ["about two", "about three", "Not now."])

    def test_only_skipped_taken_back(self):
        self.feedback("a", "b")
        self.skip("a", "b")
        self.round()
        self.assertEqual(self.place()[0], "in_review")
        self.took_back()
        self.assertEqual(self.open_pieces(), {"a", "b"})
        self.assertEqual([i["skip"] for i in self.shown()["items"]], [True, True])
        dispatcher.answer(self.pieces()["a"]["id"], ["Do it."])
        dispatcher.move(self.card, "open", [])
        self.assertIn("Do it.", self.build("a"))
        self.assertEqual(self.said(), [])

    def undo_during_the_first_reply(self):
        reply, sent = github.reply, []

        def interrupted(repo, to, says, *more, **options):
            posted = reply(repo, to, says, *more, **options)
            if not sent:
                sent.append(says)
                dispatcher.undo(self.card)
            return posted

        with patch.object(github, "reply", interrupted):
            self.round()
        self.round()
        return sent[0]

    def test_only_replies_taken_back_while_the_first_is_sent(self):
        self.only_replies("one", "two", "three")
        sent = self.undo_during_the_first_reply()
        self.assertEqual(self.place()[:2], ("planned", "Approve the plan for the feedback"))
        self.assertEqual(len(self.said()), 1)
        self.approve_again(sent)

    def test_the_only_reply_was_sent_during_the_undo(self):
        self.only_replies("one")
        self.undo_during_the_first_reply()
        self.round()
        self.assertEqual((self.place()[:2], len(self.said()), self.open_pieces()), (("in_review", None), 1, set()))
        self.refused("nothing to take back")

    def test_every_reply_is_posted(self):
        self.only_replies("one", "two")
        self.round()
        self.assertEqual(len(self.said()), 2)
        self.refused("nothing to take back")
        self.assertEqual(self.place()[0], "in_review")

    def test_only_replies_with_older_fixes_that_wait_for_his_look(self):
        self.fixed("a")
        self.feedback("c", card=self.card, minutes=11, c="disagree")
        before = self.meta(self.card)
        dispatcher.move(self.card, "open", [])
        self.took_back(feedback=2, unpushed="look")
        after = self.meta(self.card)
        keys = ("review", "reviewed", "unreviewed", "round", "undone", "branch", "worktree")
        self.assertEqual({k: after.get(k) for k in keys}, {k: before.get(k) for k in keys})
        self.assertEqual(self.pieces()["a"]["status"], "closed")
        dispatcher.move(self.card, "open", [])
        self.round()
        self.assertEqual((self.place()[:2], self.on_github()[0]), (("in_review", "Look at the fixes"), "feature"))
        self.go()
        self.round()
        self.assertEqual((self.on_github()[0], [text for _, _, text in self.said()]), ("fix a", ["about c", "Done."]))

    def test_commits_of_an_earlier_undo_are_not_forgotten(self):
        self.feedback("a", "b", b="disagree")
        DOWN.touch()
        dispatcher.move(self.card, "open", [])
        self.build("a")
        self.took_back()
        dispatcher.move(self.card, "open", [])
        self.assertEqual(self.meta(self.card)["unpushed"], "look")
        self.took_back()
        dispatcher.move(self.card, "open", [])
        self.assertEqual((self.place()[0], self.meta(self.card)["unpushed"]), ("in_review", "look"))

    def test_auto_approval_of_replies_taken_back(self):
        self.feedback("one", one="disagree")
        bd("update", self.card, "--set-metadata=auto=approve")
        DOWN.touch()
        self.round()
        self.assertEqual(self.place()[0], "in_review")
        self.took_back()
        self.round()
        self.assertEqual(self.place()[:2], ("planned", "Approve the plan for the feedback"))

    def test_not_taken_back_after_something_else_happened(self):
        self.only_replies("one")
        DOWN.touch()
        self.round()
        dispatcher.move(self.card, "deferred", [])
        dispatcher.undo(self.card)
        self.assertEqual(self.place()[0], "in_review")
        self.refused("no move to take back")

        self.only_replies("two")
        self.feedback("three", card=self.card, minutes=11)
        self.refused("no move to take back")
        self.assertNotIn("approved", self.meta(self.card))

        self.only_replies("four")
        bd("close", self.card, "--force")
        self.refused("no move to take back")

    # ------------------------------------------------ the same after he talked it through with a planner

    def planned_with_planner(self, *titles, **more):
        """A planner takes the card up and ends with a plan."""
        self.feedback(*titles, **more)
        dispatcher.plan(self.card, "-", False)
        self.round()
        bd("update", self.card, "--status", "planned")
        self.round()
        self.assertEqual((self.place()[0], "feedback" in self.meta(self.card)), ("planned", False))
        self.loop.workers.started.clear()

    def no_agent(self):
        for _ in range(3):
            self.round()
        self.assertEqual((self.loop.workers.started, self.loop.workers.jobs, self.loop.refused), ([], {}, {}))

    def test_a_planners_plan_with_only_replies(self):
        self.planned_with_planner("a", "b", "c", a="disagree", b="question")
        dispatcher.answer(self.pieces()["c"]["id"], ["--skip"])
        # work of the user in his own worktree of the branch is no reason to refuse replies
        (LAPTOP / "feature").write_text("not committed")
        self.addCleanup(dispatcher.git, LAPTOP, "checkout", "--", "feature")
        before = dispatcher.git(REMOTE, "rev-parse", self.branch)
        dispatcher.move(self.card, "open", [])
        self.assertEqual(self.place(), ("in_review", None, "coworker review"))
        self.no_agent()
        self.assertEqual(self.place(), ("in_review", None, "coworker review"))
        self.assertCountEqual([text for _, _, text in self.said()], ["about a", "about b"])
        self.assertEqual(dispatcher.git(REMOTE, "rev-parse", self.branch), before)
        self.assertFalse({"worktree", "go", "round", "unpushed"} & self.meta(self.card).keys())

    def test_a_planners_replies_with_older_fixes_that_wait_for_his_look(self):
        self.fixed("a")
        self.planned_with_planner("c", card=self.card, minutes=11, c="disagree")
        reviewed = self.meta(self.card)["reviewed"]
        dispatcher.move(self.card, "open", [])
        self.no_agent()
        self.assertEqual((self.place()[:2], self.on_github()[0]), (("in_review", "Look at the fixes"), "feature"))
        self.assertEqual((self.meta(self.card)["unpushed"], self.meta(self.card)["reviewed"]), ("look", reviewed))
        self.assertEqual([text for _, _, text in self.said()], ["about c"])
        self.go()
        self.round()
        self.assertEqual((self.on_github()[0], [text for _, _, text in self.said()]), ("fix a", ["about c", "Done."]))

    def test_a_planners_replies_taken_back(self):
        self.planned_with_planner("a", "b", a="disagree", b="disagree")
        before, items = self.meta(self.card), self.shown()["items"]
        DOWN.touch()
        dispatcher.move(self.card, "open", [])
        self.round()
        dispatcher.undo(self.card)
        DOWN.unlink()
        self.no_agent()
        after, moved = self.meta(self.card), ("from", "to")
        self.assertEqual({k: v for k, v in after.items() if k not in moved}, {k: v for k, v in before.items() if k not in moved})
        self.assertEqual((self.place()[0], self.said()), ("planned", []))
        self.assertCountEqual(self.shown()["items"], items)
        dispatcher.move(self.card, "open", [])
        self.no_agent()
        self.assertEqual((self.place()[0], len(self.said())), ("in_review", 2))

    def test_a_planners_only_reply_was_sent_during_the_undo(self):
        self.planned_with_planner("a", a="disagree")
        dispatcher.move(self.card, "open", [])
        self.undo_during_the_first_reply()
        self.no_agent()
        self.assertEqual((self.place()[:2], len(self.said())), (("in_review", None), 1))

    def test_a_planners_plan_with_work_is_released(self):
        for name in ("a fix", "a task"):
            with self.subTest(name):
                self.setUp()
                self.planned_with_planner("a", "b", a="disagree", b="fix" if name == "a fix" else "disagree")
                task = self.pieces()["b"]["id"] if name == "a fix" else bd("create", "more", "--parent", self.card, "-s", "planned", "--silent")
                dispatcher.move(self.card, "open", [])
                self.round()
                self.assertEqual([started[:2] for started in self.loop.workers.started], [(self.meta(task)["worker"], "worker")])
                self.assertEqual(self.meta(self.card).get("unpushed"), "look" if name == "a fix" else None)

    # ------------------------------------------------ a step of the user is still open

    def step(self):
        """Something only the user can do, as a part of the plan."""
        key = bd("create", "Ask which colour", "--parent", self.card, "-s", "mine", "--silent")
        bd("update", self.card, "--status", "planned")
        self.round()
        self.loop.workers.started.clear()
        return key

    def as_written(self, key):
        issue = self.show(key)
        return issue["title"], issue["status"], issue.get("notes"), dispatcher.meta(issue), issue["updated_at"]

    def test_only_replies_and_a_step_of_the_user(self):
        for plan in (self.feedback, self.planned_with_planner):
            with self.subTest(plan.__name__):
                self.setUp()
                plan("a", "b", "c", a="disagree", b="question")
                dispatcher.answer(self.pieces()["c"]["id"], ["--skip"])
                step = self.step()
                before, of_step = dispatcher.git(REMOTE, "rev-parse", self.branch), self.as_written(step)
                dispatcher.move(self.card, "open", [])
                self.no_agent()
                self.assertEqual(self.place(), ("in_review", "Ask which colour", "coworker review"))
                self.assertEqual(self.as_written(step), of_step)
                self.assertCountEqual([text for _, _, text in self.said()], ["about a", "about b"])
                dispatcher.answer(step, ["grey"])
                self.no_agent()
                self.assertEqual(self.place(), ("in_review", None, "coworker review"))
                self.assertEqual((len(self.said()), dispatcher.git(REMOTE, "rev-parse", self.branch)), (2, before))
                self.assertFalse({"worktree", "go", "round", "unpushed"} & self.meta(self.card).keys())

    def test_replies_with_a_step_of_the_user_taken_back(self):
        for plan in (self.feedback, self.planned_with_planner):
            with self.subTest(plan.__name__):
                self.setUp()
                plan("a", a="disagree")
                step = self.step()
                before, place, items = self.meta(self.card), self.place(), self.shown()["items"]
                DOWN.touch()
                dispatcher.move(self.card, "open", [])
                self.round()
                dispatcher.undo(self.card)
                DOWN.unlink()
                self.no_agent()
                after, moved = self.meta(self.card), ("from", "to")
                self.assertEqual({k: v for k, v in after.items() if k not in moved}, {k: v for k, v in before.items() if k not in moved})
                self.assertEqual((self.place(), self.said(), self.show(step)["status"]), (place, [], "mine"))
                self.assertCountEqual(self.shown()["items"], items)
                dispatcher.move(self.card, "open", [])
                self.no_agent()
                self.assertEqual((self.place()[:2], len(self.said())), (("in_review", "Ask which colour"), 1))

    def test_the_only_reply_was_sent_during_the_undo_and_a_step_is_open(self):
        for plan in (self.feedback, self.planned_with_planner):
            with self.subTest(plan.__name__):
                self.setUp()
                plan("a", a="disagree")
                self.step()
                dispatcher.move(self.card, "open", [])
                self.undo_during_the_first_reply()
                self.no_agent()
                self.assertEqual((self.place()[:2], len(self.said())), (("in_review", "Ask which colour"), 1))

    # ------------------------------------------------ a question is still open at the approval

    def approved_with_a_question(self, **more):
        self.planned_with_planner("a", "b", **({"a": "disagree"} | more), b="question")
        key = self.pieces()["b"]["id"]
        bd("update", key, "--status", "mine")
        dispatcher.move(self.card, "open", [])
        return key

    def test_a_question_answered_after_the_approval(self):
        for words, more in ((["Because."], ["Because."]), (["--skip"], [])):
            with self.subTest(words):
                self.setUp()
                before = dispatcher.git(REMOTE, "rev-parse", self.branch)
                key = self.approved_with_a_question()
                self.no_agent()
                self.assertEqual(self.place()[:2], ("in_review", "b"))
                self.assertEqual([text for _, _, text in self.said()], ["about a"])
                dispatcher.answer(key, words)
                self.assertEqual((self.place()[:2], self.shown()["starts"]), (("in_review", None), 0))
                self.no_agent()
                self.assertEqual(self.place(), ("in_review", None, "coworker review"))
                self.assertEqual([text for _, _, text in self.said()], ["about a", *more])
                self.assertEqual(self.show(key)["status"], "closed")
                self.assertEqual(dispatcher.git(REMOTE, "rev-parse", self.branch), before)
                self.assertFalse({"worktree", "go", "round", "unpushed"} & self.meta(self.card).keys())

    def test_a_question_answered_while_the_fixes_are_built(self):
        key = self.approved_with_a_question(a="fix")
        self.round()
        dispatcher.answer(key, ["Because."])
        self.round()
        self.assertEqual((self.show(key)["status"], [text for _, _, text in self.said()]), ("closed", ["Because."]))
        self.build("a")
        self.round()
        self.end(self.card, f"pass {self.card}")
        self.round()
        self.assertEqual((self.place()[:2], self.on_github()[0]), (("in_review", "Look at the fixes"), "feature"))

    def test_an_answer_after_the_approval_taken_back(self):
        key = self.approved_with_a_question()
        self.no_agent()
        DOWN.touch()
        dispatcher.answer(key, ["Because."])
        self.round()
        dispatcher.undo(self.card)
        DOWN.unlink()
        self.no_agent()
        self.assertEqual((self.place()[0], self.show(key)["status"], len(self.said())), ("planned", "planned", 1))
        dispatcher.move(self.card, "open", [])
        self.no_agent()
        self.assertEqual((self.place()[0], [text for _, _, text in self.said()]), ("in_review", ["about a", "Because."]))

    def test_a_question_answered_while_the_card_is_put_away(self):
        for approved in (True, False):
            with self.subTest(approved=approved):
                self.setUp()
                if approved:
                    key = self.approved_with_a_question()
                else:
                    self.planned_with_planner("b", b="question")
                    key = self.pieces()["b"]["id"]
                    bd("update", key, "--status", "mine")
                self.round()
                dispatcher.move(self.card, "deferred", [])
                dispatcher.answer(key, ["Because."])
                self.no_agent()
                self.assertEqual("Because." in [text for _, _, text in self.said()], approved)

    def test_work_with_a_step_of_the_user_is_released(self):
        for name in ("a fix", "a task"):
            with self.subTest(name):
                self.setUp()
                self.planned_with_planner("a", "b", a="disagree", b="fix" if name == "a fix" else "disagree")
                task = self.pieces()["b"]["id"] if name == "a fix" else bd("create", "more", "--parent", self.card, "-s", "planned", "--silent")
                step = self.step()
                bd("dep", "add", task, step)
                dispatcher.move(self.card, "open", [])
                self.no_agent()
                self.assertEqual((self.show(self.card)["status"], self.meta(self.card)["go"]), ("open", "review"))
                dispatcher.answer(step, ["grey"])
                self.round()
                self.assertEqual([started[:2] for started in self.loop.workers.started], [(self.meta(task)["worker"], "worker")])

    def test_a_planners_fix_made_before_it_was_taken_back_is_not_lost(self):
        self.planned_with_planner("a", "b", b="disagree")
        DOWN.touch()
        dispatcher.move(self.card, "open", [])
        self.build("a")
        dispatcher.undo(self.card)
        DOWN.unlink()
        self.round()
        self.loop.workers.jobs.clear()
        self.loop.workers.started.clear()
        dispatcher.move(self.card, "open", [])
        self.no_agent()
        self.assertEqual((self.place()[1], self.on_github()[0]), ("The agent review was not finished: check the result yourself", "feature"))
        self.assertEqual(self.meta(self.card)["unpushed"], "look")

    # ------------------------------------------------ an approval while new feedback is taken up

    def more(self):
        """A second review comes in while the plan for the first waits for approval."""
        self.feedback("a")
        [pr] = json.loads(stub.PRS.read_text())
        pr["reviews"]["nodes"] += [test_github.review("CHANGES_REQUESTED", at=ago(at), inside=[text]) for at, text in ((12, "b"), (11, "c"))]
        stub.PRS.write_text(json.dumps([pr]))

    def study(self, *titles):
        for title in titles:
            bd("update", self.pieces()[title]["id"], "--set-metadata=verdict=fix", f"--set-metadata=answer=about {title}")
        self.end(self.card)

    def statuses(self):
        found = dispatcher.bd_json("repo", "list", "--all", "--limit", "0", "--parent", self.card, "--label", "feedback")
        return sorted((i["title"], i["status"]) for i in found)

    def test_an_approval_while_new_feedback_is_taken_up(self):
        self.more()
        read, clicked = github.read, []

        def approved_now(card, pr, **more):
            if self.statuses() == [("a", "planned"), ("b", "planned"), ("c", "planned")] and not clicked:
                clicked.append(subprocess.Popen(
                    [sys.executable, dispatcher.__file__, "move", self.card, "open"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                ))
                with contextlib.suppress(subprocess.TimeoutExpired):
                    clicked[0].wait(4)
            return read(card, pr, **more)

        with patch.object(github, "read", approved_now):
            self.round()
        out, _ = clicked[0].communicate(timeout=60)
        self.assertEqual(clicked[0].returncode, 1, out)
        self.assertIn("is in Planning", out)
        self.round()
        self.assertEqual((self.place()[0], self.meta(self.card)["state"], "go" in self.meta(self.card)), ("planning", "running", False))
        self.study("b", "c")
        self.assertEqual(self.place()[:2], ("planned", "Approve the plan for the feedback"))
        self.assertEqual(self.statuses(), [("a", "planned"), ("b", "planned"), ("c", "planned")])
        dispatcher.move(self.card, "open", [])
        self.assertEqual(self.statuses(), [("a", "open"), ("b", "open"), ("c", "open")])

    def test_new_feedback_while_the_user_approves(self):
        self.more()
        with dispatcher.moving(self.card):
            self.round()
            self.assertEqual((self.place()[0], self.statuses()), ("planned", [("a", "planned")]))
            self.assertLess(self.loop.poll_at, time.time() + 31)
            dispatcher.move(self.card, "open", [])
        self.build("a")
        self.assertEqual(self.statuses(), [("a", "closed")])
        self.end(self.card, f"pass {self.card}")
        self.round()
        self.round()
        self.assertEqual((self.place()[0], self.shown()["feedback"]), ("planning", "feedback 2"))
        self.assertEqual(self.statuses(), [("a", "closed"), ("b", "planned"), ("c", "planned")])
        self.study("b", "c")
        self.assertEqual(self.place()[:2], ("planned", "Approve the plan for the feedback"))

    def test_a_crash_while_new_feedback_is_taken_up_leaves_nothing_to_approve(self):
        self.more()
        with patch.object(github, "read", side_effect=[*github.poll([self.show(self.card) | {"list": "repo", "repo": dispatcher.lists()["repo"]}])[self.card], dispatcher.CommandError("killed")]):
            self.round()
        self.assertEqual(self.statuses(), [("a", "planned"), ("b", "planned"), ("c", "planned")])
        with self.assertRaisesRegex(SystemExit, "still being studied"):
            dispatcher.go(self.card, None, yes=True)
        self.start_loop()
        self.round()
        self.round()
        self.study("b", "c")
        self.assertEqual((self.place()[0], self.statuses()), ("planned", [("a", "planned"), ("b", "planned"), ("c", "planned")]))

    def test_an_approval_taken_back_while_a_worker_runs(self):
        self.feedback("a")
        dispatcher.move(self.card, "open", [])
        self.round()
        self.assertEqual(self.meta(self.pieces()["a"]["id"])["state"], "running")
        dispatcher.undo(self.card)
        with self.assertRaisesRegex(SystemExit, "still being stopped"):
            self.skip("a")
        self.round()
        dispatcher.move(self.card, "open", [])
        self.round()
        self.assertEqual((self.place(), self.loop.workers.jobs), (("in_review", None, "coworker review"), {}))
        self.assertNotIn("worker", self.meta(self.pieces()["a"]["id"]))
        self.assertNotIn("unpushed", self.meta(self.card))

    def test_a_stopped_worker_goes_on_after_the_second_approval(self):
        self.feedback("a")
        dispatcher.move(self.card, "open", [])
        self.round()
        self.took_back()
        dispatcher.move(self.card, "open", [])
        self.build("a")
        self.assertIn("Your card was stopped", self.loop.workers.prompts["woken"])
        self.assertEqual(self.meta(self.card)["unpushed"], "look")

    def test_feedback_after_a_stopped_review_goes_to_a_preparer(self):
        self.feedback("a")
        dispatcher.move(self.card, "open", [])
        self.build("a")
        self.round()
        reviewer = self.meta(self.card)["worker"]
        self.assertEqual(self.loop.workers.started[-1][:2], (reviewer, "feature-reviewer"))
        bd("update", self.card, "--set-metadata", "level=2")
        self.took_back()
        self.assertEqual((self.meta(self.card)["state"], self.meta(self.card)["worker"]), ("parked", reviewer))
        left = subprocess.Popen(["sleep", "60"], env=os.environ | {"PI_SESSION_FILE": f"/x/{reviewer}.jsonl"}, start_new_session=True)
        self.addCleanup(left.wait)
        self.addCleanup(left.kill)

        self.loop.workers.started.clear()
        reviews = [test_github.review("CHANGES_REQUESTED", at=ago(minutes), inside=[text]) for minutes, text in ((15, "a"), (11, "b"))]
        self.github(reviews=reviews)
        self.round()
        self.round()
        m = self.meta(self.card)
        self.assertEqual((self.place()[0], m["job"], m["state"]), ("planning", "prepare", "running"))
        self.assertEqual(self.loop.workers.started, [(m["worker"], "preparer", False)])
        self.assertNotEqual(m["worker"], reviewer)
        self.assertNotIn("woken", self.loop.workers.prompts)
        self.assertEqual(list(self.loop.workers.jobs), [m["worker"]])
        self.assertEqual(left.wait(5), -signal.SIGTERM)

        self.loop.pause(self.show(self.card) | {"list": "repo"})
        reviews.append(test_github.review("CHANGES_REQUESTED", at=ago(10.5), inside=["c"]))
        self.github(reviews=reviews)
        self.round()
        self.round()
        self.assertEqual((sorted(self.pieces()), self.meta(self.card)["worker"]), (["a", "b", "c"], m["worker"]))
        self.assertIn("You were paused", self.loop.workers.prompts["woken"])
        self.assertEqual(len(self.loop.workers.started), 1)

    def test_a_fix_made_before_it_was_taken_back_is_not_lost(self):
        self.feedback("a", "b")
        dispatcher.move(self.card, "open", [])
        self.build("a")
        self.took_back()
        self.skip("b")
        self.round()
        self.assertEqual(self.place(), ("in_review", "The agent review was not finished: check the result yourself", None))
        self.assertEqual((self.meta(self.card)["unpushed"], self.on_github()[0], self.said()), ("look", "feature", []))
        self.go()
        self.round()
        self.assertEqual((self.on_github()[0], [text for _, _, text in self.said()]), ("fix a", ["Done."]))

    def test_taken_back_with_every_fix_made(self):
        self.feedback("a")
        dispatcher.move(self.card, "open", [])
        self.build("a")
        self.took_back()
        dispatcher.move(self.card, "open", [])
        self.round()
        self.assertEqual((self.place()[0], self.meta(self.card)["unpushed"], self.loop.workers.jobs), ("in_review", "look", {}))
        self.assertNotIn("worker", self.meta(self.card))

    def test_taken_back_with_older_fixes_that_wait_for_his_look(self):
        self.fixed("a")
        self.feedback("c", card=self.card, minutes=11)
        reviewed = self.meta(self.card)["reviewed"]
        dispatcher.move(self.card, "open", [])
        self.took_back(feedback=2, unpushed="look")
        self.assertEqual(self.meta(self.card)["reviewed"], reviewed)
        self.skip("c")
        self.round()
        self.assertEqual((self.place()[:2], self.loop.workers.jobs), (("in_review", "Look at the fixes"), {}))


if __name__ == "__main__":
    unittest.main()
