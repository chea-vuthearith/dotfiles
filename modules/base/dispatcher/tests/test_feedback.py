"""The pass over feedback: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_feedback.py'"""

import json
import sys
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_github as stub  # noqa: E402  # runs this file again in the throwaway environment
import test_preparer  # noqa: E402
from test_github import bd, pull_request, review, show, who  # noqa: E402

import cards  # noqa: E402
import dispatcher  # noqa: E402


def ago(minutes):
    return datetime.fromtimestamp(time.time() - minutes * 60, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def check(name="test", conclusion="FAILURE", at=None, started=None, event="pull_request"):
    run = {"event": event, "workflow": {"name": "CI"}}
    return {
        "__typename": "CheckRun", "id": f"check {name} {at}", "name": name, "conclusion": conclusion, "startedAt": started or at,
        "completedAt": at, "detailsUrl": "https://check", "checkSuite": {"workflowRun": run},
    }


class Feedback(unittest.TestCase):
    settings = stub.GitHub.settings
    call = test_preparer.Preparer.call

    @classmethod
    def setUpClass(cls):
        stub.GitHub.setUpClass()
        dispatcher.git(stub.REPO, "remote", "set-url", "origin", "https://github.com/made-up/repo")  # so that the `bd` of the tool finds the list

    def setUp(self):
        for profile in dispatcher.PROFILES:
            (dispatcher.RUNTIME / profile).mkdir(parents=True, exist_ok=True)
        self.settings()
        self.workers = test_preparer.FakeWorkers()
        self.loop = dispatcher.Dispatcher(self.workers)
        self.loop.waiting.take()
        self.addCleanup(self.loop.waiting.free)
        self.reds = []

    def card(self, *argv, **fields):
        made = bd("create", self.id().rsplit(".", 1)[-1], "-s", "in_review", "--silent", *(argv or ("-t", "epic")))
        clear = [word for key in ("job", "state", "worker", "auto", "feedback") for word in ("--unset-metadata", key)]
        self.addCleanup(bd, "update", made, "--status", "closed", "--force", *clear)
        fields = {"pr": 12, "watched": ago(600)} | fields
        bd("update", made, *(f"--set-metadata={key}={value}" for key, value in fields.items()))
        return made

    def look(self, *prs, poll=True):
        if prs:
            stub.PRS.write_text(json.dumps({pr["number"]: pr for pr in prs}))
        if poll:
            self.loop.poll_at = 0
        self.loop.round()

    def shown(self, card):
        return next(c for c in cards.board()["cards"] if c["id"] == card)

    def place(self, card):
        now = self.shown(card)
        return now["column"], now["red"], now["feedback"]

    def pieces(self, card):
        return {i["title"]: i for i in dispatcher.bd_json("repo", "list", "--all", "--parent", card, "--label", "feedback")}

    def study(self, card, **verdicts):
        """What the preparer does: a verdict for every piece without one, `fix` unless given by its first word."""
        for title, piece in self.pieces(card).items():
            if "verdict" not in dispatcher.meta(piece) and piece["status"] == "planned":
                verdict = verdicts.get(title.split()[0], "fix")
                done = self.call("card", card=card, action="verdict", id=piece["id"], verdict=verdict, text=f"plan, for {title}\nline two", why="else nothing")
                self.assertIn("ran", done)

    def end(self, card, line=None):
        worker = dispatcher.meta(show(card))["worker"]
        self.workers.jobs.pop(worker, None)
        self.loop.ended[worker] = line or f"done {card}"
        self.loop.round()

    # ------------------------------------------------ what starts a round

    def assert_starts(self, titles, pr, **fields):
        card = self.card(**fields)
        self.look(pr)
        self.assertEqual(sorted(self.pieces(card)), sorted(titles))
        self.assertEqual(self.place(card), ("planning", None, "feedback 1") if titles else ("in_review", self.shown(card)["red"], None))
        bd("update", card, "--status", "closed", "--force", "--unset-metadata", "job", "--unset-metadata", "feedback")

    def test_what_starts_a_round(self):
        self.settings(qa=stub.QA, people=["helper"])
        at = ago(15)
        self.assert_starts(["please rename"], pull_request(reviews=[review("CHANGES_REQUESTED", at=at, body="please rename")]))
        self.assert_starts(["one", "two"], pull_request(reviews=[review("COMMENTED", at=at, inside=["one", "two"])]))
        self.assert_starts(["Asked for changes, without a text"], pull_request(reviews=[review("CHANGES_REQUESTED", at=at)]))
        self.assert_starts([f"said {at}"], pull_request(comments=[(who("coworker"), at)]))
        self.assert_starts([f"said {at}"], pull_request(comments=[(who("helper", "Bot"), at)]))
        self.assert_starts(["QA failed: Tested - Fail"], pull_request(labels=[stub.QA["fail"]], labeled=at))
        self.assert_starts(["QA failed: Tested - Fail"], pull_request(state="MERGED", labels=[stub.QA["fail"]], labeled=at))
        self.assert_starts(["The check CI / test failed"], pull_request(checks=[check(at=at)]))
        status = {"__typename": "StatusContext", "id": "s", "context": "lint", "state": "ERROR", "createdAt": at, "targetUrl": None}
        self.assert_starts(["The check lint failed"], pull_request(checks=[status]))

    def test_what_starts_nothing(self):
        at = ago(15)
        self.assert_starts([], pull_request(comments=[(who(dispatcher.OWNER), at), (who("robot", "Bot"), at), (None, at)]))
        self.assert_starts([], pull_request(reviews=[review("COMMENTED", dispatcher.OWNER, at=at, inside=["mine"]), review("COMMENTED", "robot", "Bot", at=at, body="x")]))
        self.assert_starts([], pull_request(reviews=[review("APPROVED", at=at)]))
        self.assert_starts([], pull_request(labels=["other"], labeled=at))
        self.assert_starts([], pull_request(checks=[check(at=ago(30)), check(conclusion="SUCCESS", at=at)]))  # it ran again
        self.assert_starts([], pull_request(checks=[check(at=ago(30)), check(conclusion=None, started=at)]))
        self.assert_starts([], pull_request(state="CLOSED", comments=[(who("coworker"), at)]))

    def test_what_was_there_before_the_card_starts_nothing(self):
        card = self.card()
        bd("update", card, "--unset-metadata", "watched")
        old = (who("coworker"), ago(60))
        self.look(pull_request(comments=[old]))
        self.assertEqual(self.pieces(card), {})
        self.assertIn("watched", show(card)["metadata"])
        self.look(pull_request(comments=[old, (who("coworker"), ago(5))]))
        self.assertGreater(self.loop.clock, time.time() + 200)
        self.assertEqual(self.pieces(card), {})

    def test_what_came_before_the_first_review_counts_on_a_pull_request_of_the_workers(self):
        pr = pull_request(comments=[(who("coworker"), ago(60))], checks=[check(at=ago(20)), check("fixed", at=ago(50)), check("fixed", "SUCCESS", at=ago(40))])
        both = [f"said {pr['comments']['nodes'][0]['createdAt']}", "The check CI / test failed"]
        for fields, titles in (({"branch": "ours"}, both), ({"branch": "theirs", "adopted": 1}, [])):
            for watched in (None, ago(10)):  # the first look, and one after it
                with self.subTest(fields=fields, watched=watched):
                    card = self.card(base="main", **fields)
                    bd("update", card, *(["--unset-metadata", "watched"] if watched is None else [f"--set-metadata=watched={watched}"]))
                    self.look(pr)
                    self.assertEqual(sorted(self.pieces(card)), sorted(titles))
                    self.assertEqual(self.place(card)[::2], ("planning", "feedback 1") if titles else ("in_review", None))
                    if titles:
                        self.loop.round()
                        self.study(card, The="nothing", said="nothing")
                        self.end(card)
                        self.look(pr)
                        self.assertEqual((self.place(card)[0], len(self.pieces(card))), ("in_review", 2))  # only one round
                    bd("update", card, "--status", "closed", "--force")

    def test_changes_asked_before_the_card_are_the_users(self):
        card = self.card()
        self.look(pull_request(reviews=[review("CHANGES_REQUESTED", at=ago(700), body="old")]))
        self.assertEqual(self.place(card), ("in_review", "Changes asked on GitHub: plan the fixes", None))

    def test_two_reviews_within_ten_minutes_make_one_round(self):
        card = self.card()
        first, second = review("COMMENTED", at=ago(12), body="first"), review("CHANGES_REQUESTED", "other", at=ago(9), body="second")
        self.look(pull_request(reviews=[first, second]))
        self.assertEqual(self.place(card), ("in_review", None, None))
        self.assertEqual(self.shown(card)["review"], "changes asked")
        self.assertEqual(self.pieces(card), {})
        self.assertLess(self.loop.clock, time.time() + 90)  # it looks again when the ten minutes are over
        second["submittedAt"] = ago(11)
        self.look(pull_request(reviews=[first, second]))
        self.assertEqual(sorted(self.pieces(card)), ["first", "second"])
        self.loop.round()
        self.assertEqual(self.workers.started, [(card, "preparer")])

    # ------------------------------------------------ the pass

    def test_a_round(self):
        card = self.card(look=1, go="review", finish="review")
        pr = pull_request(reviews=[review("COMMENTED", at=ago(15), body="b, c\r\nmore", inside=["x" * 300, "looks good"])])
        self.look(pr)
        self.loop.round()
        self.assertEqual(self.workers.started, [(card, "preparer")])
        pieces = self.pieces(card)
        self.assertEqual(pieces["b, c"]["description"], "more\n\nhttps://review")
        long = pieces["x" * 199 + "…"]
        self.assertEqual(long["description"], f"{'x' * 300}\n\na.py:3\n\nhttps://line")
        self.assertEqual({(i["status"], i["metadata"]["from"]) for i in pieces.values()}, {("planned", "coworker")})
        self.assertEqual(len(json.loads(self.call("card", card=card, action="feedback")["text"])), 3)

        self.study(card, looks="nothing")
        self.look()
        self.assertEqual(self.place(card), ("planning", None, "feedback 1"))  # the preparer has not ended
        self.end(card)
        now = self.shown(card)
        self.assertEqual((now["column"], now["red"], now["tasks"]), ("planned", "Approve the plan for the feedback", []))
        self.assertEqual({(i["verdict"], i["from"]) for i in now["items"]}, {("fix", "coworker")})
        self.assertIn("plan, for b, c\nline two", [i["answer"] for i in now["items"]])
        self.assertEqual(len(now["items"]), 2)
        before = show(card)
        self.look()
        self.assertEqual((show(card), len(self.workers.started)), (before, 1))

    def test_a_long_first_line_in_any_language(self):
        for letter in ("ខ", "中", "😀", "aខ"):
            with self.subTest(letter):
                texts = [letter * 250 + end for end in ("\nreview", "\nline", "\ncomment")]
                pr = pull_request(reviews=[review("CHANGES_REQUESTED", at=ago(15), body=texts[0], inside=[texts[1]])], comments=[(who("coworker"), ago(14))])
                pr["comments"]["nodes"][0]["body"] = texts[2]
                card = self.card()
                self.look(pr)
                self.assertEqual(self.place(card), ("planning", None, "feedback 1"))
                pieces = dispatcher.bd_json("repo", "list", "--all", "--parent", card, "--label", "feedback")
                self.assertEqual(sorted(i["description"].split("\n\n")[0] for i in pieces), sorted(texts))
                for piece in pieces:
                    self.assertTrue(piece["title"].endswith("…"))
                    self.assertTrue(texts[0].startswith(piece["title"][:-1]))
                    self.assertGreater(len(piece["title"]), 100)
                    self.assertLessEqual(len(f"Agents are stuck: {piece['title']}".encode()), 500)
                bd("update", card, "--status", "closed", "--force", "--unset-metadata", "job", "--unset-metadata", "feedback")

    def test_the_next_round(self):
        card = self.card("-t", "epic", "-l", "feedback 1", seen=f"12 {ago(20)}")
        self.look(pull_request(reviews=[review("COMMENTED", at=ago(30), body="old"), review("COMMENTED", at=ago(15), body="new")]))
        self.assertEqual((self.place(card), list(self.pieces(card))), (("planning", None, "feedback 2"), ["new"]))

    def test_a_loose_task(self):
        card = self.card("-t", "task")
        self.look(pull_request(reviews=[review("COMMENTED", at=ago(15), body="new")]))
        self.assertEqual((self.place(card)[0], len(self.shown(card)["items"]), show(card)["issue_type"]), ("planning", 1, "epic"))

    def test_every_piece_needs_a_verdict(self):
        card = self.card()
        self.look(pull_request(reviews=[review("COMMENTED", at=ago(15), body="new")]))
        self.loop.round()
        bd("update", card, f"--set-metadata=since={int(time.time()) + 5}")
        self.end(card)
        self.assertEqual((self.place(card)[:2], self.workers.woken), (("planning", None), [card]))
        self.assertEqual(show(card)["metadata"]["nudged"], 1)

    def test_only_news_that_asks_for_nothing(self):
        card = self.card()
        self.look(pull_request(reviews=[review("APPROVED", at=ago(15), body="LGTM")]))
        self.loop.round()
        self.study(card, LGTM="nothing")
        self.end(card)
        self.assertEqual((self.place(card)[0], self.shown(card)["starts"]), ("in_review", 0))
        self.look()
        self.assertEqual((self.place(card)[0], self.shown(card)["review"]), ("in_review", "ready to merge"))

    def test_changes_asked_that_ask_for_nothing_never_turn_red(self):
        self.settings(qa=stub.QA)
        at = ago(15)
        asked = pull_request(reviews=[review("CHANGES_REQUESTED", at=at, body="LGTM")])
        failed = pull_request(state="MERGED", labels=[stub.QA["fail"]], labeled=at)
        for pr, waits in ((asked, "coworker review"), (failed, "QA")):
            with self.subTest(waits):
                card = self.card()
                self.look(pr)
                self.loop.round()
                self.study(card, LGTM="nothing", QA="nothing")
                self.end(card)
                self.assertEqual((*self.place(card)[:2], self.shown(card)["review"]), ("in_review", None, waits))
                self.loop.poll_at = time.time() + 300
                self.look(poll=False)
                self.assertEqual((*self.place(card)[:2], self.shown(card)["review"]), ("in_review", None, waits))
                self.look()
                self.assertEqual((*self.place(card)[:2], self.shown(card)["review"]), ("in_review", None, waits))
                bd("update", card, "--status", "closed", "--force")

    def test_a_crash_while_it_is_taken_up(self):
        card = self.card()
        update = self.loop.update

        def killed(issue, *args, **fields):
            if "--status" in args:
                raise dispatcher.CommandError("killed")
            update(issue, *args, **fields)

        self.loop.update = killed
        self.look(pull_request(reviews=[review("COMMENTED", at=ago(15), body="new", inside=["one"])]))
        self.assertEqual((self.place(card)[0], len(self.pieces(card))), ("in_review", 2))
        self.loop.update = update
        self.look()
        self.assertEqual((self.place(card)[0], len(self.pieces(card))), ("planning", 2))

    def test_stuck_preparers_ask_the_user(self):
        card = self.card()
        self.look(pull_request(reviews=[review("COMMENTED", at=ago(15), body="new")]))
        self.loop.round()
        self.end(card, f"failed {card}")
        self.end(card, f"failed {card}")
        self.assertEqual(self.place(card)[:2], ("planning", "Agents are stuck: test_stuck_preparers_ask_the_user"))

    def test_stuck_preparers_of_a_card_with_a_long_title(self):
        card = self.card()
        bd("update", card, "--title", "ខ" * 166)
        self.look(pull_request(reviews=[review("COMMENTED", at=ago(15), body="new")]))
        self.loop.round()
        self.end(card, f"failed {card}")
        self.end(card, f"failed {card}")
        self.assertEqual(self.place(card)[:2], ("planning", f"Agents are stuck: {'ខ' * 159}…"))

    # ------------------------------------------------ later comments

    def test_later_comments_join(self):
        card = self.card()
        first, second, third = (review("COMMENTED", at=ago(15 - n), body=f"c{n}") for n in range(3))
        self.look(pull_request(reviews=[first]))
        self.loop.round()
        self.study(card)
        self.look(pull_request(reviews=[first, second]))  # while the preparer runs
        self.assertEqual(sorted(self.pieces(card)), ["c0", "c1"])
        bd("update", card, "--set-metadata=since=1")
        self.end(card)
        self.assertEqual((self.place(card)[:2], self.workers.woken), (("planning", None), [card]))
        self.assertNotIn("nudged", show(card)["metadata"])
        self.study(card)

        fresh = review("COMMENTED", at=ago(1), body="c3")
        stub.PRS.write_text(json.dumps({12: pull_request(reviews=[first, second, fresh])}))
        self.end(card)  # done, but somebody is still writing
        self.assertEqual(self.place(card)[:2], ("planning", None))
        self.look(pull_request(reviews=[first, second]))
        self.assertEqual(self.place(card)[0], "planned")

        self.look(pull_request(reviews=[first, second, third]))  # he has not approved yet
        self.assertEqual(self.place(card), ("planning", None, "feedback 1"))
        self.loop.round()
        self.study(card)
        self.end(card)
        self.assertEqual(self.place(card), ("planned", "Approve the plan for the feedback", "feedback 1"))
        self.assertEqual(len(self.pieces(card)), 3)

    def test_nothing_joins_after_the_approval_or_with_a_planner(self):
        for act in (lambda card: dispatcher.move(card, "open", []), lambda card: dispatcher.plan(card, "-", False)):
            card = self.card()
            first = review("COMMENTED", at=ago(15), body="c0")
            self.look(pull_request(reviews=[first]))
            self.loop.round()
            self.study(card)
            self.end(card)
            act(card)
            self.assertFalse(dispatcher.in_round(show(card)))
            self.loop.followed = []
            self.loop.read("repo", dispatcher.lists()["repo"])
            self.assertNotIn(card, [c["id"] for c in self.loop.followed])
            bd("update", card, "--status", "closed", "--force")

    def test_his_own_plan_after_a_round_is_not_one_for_feedback(self):
        card = self.card()
        self.look(pull_request(reviews=[review("COMMENTED", at=ago(15), body="c0")]))
        self.loop.round()
        self.study(card)
        self.end(card)
        self.assertEqual(self.place(card), ("planned", "Approve the plan for the feedback", "feedback 1"))
        dispatcher.move(card, "open", [])
        bd("update", card, "--status", "in_review")
        dispatcher.plan(card, "-", False)
        bd("create", "his own", "--parent", card, "-s", "planned", "--silent")
        bd("update", card, "--status", "planned")
        self.assertEqual(self.place(card), ("planned", cards.NOT_TOLD["planned"], "feedback 1"))  # red without a message

    def test_a_planner_has_the_card_alone(self):
        def ends(card):  # its end is read in the same round as the planner's move
            worker = show(card)["metadata"]["worker"]
            self.workers.jobs.pop(worker, None)
            self.loop.ended[worker] = f"failed {card}"

        def pauses(card):
            self.loop.pause(show(card) | {"list": "repo"})

        for name, studied, before in (
            ("not started", False, None), ("running", True, None), ("failed", True, ends), ("paused", True, pauses),
        ):
            with self.subTest(name):
                self.workers.jobs.clear()
                card = self.card()
                with patch.object(self.loop, "fill"):
                    self.look(pull_request(reviews=[review("COMMENTED", at=ago(15), body="c0")]))
                if studied:
                    self.loop.round()
                started = [(card, "preparer")] if studied else []
                self.assertEqual([s for s in self.workers.started if s[0] == card], started)
                if before:
                    before(card)
                dispatcher.plan(card, "-", False)
                self.loop.round()
                self.loop.round()
                now = show(card)
                self.assertEqual(now["status"], "planning")
                self.assertFalse({"job", "feedback", *dispatcher.OF_WORKER} & now["metadata"].keys())
                self.assertEqual(([s for s in self.workers.started if s[0] == card], self.workers.jobs), (started, {}))
                self.assertEqual(self.workers.woken, [])
                bd("update", card, "--status", "planned")
                self.loop.round()
                bd("update", card, "--status", "planning")
                self.loop.round()
                self.assertEqual(self.workers.jobs, {})
                bd("update", card, "--status", "planned")
                dispatcher.go(card, None, yes=True)
                self.loop.round()
                self.assertNotIn("job", show(card)["metadata"])
                self.assertEqual([s for s in self.workers.started if s == (card, "preparer")], started)
                bd("update", card, "--status", "closed", "--force")

    def test_a_planner_who_comes_while_the_round_starts_agents(self):
        card = self.card()
        fill = self.loop.fill

        def late(starts):
            dispatcher.plan(card, "-", False)
            fill(starts)

        with patch.object(self.loop, "fill"):
            self.look(pull_request(reviews=[review("COMMENTED", at=ago(15), body="c0")]))
        with patch.object(self.loop, "fill", late):
            self.loop.round()
        self.assertEqual(self.workers.started, [])
        self.assertNotIn("worker", show(card)["metadata"])

    def test_changes_on_an_adopted_card_have_their_own_mark(self):
        card = self.card(adopted=1, branch="theirs", base="main")
        self.look(pull_request(reviews=[review("COMMENTED", at=ago(15), body="c0")]))
        self.loop.round()
        self.study(card)
        self.end(card)
        self.assertNotIn("round", show(card)["metadata"])
        dispatcher.go(card, None, yes=True)
        now = show(card)["metadata"]
        self.assertEqual((now["round"], "feedback" in now), ("new", False))
        bd("update", card, "--status", "planned")
        dispatcher.plan(card, "-", False)
        self.assertEqual(show(card)["metadata"]["round"], "new")
        bd("update", card, "--set-metadata", "job=prepare")
        self.workers.jobs.clear()
        with patch.object(self.loop, "folder_of_pull_request") as prepared:
            self.loop.round()
        self.assertEqual((len(self.workers.jobs), prepared.called), (1, False))

    # ------------------------------------------------ his answers, and auto approve

    def round_with_question(self, **fields):
        card = self.card(**fields)
        self.look(pull_request(reviews=[review("COMMENTED", at=ago(15), body="why so", inside=["rename"])]))
        self.loop.round()
        self.study(card, why="question")
        self.end(card)
        return card, self.pieces(card)["why so"]["id"]

    def test_a_question_waits_in_planned(self):
        card, question = self.round_with_question()
        self.assertEqual(self.place(card)[:2], ("planned", "Approve the plan for the feedback"))
        dispatcher.answer(question, ["because"])
        found = show(question)
        self.assertEqual((found["status"], found["metadata"]["answer"], found["metadata"]["answered"]), ("planned", "because", 1))
        self.assertIn("answered", self.call("card", card=card, action="verdict", id=question, verdict="fix", text="x")["failed"])
        dispatcher.answer(question, ["--skip"])
        self.assertTrue(next(i for i in self.shown(card)["items"] if i["id"] == question)["skip"])

    def answered_too_early(self, **verdicts):
        """He answers and skips while the preparer runs, before it wrote a verdict."""
        card = self.card()
        self.look(pull_request(reviews=[review("COMMENTED", at=ago(15), body="b0", inside=["mine", "left"])]))
        self.loop.round()
        ids = {title: piece["id"] for title, piece in self.pieces(card).items()}
        dispatcher.answer(ids["mine"], ["my words"])
        dispatcher.answer(ids["left"], ["--skip"])
        self.assertEqual(self.place(card)[:2], ("planning", None))
        self.study(card, **verdicts)
        self.end(card)
        self.assertEqual((self.place(card)[:2], self.workers.woken), (("planned", "Approve the plan for the feedback"), []))
        items = {i["id"]: i for i in self.shown(card)["items"]}
        self.assertEqual((items[ids["mine"]]["answer"], items[ids["mine"]]["skip"]), ("my words", False))
        self.assertTrue(items[ids["left"]]["skip"])
        return card, ids

    def test_an_answer_before_the_verdict_is_the_plan(self):
        card, ids = self.answered_too_early()
        dispatcher.answer(ids["left"], ["do it after all"])
        dispatcher.go(card, None, yes=True)
        self.assertEqual({title: piece["status"] for title, piece in self.pieces(card).items()}, dict.fromkeys(("b0", "mine", "left"), "open"))

    def test_an_answer_before_the_verdict_is_the_reply(self):
        card, ids = self.answered_too_early(mine="disagree")
        dispatcher.go(card, None, yes=True)
        self.assertEqual({title: piece["status"] for title, piece in self.pieces(card).items()}, {"b0": "open", "mine": "closed", "left": "closed"})
        self.assertEqual(show(ids["mine"])["metadata"]["reply"], "my words")
        self.assertNotIn("reply", show(ids["left"])["metadata"])

    def test_an_early_answer_is_not_taken_off_the_list(self):
        card = self.card()
        self.look(pull_request(reviews=[review("COMMENTED", at=ago(15), body="b0")]))
        self.loop.round()
        piece = self.pieces(card)["b0"]["id"]
        dispatcher.answer(piece, ["my words"])
        for verdict in ("nothing", "question"):
            self.assertIn("failed", self.call("card", card=card, action="verdict", id=piece, verdict=verdict, text="x", why="y"))
        self.assertEqual((show(piece)["status"], show(piece)["metadata"]["answer"]), ("planned", "my words"))

    def test_auto_waits_for_the_answer_in_planning(self):
        card, question = self.round_with_question(auto="approve")
        self.assertEqual(self.place(card)[:2], ("planning", "why so"))
        self.look()
        self.assertEqual(self.place(card)[:2], ("planning", "why so"))
        dispatcher.answer(question, ["because"])
        self.assertEqual(self.place(card)[:2], ("planning", None))
        self.look()
        self.assertEqual(self.place(card)[:2], ("planned", None))
        self.loop.read("repo", dispatcher.lists()["repo"])
        self.assertIn("go", show(card)["metadata"])
        self.assertNotIn("feedback", show(card)["metadata"])

    def test_a_card_that_comes_back_is_studied_to_the_end(self):
        def move(card):
            dispatcher.move(card, "planning", [])

        for back, studied, fields in (
            (dispatcher.undo, False, {}), (move, False, {}), (dispatcher.undo, True, {}), (dispatcher.undo, False, {"auto": "approve"}),
        ):
            with self.subTest(back=back.__name__, studied=studied, **fields):
                self.workers.jobs.clear()
                card = self.card(**fields)
                self.look(pull_request(reviews=[review("COMMENTED", at=ago(15), body="c0", inside=["c1"])]))
                self.loop.round()
                if studied:
                    self.study(card)
                dispatcher.move(card, "dropped", [])
                self.look()
                self.assertEqual((self.place(card)[0], self.workers.jobs), ("dropped", {}))
                back(card)
                if not studied:
                    for _ in range(2):
                        self.look()
                        self.assertEqual(self.place(card)[:2], ("planning", None))
                        self.assertNotIn("go", show(card)["metadata"])
                    self.study(card)
                    self.end(card)
                self.look()
                if fields:
                    self.loop.read("repo", dispatcher.lists()["repo"])
                    self.assertIn("go", show(card)["metadata"])
                else:
                    self.assertEqual(self.place(card)[:2], ("planned", "Approve the plan for the feedback"))
                self.assertEqual(self.workers.started.count((card, "preparer")), 1 if studied else 2)
                bd("update", card, "--status", "closed", "--force")

    # ------------------------------------------------ the preparer's tool

    def test_a_verdict_only_on_its_own_feedback(self):
        card, other = self.card(), self.card()
        task = bd("create", "task", "--parent", card, "-s", "planned", "--silent")
        foreign = bd("create", "foreign", "--parent", other, "-s", "planned", "-l", "feedback", "--silent")
        for key in (card, task, foreign, "--help"):
            self.assertIn("failed", self.call("card", card=card, action="verdict", id=key, verdict="fix", text="x"), key)
        self.assertNotIn("verdict", dispatcher.meta(show(foreign)))


if __name__ == "__main__":
    unittest.main()
