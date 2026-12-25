"""`dispatch ship` and the deploy after a merge: python3 -m unittest discover -s modules/base/dispatcher/tests -p 'test_ship.py'"""

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
if "THROWAWAY" not in os.environ:
    throwaway = str(HERE.parents[1] / "beads/throwaway.sh")
    os.execv(throwaway, [throwaway, sys.executable, *sys.orig_argv[1:]])
os.environ["DISPATCHER_PROFILE"] = "default"
os.environ["DISPATCHER_MIN_FREE_MB"] = "0"
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True
import dispatcher  # noqa: E402

THROWAWAY = Path(os.environ["THROWAWAY"])
CALLS = THROWAWAY / "calls.log"
REPO = Path(os.environ["HOME"]) / "repo"
LIST = Path(os.environ["XDG_DATA_HOME"]) / "beads/lists/repo"
DEPLOY = HERE.parents[3] / "scripts/deploy.sh"
# The desktop is up when the file `up` exists, a machine is off when `off-NAME` exists, and `deploy-NAME` holds the exit
# status and the last line of its deploy-main.
STUBS = {
    "gh": """
echo "gh $*" >>"$CALLS"
if [[ "$1 $2" == "pr list" ]]; then
  cat "$THROWAWAY/prs.json"
elif [[ "$1 $2" == "pr close" || "$1 $2" == "pr reopen" ]]; then
  if [[ -e $THROWAWAY/no-$2 ]]; then echo "Could not open the pull request" >&2; exit 1; fi
  state=OPEN
  if [[ $2 == close ]]; then state=CLOSED; fi
  prs=$(jq --argjson n "$3" --arg state "$state" 'map(if .number == $n then .state = $state else . end)' "$THROWAWAY/prs.json")
  echo "$prs" >"$THROWAWAY/prs.json"
fi""",
    "hostname": "echo server",
    "run-test": """
echo "check-$*" >>"$CALLS"
[[ $1 != broken ]]""",
    "deploy-main": """
host=${1:-server}
echo "deploy-main $host" >>"$CALLS"
[[ -e $THROWAWAY/deploy-$host ]] || exit 0
read -r code line <"$THROWAWAY/deploy-$host"
echo "$line" >&2
exit "$code" """,
    "ssh": """
while [[ $1 == -* ]]; do
  if [[ $1 == -o ]]; then shift; fi
  shift
done
[[ ! -e $THROWAWAY/off-$1 ]] || exit 255
case $2 in
  true) ;;
  deploy-main) exec deploy-main "$1" ;;
  *) exit 99 ;;
esac""",
    "tailscale": """
echo "desktop: $4" >>"$CALLS"
[[ -e $THROWAWAY/up ]] || exit 1
case $4 in
  "read -r up"*) date +%s ;;
  *is-active*) echo inactive ;;
esac""",
    "wake-desktop": """
echo wake-desktop >>"$CALLS"
touch "$THROWAWAY/up" """,
    # runs what the unit dispatch-deploy@ runs
    "systemctl": f"""
case "$*" in
  "--user start dispatch-deploy@"*)
    echo start >>"$CALLS"
    id=${{3#dispatch-deploy@}}
    files=$DISPATCHER_STATE/deploy/${{id%.service}}
    . "$files.env"
    bash {DEPLOY} --report "$files.report" $HOSTS ;;
  "--user show "*) echo inactive ;;
  *) exit 99 ;;
esac""",
}


class FakeWorkers:
    jobs = {}

    def own_job(self, worker):
        return False


def bd(*argv):
    return dispatcher.bd("repo", *argv).strip()


def show(issue):
    return dispatcher.bd_json("repo", "show", issue)[0]


class Ship(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["CALLS"] = str(CALLS)
        for name, text in STUBS.items():
            path = THROWAWAY / "bin" / name
            path.write_text(f"#!{shutil.which('bash')}\n{text.strip()}\n")
            path.chmod(0o755)
            assert shutil.which(name) == str(path), f"the real {name} would run"
        remote = THROWAWAY / "remote.git"
        dispatcher.sh("git", "init", "-q", "--bare", "-b", "main", str(remote))
        dispatcher.sh("git", "init", "-q", "-b", "main", str(REPO))
        dispatcher.git(REPO, "commit", "-q", "--allow-empty", "-m", "start")
        dispatcher.sh("bd", "create", "first", "-s", "todo", "--silent", cwd=REPO)
        dispatcher.git(REPO, "remote", "add", "origin", str(remote))
        dispatcher.git(REPO, "push", "-q", "-u", "origin", "main")
        dispatcher.git(REPO, "remote", "set-head", "origin", "main")

    def setUp(self):
        for profile in dispatcher.PROFILES:
            (dispatcher.RUNTIME / profile).mkdir(parents=True, exist_ok=True)
        self.loop = dispatcher.Dispatcher(FakeWorkers())
        self.loop.waiting.take()
        self.addCleanup(self.loop.waiting.free)
        for path in (THROWAWAY / "up", THROWAWAY / "no-reopen", *THROWAWAY.glob("off-*"), *THROWAWAY.glob("deploy-*")):
            path.unlink(missing_ok=True)
        CALLS.write_text("")
        (THROWAWAY / "telegram-send.log").write_text("")
        self.pull_requests((12, "OPEN", ""))
        self.project()
        self.epic = self.reviewable()

    def project(self, source=dispatcher.DEPLOY_REPO, ending="merge"):
        (LIST / "source").write_text(f"{source}\n")
        (LIST / "settings.json").write_text(json.dumps({"ending": ending}))

    def pull_requests(self, *found):
        (THROWAWAY / "prs.json").write_text(json.dumps([
            {"number": number, "state": state, "isDraft": True, "author": {"login": dispatcher.OWNER}, "headRefOid": head, "baseRefName": "main"} for number, state, head in found
        ]))

    def merged_on_github(self, updated=False, how="squash"):
        """Somebody merges #12 there. `updated`: after a commit on the branch that this machine does not have."""
        folder = show(self.epic)["metadata"]["worktree"]
        branch = show(self.epic)["metadata"]["branch"]
        dispatcher.git(folder, "push", "-q", "origin", branch)
        clone = THROWAWAY / f"clone-{self.epic}"
        dispatcher.sh("git", "clone", "-q", str(THROWAWAY / "remote.git"), str(clone))
        self.addCleanup(shutil.rmtree, clone)
        dispatcher.git(clone, "switch", "-q", branch)
        if updated:
            dispatcher.git(clone, "commit", "-q", "--allow-empty", "-m", "updated on GitHub")
        head = dispatcher.git(clone, "rev-parse", "HEAD")
        dispatcher.git(clone, "push", "-q", "origin", f":{branch}")
        self.merge_there(clone, head, how)
        dispatcher.git(REPO, "fetch", "-q", "origin", "main")
        return head

    def merge_there(self, clone, head, how="squash"):
        dispatcher.git(clone, "switch", "-q", "main")
        if how == "squash":
            dispatcher.git(clone, "merge", "-q", "--squash", head)
            dispatcher.git(clone, "commit", "-q", "-m", "squashed")
        elif how == "rebase":
            dispatcher.git(clone, "commit", "-q", "--allow-empty", "-m", "other work")
            dispatcher.git(clone, "cherry-pick", "--allow-empty", f"main..{head}")
        else:
            dispatcher.git(clone, "merge", "-q", "--no-ff", "--no-edit", head)
        dispatcher.git(clone, "push", "-q", "--force", "origin", "main", f"{head}:refs/pull/12/head")
        self.pull_requests((12, "MERGED", head))

    def clone_with_other_work(self):
        """The repo of somebody else, with the branch pushed and a commit on main that this machine does not have."""
        folder, branch = (show(self.epic)["metadata"][key] for key in ("worktree", "branch"))
        dispatcher.git(folder, "push", "-q", "origin", branch)
        clone = THROWAWAY / f"clone-{self.epic}"
        dispatcher.sh("git", "clone", "-q", str(THROWAWAY / "remote.git"), str(clone))
        self.addCleanup(shutil.rmtree, clone)
        self.write_and_commit(clone, f"{self.epic}-other.txt", "other work")
        dispatcher.git(clone, "push", "-q", "origin", "main")
        return clone, branch

    def rebased_and_merged(self, how):
        """`Update with rebase` on GitHub, then the merge."""
        clone, branch = self.clone_with_other_work()
        dispatcher.git(clone, "switch", "-q", branch)
        dispatcher.git(clone, "rebase", "-q", "main")
        dispatcher.git(clone, "push", "-q", "--force", "origin", branch)
        self.merge_there(clone, dispatcher.git(clone, "rev-parse", "HEAD"), how)

    def merged_during_the_checks(self, finish, how):
        self.set_check("true")
        clone, _ = self.clone_with_other_work()
        old = self.head()
        self.pull_requests((12, "OPEN", old))
        self.release(finish)
        real = dispatcher.sh

        def sh(*argv, **options):
            if argv[:2] == ("bash", "-c"):
                self.merge_there(clone, old, how)
            if argv[:3] == ("gh", "pr", "ready"):
                raise dispatcher.CommandError("the pull request is merged")
            return real(*argv, **options)

        with patch.object(dispatcher, "sh", sh):
            self.look()
            self.assertEqual(show(self.epic)["status"], "open")
            self.assertNotEqual(self.head(), old)
            tries, _ = self.loop.failed[self.epic]
            self.loop.failed[self.epic] = (tries, 0)
            self.look()

    def release(self, finish):
        bd("update", self.epic, "-s", "open", "--set-metadata", f"go={finish}", "--set-metadata", "reviewed=" + self.head())

    def assert_closed_without_new_work(self):
        issue = show(self.epic)
        self.assertEqual((issue["status"], issue["metadata"].get("merged"), issue["metadata"].get("fixes")), ("closed", 1, None))
        self.assertEqual(self.new_pull_request_task(), [])
        self.assertEqual(self.calls("gh pr merge"), [])

    def change(self, finish):
        """The user plans a change on the card, and it is built and reviewed."""
        self.dispatch("plan", self.epic, "-")
        task = bd("create", "change", "--parent", self.epic, "-s", "planned", "--silent")
        bd("update", self.epic, "-s", "planned")
        self.assertIn("released", self.dispatch("go", self.epic, finish))
        self.commit("change")
        bd("update", task, "-s", "closed")
        bd("update", self.epic, "--set-metadata", "reviewed=" + self.head())

    def commit(self, name):
        self.write_and_commit(show(self.epic)["metadata"]["worktree"], f"{self.epic}-{name}.txt", name)

    def write_and_commit(self, folder, name, text):
        (Path(folder) / name).write_text(text)
        dispatcher.git(folder, "add", ".")
        dispatcher.git(folder, "commit", "-q", "-m", text)

    def new_pull_request_task(self):
        return [i for i in dispatcher.bd_json("repo", "list", "--parent", self.epic, "--all", "--limit", "0") if i["title"] == "Open a draft PR for the new commits"]

    def assert_waits_for_a_new_pull_request(self):
        issue = show(self.epic)
        self.assertEqual((issue["status"], issue["metadata"].get("merged")), ("open", None))
        self.assertTrue(Path(issue["metadata"]["worktree"]).is_dir())
        [task] = self.new_pull_request_task()
        self.assertEqual(task["status"], "open")
        self.assertIn("#12", task["description"])
        self.assertEqual(self.calls("start"), [])
        return task["id"]

    def reviewable(self):
        """A finished feature in review, with a commit on its branch."""
        epic = bd("create", self.id().rsplit(".", 1)[-1], "-t", "epic", "-s", "planned", "--silent")
        self.addCleanup(bd, "update", epic, "-s", "closed", "--force")
        bd("create", "task", "--parent", epic, "-s", "closed", "--silent")
        issue = show(epic) | {"list": "repo", "repo": dispatcher.lists()["repo"]}
        folder = Path(self.loop.folder(issue))
        (folder / f"{epic}.txt").write_text("work")
        dispatcher.git(folder, "add", ".")
        dispatcher.git(folder, "commit", "-q", "-m", "work")
        bd("update", epic, "-s", "in_review", "--set-metadata", "go=review", "--set-metadata", "pr=12")
        return epic

    def dispatch(self, *argv):
        done = subprocess.run([sys.executable, HERE.parent / "dispatcher.py", *argv], stdin=subprocess.DEVNULL, text=True, capture_output=True)
        return done.stdout + done.stderr

    def ship(self, *hosts):
        text = self.dispatch("ship", self.epic, *hosts, "--yes")
        self.assertIn("is being merged, then main is deployed to", text)
        self.look()

    def look(self):
        self.loop.round()
        self.loop.finisher.submit(lambda: None).result()

    def calls(self, *words):
        return [line for line in CALLS.read_text().splitlines() if line.startswith(words or "")]

    def comments(self):
        return [c["text"].strip() for c in dispatcher.bd_json("repo", "comments", self.epic)]

    def cards_for_the_user(self):
        found = [i for i in dispatcher.bd_json("repo", "list", "--all", "--limit", "0") if i["status"] == "mine"]
        for issue in found:
            self.addCleanup(bd, "update", issue["id"], "-s", "closed", "--force")
        return found

    def assert_untouched(self):
        self.assertEqual(show(self.epic)["status"], "in_review")
        self.look()
        self.assertEqual(self.calls("gh pr merge", "deploy-main", "start", "wake-desktop"), [])

    # ------------------------------------------------ the machines

    def test_one_host(self):
        self.ship("server")
        self.assertEqual(show(self.epic)["status"], "closed")
        order = [line.split(" --")[0].split(" feat")[0] for line in self.calls("gh pr merge", "start", "deploy-main")]
        self.assertTrue(order[0].startswith("gh pr merge"), order)
        self.assertEqual(order[1:], ["start", "deploy-main server"])
        self.assertEqual(self.calls("wake-desktop", "desktop"), [])
        self.assertEqual(self.comments(), ["Deploy of main:\n- server: done"])
        self.assertEqual(self.cards_for_the_user(), [])

    def test_two_hosts(self):
        self.ship("server", "laptop")
        self.assertEqual(self.calls("deploy-main"), ["deploy-main server", "deploy-main laptop"])
        self.assertEqual(self.calls("wake-desktop", "desktop"), [])
        self.assertEqual(self.comments(), ["Deploy of main:\n- server: done\n- laptop: done"])

    def test_all_wakes_the_desktop_first_and_powers_it_off(self):
        self.ship("all")
        self.assertEqual(self.calls("deploy-main", "wake-desktop"), ["wake-desktop", "deploy-main desktop", "deploy-main server", "deploy-main laptop"])
        self.assertEqual(self.calls()[-1], "desktop: systemctl poweroff")
        self.assertEqual(show(self.epic)["status"], "closed")

    def test_a_desktop_that_was_on_stays_on(self):
        (THROWAWAY / "up").touch()
        self.ship("desktop")
        self.assertEqual(self.calls("deploy-main", "wake-desktop"), ["deploy-main desktop"])
        self.assertNotIn("desktop: systemctl poweroff", self.calls())

    def test_a_deploy_without_names_leaves_the_desktop_alone(self):
        bd("update", self.epic, "-s", "open", "--set-metadata", "go=deploy", "--set-metadata", "reviewed=" + self.head())
        self.look()
        self.assertEqual(self.calls("deploy-main"), ["deploy-main server", "deploy-main laptop"])
        self.assertEqual(self.calls("wake-desktop", "desktop"), [])

    def head(self):
        return dispatcher.git(show(self.epic)["metadata"]["worktree"], "rev-parse", "HEAD")

    # ------------------------------------------------ brought back from Dropped

    def drop_and_bring_back(self):
        """What `dispatch cards` asks then."""
        self.dispatch("move", self.epic, "dropped")
        bd("update", self.epic, "--set-metadata", "close_pr_at=1")
        self.look()
        self.dispatch("move", self.epic, "in_review")
        self.look()
        self.assertEqual(show(self.epic)["status"], "in_review")
        self.assertEqual(self.calls("gh pr reopen"), [])
        return dispatcher.find_card(self.epic).card["go"]

    def closed_by_the_drop(self):
        question = self.drop_and_bring_back()
        self.assertEqual(self.calls("gh pr close"), [f"gh pr close 12 -R {(LIST / 'source').read_text().strip()}"])
        return question

    def assert_says_closed(self, text, number=12):
        self.assertIn(f"#{number}, is closed", text)
        self.assertIn(f"dispatch plan {self.epic}", text)
        self.assertNotIn(f"close {self.epic}", text)
        self.assertNotIn("Traceback", text)
        self.assertEqual(show(self.epic)["status"], "in_review")
        self.assertEqual(self.calls("gh pr merge", "gh pr ready", "start"), [])

    def test_go_opens_what_the_drop_closed_and_merges_it(self):
        question = self.closed_by_the_drop()
        self.assertEqual(question, "Merge #12 into main and close the card?")
        self.dispatch("go", self.epic)
        self.assertEqual(self.calls("gh pr reopen"), [])
        self.assertIn("is being merged", self.dispatch("go", self.epic, "--yes", question))
        self.look()
        self.assertEqual(self.calls("gh pr reopen"), [f"gh pr reopen 12 -R {dispatcher.DEPLOY_REPO}"])
        self.assertEqual(len(self.calls("gh pr merge")), 1)
        issue = show(self.epic)
        self.assertEqual((issue["status"], issue["metadata"].get("closed_pr")), ("closed", None))

    def test_ship_opens_what_the_drop_closed_and_deploys_it(self):
        self.closed_by_the_drop()
        self.ship("server")
        self.assertEqual((len(self.calls("gh pr reopen")), len(self.calls("gh pr merge"))), (1, 1))
        self.assertEqual(self.calls("deploy-main"), ["deploy-main server"])
        self.assertEqual(show(self.epic)["status"], "closed")

    def test_go_without_merge_opens_it_and_takes_it_out_of_draft(self):
        self.project(ending="ready")
        self.dispatch("go", self.epic, "--yes", self.closed_by_the_drop())
        self.look()
        self.assertEqual([line.split()[2] for line in self.calls("gh pr reopen", "gh pr ready", "gh pr merge")], ["reopen", "ready"])
        self.assertEqual(json.loads((THROWAWAY / "prs.json").read_text())[0]["state"], "OPEN")
        self.assertEqual(show(self.epic)["status"], "in_review")

    def test_nothing_is_merged_when_github_does_not_open_it(self):
        question = self.closed_by_the_drop()
        (THROWAWAY / "no-reopen").touch()
        for argv in (("go", self.epic, "--yes", question), ("ship", self.epic, "server", "--yes")):
            with self.subTest(argv[0]):
                text = self.dispatch(*argv)
                self.assertIn("Could not open the pull request", text)
                self.assert_says_closed(text)
        (THROWAWAY / "no-reopen").unlink()
        self.assertIn("is being merged", self.dispatch("go", self.epic, "--yes", question))

    def test_a_pull_request_closed_by_hand_stays_closed(self):
        self.pull_requests((12, "CLOSED", ""))
        self.assert_says_closed(self.dispatch("go", self.epic, "--yes"))
        self.drop_and_bring_back()
        self.assertEqual(self.calls("gh pr close"), [])
        self.assert_says_closed(self.dispatch("go", self.epic, "--yes"))
        self.assertEqual(self.calls("gh pr reopen"), [])

    def test_one_of_somebody_else_is_never_opened(self):
        self.closed_by_the_drop()
        found = json.loads((THROWAWAY / "prs.json").read_text())
        found[0]["author"]["login"] = "coworker"
        (THROWAWAY / "prs.json").write_text(json.dumps(found))
        self.assert_says_closed(self.dispatch("go", self.epic, "--yes"))
        self.assertEqual(self.calls("gh pr reopen"), [])

    def test_the_closed_one_counts_and_not_an_older_merged_one(self):
        bd("update", self.epic, "--set-metadata", "pr=13")
        self.pull_requests((13, "CLOSED", ""), (12, "MERGED", ""))
        for ending in ("merge", "ready"):
            with self.subTest(ending):
                self.project(ending=ending)
                self.assert_says_closed(self.dispatch("go", self.epic, "--yes"), 13)
        self.project()
        self.pull_requests((13, "OPEN", ""), (12, "MERGED", ""))
        self.assertEqual(self.drop_and_bring_back(), "Merge #13 into main and close the card?")
        self.dispatch("go", self.epic, "--yes")
        self.look()
        self.assertEqual((len(self.calls("gh pr reopen 13")), len(self.calls("gh pr merge"))), (1, 1))

    def test_a_drop_undone_in_time_closes_and_opens_nothing(self):
        self.dispatch("move", self.epic, "dropped")
        self.look()
        self.dispatch("undo", self.epic)
        self.look()
        self.dispatch("go", self.epic, "--yes")
        self.look()
        self.assertEqual(self.calls("gh pr close", "gh pr reopen"), [])
        self.assertEqual(len(self.calls("gh pr merge")), 1)

    # ------------------------------------------------ refused

    def test_an_unknown_host_merges_nothing(self):
        for hosts in (["toaster"], ["server", "toaster"], ["all", "server"], []):
            with self.subTest(hosts):
                self.assertIn("names of machines", self.dispatch("ship", self.epic, *hosts, "--yes"))
        self.assert_untouched()

    def test_other_projects_are_refused(self):
        self.project(source=f"{dispatcher.OWNER}/repo")
        self.assertIn("only chea-vuthearith/dotfiles can be deployed", self.dispatch("ship", self.epic, "server", "--yes"))
        self.project(ending="ready")
        self.assertIn("without a merge", self.dispatch("ship", self.epic, "server", "--yes"))
        self.assert_untouched()

    def test_it_asks_first_and_only_in_review(self):
        text = self.dispatch("ship", self.epic, "server", "desktop")
        self.assertIn("deploy it to server, desktop and close the card? The desktop is woken", text)
        self.assertNotIn("woken", self.dispatch("ship", self.epic, "server"))
        self.assert_untouched()
        bd("update", self.epic, "-s", "deferred")
        self.assertIn("is in Deferred", self.dispatch("ship", self.epic, "server", "--yes"))

    # ------------------------------------------------ results

    def test_a_laptop_that_is_off_does_not_stop_the_server(self):
        (THROWAWAY / "off-laptop").touch()
        self.ship("laptop", "server")
        self.assertEqual(self.calls("deploy-main"), ["deploy-main server"])
        self.assertEqual(show(self.epic)["status"], "closed")
        self.assertIn("- laptop: unreachable", self.comments()[0])
        self.assertIn("- server: done", self.comments()[0])
        [made] = self.cards_for_the_user()
        self.assertEqual((made["title"], made.get("parent")), ("Deploy main to laptop: unreachable", None))
        self.look()
        self.assertEqual(self.calls("start"), ["start"])

    def test_failed_and_half_done_name_the_reason(self):
        (THROWAWAY / "deploy-server").write_text("1 deploy-main: failed; the running system is unchanged\n")
        (THROWAWAY / "deploy-laptop").write_text("3 deploy-main: half done; /home/x was left as it is\n")
        self.ship("server", "laptop")
        self.assertEqual(show(self.epic)["status"], "closed")
        made = {i["title"]: i["description"] for i in self.cards_for_the_user()}
        self.assertEqual(sorted(made), ["Deploy main to laptop: half done", "Deploy main to server: failed"])
        self.assertIn("failed; the running system is unchanged", made["Deploy main to server: failed"])
        self.assertIn("half done; the system is deployed, but /home/x was left", made["Deploy main to laptop: half done"])

    def test_a_restarted_dispatcher_waits_and_does_not_deploy_again(self):
        """The deploy of the server restarts the dispatcher."""
        bd("update", self.epic, "--set-metadata", "reviewed=" + self.head())
        bd("update", self.epic, "-s", "open", "--set-metadata", "go=deploy", "--set-metadata", "merged=1", "--set-metadata", "deploy=9999999999", "--set-metadata", "auto=merge deploy server laptop")
        dispatcher.DEPLOYS.mkdir(parents=True, exist_ok=True)
        report = dispatcher.DEPLOYS / f"{self.epic}.report"
        states = iter(["activating\n", "inactive\n"])
        real = dispatcher.sh

        def sh(*argv, **options):
            return next(states) if argv[:3] == ("systemctl", "--user", "show") else real(*argv, **options)

        with patch.object(dispatcher, "sh", sh), patch.object(dispatcher.time, "sleep", lambda _: report.write_text("server: done\n")):
            self.look()
        self.assertEqual(self.calls("start", "deploy-main", "gh pr merge"), [])
        self.assertEqual(show(self.epic)["status"], "closed")
        self.assertIn("- server: done\n- laptop: failed; the deploy stopped before", self.comments()[0])
        self.assertEqual([i["title"] for i in self.cards_for_the_user()], ["Deploy main to laptop: failed"])

    def test_a_failed_cleanup_does_not_report_twice(self):
        folder = Path(show(self.epic)["metadata"]["worktree"])
        self.assertIn("is being merged", self.dispatch("ship", self.epic, "server", "--yes"))
        real = dispatcher.sh

        def sh(*argv, **options):
            if argv[0] == "wt" and "remove" in argv:
                raise dispatcher.CommandError("no")
            return real(*argv, **options)

        with patch.object(dispatcher, "sh", sh):
            self.look()
        self.assertEqual(show(self.epic)["status"], "open")
        self.loop.failed.clear()
        self.look()
        self.assertEqual((show(self.epic)["status"], folder.exists()), ("closed", False))
        self.assertEqual((len(self.comments()), self.calls("start")), (1, ["start"]))

    def test_a_merged_card_waits_for_qa(self):
        (LIST / "settings.json").write_text(json.dumps({"ending": "merge", "qa": {"pass": "good", "fail": "bad"}}))
        self.merged_on_github()
        self.release("merge")
        self.look()
        issue = show(self.epic)
        self.assertEqual((issue["status"], issue["metadata"]["review"]), ("in_review", "QA"))
        self.assertTrue(Path(issue["metadata"]["worktree"]).is_dir())

    def test_changes_to_one_that_is_no_draft_wait_for_the_user(self):
        for draft in (True, False):
            with self.subTest(draft=draft):
                self.pull_requests((12, "OPEN", ""))
                path = THROWAWAY / "prs.json"
                path.write_text(json.dumps([pr | {"isDraft": draft} for pr in json.loads(path.read_text())]))
                self.release("review")
                self.look()
                issue = show(self.epic)
                self.assertEqual((issue["status"], issue["metadata"].get("look")), ("in_review", None if draft else 1))

    # ------------------------------------------------ merged on GitHub

    def test_new_commits_on_a_merged_card_get_their_own_pull_request(self):
        for finish, end in (("review", "in_review"), ("merge", "closed"), ("deploy", "closed")):
            for updated in (False, True):
                with self.subTest(finish=finish, updated=updated):
                    CALLS.write_text("")
                    self.epic = self.reviewable()
                    old = self.merged_on_github(updated)
                    self.change(finish)
                    self.look()
                    task = self.assert_waits_for_a_new_pull_request()
                    folder = show(self.epic)["metadata"]["worktree"]
                    dispatcher.git(folder, "fetch", "-q", "origin")
                    dispatcher.git(folder, "merge", "-q", "--no-edit", "origin/main")
                    self.pull_requests((13, "OPEN", self.head()), (12, "MERGED", old))
                    bd("update", task, "-s", "closed")
                    bd("update", self.epic, "--set-metadata", "reviewed=" + self.head())
                    self.look()
                    issue = show(self.epic)
                    self.assertEqual((issue["status"], issue["metadata"]["pr"]), (end, 13))
                    self.assertEqual(len(self.new_pull_request_task()), 1)
                    self.assertEqual(len(self.calls("gh pr merge")), finish != "review")

    def test_a_merged_card_with_everything_closes(self):
        for finish in dispatcher.FINISH:
            for how in ("merge", "squash", "rebase"):
                for updated in (False, True):
                    with self.subTest(finish=finish, how=how, updated=updated):
                        self.epic = self.reviewable()
                        self.merged_on_github(updated, how)
                        bd("update", self.epic, "-s", "open", "--set-metadata", f"go={finish}", "--set-metadata", "reviewed=" + self.head())
                        self.look()
                        self.assertEqual((show(self.epic)["status"], show(self.epic)["metadata"].get("merged")), ("closed", 1))
                        self.assertEqual(self.new_pull_request_task(), [])

    def test_go_closes_a_card_merged_on_github(self):
        for how in ("merge", "squash", "rebase"):
            with self.subTest(how):
                self.epic = self.reviewable()
                self.merged_on_github(how=how)
                folder = Path(show(self.epic)["metadata"]["worktree"])
                self.dispatch("go", self.epic, "--yes")
                self.look()
                issue = show(self.epic)
                self.assertEqual((issue["status"], issue["metadata"].get("merged"), folder.exists()), ("closed", 1, False))
                self.assertEqual(self.calls("gh pr merge", "start"), [])

    def test_ship_deploys_a_card_merged_on_github(self):
        for how in ("merge", "squash", "rebase"):
            with self.subTest(how):
                CALLS.write_text("")
                self.epic = self.reviewable()
                self.merged_on_github(how=how)
                self.ship("server")
                self.assertEqual(show(self.epic)["status"], "closed")
                self.assertEqual(self.calls("gh pr merge", "deploy-main"), ["deploy-main server"])
                self.assertEqual(self.comments(), ["Deploy of main:\n- server: done"])

    def test_a_feature_without_commits_and_pull_request_goes_to_review(self):
        dispatcher.git(show(self.epic)["metadata"]["worktree"], "reset", "-q", "--hard", "origin/main")
        self.pull_requests()
        bd("update", self.epic, "-s", "open", "--set-metadata", "go=merge", "--set-metadata", "reviewed=" + self.head())
        self.look()
        issue = show(self.epic)
        self.assertEqual((issue["status"], issue["metadata"].get("merged")), ("in_review", None))

    def test_an_older_commit_merged_during_the_checks_does_not_close_the_card(self):
        self.merged_on_github()
        merged = (THROWAWAY / "prs.json").read_text()
        self.pull_requests((12, "OPEN", ""))
        self.commit("late")
        bd("update", self.epic, "-s", "open", "--set-metadata", "go=merge", "--set-metadata", "reviewed=" + self.head())
        real = dispatcher.sh

        def sh(*argv, **options):
            if argv[:3] == ("gh", "pr", "merge"):  # gh only warns that it is merged already
                (THROWAWAY / "prs.json").write_text(merged)
            return real(*argv, **options)

        with patch.object(dispatcher, "sh", sh):
            self.look()
        self.assert_waits_for_a_new_pull_request()

    def test_merged_during_the_checks_closes(self):
        for finish in ("merge", "deploy"):
            for how in ("squash", "merge"):
                with self.subTest(finish=finish, how=how):
                    CALLS.write_text("")
                    self.epic = self.reviewable()
                    self.merged_during_the_checks(finish, how)
                    self.assert_closed_without_new_work()
                    self.assertEqual(len(self.calls("start")), finish == "deploy")

    def test_merged_after_an_update_with_rebase_closes(self):
        for way in ("go", "ship", "review"):
            for how in ("squash", "merge"):
                with self.subTest(way=way, how=how):
                    CALLS.write_text("")
                    self.epic = self.reviewable()
                    self.commit("more")
                    self.rebased_and_merged(how)
                    if way == "ship":
                        self.ship("server")
                    elif way == "go":
                        self.assertIn("#12 is being merged", self.dispatch("go", self.epic, "--yes"))
                        self.look()
                    else:
                        self.release("review")
                        self.look()
                    self.assert_closed_without_new_work()
                    self.assertEqual(len(self.calls("start")), way == "ship")

    def test_new_work_after_an_update_with_rebase_does_not_close(self):
        def undo():
            folder = show(self.epic)["metadata"]["worktree"]
            dispatcher.git(folder, "rm", "-q", f"{self.epic}.txt")
            dispatcher.git(folder, "commit", "-q", "-m", "undo a part")

        for name, work in (("late", lambda: self.commit("late")), ("undo", undo)):
            for how in ("squash", "merge"):
                with self.subTest(name, how=how):
                    CALLS.write_text("")
                    self.epic = self.reviewable()
                    self.commit("more")
                    self.rebased_and_merged(how)
                    work()
                    self.release("merge")
                    self.look()
                    task = self.assert_waits_for_a_new_pull_request()
                    bd("update", task, self.epic, "-s", "closed", "--force")  # the next round would start a worker

    def test_a_conflict_with_the_base_does_not_close(self):
        clone, branch = self.clone_with_other_work()
        self.write_and_commit(clone, f"{self.epic}.txt", "work of somebody else")
        dispatcher.git(clone, "switch", "-q", branch)
        dispatcher.git(clone, "rebase", "-q", "-X", "theirs", "main")
        self.merge_there(clone, dispatcher.git(clone, "rev-parse", "HEAD"))
        self.release("merge")
        self.look()
        self.assert_waits_for_a_new_pull_request()

    # ------------------------------------------------ the checks before the merge

    def set_check(self, command):
        [task] = dispatcher.bd_json("repo", "list", "--parent", self.epic, "--all")
        bd("update", task["id"], "--metadata", json.dumps({"check": command}))

    def test_only_the_checks_of_closed_tasks_run(self):
        for status in ("dropped", "todo"):
            with self.subTest(status):
                CALLS.write_text("")
                self.epic = self.reviewable()
                self.set_check('echo check-closed >>"$CALLS"')
                other = json.dumps({"check": 'echo check-other >>"$CALLS"; false'})
                bd("create", "not wanted", "--parent", self.epic, "-s", status, "--metadata", other, "--silent")
                self.dispatch("go", self.epic, "--yes")
                self.look()
                self.assertEqual(self.calls("check-"), ["check-closed"])
                self.assertEqual(len(self.calls("gh pr merge")), 1)
                self.assertEqual(len(dispatcher.bd_json("repo", "list", "--parent", self.epic, "--all")), 2)
                self.assertEqual(show(self.epic)["status"], "closed")

    def add_closed(self, check):
        task = bd("create", "another", "--parent", self.epic, "--metadata", json.dumps({"check": check}), "--silent")
        bd("update", task, "-s", "closed")

    def test_a_command_that_two_checks_share_runs_once(self):
        self.set_check("run-test 'a b' && run-test slow")
        self.add_closed("run-test slow && run-test c")
        self.dispatch("go", self.epic, "--yes")
        self.look()
        self.assertCountEqual(self.calls("check-"), ["check-a b", "check-slow", "check-c"])
        self.assertEqual(len(self.calls("gh pr merge")), 1)

    def test_a_failing_part_of_a_check_stops_the_merge_and_is_named(self):
        self.set_check("run-test a && run-test broken && run-test c")
        self.dispatch("go", self.epic, "--yes")
        self.look()
        self.assertEqual(self.calls("check-"), ["check-a", "check-broken"])
        self.assertEqual(self.calls("gh pr merge"), [])
        [fix] = [i for i in dispatcher.bd_json("repo", "list", "--parent", self.epic, "--all") if i["title"] == "Check fails after the update to main"]
        self.assertIn("run-test broken", fix["description"])
        self.assertNotIn("run-test a", fix["description"])

    def test_only_checks_whose_parts_stand_alone_are_split(self):
        self.assertEqual(dispatcher.commands_of("a -p 'x && y' && ./b \"c d\"&&e"), ["a -p 'x && y'", './b "c d"', "e"])
        for check in (
            "cd sub && make test", "X=1 && a", "a && b $X", 'a && b "$X"', "export X=1 && a", "a || b && c", "(a && b)",
            "{ a && b; }", "bash -c 'a && b'", "a && b | c", "a >f && b", "a; b && c", "a && b `c`", "a &&", "a\n&& b",
            "a && b 'c", "a && b # c && d", "if a && b; then c; fi", ". ./env && a", "! a && b", "a && b \\&& c",
        ):  # fmt: skip
            with self.subTest(check):
                self.assertEqual(dispatcher.commands_of(check), [check])

    # ------------------------------------------------ a task added while the feature is finished

    def during(self, argv, action):
        """Looks once, and does the action right after the first command that starts with argv."""
        real, left = dispatcher.sh, [action]

        def sh(*given, **options):
            found = real(*given, **options)
            if left and given[: len(argv)] == argv:
                left.pop()()
            return found

        with patch.object(dispatcher, "sh", sh):
            self.look()
        self.assertEqual(left, [], f"{argv} did not run")

    def add_late(self, release=None):
        self.late = bd("create", "late", "--parent", self.epic, "--silent")
        if release:
            self.assertIn("released", self.dispatch("go", self.epic, release))

    def merged_by_the_dispatcher(self):
        """The stub of `gh pr merge` merges nothing."""
        clone = THROWAWAY / f"clone-{self.epic}"
        dispatcher.sh("git", "clone", "-q", str(THROWAWAY / "remote.git"), str(clone))
        self.addCleanup(shutil.rmtree, clone)
        self.merge_there(clone, self.head())

    def work_on_late(self):
        """What its worker does."""
        issue = show(self.epic) | {"list": "repo", "repo": dispatcher.lists()["repo"]}
        self.assertEqual(issue["status"], "open")
        self.loop.folder(issue)
        self.commit("late")
        bd("update", self.late, "-s", "closed")
        self.loop.failed.clear()

    def look_until_review(self):
        """Rounds until the feature is given to an agent review, which passes."""
        with patch.object(self.loop, "fill") as fill:
            for _ in range(3):
                self.look()
                if any(start["issue"]["id"] == self.epic for call in fill.call_args_list for start in call.args[0]):
                    bd("update", self.epic, "--set-metadata", "reviewed=" + self.head())
                    return
        self.fail("no agent review")

    def late_gets_its_own_pull_request(self, finish):
        """From the finished work of the late task to the end of the card."""
        old = json.loads((THROWAWAY / "prs.json").read_text())[0]["headRefOid"]
        self.look_until_review()
        self.assertEqual(show(self.epic)["status"], "open")
        self.look()
        task = self.assert_open_with_a_new_pull_request_task()
        folder = show(self.epic)["metadata"]["worktree"]
        dispatcher.git(folder, "fetch", "-q", "origin")
        dispatcher.git(folder, "merge", "-q", "--no-edit", "origin/main")
        self.pull_requests((13, "OPEN", self.head()), (12, "MERGED", old))
        bd("update", task, "-s", "closed")
        self.look_until_review()
        self.look()
        issue = show(self.epic)
        self.assertEqual((issue["status"], issue["metadata"]["pr"]), ("in_review" if finish == "review" else "closed", 13))

    def assert_open_with_a_new_pull_request_task(self):
        self.assertEqual((show(self.epic)["status"], show(self.epic)["metadata"].get("merged")), ("open", None))
        [task] = self.new_pull_request_task()
        self.assertEqual(task["status"], "open")
        return task["id"]

    def assert_late_is_started(self):
        self.assertEqual(show(self.epic)["status"], "open")
        with patch.object(self.loop, "fill") as fill:
            self.look()
        self.assertEqual([start["issue"]["id"] for start in fill.call_args.args[0]], [self.late])

    def late_goes_to_review(self):
        self.assert_late_is_started()
        self.work_on_late()
        self.look_until_review()
        self.assertEqual(show(self.epic)["status"], "open")
        self.look()
        self.assertEqual(show(self.epic)["status"], "in_review")

    def test_a_task_added_during_the_push_is_started(self):
        for release in (None, "review"):
            with self.subTest(release=release):
                self.epic = self.reviewable()
                self.pull_requests((12, "OPEN", self.head()))
                self.release("review")
                self.during(("git", "push"), lambda: self.add_late(release))
                self.late_goes_to_review()

    def test_a_task_added_to_a_feature_without_commits_is_started(self):
        for release in (None, "merge"):
            with self.subTest(release=release):
                self.epic = self.reviewable()
                dispatcher.git(show(self.epic)["metadata"]["worktree"], "reset", "-q", "--hard", "origin/main")
                self.pull_requests()
                self.release("merge")
                self.during(("gh", "pr", "list"), lambda: self.add_late(release))
                self.assert_late_is_started()
                bd("update", self.late, "-s", "closed")
                if release:  # without it nothing new is there to review
                    self.look_until_review()
                self.look()
                self.assertEqual(show(self.epic)["status"], "in_review")

    def test_a_task_added_to_a_feature_that_is_not_on_github_is_started(self):
        self.project(source="repo")
        for release in (None, "review"):
            with self.subTest(release=release):
                self.epic = self.reviewable()
                self.release("review")
                real, left = self.loop.tasks, [release]

                def tasks(epic):
                    found = real(epic)
                    if left:
                        self.add_late(left.pop())
                    return found

                with patch.object(self.loop, "tasks", tasks):
                    self.look()
                self.assertEqual(left, [])
                self.late_goes_to_review()

    def test_a_finished_feature_goes_to_review_after_one_push(self):
        self.pull_requests((12, "OPEN", self.head()))
        self.release("review")
        pushes, real = [], dispatcher.sh

        def sh(*argv, **options):
            if argv[:2] == ("git", "push"):
                pushes.append(argv)
            return real(*argv, **options)

        with patch.object(dispatcher, "sh", sh):
            self.look()
            self.look()
        self.assertEqual((show(self.epic)["status"], len(pushes)), ("in_review", 1))

    def test_a_blocked_quick_task_goes_to_review(self):
        bd("update", self.epic, "--add-label", "quick")
        self.release("review")
        self.add_late()
        task = show(self.late) | {"list": "repo", "repo": dispatcher.lists()["repo"]}
        self.loop.settle(task, f"blocked {self.late}", None)
        self.assertEqual((show(self.epic)["status"], show(self.late)["status"]), ("in_review", "blocked"))

    def give_up_review(self, meanwhile=()):
        """The third reviewer ends without a usable answer; `meanwhile`: what the user does to the card before that is handled."""
        bd("update", self.epic, "--add-label", "quick", "-s", "open", "--set-metadata", "worker=w-1", "--set-metadata", "state=running",
           "--set-metadata", "since=1", "--set-metadata", "level=2", "--set-metadata", "nudged=1")  # fmt: skip
        issue = show(self.epic) | {"list": "repo", "repo": dispatcher.lists()["repo"]}
        if meanwhile:
            bd("update", self.epic, *meanwhile)
        self.loop.settle(issue, "I could not review it", None)
        self.assertEqual(show(self.epic)["metadata"].keys() & {"worker", "state", "level"}, set())

    def shown(self):
        card = next(c for c in json.loads(self.dispatch("cards"))["cards"] if c["id"] == self.epic)
        return card["column"], card["red"]

    def test_a_quick_card_without_a_finished_review_says_so(self):
        unreviewed = ("in_review", "The agent review was not finished: check the result yourself")
        self.give_up_review()
        self.assertEqual(self.shown(), unreviewed)
        self.change("review")
        self.look()
        self.assertEqual(self.shown(), ("in_review", "Look at the result"))

        self.give_up_review()
        self.assertEqual(self.shown(), unreviewed)
        bd("update", self.epic, "-s", "open")  # as after `pair`
        issue = show(self.epic) | {"list": "repo", "repo": dispatcher.lists()["repo"]}
        self.loop.settle(issue, f"pass {self.epic}", lambda *_: [])
        self.look()
        self.assertEqual(self.shown(), ("in_review", "Look at the result"))

    def test_a_card_moved_during_its_last_review_stays_there(self):
        self.give_up_review(("-s", "deferred"))
        self.assertEqual(self.shown(), ("deferred", None))

    def test_a_task_added_during_the_checks_is_in_the_same_merge(self):
        for finish in ("merge", "deploy"):
            with self.subTest(finish):
                CALLS.write_text("")
                self.epic = self.reviewable()
                self.release(finish)
                self.during(("gh", "pr", "checks"), self.add_late)
                self.assertEqual((show(self.epic)["status"], show(self.epic)["metadata"].get("merged")), ("open", None))
                self.assertEqual(self.calls("gh pr merge", "start"), [])
                self.work_on_late()
                self.look_until_review()
                self.look()
                self.assertEqual(show(self.epic)["status"], "closed")
                self.assertEqual((len(self.calls("gh pr merge")), len(self.calls("start"))), (1, finish == "deploy"))

    def test_a_task_added_during_the_merge_gets_its_own_pull_request(self):
        for finish in ("merge", "deploy"):
            with self.subTest(finish):
                CALLS.write_text("")
                self.epic = self.reviewable()
                self.pull_requests((12, "OPEN", self.head()))
                self.release(finish)
                self.during(("gh", "pr", "merge"), lambda: (self.merged_by_the_dispatcher(), self.add_late()))
                self.work_on_late()
                self.late_gets_its_own_pull_request(finish)
                self.assertEqual((len(self.calls("gh pr merge")), len(self.calls("start"))), (2, 2 * (finish == "deploy")))

    def test_a_task_added_during_the_deploy_is_deployed_too(self):
        for release in (None, "deploy", "review"):
            with self.subTest(release=release):
                CALLS.write_text("")
                self.epic = self.reviewable()
                self.pull_requests((12, "OPEN", self.head()))
                self.release("deploy")
                self.during(("systemctl", "--user", "start"), lambda: (self.merged_by_the_dispatcher(), self.add_late(release)))
                self.assertEqual(len(self.comments()), 1)
                self.work_on_late()
                self.late_gets_its_own_pull_request(release)
                deploys = 1 if release == "review" else 2
                self.assertEqual((len(self.calls("start")), len(self.comments())), (deploys, deploys))

    def test_a_late_task_without_commits_does_not_deploy_again(self):
        for release in (None, "deploy"):
            with self.subTest(release=release):
                CALLS.write_text("")
                self.epic = self.reviewable()
                self.release("deploy")
                self.during(("systemctl", "--user", "start"), lambda: self.add_late(release))
                self.assertEqual(show(self.epic)["status"], "open")
                bd("update", self.late, "-s", "dropped")
                self.look()
                self.assertEqual(show(self.epic)["status"], "closed")
                self.assertEqual((len(self.calls("gh pr merge")), len(self.calls("start"))), (1, 1))

    def test_a_card_that_closes_right_after_its_drop_is_not_looked_up_again(self):
        for finish, step in (("merge", ("gh", "pr", "merge")), ("deploy", ("systemctl", "--user", "start"))):
            with self.subTest(finish):
                self.epic = self.reviewable()
                self.release(finish)
                self.during(step, lambda: self.dispatch("move", self.epic, "dropped"))
                self.assertEqual(show(self.epic)["status"], "closed")
                self.assertIn("close_pr_at", show(self.epic)["metadata"])
                bd("update", self.epic, "--set-metadata", "close_pr_at=1")
                CALLS.write_text("")
                self.look()
                self.assertNotIn("close_pr_at", show(self.epic)["metadata"])
                self.look()
                self.assertEqual(self.calls("gh"), [])

    def test_a_restart_between_the_merge_and_the_close_repeats_nothing(self):
        self.release("deploy")
        with patch.object(self.loop, "deploy", side_effect=dispatcher.CommandError("killed")):
            self.look()
        self.assertEqual((show(self.epic)["status"], show(self.epic)["metadata"]["merged"]), ("open", 1))
        self.loop.failed.clear()
        self.look()
        self.assertEqual(show(self.epic)["status"], "closed")
        self.assertEqual((len(self.calls("gh pr merge")), len(self.calls("start"))), (1, 1))

    def test_a_failing_check_of_a_closed_task_gives_a_fix_task(self):
        self.set_check("exit 1")
        self.dispatch("go", self.epic, "--yes")
        self.look()
        fixes = [i for i in dispatcher.bd_json("repo", "list", "--parent", self.epic, "--all") if i["title"] == "Check fails after the update to main"]
        self.assertEqual([i["status"] for i in fixes], ["open"])
        self.assertEqual((show(self.epic)["status"], show(self.epic)["metadata"]["fixes"]), ("open", 1))
        self.assertEqual(self.calls("gh pr merge"), [])

    # ------------------------------------------------ merge conflicts

    def test_both_conflicts_say_when_to_ask_the_user(self):
        rule = "If both changes can't be kept, or one undoes something the user decided, ask the user and don't choose yourself."
        issue = show(self.epic) | {"list": "repo", "repo": dispatcher.lists()["repo"]}
        task = {"id": "x", "status": "closed", "labels": ["parallel"], "metadata": {"worktree": "/x", "branch": "other"}}
        with patch.object(self.loop, "merge_into", return_value=False), patch.object(self.loop, "add_fix") as add_fix, patch.object(self.loop, "update"):
            self.loop.merge(issue, issue["metadata"]["worktree"], [], "branch", "main")
            self.loop.complete(issue, [task])
        self.assertEqual(add_fix.call_count, 2)
        for call in add_fix.call_args_list:
            self.assertIn(rule, call.args[2])


if __name__ == "__main__":
    unittest.main()
