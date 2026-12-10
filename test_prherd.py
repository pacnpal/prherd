import io
import json
import os
import pathlib
import re
import subprocess
import tempfile
import time
import unittest
from unittest import mock

import prherd as ca

SEND = ca.send  # the real one: setUp swaps in one that refuses to reach the network
KEYCHAIN = ca.keychain  # and this, one that keeps sign-ins in a dict

REPO = "github.com/octo/direct-repo"
ROW = f"{REPO}#7"  # FakeGitHub's one PR, as a window row
HEAD = "bfd4fae453adcbc45e6cc0a4034898a3002d97ea"
BOT = {"login": "chatgpt-codex-connector[bot]", "id": 199175422}
ME = {"login": "watcher", "id": 42}  # the account signed in
CLEAN = "<!-- codex-review-receipt:v1 -->\n\nCodex Review: Didn't find any major issues. Keep them coming!\n\n**Reviewed commit:** `{}`"
PUSHED, AFTER, BEFORE = "2026-10-26T11:17:58Z", "2026-10-26T11:27:33Z", "2026-10-26T11:00:00Z"
THUMBS = [{"user": BOT, "content": "+1", "created_at": AFTER}]
MERGED = (200, {"sha": "abc", "merged": True, "message": "Pull Request successfully merged"})


def receipt(sha=HEAD[:10], at=AFTER, body=CLEAN):
    return {"user": BOT, "body": body.format(sha), "created_at": at}


def graphql_names():
    """prherd's GraphQL documents, by the name FakeGitHub records each under."""
    return {ca.LIST_PRS: "list", ca.MERGE_STATE % ca.QUEUE_FIELDS: "merge state", ca.MERGE_STATE % "": "merge state",
            ca.ENABLE_AUTO: "enable auto", ca.DISABLE_AUTO: "disable auto", ca.UPDATE_STATE: "update state",
            ca.UPDATE_BRANCH: "update branch", ca.PR_STATE: "pr state", ca.CAN_MERGE: "can merge"}


def response(status, body, headers=None):
    return status, dict(headers or {}), json.dumps(body).encode() if not isinstance(body, bytes) else body


class FakeGitHub:
    """Stands in for GitHub at send(), the one place prherd's requests leave; records every request as
    (what, payload): "GET repos/o/r/issues/7/labels" and the JSON sent, or "graphql <name>" and its variables.
    A request matching one of fail (a regex searched in what) fails: GitHub's error for it says boom."""

    def __init__(self, reactions=(), comments=(), fail=(), merge=MERGED, suites=(PUSHED,), timeline=(),
                 mergeable="MERGEABLE", labels=(), late_labels=None, auto=None, more=(), status="UNKNOWN",
                 auto_error=None, queue=False, behind=1, permission="ADMIN", states=None):
        self.calls = []
        self.reactions, self.comments, self.fail, self.merge = reactions, comments, fail, merge
        self.suites, self.timeline, self.mergeable = suites, timeline, mergeable
        self.labels, self.auto = labels, auto
        self.more = more  # further PRs after #7, each as {"number": n, ...fields that differ from #7}
        self.late_labels = labels if late_labels is None else late_labels  # as seen right before a merge
        # The merge: GitHub's mergeStateStatus (UNKNOWN: still working it out, so Queue waits and Force tries),
        # what it says to enabling auto-merge, and whether a merge queue is required.
        self.status, self.auto_error, self.queue = status, auto_error, queue
        self.behind, self.permission, self.states = behind, permission, states or {}
        self.names = graphql_names()

    def __call__(self, method, url, body=None, headers=None):
        m = re.match(r"https?://([^/]+)/(?:api/v3/)?(.*)", url)
        host, path = m[1].removeprefix("api."), m[2].split("?")[0]
        if path.startswith("login/"):  # GitHub's sign-in: a form, not JSON
            payload = dict(ca.urllib.parse.parse_qsl(body.decode()))
            self.calls.append((f"{method} {path}", payload))
            return self.signin(path, payload)
        payload = json.loads(body) if body else None
        if path in ("graphql", "api/graphql"):
            what, payload = f"graphql {self.names[payload['query']]}", payload["variables"]
        else:
            what = f"{method} {path}"
        self.calls.append((what, payload))
        if any(re.search(f, what) for f in self.fail):
            return response(200, {"errors": [{"message": "boom"}]}) if what.startswith("graphql") else \
                response(422, {"message": "boom"})
        return self.answer(host, what, payload or {})

    approved = True  # whether the device flow's code has been entered and approved on GitHub

    def signin(self, path, payload):
        if path == "login/device/code":
            return response(200, {"device_code": "dc", "user_code": "WDJB-MJHT", "interval": 0.01, "expires_in": 900,
                                  "verification_uri": "https://github.com/login/device"})
        if not self.approved:
            return response(200, {"error": "authorization_pending"})
        return response(200, {"access_token": "gho_signed_in", "token_type": "bearer", "scope": "repo,workflow"})

    def pr(self, number):
        pr = {"id": "PR_7", "number": 7, "title": "t", "headRefOid": HEAD, "mergeable": self.mergeable,
              "baseRefName": "main", "headRefName": "feature", "labels": {"nodes": [{"name": n} for n in self.labels]},
              "autoMergeRequest": self.auto, "isDraft": False, "updatedAt": AFTER,
              "author": {"login": "octocat", "__typename": "User"}}
        for more in self.more:
            if more["number"] == number:
                more = dict(more, id=f"PR_{number}")
                if "labels" in more:
                    more["labels"] = {"nodes": more["labels"]}
                return dict(pr, **more)
        return pr

    def open_prs(self):
        return [self.pr(7), *(self.pr(more["number"]) for more in self.more)]

    def answer(self, host, what, payload):
        ok = lambda body: response(200, body)
        if what == "graphql list":
            return ok({"data": {"repository": {"pullRequests": {
                "pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": self.open_prs()}}}})
        if what == "graphql merge state":
            return ok({"data": {"repository": {"pullRequest": {
                "id": f"PR_{payload['number']}", "state": "OPEN", "mergeStateStatus": self.status,
                "baseRefName": "main", "isInMergeQueue": False, "isMergeQueueEnabled": self.queue}}}})
        if what == "graphql enable auto" and self.auto_error:
            return ok({"errors": [{"message": self.auto_error, "path": ["enablePullRequestAutoMerge"]}]})
        if what in ("graphql enable auto", "graphql disable auto", "graphql update branch"):
            return ok({"data": {}})
        if what == "graphql update state":
            pr = self.pr(payload["number"])
            return ok({"data": {"repository": {"pullRequest": dict(
                {k: pr[k] for k in ("id", "mergeable", "headRefOid", "headRefName", "baseRefName")},
                headRepositoryOwner={"login": "octo"})}}})
        if what == "graphql pr state":
            state = self.states.get(payload["number"], {"state": "OPEN", "mergedAt": None, "title": "t",
                                                        "number": payload["number"]})
            return ok({"data": {"repository": {"pullRequest": state}}})
        if what == "graphql can merge":
            return ok({"data": {"repository": {"viewerPermission": self.permission}}})
        if what == "GET user":
            return response(200, ME, {"x-oauth-scopes": "repo, workflow"})
        method, path = what.split(" ", 1)
        if m := re.fullmatch(r"repos/([^/]+/[^/]+)", path):
            return ok({"html_url": f"https://{host}/{m[1]}"})
        if path.endswith("/check-suites"):
            return ok({"check_suites": [{"created_at": t} for t in self.suites]})
        if path.endswith("/timeline"):
            return ok(list(self.timeline))
        if path.endswith("/reactions"):
            return ok(list(self.reactions))
        if method == "GET" and path.endswith("/comments"):
            return ok(list(self.comments))
        if method == "GET" and path.endswith("/labels"):
            return ok([{"name": n} for n in self.late_labels])
        if method == "PUT" and path.endswith("/merge"):
            return response(*self.merge)
        if "/compare/" in path:
            return ok({"behind_by": self.behind})
        if method in ("POST", "DELETE"):
            return response(201 if method == "POST" else 200, {})
        return response(404, {"message": "Not Found"})

    def merges(self):
        """Every request that merges or queues one, or takes it out of the queue: (what, payload)."""
        return [(what, payload) for what, payload in self.calls
                if what in ("graphql enable auto", "graphql disable auto") or what.endswith("/merge")]

    def comments_posted(self):
        return [payload["body"] for what, payload in self.calls
                if what.startswith("POST") and what.endswith("/comments")]


def queued(number=7, head=HEAD):
    return ("graphql enable auto", {"id": f"PR_{number}", "sha": head})


def merged(number=7, head=HEAD, repo="octo/direct-repo"):
    return (f"PUT repos/{repo}/pulls/{number}/merge", {"merge_method": "squash", "sha": head})


def cancelled(number=7):
    return ("graphql disable auto", {"id": f"PR_{number}"})


class StatefulGitHub(FakeGitHub):
    """A FakeGitHub whose label and auto-merge change as they're acted on, as GitHub's would."""

    def answer(self, host, what, payload):
        if what.endswith("/issues/7/labels") and what.startswith("POST"):
            self.labels = self.late_labels = ["do-not-merge"]
        elif what.startswith("DELETE") and "/labels/" in what:
            self.labels = self.late_labels = []
        elif what == "graphql disable auto":
            self.auto = None
        return super().answer(host, what, payload)


def run(fake, mode=""):
    logs = []
    with mock.patch.object(ca, "send", fake):
        rows = ca.poll(REPO, logs.append, lambda: mode)
    return rows, "\n".join(logs)


def offline(method, url, body=None, headers=None):
    raise AssertionError(f"a test reached for the network: {method} {url}")


class Test(unittest.TestCase):
    def setUp(self):
        # Signed in with $GH_TOKEN, nothing saved or held from another test, nothing kept in a real keychain or
        # file, and no request leaving unless a test hands send() a fake.
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.keychain = {}
        for patch in (mock.patch.dict(os.environ, {"GH_TOKEN": "test-token"}),
                      mock.patch.object(ca, "SIGNINS", {}), mock.patch.object(ca, "REJECTED", set()),
                      mock.patch.object(ca, "REFUSED", set()), mock.patch.object(ca, "HELD", {}), mock.patch.object(ca, "SIGNED_OUT", []),
                      mock.patch.object(ca, "TOKENS", f"{self.home.name}/signin.json"),
                      mock.patch.object(ca, "keychain", self.fake_keychain), mock.patch.object(ca, "send", offline)):
            patch.start()
            self.addCleanup(patch.stop)
        for name in ("GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "GH_HOST", "PRHERD_API_URL"):
            os.environ.pop(name, None)

    def fake_keychain(self, action, host, secret=None):
        if action == "read":
            return self.keychain.get(host, "")
        if action == "delete":
            if getattr(self, "keychain_stuck", False):  # a keychain that won't let go: locked, or denied
                return None
            self.keychain.pop(host, None)
        else:
            self.keychain[host] = secret
        return True


    def test_resolve(self):
        fake = FakeGitHub()
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ca, "send", fake):
            git = lambda *args: subprocess.run(["git", "-C", d, *args], check=True, capture_output=True)
            git("init", "-q")
            git("remote", "add", "origin", "git@github.example:acme/local-repo.git")
            with mock.patch.dict(os.environ, {"GH_ENTERPRISE_TOKEN": "t"}), \
                    mock.patch.object(ca, "ssh_hostname", lambda alias: alias):
                self.assertEqual(ca.resolve(d), "github.example/acme/local-repo")
            git("remote", "add", "upstream", "https://github.com/acme/upstream.git")  # upstream wins over origin
            self.assertEqual(ca.resolve(d), "github.com/acme/upstream")
            git("config", "remote.origin.gh-resolved", "base")  # as gh repo set-default leaves it: that wins
            with mock.patch.dict(os.environ, {"GH_ENTERPRISE_TOKEN": "t"}), \
                    mock.patch.object(ca, "ssh_hostname", lambda alias: alias):
                self.assertEqual(ca.resolve(d), "github.example/acme/local-repo")
            self.assertEqual(ca.resolve("octo/direct-repo"), REPO)
            self.assertEqual(ca.resolve("https://github.com/octo/direct-repo.git"), REPO)
        self.assertEqual(fake.calls[-1], ("GET repos/octo/direct-repo", None))
        with mock.patch.object(ca, "send", FakeGitHub(fail=["octo/missing"])), self.assertRaises(ca.GitHubError) as e:
            ca.resolve("octo/missing")
        self.assertEqual(str(e.exception), "HTTP 422: boom (https://api.github.com/repos/octo/missing)")
        with self.assertRaises(ca.GitHubError):
            ca.resolve("not a repo")

    def test_parse_target(self):
        for text, parsed in (("octo/repo", ("github.com", "octo/repo", False)),
                             ("https://github.com/o/r.git", ("github.com", "o/r", False)),
                             ("https://GHE.example/o/r/", ("ghe.example", "o/r", False)),
                             ("git@github.com:o/r.git", ("github.com", "o/r", True)),
                             ("ssh://git@ghe.example:22/o/r.git", ("ghe.example", "o/r", True)),
                             ("ghe.example/o/r", ("ghe.example", "o/r", False)),
                             ("git@work-alias:o/r", ("work-alias", "o/r", True)),
                             ("https://x/", None), ("junk", None)):
            self.assertEqual(ca.parse_target(text), parsed, text)
        with mock.patch.dict(os.environ, {"GH_HOST": "ghe.example"}):
            self.assertEqual(ca.parse_target("o/r"), ("ghe.example", "o/r", False))

    def test_endpoints_by_host(self):
        self.assertEqual(ca.endpoints("github.com"), ("https://api.github.com", "https://api.github.com/graphql",
                                                      "https://github.com"))
        self.assertEqual(ca.endpoints("acme.ghe.com"), ("https://api.acme.ghe.com", "https://api.acme.ghe.com/graphql",
                                                        "https://acme.ghe.com"))
        self.assertEqual(ca.endpoints("ghe.example"), ("https://ghe.example/api/v3", "https://ghe.example/api/graphql",
                                                       "https://ghe.example"))
        with mock.patch.dict(os.environ, {"PRHERD_API_URL": "http://127.0.0.1:8080/"}):
            self.assertEqual(ca.endpoints("github.com")[0], "http://127.0.0.1:8080")
        with mock.patch.dict(os.environ, {"PRHERD_API_URL": "https://evil.example"}):  # only a stand-in on this machine
            self.assertEqual(ca.endpoints("github.com")[0], "https://api.github.com")

    def test_thumbs_up_merges_queued_on_head(self):
        fake = FakeGitHub(reactions=THUMBS)
        rows, log = run(fake)
        self.assertEqual(rows[0][1], "👍")
        self.assertEqual(fake.merges(), [queued()])  # auto-merge, pinned to the head the poll saw
        self.assertIn("#7: merge queued behind required checks", log)
        self.assertEqual(fake.calls[-2], ("graphql merge state", {"owner": "octo", "name": "direct-repo", "number": 7}))

    def test_eyes_shows_reviewing_without_merging(self):
        fake = FakeGitHub(reactions=[dict(THUMBS[0], content="eyes")])
        rows, log = run(fake)
        self.assertEqual(rows[0][1], "👀")
        self.assertIn("#7: Codex is reviewing (👀)", log)
        self.assertEqual(fake.merges(), [])
        # A clean verdict wins over a leftover 👀; a 👀 from before this head doesn't count.
        rows, _ = run(FakeGitHub(reactions=[dict(THUMBS[0], content="eyes")], comments=[receipt()]))
        self.assertEqual(rows[0][1], "no major issues")
        fake = FakeGitHub(reactions=[dict(THUMBS[0], content="eyes", created_at=BEFORE)])
        rows, _ = run(fake)
        self.assertIsNone(rows[0][1])
        self.assertEqual(fake.merges(), [])

    def test_marked_pr_is_not_merged_in_any_mode(self):
        for mode in ("", "force", "admin"):
            for label in ("do-not-merge", "Do-Not-Merge"):  # GitHub labels ignore case
                fake = FakeGitHub(reactions=THUMBS, labels=[label, "bug"])
                rows, log = run(fake, mode)
                self.assertEqual(rows[0][1], "don't merge")
                self.assertIn("#7: marked don't merge; skipping", log)
                self.assertEqual(fake.merges(), [])

    def test_other_labels_do_not_block(self):
        fake = FakeGitHub(reactions=THUMBS, labels=["do-not-merge-yet", "bug"])
        rows, _ = run(fake)
        self.assertEqual((rows[0][1], len(fake.merges())), ("👍", 1))

    def test_marked_while_polling_is_not_merged(self):
        fake = FakeGitHub(reactions=THUMBS, late_labels=["do-not-merge"])
        _, log = run(fake)
        self.assertEqual(fake.merges(), [])
        self.assertIn("marked don't merge; not merging", log)

    def test_labels_unreadable_before_merging_does_not_merge(self):
        fake = FakeGitHub(reactions=THUMBS, fail=["GET .*/labels"])
        _, log = run(fake)
        self.assertEqual(fake.merges(), [])
        self.assertIn("failed to re-check labels; not merging", log)

    def test_marking_cancels_queued_auto_merge(self):
        # Even with Auto-merge unticked: GitHub merges a queued PR by itself.
        fake = FakeGitHub(labels=["do-not-merge"], auto={"enabledAt": AFTER}, reactions=THUMBS)
        with mock.patch.object(ca, "send", fake):
            logs = []
            ca.poll(REPO, logs.append, lambda: None)
        self.assertEqual(fake.merges(), [cancelled()])
        self.assertIn(f"  {REPO}#7: cancelled queued auto-merge", logs)
        fake = FakeGitHub(labels=["do-not-merge"], auto={"enabledAt": AFTER}, fail=["disable auto"])
        _, log = run(fake)
        self.assertIn("cancelling auto-merge FAILED: GraphQL: boom", log)

    def test_marked_conflict_is_not_commented_but_still_cancels_auto_merge(self):
        # Queued and conflicting: GitHub would merge it the moment the conflict is resolved.
        fake = FakeGitHub(labels=["do-not-merge"], mergeable="CONFLICTING", auto={"enabledAt": AFTER})
        rows, _ = run(fake)
        self.assertEqual(rows[0][1], "don't merge")
        self.assertEqual(fake.comments_posted(), [])
        self.assertEqual(fake.merges(), [cancelled()])

    def test_mark_adds_and_removes_the_label(self):
        fake = FakeGitHub()
        with mock.patch.object(ca, "send", fake):
            self.assertEqual(ca.mark(REPO, "7", True), "marked don't merge")
            self.assertEqual(ca.mark(REPO, "7", False), "cleared don't merge")
        path = "repos/octo/direct-repo/issues/7/labels"
        # Created with POST, which leaves a repo's own label as it is (its color and description); never PATCHed.
        self.assertEqual(fake.calls, [
            ("POST repos/octo/direct-repo/labels",
             {"name": "do-not-merge", "color": "B60205", "description": "prherd won't merge this pull request"}),
            (f"POST {path}", {"labels": ["do-not-merge"]}), (f"DELETE {path}/do-not-merge", None)])

    def test_mark_failure_is_reported(self):
        # Creating the label also fails when it already exists, so only the labeling call decides.
        with mock.patch.object(ca, "send", FakeGitHub(fail=["POST repos/[^/]+/[^/]+/labels$"])):
            self.assertEqual(ca.mark(REPO, "7", True), "marked don't merge")
        issue = "https://api.github.com/repos/octo/direct-repo/issues/7/labels"
        with mock.patch.object(ca, "send", FakeGitHub(fail=["POST"])):
            self.assertEqual(ca.mark(REPO, "7", True), f"marked don't merge FAILED: HTTP 422: boom ({issue})")
        with mock.patch.object(ca, "send", FakeGitHub(fail=["DELETE"])):
            self.assertEqual(ca.mark(REPO, "7", False),
                             f"cleared don't merge FAILED: HTTP 422: boom ({issue}/do-not-merge)")

    def test_browse_opens_a_pr_or_the_repo(self):
        with mock.patch.object(ca.webbrowser, "open", return_value=True) as opened:
            self.assertEqual(ca.browse(REPO, "7"), "opened in browser")
            self.assertEqual(ca.browse("ghe.example/o/r"), "opened in browser")
        self.assertEqual(opened.call_args_list, [mock.call(f"https://{REPO}/pull/7"), mock.call("https://ghe.example/o/r")])
        with mock.patch.object(ca.webbrowser, "open", return_value=False):
            self.assertEqual(ca.browse(REPO, "7"), f"open in browser FAILED: no browser to open https://{REPO}/pull/7")
        with mock.patch.object(ca.webbrowser, "open", side_effect=ca.webbrowser.Error("boom")):
            self.assertEqual(ca.browse(REPO, "7"), "open in browser FAILED: boom")

    def test_update_branch(self):
        fake = FakeGitHub()
        with mock.patch.object(ca, "send", fake):
            self.assertEqual(ca.update_branch(REPO, "7"), "branch updated")
        self.assertEqual([what for what, _ in fake.calls],
                         ["graphql update state", "GET repos/octo/direct-repo/compare/main...feature",
                          "graphql update branch"])
        self.assertEqual(fake.calls[-1][1], {"id": "PR_7", "sha": HEAD})  # only if no one has pushed since
        fake = FakeGitHub(behind=0)  # already up to date: nothing to do, as gh had it
        with mock.patch.object(ca, "send", fake):
            self.assertEqual(ca.update_branch(REPO, "7"), "branch updated")
        self.assertNotIn("graphql update branch", [what for what, _ in fake.calls])
        conflicts = "update branch FAILED: Cannot update PR branch due to conflicts"
        with mock.patch.object(ca, "send", FakeGitHub(mergeable="CONFLICTING")):
            self.assertEqual(ca.update_branch(REPO, "7"), conflicts)
        fake = FakeGitHub()
        fake.answer = lambda host, what, payload: response(200, {"errors": [
            {"message": "merge conflict between base and head", "path": ["updatePullRequestBranch"]}]}) \
            if what == "graphql update branch" else FakeGitHub.answer(fake, host, what, payload)
        with mock.patch.object(ca, "send", fake):
            self.assertEqual(ca.update_branch(REPO, "7"), conflicts)
        with mock.patch.object(ca, "send", FakeGitHub(fail=["update branch"])):
            self.assertEqual(ca.update_branch(REPO, "7"), "update branch FAILED: GraphQL: boom")
        fork = FakeGitHub()  # a fork's branch is compared as owner:branch
        fork.answer = lambda host, what, payload: response(200, {"data": {"repository": {"pullRequest": {
            "id": "PR_7", "mergeable": "MERGEABLE", "headRefOid": HEAD, "headRefName": "feature", "baseRefName": "main",
            "headRepositoryOwner": {"login": "someone"}}}}}) if what == "graphql update state" \
            else FakeGitHub.answer(fork, host, what, payload)
        with mock.patch.object(ca, "send", fork):
            ca.update_branch(REPO, "7")
        self.assertEqual(fork.calls[1][0], "GET repos/octo/direct-repo/compare/main...someone%3Afeature")

    def test_row_values(self):
        pr = {"isDraft": False, "autoMergeRequest": None, "author": {"login": "octocat"}}
        self.assertEqual(ca.row_values(pr, None), ("Awaiting Codex", "octocat", "Open", "", ""))
        labels = {v: ca.row_values(pr, v)[0] for v in ("👍", "no major issues", "👀", "merge conflict", "?", "don't merge")}
        self.assertEqual(labels, {"👍": "Thumbs up", "no major issues": "No major issues", "👀": "Reviewing",
                                  "merge conflict": "Merge conflict", "?": "Lookup failed", "don't merge": "Don't merge"})
        self.assertEqual(ca.row_values(dict(pr, autoMergeRequest={}), "👍")[2], "Open")  # gh's empty value: not queued
        self.assertEqual(ca.row_values(dict(pr, autoMergeRequest={"enabledAt": AFTER}), "👍")[2], "Queued")
        self.assertEqual(ca.row_values(dict(pr, autoMergeRequest={"enabledAt": AFTER}), "don't merge")[2], "Open")
        self.assertEqual(ca.row_values(dict(pr, isDraft=True, autoMergeRequest={"enabledAt": AFTER}), "👍")[2], "Draft")
        self.assertEqual(ca.row_values(dict(pr, author=None), "👍")[1], "")  # a deleted account

    def window(self, fake, check, interval=3600, mode=None, config=None):
        """Run the window against fake gh; check(root, tree, buttons, wait_for) drives it, then closes it. With
        config, a settings file to start from; mode and interval are the CLI's flags."""
        try:
            import tkinter as tk
            from tkinter import ttk
            tk.Tk().destroy()
        except Exception as e:  # no tkinter, or tk.TclError with no display
            if os.environ.get("CI"):  # CI must run these, so a broken display fails instead of going green
                self.fail(f"no window available: {e}")
            self.skipTest(f"no window available: {e}")

        def drive(root, *_):  # stands in for mainloop, and pumps it
            def widgets(parent):
                yield parent
                for child in parent.winfo_children():
                    yield from widgets(child)

            def wait_for(label):
                deadline = time.time() + 10
                while not (tree.exists(ROW) and tree.set(ROW, "codex") == label):
                    self.assertLess(time.time(), deadline, f"row never showed {label}")
                    root.update()
                    time.sleep(0.01)

            found = list(widgets(root))
            tree = next(w for w in found if isinstance(w, ttk.Treeview))
            buttons = {w.cget("text"): w for w in found if isinstance(w, ttk.Button)}
            try:
                check(root, tree, buttons, wait_for)
            finally:  # even when check fails: a window left open, or a sheet's grab, breaks every test after it
                for pending in root.tk.call("after", "info"):  # else drain fires in the next test's window
                    root.after_cancel(pending)
                root.destroy()

        # Stand-ins for the two things a window would otherwise do to this machine: post notifications, and put
        # an item in the menu bar.
        self.notified, self.menubar = mock.Mock(return_value=True), mock.Mock()
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ca, "CONFIG", config or f"{d}/s.json"), \
                mock.patch.object(ca, "send", fake), mock.patch.object(tk.Misc, "mainloop", drive), \
                mock.patch.object(ca, "notify", self.notified), mock.patch.object(ca, "MenuBar", self.menubar):
            ca.gui(["octo/direct-repo"], mode, interval)

    def menu_for(self, root, tree):
        """Right-click the PR row; return the menu that opened and its entries' states by label."""
        import tkinter as tk
        root.update()
        x, y, _, height = tree.bbox(ROW)
        with mock.patch.object(tk.Menu, "tk_popup", autospec=True) as popup:  # a real popup is modal on macOS
            tree.event_generate("<Button-3>", x=x + 5, y=y + height // 2)
        menu = popup.call_args.args[0]
        states = {menu.entrycget(i, "label"): menu.entrycget(i, "state")
                  for i in range(menu.index("end") + 1) if menu.type(i) == "command"}
        return menu, states

    def test_window_marks_and_clears_without_merging(self):
        fake = StatefulGitHub(reactions=THUMBS, auto={"enabledAt": AFTER})

        def check(root, tree, buttons, wait_for):
            wait_for("Thumbs up")
            tree.selection_set(ROW)
            buttons["Don't merge"].invoke()
            wait_for("Don't merge")  # refreshed right away, with no tick: the interval is an hour
            self.assertIsNone(fake.auto)
            buttons["Allow merge"].invoke()
            wait_for("Thumbs up")

        self.window(fake, check)
        # Cancelling the queued auto-merge is the only `gh pr merge`: neither refresh started one.
        self.assertEqual(fake.merges(), [cancelled()])
        self.assertEqual(fake.labels, [])

    def test_menu_guards_read_the_verdict_not_the_label(self):
        # A held PR: Allow merge on, Don't merge and Merge now off.
        def held(root, tree, buttons, wait_for):
            wait_for("Don't merge")
            _, states = self.menu_for(root, tree)
            self.assertEqual((states["Allow merge"], states["Don't merge"], states["Merge now…"]),
                             ("normal", "disabled", "disabled"))

        self.window(FakeGitHub(reactions=THUMBS, labels=["do-not-merge"]), held)

        def conflicting(root, tree, buttons, wait_for):
            wait_for("Merge conflict")
            _, states = self.menu_for(root, tree)
            self.assertEqual((states["Merge now…"], states["Allow merge"]), ("disabled", "disabled"))

        self.window(FakeGitHub(mergeable="CONFLICTING"), conflicting)

    def test_merge_now_skips_held_and_conflicting_prs(self):
        held = {"number": 8, "title": "held", "labels": [{"name": "do-not-merge"}]}
        fake = FakeGitHub(reactions=THUMBS, more=[held, {"number": 9, "title": "conflicting", "mergeable": "CONFLICTING"}])

        def check(root, tree, buttons, wait_for):
            wait_for("Thumbs up")
            self.assertEqual([tree.set(f"{REPO}#{n}", "codex") for n in (8, 9)], ["Don't merge", "Merge conflict"])
            tree.selection_set([f"{REPO}#{n}" for n in (7, 8, 9)])
            menu, states = self.menu_for(root, tree)
            self.assertEqual(states["Merge now…"], "normal")
            menu.invoke("Merge now…")
            sheet = root.app.sheet
            said = self.texts(sheet.top)
            self.assertIn("Merge this pull request now?", said)
            # #7 with the commit it merges at; then #8 and #9, skipped, each with why.
            self.assertEqual(said[said.index("t"):][:9],
                             ["t", "octo/direct-repo #7", HEAD[:7], "held", "Skipped — marked don't merge", "#8",
                              "conflicting", "Skipped — merge conflict", "#9"])
            self.assertEqual(sheet.merge_button.cget("text"), "Merge now")
            sheet.cancel_button.invoke()
            self.assertIsNone(root.app.sheet)
            root.update()

        self.window(fake, check)
        self.assertEqual(fake.merges(), [])  # cancelled

    def test_merged_today_counts_per_repo_and_starts_over_at_midnight(self):
        other = "github.com/octo/other"
        tally = ca.merged_today(("", {}), "2026-11-09")  # just asked what day it is
        self.assertEqual(tally, ("2026-11-09", {}))
        for repo in (REPO, other, REPO):
            tally = ca.merged_today(tally, "2026-11-09", repo)
        self.assertEqual(tally, ("2026-11-09", {REPO: 2, other: 1}))
        self.assertEqual(ca.merged_today(tally, "2026-11-09"), tally)
        self.assertEqual(ca.merged_today(tally, "2026-11-10"), ("2026-11-10", {}))  # past midnight
        self.assertEqual(ca.merged_today(tally, "2026-11-10", other), ("2026-11-10", {other: 1}))
        self.assertEqual(tally, ("2026-11-09", {REPO: 2, other: 1}))  # a new tally each time: the old one is as it was

    def test_notify_and_menubar_settings_round_trip_and_fall_back(self):
        on = dict.fromkeys(ca.NOTIFY_KINDS, True)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ca, "CONFIG", f"{d}/s.json"):
            extras = lambda: {key: ca.load_settings()[key] for key in ("notify", "menubar")}
            self.assertEqual(extras(), {"notify": on, "menubar": True})
            ca.save_settings({"notify": dict(on, merged=False), "menubar": False})
            self.assertEqual(extras(), {"notify": dict(on, merged=False), "menubar": False})
            for bad in ({"menubar": "no"}, {"menubar": 0}, {"menubar": None}, {"menubar": []}, {"notify": "none"},
                        {"notify": ["merged"]}, {"notify": {"merged": "no", "other": False}}):
                pathlib.Path(ca.CONFIG).write_text(json.dumps(bad))
                self.assertEqual(extras(), {"notify": on, "menubar": True}, bad)

    def leaving_gh(self, **kwargs):
        """A FakeGitHub whose PRs numbered in its .merged have left the open list, and are merged when asked about."""
        class Gone(FakeGitHub):
            merged = ()

            def open_prs(self):
                return [pr for pr in super().open_prs() if pr["number"] not in self.merged]

            def answer(self, host, what, payload):
                if what == "graphql pr state":
                    number = payload["number"]
                    self.states = {number: {"state": "MERGED" if number in self.merged else "CLOSED",
                                            "title": f"title {number}", "number": number}}
                return super().answer(host, what, payload)

        return Gone(**kwargs)

    def logged(self, root, text):
        """Pump the window until its activity log has text."""
        self.settle(root, lambda: text in root.app.logbox.get("1.0", "end"), f"the log never said {text!r}")

    def test_window_notifies_of_changes_in_the_kinds_switched_on(self):
        conflicting = {"number": 8, "mergeable": "CONFLICTING"}
        fake = self.leaving_gh(reactions=THUMBS, more=[conflicting])
        asked = lambda: [payload for what, payload in fake.calls if what == "graphql pr state"]

        def check(root, tree, buttons, wait_for):
            app, sent = root.app, self.notified
            wait_for("Thumbs up")
            app.refresh(REPO)  # here, not on a worker, so it's done before the next line
            sent.assert_not_called()  # launch notifies nothing, whatever the PRs are up to; nor does no change
            self.assertEqual({n: v for n, (_, v) in app.seen[REPO].items()}, {7: "👍", 8: "merge conflict"})

            fake.reactions, fake.more = (), [{"number": 8}]
            app.refresh(REPO)
            sent.assert_not_called()  # no longer cleared, no longer conflicting: neither is news
            app.notify["conflict"] = False
            fake.reactions, fake.more = THUMBS, [conflicting]
            app.refresh(REPO)
            self.assertEqual(sent.call_args_list, [mock.call("Codex cleared #7", "octo/direct-repo · t")])
            self.logged(root, "octo/direct-repo notified: Codex cleared #7 · t")
            self.assertNotIn("Merge conflict on #8", app.logbox.get("1.0", "end"))  # switched off: not sent, not logged

            # A listing that fails isn't every PR leaving. Nor is it the list to compare the next one with.
            fake.fail = ("pr list",)
            app.refresh(REPO)
            self.assertEqual((sent.call_count, asked(), sorted(app.seen[REPO])), (1, [], [7, 8]))
            fake.fail, fake.merged = (), (8,)
            sent.return_value = False  # this one can't be posted
            app.refresh(REPO)
            self.assertEqual(sent.call_args_list[1:], [mock.call("Merged #8", "octo/direct-repo · title 8")])
            self.assertEqual([payload["number"] for payload in asked()], [8])
            self.logged(root, "octo/direct-repo can't notify: Merged #8 · title 8")

            # A poll that began before the one last compared is too old to compare: #8 isn't back, to merge again.
            fake.merged = ()
            app.notice(REPO, 0, ca.poll(REPO, lambda msg: None, lambda: None), 0)
            self.assertEqual(sorted(app.seen[REPO]), [7])
            fake.merged = (8,)
            app.refresh(REPO)
            self.assertEqual(sent.call_count, 2)

        self.window(fake, check)

    def test_window_counts_merges_today_whether_or_not_they_are_announced(self):
        fake = self.leaving_gh(reactions=THUMBS, more=[{"number": 8}, {"number": 9, "mergeable": "CONFLICTING"}])

        def check(root, tree, buttons, wait_for):
            app = root.app
            chips = lambda: {key: str(value.cget("text")) for key, (_, value) in app.chips.items()}
            wait_for("Thumbs up")
            app.refresh(REPO)
            self.settle(root, lambda: chips() == {"ready": "2", "reviewing": "0", "attention": "1", "merged": "0"})
            app.notify["merged"] = False
            fake.merged = (8,)
            with mock.patch.object(ca.App, "today", return_value="2026-11-09"):
                app.refresh(REPO)
                self.settle(root, lambda: chips() == {"ready": "1", "reviewing": "0", "attention": "1", "merged": "1"})
                self.notified.assert_not_called()
                fake.merged = (8, 9)
                app.refresh(REPO)
                self.settle(root, lambda: chips()["merged"] == "2")
                self.assertEqual(app.merged, ("2026-11-09", {REPO: 2}))
                app.pick_repo(REPO)  # the chips count what the sidebar is showing: this repo, as it happens
                self.assertEqual(chips(), {"ready": "1", "reviewing": "0", "attention": "0", "merged": "2"})
                app.pick_repo(REPO)
            with mock.patch.object(ca.App, "today", return_value="2026-11-10"):  # midnight has passed
                app.render()
                self.assertEqual((chips()["merged"], app.merged), ("0", ("2026-11-10", {})))
                fake.merged = (7, 8, 9)
                app.refresh(REPO)
                self.settle(root, lambda: chips()["merged"] == "1")

        self.window(fake, check)

    def test_stat_chips_make_way_for_the_heading(self):
        def check(root, tree, buttons, wait_for):
            app = root.app
            wait_for("Thumbs up")
            root.update()
            self.assertEqual(app.fitted, ["ready", "reviewing", "attention", "merged"])
            self.assertTrue(all(chip.winfo_ismapped() for chip, _ in app.chips.values()))
            root.geometry("780x480")
            self.settle(root, lambda: app.heading.winfo_width() < 600)
            self.settle(root, lambda: app.fitted != ["ready", "reviewing", "attention", "merged"])
            self.assertEqual(app.fitted[-1:], ["merged"])  # the last to go
            self.assertFalse(app.chips["reviewing"][0].winfo_ismapped())  # the first
            app.query.set("a search long enough that the line under the heading needs the whole of its width")
            root.update()
            self.assertEqual(app.fitted, [])
            self.assertFalse(app.stats.winfo_ismapped())

        self.window(FakeGitHub(reactions=THUMBS), check)

    def test_menu_bar_words(self):
        self.assertEqual(ca.MenuBar.words(0, 0, 0), ("", "prherd: 0 ready to merge, 0 need attention, 0 merged today",
                                                     ["0 ready to merge", "0 need attention", "0 merged today"]))
        self.assertEqual(ca.MenuBar.words(3, 1, 12)[::2],
                         ("3  ⚠︎ 1", ["3 ready to merge", "1 needs attention", "12 merged today"]))
        self.assertEqual([ca.MenuBar.words(*counts)[0] for counts in ((2, 0, 5), (0, 2, 0))], ["2", "⚠︎ 2"])

    def test_menu_bar_item_is_only_on_macos_and_only_an_extra(self):
        def check(root, tree, buttons, wait_for):
            app, made = root.app, self.menubar
            said = lambda: app.logbox.get("1.0", "end")
            saved = lambda: json.loads(pathlib.Path(ca.CONFIG).read_text())["menubar"]
            wait_for("Thumbs up")
            self.assertEqual(made.call_count, ca.sys.platform == "darwin")  # at launch: the stand-in, if anything
            made.reset_mock()
            for platform in ("linux", "win32"):
                with mock.patch.object(ca.sys, "platform", platform):
                    app.set_menubar(True)
            made.assert_not_called()
            self.assertIsNone(app.status)

            with mock.patch.object(ca.sys, "platform", "darwin"):
                made.side_effect = OSError("no libobjc")  # it can't be made: the window goes without
                app.set_menubar(True)
                self.assertIsNone(app.status)
                self.logged(root, "no menu bar item: OSError('no libobjc')")
                app.refresh(REPO)
                app.render()
                self.assertEqual(tree.set(ROW, "codex"), "Thumbs up")

                made.side_effect = None
                app.set_menubar(True)
                item = made.return_value
                self.assertIs(app.status, item)
                self.assertIs(made.call_args.kwargs["settings"], True)  # its menu has Settings…
                item.show.assert_called_with(1, 0, 0, True)  # one ready, none needing attention, none merged; merging
                item.close.reset_mock()
                app.set_menubar(True)
                item.close.assert_called_once_with()  # the one it replaces
                self.assertTrue(saved())

                item.show.side_effect = RuntimeError("Cocoa has no setTitle:")  # it breaks later: the same
                item.close.reset_mock()
                app.render()
                self.assertIsNone(app.status)
                item.close.assert_called_once_with()  # not left in the menu bar with counts that have gone stale
                self.logged(root, "menu bar item failed, so it's off: RuntimeError('Cocoa has no setTitle:')")
                app.render()
                self.assertEqual(said().count("menu bar item failed"), 1)
                self.assertEqual(tree.set(ROW, "codex"), "Thumbs up")

                item.show.side_effect = None
                app.set_menubar(True)
                item.close.reset_mock()
                app.set_menubar(False)  # switched off: taken away, and saved
                item.close.assert_called_once_with()
                self.assertEqual((app.status, app.menubar, saved()), (None, False, False))

        self.window(FakeGitHub(reactions=THUMBS), check)

    def test_menu_bar_without_objective_c_makes_nothing(self):
        import ctypes
        with mock.patch.object(ca.MenuBar, "c", None), \
                mock.patch.object(ctypes.cdll, "LoadLibrary", side_effect=OSError("no libobjc")) as load:
            with self.assertRaises(OSError):
                ca.MenuBar(mock.Mock(side_effect=AssertionError("nothing was chosen")))
        load.assert_called_once()
        self.assertEqual(ca.MenuBar.live, {})

    def test_menu_choices_go_through_the_event_queue(self):
        # Cocoa's side: a chosen item names its target and its tag. The MenuBar that target belongs to is told.
        bar = mock.Mock()
        with mock.patch.dict(ca.MenuBar.live, {1234: bar}):
            for tag in (2, 6, 7, -1):  # the last two aren't actions
                ca.MenuBar.chose(1234, tag)
            ca.MenuBar.chose(99, 2)  # an item whose MenuBar is gone
        self.assertEqual(bar.post.call_args_list, [mock.call("poll"), mock.call("quit")])
        self.assertEqual(ca.MenuBar.ACTIONS[:2], ("ready", "attention"))  # the counts that open a view: both are views
        self.assertLessEqual(set(ca.MenuBar.ACTIONS[:2]), set(ca.VIEWS))
        fake = FakeGitHub(reactions=THUMBS)

        def check(root, tree, buttons, wait_for):
            app = root.app
            wait_for("Thumbs up")
            with mock.patch.object(ca.sys, "platform", "darwin"):
                app.set_menubar(True)
            post, item = self.menubar.call_args.args[0], self.menubar.return_value
            polls = lambda: sum(what == "graphql list" for what, _ in fake.calls)
            # The window's side: post() is called inside Cocoa, so it only queues. drain() does the rest.
            before = polls()
            for action in ("merging", "poll", "no such action"):
                post(action)
            self.assertEqual((app.live["merging"], app.merging.get(), polls()), (True, True, before))
            self.assertEqual(app.events.qsize(), 3)
            self.settle(root, lambda: polls() > before and not app.busy)
            self.assertEqual((app.live["merging"], app.merging.get()), (False, False))  # off first, so nothing merged
            self.assertEqual(fake.merges(), [])
            item.show.assert_called_with(1, 0, 0, False)
            post("merging")
            self.settle(root, lambda: app.live["merging"])
            with mock.patch.object(root, "focus_force") as forced:
                post("open")
                self.settle(root, lambda: forced.called)
                app.pick_repo(REPO)
                app.query.set("nothing like it")
                post("attention")  # a count in the menu: the window comes forward listing what it counted
                self.settle(root, lambda: forced.call_count == 2)
            self.assertEqual((app.view, app.only, app.query.get()), ("attention", None, ""))
            app.settings = mock.Mock()
            post("settings")
            self.settle(root, lambda: app.settings.called)
            with mock.patch.object(app, "close") as closed:
                post("quit")
                self.settle(root, lambda: closed.called)

        self.window(fake, check)

    def test_window_follows_system_appearance(self):
        # Re-checked on each tick; the window is re-themed only when it changes.
        system = iter([False, False, True])
        themed = []

        def check(root, tree, buttons, wait_for):
            deadline = time.time() + 10
            while len(themed) < 2:
                self.assertLess(time.time(), deadline, "never re-themed")
                root.update()
                time.sleep(0.01)

        with mock.patch.object(ca, "system_dark", lambda root: next(system, True)), \
                mock.patch.object(ca, "theme", side_effect=lambda root, dark, appearance: themed.append(dark)):
            self.window(FakeGitHub(), check, interval=1)
        self.assertEqual(themed, [False, True])

    def test_system_dark_falls_back_to_defaults(self):
        from tkinter import TclError

        class Root:  # a Tk older than 8.6.10, which has no isdark
            _w = "."
            update_idletasks = lambda self: None
            tk = mock.Mock(call=mock.Mock(side_effect=TclError("bad option")))

        for out, dark in (("Dark\n", True), ("", False)):
            with mock.patch.object(ca.sys, "platform", "darwin"), \
                    mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, out, "")):
                self.assertIs(ca.system_dark(Root()), dark)
        # Linux asks the freedesktop settings portal, through gdbus: 1 is dark, 0 (no preference) and 2 are light.
        for out, dark in (("(<<uint32 1>>,)\n", True), ("(<<uint32 0>>,)\n", False), ("", False)):
            with mock.patch.object(ca.sys, "platform", "linux"), mock.patch.object(ca.shutil, "which", return_value="gdbus"), \
                    mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, out, "")) as run:
                self.assertIs(ca.system_dark(Root()), dark)
            self.assertEqual(run.call_args.args[0], ["gdbus", *ca.PORTAL])
        with mock.patch.object(ca.sys, "platform", "linux"), mock.patch.object(ca.shutil, "which", return_value=None), \
                mock.patch("subprocess.run") as run:
            self.assertFalse(ca.system_dark(Root()))  # no gdbus: light, without asking
        run.assert_not_called()

    def test_merge_mode_is_asked_at_merge_time(self):
        # GUI: repo removed or Auto-merge unticked while this poll was running.
        fake = FakeGitHub(reactions=THUMBS)
        with mock.patch.object(ca, "send", fake):
            rows = ca.poll(REPO, lambda _: None, lambda: None)
        self.assertEqual(rows[0][1], "👍")
        self.assertEqual(fake.merges(), [])

    def test_impersonator_does_not_merge(self):
        # Codex's login on another account: only the id counts.
        fake = FakeGitHub(reactions=[dict(THUMBS[0], user=dict(BOT, id=1))],
                      comments=[dict(receipt(), user=dict(BOT, id=1))])
        _, log = run(fake)
        self.assertIn("#7: no 👍 or clean review yet", log)
        self.assertEqual(fake.merges(), [])

    def test_clean_comment_on_current_head_merges(self):
        for c in (receipt(), receipt(HEAD, body=CLEAN.replace("'", "’"))):
            fake = FakeGitHub(comments=[c])
            rows, _ = run(fake)
            self.assertEqual(rows[0][1], "no major issues")
            self.assertEqual(len(fake.merges()), 1)

    def test_clean_comment_on_stale_head_does_not_merge(self):
        fake = FakeGitHub(comments=[receipt("0123456789")])
        rows, _ = run(fake)
        self.assertIsNone(rows[0][1])
        self.assertEqual(fake.merges(), [])

    def test_signals_older_than_the_push_do_not_merge(self):
        # Pushed after Codex's go-ahead: a 👍 or a receipt whose short hash a crafted commit shares.
        fake = FakeGitHub(reactions=[dict(THUMBS[0], created_at=BEFORE)], comments=[receipt(at=BEFORE)])
        rows, _ = run(fake)
        self.assertIsNone(rows[0][1])
        self.assertEqual(fake.merges(), [])

    def test_no_push_time_means_no_go_ahead(self):
        fake = FakeGitHub(reactions=THUMBS, comments=[receipt()], suites=())
        rows, _ = run(fake)
        self.assertIsNone(rows[0][1])
        self.assertEqual(fake.merges(), [])

    def test_force_push_after_go_ahead_voids_it(self):
        # Head force-pushed back to an older commit whose check suites predate the 👍.
        fake = FakeGitHub(reactions=THUMBS, comments=[receipt()], suites=(BEFORE,),
                      timeline=[{"event": "committed"},
                                {"event": "head_ref_force_pushed", "created_at": "2026-10-26T12:00:00Z"}])
        rows, _ = run(fake)
        self.assertIsNone(rows[0][1])
        self.assertEqual(fake.merges(), [])

    def test_only_codex_review_receipts_count(self):
        reply = "Sure! Codex Review: Didn't find any major issues.\n**Reviewed commit:** `{}`"
        for c in (receipt(body=reply), receipt(HEAD[:7])):  # free-text reply; hash too short
            rows, _ = run(FakeGitHub(comments=[c]))
            self.assertIsNone(rows[0][1])

    def test_conflict_is_commented_once_per_head_and_not_merged(self):
        fake = FakeGitHub(reactions=THUMBS, mergeable="CONFLICTING")
        rows, log = run(fake)
        self.assertEqual(rows[0][1], "merge conflict")
        self.assertEqual(fake.merges(), [])
        [body] = fake.comments_posted()
        self.assertIn("merge conflicts with `main`", body)
        self.assertIn(ca.CONFLICT.format(HEAD), body)
        self.assertNotIn("@codex", body)
        self.assertIn("#7: merge conflict; commented on the PR", log)
        # Already flagged for this head (e.g. before a restart): no second comment.
        fake = FakeGitHub(mergeable="CONFLICTING", comments=[{"user": ME, "body": body}])
        _, log = run(fake)
        self.assertEqual(fake.comments_posted(), [])
        self.assertIn("#7: merge conflict; already commented", log)
        # Someone else planting the marker doesn't silence the notice.
        fake = FakeGitHub(mergeable="CONFLICTING", comments=[{"user": BOT, "body": body}])
        run(fake)
        self.assertEqual(len(fake.comments_posted()), 1)

    def test_conflict_commented_even_when_not_merging(self):
        fake = FakeGitHub(mergeable="CONFLICTING")
        with mock.patch.object(ca, "send", fake):
            rows = ca.poll(REPO, lambda _: None, lambda: None)
        self.assertEqual(rows[0][1], "merge conflict")
        self.assertEqual(len(fake.comments_posted()), 1)

    def test_unknown_mergeability_takes_the_normal_path(self):
        fake = FakeGitHub(reactions=THUMBS, mergeable="UNKNOWN")
        rows, _ = run(fake)
        self.assertEqual(rows[0][1], "👍")
        self.assertEqual((len(fake.merges()), fake.comments_posted()), (1, []))

    def test_verdict_detail_times(self):
        pr, mid = {"number": 7, "headRefOid": HEAD}, "2026-10-26T11:20:00Z"  # mid: after the push, before AFTER

        def detail(**gh):
            with mock.patch.object(ca, "send", FakeGitHub(**gh)):
                d = ca.verdict_detail(REPO, pr)
                self.assertEqual(ca.verdict(REPO, pr), d["verdict"])
            return d

        eyes = dict(THUMBS[0], content="eyes", created_at=mid)
        self.assertEqual(detail(reactions=THUMBS), {"verdict": "👍", "pushed": PUSHED, "cleared_at": AFTER,
                                                    "reviewing_at": None})
        self.assertEqual(detail(reactions=[eyes, *THUMBS]), {"verdict": "👍", "pushed": PUSHED, "cleared_at": AFTER,
                                                             "reviewing_at": mid})
        # The receipt that counted gives the time, not an earlier one for another commit.
        self.assertEqual(detail(reactions=[eyes], comments=[receipt("0123456789", at=mid), receipt()]),
                         {"verdict": "no major issues", "pushed": PUSHED, "cleared_at": AFTER, "reviewing_at": mid})
        self.assertEqual(detail(reactions=[eyes]), {"verdict": "👀", "pushed": PUSHED, "cleared_at": None,
                                                    "reviewing_at": mid})
        # Signals from before this head arrived give no times, as they give no verdict.
        stale = [dict(THUMBS[0], created_at=BEFORE), dict(eyes, created_at=BEFORE)]
        self.assertEqual(detail(reactions=stale, comments=[receipt(at=BEFORE)]),
                         {"verdict": None, "pushed": PUSHED, "cleared_at": None, "reviewing_at": None})
        self.assertEqual(detail(reactions=THUMBS, comments=[receipt()], suites=()),
                         {"verdict": None, "pushed": None, "cleared_at": None, "reviewing_at": None})

    def test_poll_stores_details_for_looked_up_prs(self):
        held = {"number": 8, "labels": [{"name": "do-not-merge"}]}
        gh = lambda: FakeGitHub(reactions=THUMBS, more=[held, {"number": 9, "mergeable": "CONFLICTING"}])
        plain, plain_log = run(gh())
        details, logs = {}, []
        with mock.patch.object(ca, "send", gh()):
            rows = ca.poll(REPO, logs.append, lambda: "", details)
        self.assertEqual((rows, "\n".join(logs)), (plain, plain_log))  # asking for details changes nothing else
        self.assertEqual(details, {7: {"verdict": "👍", "pushed": PUSHED, "cleared_at": AFTER, "reviewing_at": None}})
        details = {}
        with mock.patch.object(ca, "send", FakeGitHub(fail=["^GET"])):
            rows = ca.poll(REPO, lambda _: None, lambda: None, details)
        self.assertEqual((rows[0][1], details), ("?", {}))
        details = {}
        with mock.patch.object(ca, "send", FakeGitHub()):  # looked up, with nothing found: still stored
            ca.poll(REPO, lambda _: None, lambda: None, details)
        self.assertEqual(details, {7: {"verdict": None, "pushed": PUSHED, "cleared_at": None, "reviewing_at": None}})

    def test_readiness_for_every_verdict(self):
        pr = {"number": 7, "headRefOid": HEAD, "baseRefName": "main", "mergeable": "MERGEABLE", "isDraft": False,
              "autoMergeRequest": None}
        go = {"👍": ("ok", "Codex go-ahead on the current head", "Newer than bfd4fae"),
              "no major issues": ("ok", "Codex go-ahead on the current head", "Receipt names bfd4fae"),
              "👀": ("warn", "Codex is reviewing", "Its verdict lands on the next poll"),
              "merge conflict": ("warn", "Not checked while conflicting", "Resolve the conflict first"),
              "?": ("err", "Couldn't read Codex's verdict", "GitHub returned an error; retrying"),
              "don't merge": ("warn", "Not checked while held", "Allow merge to check again"),
              None: ("warn", "No go-ahead yet", "Request a Codex review to get one")}
        self.assertEqual(set(go), set(ca.VERDICTS))
        tones = {v["tone"] for v in ca.VERDICTS.values()}
        for v, first in go.items():
            items = ca.readiness(pr, v)
            self.assertEqual((len(items), items[0]), (5, first), v)
            self.assertLessEqual({tone for tone, _, _ in items}, tones)
            conflict, label, draft, queue = items[1:]
            clear = ("ok", "No conflicts with main", "Mergeable as of the last poll")
            self.assertEqual(conflict, ("bad", "Conflicts with main", "Commented once on bfd4fae")
                             if v == "merge conflict" else clear)
            self.assertEqual(label, ("bad", "Labeled do-not-merge", "Allow merge to release it")
                             if v == "don't merge" else ("ok", "Not labeled do-not-merge", ""))
            self.assertEqual(draft, ("ok", "Ready for review", "Not a draft"))
            self.assertEqual(queue[:2], ("warn", "Not queued yet") if v in ("👍", "no major issues")
                             else ("none", "Not queued"))
        self.assertEqual(ca.readiness(dict(pr, isDraft=True), None)[3],
                         ("warn", "Draft pull request", "Mark ready for review on GitHub"))
        queued = dict(pr, autoMergeRequest={"enabledAt": AFTER})
        self.assertEqual(ca.readiness(queued, "👍")[4][:2], ("ok", "Auto-merge queued"))
        self.assertEqual(ca.readiness(queued, "don't merge")[4][:2], ("none", "Not queued"))  # the poll cancels it
        self.assertEqual(ca.readiness(dict(pr, autoMergeRequest={}), "👍")[4][:2], ("warn", "Not queued yet"))
        # Held and conflicting, and GitHub still working out whether it conflicts.
        self.assertEqual(ca.readiness(dict(pr, mergeable="CONFLICTING"), "don't merge")[1],
                         ("bad", "Conflicts with main", "Not commented on while held"))
        self.assertEqual(ca.readiness(dict(pr, mergeable="UNKNOWN"), "👍")[1][:2],
                         ("warn", "Checking for conflicts with main"))
        self.assertEqual(len(ca.readiness({"number": 7}, None)), 5)  # a PR with no other fields

    def test_headline_for_every_verdict(self):
        pr = {"number": 7, "headRefOid": HEAD, "isDraft": False, "autoMergeRequest": None}
        queued, draft = dict(pr, autoMergeRequest={"enabledAt": AFTER}), dict(pr, isDraft=True)
        titles = {"don't merge": ("hold", "Held — won't merge"),
                  "merge conflict": ("bad", "Blocked by a merge conflict"),
                  "?": ("err", "Couldn't read Codex's verdict"), "👀": ("warn", "Codex is reviewing"),
                  None: ("none", "Waiting for Codex"), "👍": ("ok", "Cleared — merges on the next poll"),
                  "no major issues": ("ok", "Cleared — merges on the next poll")}
        self.assertEqual(set(titles), set(ca.VERDICTS))
        for v, expected in titles.items():
            tone, title, detail = ca.headline(pr, v)
            self.assertEqual((tone, title), expected)
            self.assertEqual(tone, ca.VERDICTS[v]["tone"])  # the card matches the row's pill
            self.assertTrue(detail)
        for v in ("👍", "no major issues"):
            self.assertEqual(ca.headline(queued, v)[:2], ("ok", "Cleared — queued to merge"))
            self.assertIn("queued at bfd4fae", ca.headline(queued, v)[2])
            self.assertEqual(ca.headline(pr, v, merging=False)[:2], ("ok", "Cleared — watching only"))
            # Queued on GitHub merges whatever the switch says; a draft merges nowhere.
            self.assertEqual(ca.headline(queued, v, merging=False)[1], "Cleared — queued to merge")
            self.assertEqual(ca.headline(dict(queued, isDraft=True), v)[:2], ("warn", "Draft — not merging yet"))
        self.assertEqual(ca.headline(draft, None)[:2], ("none", "Draft — not merging yet"))
        self.assertIn("No go-ahead newer than bfd4fae", ca.headline(pr, None)[2])
        self.assertNotEqual(ca.headline(pr, "👀")[2], ca.headline(pr, "👀", merging=False)[2])
        # A held or conflicting PR says so, queued or draft or not.
        self.assertEqual(ca.headline(dict(queued, isDraft=True), "don't merge")[1], "Held — won't merge")
        self.assertEqual(ca.headline(queued, "merge conflict")[1], "Blocked by a merge conflict")
        self.assertEqual(ca.headline({"number": 7}, "👍")[1], "Cleared — merges on the next poll")

    def test_timeline_is_in_time_order(self):
        mid, late = "2026-10-26T11:20:00Z", "2026-10-26T11:30:00Z"
        pr = {"number": 7, "headRefOid": HEAD, "autoMergeRequest": {"enabledAt": late}}
        detail = {"verdict": "👍", "pushed": PUSHED, "cleared_at": AFTER, "reviewing_at": mid}
        self.assertEqual(ca.timeline(pr, "👍", detail), [
            (PUSHED, "none", "Head bfd4fae pushed"), (mid, "warn", "Codex started reviewing"),
            (AFTER, "ok", "Codex gave a thumbs-up"), (late, "acc", "Auto-merge queued behind checks")])
        self.assertEqual(ca.timeline(pr, "no major issues", dict(detail, verdict="no major issues"))[2],
                         (AFTER, "ok", "Codex: no major issues on bfd4fae"))
        # Auto-merge left queued from an earlier head comes first: order is by time, not by kind.
        early = dict(pr, autoMergeRequest={"enabledAt": BEFORE})
        reviewing = ca.timeline(early, "👀", dict(detail, verdict="👀", cleared_at=None))
        self.assertEqual([text for _, _, text in reviewing],
                         ["Auto-merge queued behind checks", "Head bfd4fae pushed", "Codex started reviewing"])
        # What isn't known is left out: no detail for a held, conflicting or failed PR.
        self.assertEqual(ca.timeline(pr, "don't merge", None), [(late, "acc", "Auto-merge queued behind checks")])
        self.assertEqual(ca.timeline({"number": 7, "headRefOid": HEAD, "autoMergeRequest": None}, "?", None), [])
        self.assertEqual(ca.timeline({"number": 7}, None, {"verdict": None, "pushed": None, "cleared_at": None,
                                                           "reviewing_at": None}), [])

    def test_setup_checks(self):
        fake = FakeGitHub()
        with mock.patch.object(ca, "send", fake):
            self.assertEqual(ca.setup_checks(), [(True, "Signed in to GitHub", "watcher")])
            self.assertEqual(ca.setup_checks("ghe.example"), [(False, "Signed in to GitHub", "sign in below")])
            with mock.patch.dict(os.environ, {"GH_ENTERPRISE_TOKEN": "t"}):
                self.assertEqual(ca.setup_checks("ghe.example"), [(True, "Signed in to GitHub", "watcher on ghe.example")])
        self.assertEqual(fake.calls, [("GET user", None), ("GET user", None)])  # no token for ghe.example: not asked
        refused = FakeGitHub()
        refused.answer = lambda *_: response(401, {"message": "Bad credentials"})
        with mock.patch.object(ca, "send", refused), mock.patch.object(ca, "REJECTED", set()):
            self.assertEqual(ca.setup_checks(), [(False, "Signed in to GitHub",
                                                  "GitHub refused $GH_TOKEN; set it to a working token")])
        with mock.patch.object(ca, "send", FakeGitHub(fail=["GET user"])):
            self.assertEqual(ca.setup_checks(), [(False, "Signed in to GitHub",
                                                  "couldn't check: HTTP 422: boom (https://api.github.com/user)")])

    def test_pr_state(self):
        merged = {"state": "MERGED", "mergedAt": AFTER, "title": "t", "number": 7}
        fake = FakeGitHub(states={7: merged})
        with mock.patch.object(ca, "send", fake):
            self.assertEqual(ca.pr_state(REPO, 7), merged)
        self.assertEqual(fake.calls, [("graphql pr state", {"owner": "octo", "name": "direct-repo", "number": 7})])
        for broken in (FakeGitHub(fail=["pr state"]), FakeGitHub(states={7: None})):
            with mock.patch.object(ca, "send", broken):
                self.assertIsNone(ca.pr_state(REPO, 7))
        with mock.patch.object(ca, "send", mock.Mock(side_effect=ca.GitHubError("can't reach api.github.com"))):
            self.assertIsNone(ca.pr_state(REPO, 7))

    def notice_prs(self, verdicts):
        """{number: verdict} -> poll()-shaped rows, and the same as a `before`."""
        rows = [({"number": n, "title": f"title {n}"}, v) for n, v in verdicts.items()]
        return rows, {pr["number"]: (pr, v) for pr, v in rows}

    def test_notices_nothing_on_first_poll_or_first_sight(self):
        rows, seen = self.notice_prs({7: "👍", 8: "merge conflict", 9: "?"})
        no_state = mock.Mock(side_effect=AssertionError("nothing left the list"))
        streaks = {}
        self.assertEqual(ca.notices(REPO, None, rows, streaks, no_state), [])  # launch: no burst
        self.assertEqual(streaks, {(REPO, 9): 1})  # but the failure counts towards two in a row
        self.assertEqual(ca.notices(REPO, {}, rows, {}, no_state), [])  # PRs opened since the last poll
        self.assertEqual(ca.notices(REPO, seen, rows, {}, no_state), [])  # nothing changed
        self.assertEqual(ca.notices(REPO, seen, None, {}, no_state), [])  # the listing failed: not "all gone"

    def test_notices_conflict_and_cleared(self):
        no_state = mock.Mock(side_effect=AssertionError("nothing left the list"))
        _, before = self.notice_prs({7: None, 8: "👀", 9: "👍", 10: "merge conflict", 11: "don't merge", 12: "?"})
        rows, _ = self.notice_prs({7: "merge conflict", 8: "👍", 9: "no major issues", 10: "merge conflict",
                                   11: "no major issues", 12: "merge conflict"})
        self.assertEqual(ca.notices(REPO, before, rows, {}, no_state), [
            ("conflict", "Merge conflict on #7", "octo/direct-repo · title 7"),
            ("cleared", "Codex cleared #8", "octo/direct-repo · title 8"),  # 9 and 10 were already there
            ("cleared", "Codex cleared #11", "octo/direct-repo · title 11"),
            ("conflict", "Merge conflict on #12", "octo/direct-repo · title 12")])
        # Leaving those states is quiet.
        rows, _ = self.notice_prs({7: None, 8: "👀", 9: "don't merge", 10: None, 11: "👀", 12: None})
        _, before = self.notice_prs({7: "merge conflict", 8: "👍", 9: "👍", 10: "merge conflict", 11: "👍",
                                     12: "👍"})
        self.assertEqual(ca.notices(REPO, before, rows, {}, no_state), [])
        # Another host is named; github.com isn't.
        rows, _ = self.notice_prs({7: "👍"})
        _, before = self.notice_prs({7: None})
        self.assertEqual(ca.notices("github.example/acme/local-repo", before, rows, {}, no_state),
                         [("cleared", "Codex cleared #7", "github.example/acme/local-repo · title 7")])

    def test_notices_failed_lookup_after_two_polls_in_a_row(self):
        failed, seen = self.notice_prs({7: "?"})
        fine, _ = self.notice_prs({7: None})
        streaks = {}
        kinds = lambda rows: [kind for kind, _, _ in ca.notices(REPO, seen, rows, streaks)]
        self.assertEqual(kinds(failed), [])  # one failure is a blip
        self.assertEqual(ca.notices(REPO, seen, failed, streaks),
                         [("failed", "Lookup failed for #7", "octo/direct-repo · title 7")])
        self.assertEqual(kinds(failed), [])  # the third in a row: already said
        self.assertEqual(streaks, {(REPO, 7): 3})
        self.assertEqual(kinds(fine), [])
        self.assertEqual(streaks, {})  # recovered: the count starts over
        # Never two in a row.
        self.assertEqual([kinds(failed), kinds(fine), kinds(failed), kinds(fine)], [[], [], [], []])
        self.assertEqual([kinds(failed), kinds(failed)], [[], ["failed"]])
        # Counted per repo, and dropped with a PR that leaves the list.
        other = "github.com/octo/other"
        self.assertEqual(ca.notices(other, seen, failed, streaks), [])
        self.assertEqual(streaks, {(REPO, 7): 2, (other, 7): 1})
        self.assertEqual(ca.notices(other, seen, [], streaks, lambda repo, number: None), [])
        self.assertEqual(streaks, {(REPO, 7): 2})

    def test_notices_merged_but_not_closed(self):
        _, before = self.notice_prs({7: "👍", 8: None, 9: "👀", 10: None})
        rows, _ = self.notice_prs({10: None})
        states = {7: {"state": "MERGED", "mergedAt": AFTER, "title": "renamed since", "number": 7},
                  8: {"state": "CLOSED", "mergedAt": None, "title": "title 8", "number": 8},
                  9: None}  # the lookup failed
        asked = []
        state = lambda repo, number: asked.append((repo, number)) or states[number]
        self.assertEqual(ca.notices(REPO, before, rows, {}, state),
                         [("merged", "Merged #7", "octo/direct-repo · renamed since")])
        self.assertEqual(asked, [(REPO, 7), (REPO, 8), (REPO, 9)])  # only the PRs that left the list
        # By default it asks GitHub, and falls back on the title it last saw.
        fake = FakeGitHub(states={7: {"state": "MERGED", "mergedAt": AFTER, "number": 7}})
        with mock.patch.object(ca, "send", fake):
            self.assertEqual(ca.notices(REPO, {7: before[7]}, [], {}),
                             [("merged", "Merged #7", "octo/direct-repo · title 7")])
        self.assertEqual(fake.calls, [("graphql pr state", {"owner": "octo", "name": "direct-repo", "number": 7})])

    def test_checked_notify(self):
        on = dict.fromkeys(ca.NOTIFY_KINDS, True)
        self.assertEqual(ca.NOTIFY_KINDS, ("merged", "conflict", "failed", "cleared"))
        for junk in (None, [], "no", 0, {}, {"other": False}):
            self.assertEqual(ca.checked_notify(junk), on)
        self.assertEqual(ca.checked_notify({"merged": False, "cleared": False, "extra": False}),
                         dict(on, merged=False, cleared=False))
        self.assertEqual(ca.checked_notify({"merged": 0, "conflict": "false", "failed": None}), on)  # only real bools

    def test_notify_passes_text_as_arguments_on_macos(self):
        title, body = 'Merged #7"; do shell script "id', "octo/direct-repo · $(id) `id` \\"
        with mock.patch.object(ca.sys, "platform", "darwin"), \
                mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, "", "")) as spawn:
            self.assertIs(ca.notify(title, body), True)
        argv = spawn.call_args.args[0]
        # -- ends osascript's options, so a title starting with "-" is still text.
        self.assertEqual(argv, ["/usr/bin/osascript", "-e", ca.NOTIFY_SCRIPT, "--", title, body])
        self.assertEqual(ca.NOTIFY_SCRIPT,
                         "on run argv\ndisplay notification (item 2 of argv) with title (item 1 of argv)\nend run")
        how = spawn.call_args.kwargs
        self.assertNotIn("shell", how)  # an argv, never a command line
        self.assertEqual((how["close_fds"], how["creationflags"], bool(how["timeout"])), (False, ca.NO_WINDOW, True))

    def test_notify_never_raises_and_says_when_it_cannot(self):
        with mock.patch.object(ca.sys, "platform", "darwin"):
            with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 1, "", "nope")):
                self.assertIs(ca.notify("t", "b"), False)
            for error in (FileNotFoundError("osascript"), subprocess.TimeoutExpired("osascript", 10),
                          ValueError("embedded null byte")):
                with mock.patch("subprocess.run", side_effect=error):
                    self.assertIs(ca.notify("t", "b\0"), False)
        for platform in ("linux", "win32"):  # no notify-send; Windows has nothing to call
            with mock.patch.object(ca.sys, "platform", platform), mock.patch("shutil.which", return_value=None), \
                    mock.patch("subprocess.run") as spawn:
                self.assertIs(ca.notify("t", "b"), False)
            spawn.assert_not_called()
        with mock.patch.object(ca.sys, "platform", "linux"), \
                mock.patch("shutil.which", return_value="/usr/bin/notify-send"), \
                mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, "", "")) as spawn:
            self.assertIs(ca.notify("--help", "<b>body</b>"), True)
        self.assertEqual(spawn.call_args.args[0],
                         ["/usr/bin/notify-send", "--app-name=prherd", "--", "--help", "<b>body</b>"])

    def login_home(self, platform, **env):
        """A throwaway home on the given platform, so no test touches the real login items."""
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        # expanduser reads HOME, or USERPROFILE when the tests themselves run on Windows.
        for patch in (mock.patch.object(ca.sys, "platform", platform),
                      mock.patch.dict(os.environ, {"HOME": home.name, "USERPROFILE": home.name, **env})):
            patch.start()
            self.addCleanup(patch.stop)
        if "XDG_CONFIG_HOME" not in env:
            os.environ.pop("XDG_CONFIG_HOME", None)
        return home.name

    def test_launch_command(self):
        with mock.patch.object(ca.sys, "frozen", True, create=True), \
                mock.patch.object(ca.sys, "executable", "/Apps/prherd"):
            self.assertEqual(ca.launch_command(), ["/Apps/prherd"])
        source = pathlib.Path(ca.__file__).resolve()
        command = ca.launch_command()
        self.assertEqual((command[0], pathlib.Path(command[1]).resolve()), (ca.sys.executable, source))
        self.assertTrue(os.path.isabs(command[1]))

    def test_login_item_on_macos(self):
        import plistlib
        d = self.login_home("darwin")
        path = os.path.join(d, "Library", "LaunchAgents", "com.pacnpal.prherd.plist")
        self.assertEqual(ca.login_item_path(), path)
        self.assertFalse(ca.login_item_enabled())
        self.assertEqual(ca.login_item(False), "no longer opens at login")  # already off, and no folder yet
        with mock.patch.object(ca, "launch_command", return_value=["/Apps/pr herd/prherd", "it's \"quoted\""]):
            self.assertEqual(ca.login_item(True), "opens at login")
            self.assertEqual(ca.login_item(True), "opens at login")  # again: rewritten, not an error
        self.assertTrue(ca.login_item_enabled())
        with open(path, "rb") as f:
            self.assertEqual(plistlib.load(f), {"Label": "com.pacnpal.prherd", "RunAtLoad": True,
                                                "ProgramArguments": ["/Apps/pr herd/prherd", "it's \"quoted\""]})
        self.assertEqual(ca.login_item(False), "no longer opens at login")
        self.assertFalse(os.path.exists(path))
        self.assertFalse(ca.login_item_enabled())

    def test_login_item_on_linux(self):
        d = self.login_home("linux")
        path = os.path.join(d, ".config", "autostart", "prherd.desktop")
        self.assertEqual(ca.login_item_path(), path)
        self.assertFalse(ca.login_item_enabled())
        with mock.patch.object(ca, "launch_command", return_value=["/usr/bin/python3", "/home/o'neil/pr herd/100%.py"]):
            self.assertEqual(ca.login_item(True), "opens at login")
        self.assertTrue(ca.login_item_enabled())
        self.assertEqual(pathlib.Path(path).read_text(encoding="utf-8"),
                         "[Desktop Entry]\nType=Application\nName=prherd\n"
                         "Exec=\"/usr/bin/python3\" \"/home/o'neil/pr herd/100%%.py\"\nTerminal=false\n")
        self.assertEqual(ca.login_item(False), "no longer opens at login")
        self.assertEqual((os.path.exists(path), ca.login_item_enabled()), (False, False))
        # The spec's two rounds of escaping: \" $ ` and \ inside the quotes, then every backslash doubled.
        self.assertEqual(ca.desktop_exec(['a"b', "$HOME", "`id`", "c\\d"]), r'"a\\"b" "\\$HOME" "\\`id\\`" "c\\\\d"')

    def test_login_item_follows_xdg_config_home(self):
        elsewhere = tempfile.TemporaryDirectory()
        self.addCleanup(elsewhere.cleanup)
        d = self.login_home("linux", XDG_CONFIG_HOME=os.path.join(elsewhere.name, "cfg"))
        path = os.path.join(elsewhere.name, "cfg", "autostart", "prherd.desktop")
        self.assertEqual(ca.login_item_path(), path)
        self.assertEqual(ca.login_item(True), "opens at login")
        self.assertTrue(os.path.exists(path))
        self.assertEqual(os.listdir(d), [])  # nothing under the home's .config

    def test_login_item_failure_is_reported(self):
        d = self.login_home("darwin")
        pathlib.Path(d, "Library").write_text("a file where the folder should be")
        self.assertRegex(ca.login_item(True), r"^open at login FAILED: .+")
        self.assertFalse(ca.login_item_enabled())
        with mock.patch("os.remove", side_effect=PermissionError(13, "Permission denied")):
            self.assertRegex(ca.login_item(False), r"^turning off open at login FAILED: .*Permission denied")

    def test_login_item_on_windows(self):
        self.login_home("win32")
        winreg = mock.MagicMock(HKEY_CURRENT_USER="HKCU", KEY_SET_VALUE="set", REG_SZ="sz")
        key = winreg.OpenKey.return_value.__enter__.return_value
        with mock.patch.dict("sys.modules", winreg=winreg), \
                mock.patch.object(ca, "launch_command", return_value=[r"C:\Program Files\prherd\prherd.exe"]):
            self.assertIsNone(ca.login_item_path())
            self.assertEqual(ca.login_item(True), "opens at login")
            winreg.OpenKey.assert_called_with("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Run", 0, "set")
            winreg.SetValueEx.assert_called_once_with(key, "prherd", 0, "sz", r'"C:\Program Files\prherd\prherd.exe"')
            self.assertTrue(ca.login_item_enabled())
            winreg.QueryValueEx.assert_called_once_with(key, "prherd")
            self.assertEqual(ca.login_item(False), "no longer opens at login")
            winreg.DeleteValue.assert_called_once_with(key, "prherd")
            winreg.DeleteValue.side_effect = FileNotFoundError(2, "not there")  # already off
            self.assertEqual(ca.login_item(False), "no longer opens at login")
            winreg.QueryValueEx.side_effect = FileNotFoundError(2, "not there")
            self.assertFalse(ca.login_item_enabled())
            winreg.OpenKey.side_effect = PermissionError(13, "Access is denied")
            self.assertEqual(ca.login_item(True), "open at login FAILED: [Errno 13] Access is denied")

    def test_modes(self):
        admin, force = FakeGitHub(reactions=THUMBS, status="BLOCKED"), FakeGitHub(reactions=THUMBS)
        _, log = run(admin, "admin")
        run(force, "force")
        # Both merge now, pinned to the head the poll saw; neither queues. Admin gets past branch protection.
        self.assertEqual((admin.merges(), force.merges()), ([merged()], [merged()]))
        self.assertIn("#7: merged now (admin)", log)
        blocked = FakeGitHub(reactions=THUMBS, status="BLOCKED")
        _, log = run(blocked, "force")
        self.assertEqual(blocked.merges(), [])
        self.assertIn("#7: MERGE FAILED: not mergeable: the base branch policy prohibits the merge", log)
        for mode in ("force", "admin"):  # a conflict stops even an admin
            fake = FakeGitHub(reactions=THUMBS, status="DIRTY")
            _, log = run(fake, mode)
            self.assertEqual(fake.merges(), [])
            self.assertIn("MERGE FAILED: not mergeable: the merge commit cannot be cleanly created", log)
        behind = FakeGitHub(reactions=THUMBS, status="BEHIND")
        _, log = run(behind, "admin")
        self.assertEqual(behind.merges(), [merged()])

    def test_queue_merges_at_once_when_nothing_is_pending(self):
        for status in ("CLEAN", "HAS_HOOKS", "UNSTABLE"):  # as gh pr merge --auto did: auto-merge has nothing to wait for
            fake = FakeGitHub(reactions=THUMBS, status=status)
            _, log = run(fake)
            self.assertEqual(fake.merges(), [merged()], status)
            self.assertIn("#7: merged now (checks already passed)", log)

    def test_merge_queue(self):
        # A base branch that requires a merge queue: Queue and Force join it; only Admin merges past it.
        for mode, says in (("", "merge queued behind required checks"),
                           ("force", "not merged — will be added to the merge queue for main when ready")):
            fake = FakeGitHub(reactions=THUMBS, queue=True, status="CLEAN")
            _, log = run(fake, mode)
            self.assertEqual(fake.merges(), [queued()], mode)
            self.assertIn(f"#7: {says}", log)
        fake = FakeGitHub(reactions=THUMBS, queue=True)
        run(fake, "admin")
        self.assertEqual(fake.merges(), [merged()])
        # Already in it: nothing to do. An older GitHub Enterprise Server without merge queues is asked again.
        fake = FakeGitHub(reactions=THUMBS)
        fake.answer = lambda host, what, payload: response(200, {"data": {"repository": {"pullRequest": {
            "id": "PR_7", "state": "OPEN", "mergeStateStatus": "BLOCKED", "baseRefName": "main", "isInMergeQueue": True,
            "isMergeQueueEnabled": True}}}}) if what == "graphql merge state" else FakeGitHub.answer(fake, host, what, payload)
        for mode, says in (("", "merge queued behind required checks"), ("force", "not merged — already in the merge queue")):
            _, log = run(fake, mode)
            self.assertIn(f"#7: {says}", log)
        self.assertEqual(fake.merges(), [])
        old = FakeGitHub(reactions=THUMBS)
        old.answer = lambda host, what, payload: response(200, {"errors": [
            {"message": "Field 'isInMergeQueue' doesn't exist on type 'PullRequest'"}]}) \
            if what == "graphql merge state" and "isInMergeQueue" in old.last else FakeGitHub.answer(old, host, what, payload)
        send = old.__call__
        old_send = lambda method, url, body=None, headers=None: (setattr(old, "last", (body or b"").decode()),
                                                                  send(method, url, body, headers))[1]
        with mock.patch.object(ca, "send", old_send):
            logs = []
            ca.poll(REPO, logs.append, lambda: "")
        self.assertEqual([what for what, _ in old.calls].count("graphql merge state"), 2)
        self.assertEqual(old.merges(), [queued()])

    def test_auto_fallback_only_on_auto_merge_error(self):
        fake = FakeGitHub(reactions=THUMBS, auto_error="Auto merge is not allowed for this repository")
        _, log = run(fake)
        self.assertEqual(fake.merges(), [queued(), merged()])  # refused, then merged at once, still pinned
        self.assertIn("#7: merged now (auto-merge unavailable)", log)
        fake = FakeGitHub(reactions=THUMBS, auto_error="Pull request is in clean status")  # names no auto-merge
        _, log = run(fake)
        self.assertEqual(fake.merges(), [queued()])
        self.assertIn("MERGE FAILED: GraphQL: Pull request is in clean status (enablePullRequestAutoMerge)", log)
        # Merging now after the fallback still stops where gh pr merge would have.
        fake = FakeGitHub(reactions=THUMBS, auto_error="Auto merge is not allowed for this repository", status="BLOCKED")
        _, log = run(fake)
        self.assertEqual(fake.merges(), [queued()])
        self.assertIn("MERGE FAILED: not mergeable: the base branch policy prohibits the merge", log)

    def test_head_commit_guard(self):
        # Someone pushed since the poll: GitHub refuses the pinned merge, and nothing merges.
        fake = FakeGitHub(reactions=THUMBS, merge=(409, {"message": "Head branch was modified. Review and try the merge again."}))
        _, log = run(fake, "force")
        self.assertEqual(fake.merges(), [merged()])
        self.assertIn("#7: MERGE FAILED: HTTP 409: Head branch was modified. Review and try the merge again. "
                      "(https://api.github.com/repos/octo/direct-repo/pulls/7/merge)", log)

    def test_not_merged_unless_github_says_so(self):
        fake = FakeGitHub(reactions=THUMBS, merge=(200, {"merged": False, "message": "enabled auto-merge"}))
        _, log = run(fake, "force")
        self.assertIn("not merged — enabled auto-merge", log)
        fake = FakeGitHub(reactions=THUMBS)
        fake.answer = lambda host, what, payload: response(200, {"data": {"repository": {"pullRequest": {
            "id": "PR_7", "state": "MERGED", "mergeStateStatus": "UNKNOWN", "baseRefName": "main"}}}}) \
            if what == "graphql merge state" else FakeGitHub.answer(fake, host, what, payload)
        _, log = run(fake)
        self.assertIn("#7: not merged — already merged", log)
        self.assertEqual(fake.merges(), [])

    def test_failures_are_logged_and_retried(self):
        rows, log = run(FakeGitHub(fail=["graphql list"]))
        self.assertIsNone(rows)
        self.assertIn("failed to list open PRs; retrying (GraphQL: boom)", log)
        _, log = run(FakeGitHub(fail=["^GET"]))
        self.assertIn("#7: failed to fetch Codex reactions/comments; retrying", log)

    def test_listing_pages_and_names_apps_as_gh_did(self):
        fake = FakeGitHub()
        first = [dict(fake.pr(7), number=n, id=f"PR_{n}") for n in (9, 8)]
        bot = dict(fake.pr(7), author={"login": "dependabot", "__typename": "Bot"})

        def answer(host, what, payload):
            if what != "graphql list":
                return FakeGitHub.answer(fake, host, what, payload)
            page = ({"pageInfo": {"hasNextPage": True, "endCursor": "c1"}, "nodes": first} if not payload["after"] else
                    {"pageInfo": {"hasNextPage": False, "endCursor": "c2"}, "nodes": [bot, {**fake.pr(7), "author": None}]})
            return response(200, {"data": {"repository": {"pullRequests": page}}})

        fake.answer = answer
        with mock.patch.object(ca, "send", fake):
            prs = ca.open_prs(REPO)
        self.assertEqual([pr["number"] for pr in prs], [9, 8, 7, 7])
        self.assertEqual([payload["after"] for what, payload in fake.calls], [None, "c1"])
        self.assertEqual([pr["author"]["login"] for pr in prs], ["octocat", "octocat", "app/dependabot", ""])
        self.assertEqual(prs[0]["labels"], [])

    def test_rate_limits_are_waited_out_then_held(self):
        answers = [response(429, {"message": "slow down"}, {"retry-after": "3"}),
                   response(403, {"message": "You have exceeded a secondary rate limit"}),
                   response(200, ME)]
        sent = []
        send = lambda method, url, body=None, headers=None: sent.append(headers) or answers.pop(0)
        with mock.patch.object(ca, "send", send), mock.patch.object(ca.time, "sleep") as slept:
            self.assertEqual(ca.rest("github.com", "GET", "user"), ME)
        self.assertEqual(slept.call_args_list, [mock.call(3), mock.call(60)])  # retry-after, then a minute
        self.assertEqual(sent[0]["Authorization"], "Bearer test-token")
        # Out of requests for the hour: not waited out in place, but held, so nothing asks again until the reset.
        reset = int(time.time()) + 1800
        out = lambda *_: response(403, {"message": "API rate limit exceeded"},
                                  {"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(reset)})
        with mock.patch.object(ca, "send", out), mock.patch.object(ca.time, "sleep") as slept:
            with self.assertRaisesRegex(ca.GitHubError, r"^rate limited by GitHub until \d\d:\d\d$"):
                ca.rest("github.com", "GET", "user")
            slept.assert_not_called()
        with mock.patch.object(ca, "send", offline), self.assertRaisesRegex(ca.GitHubError, "rate limited"):
            ca.rest("github.com", "GET", "user")  # held: not sent
        # A refusal that isn't a rate limit fails at once.
        with mock.patch.object(ca, "send", lambda *_: response(403, {"message": "Resource not accessible by integration"})), \
                mock.patch.object(ca, "HELD", {}), mock.patch.object(ca.time, "sleep") as slept:
            with self.assertRaisesRegex(ca.GitHubError, "HTTP 403: Resource not accessible by integration"):
                ca.rest("github.com", "GET", "user")
            slept.assert_not_called()

    def test_missing_or_revoked_token(self):
        told = []
        ca.SIGNED_OUT.append(told.append)
        with mock.patch.dict(os.environ, {"GH_TOKEN": ""}), mock.patch.object(ca, "send", offline):
            with self.assertRaisesRegex(ca.Unauthorized, "^not signed in to github.com$"):
                ca.rest("github.com", "GET", "user")  # nothing to send: nothing sent
            rows, log = run(offline)
            self.assertIsNone(rows)
            self.assertIn("failed to list open PRs; retrying (not signed in to github.com)", log)
        sent = []
        revoked = lambda method, url, body=None, headers=None: sent.append(url) or response(401, {"message": "Bad credentials"})
        with mock.patch.object(ca, "send", revoked):
            for _ in range(3):  # said once, then not sent again: a poll every minute isn't a 401 every minute
                with self.assertRaisesRegex(ca.Unauthorized, "GitHub rejected the sign-in for github.com; sign in again"):
                    ca.rest("github.com", "GET", "user")
        self.assertEqual((len(sent), told), (1, ["github.com"]))
        # A saved sign-in GitHub refuses is forgotten.
        os.environ["GH_TOKEN"] = ""
        ca.save_signin("github.com", {"token": "saved", "via": "browser"})
        self.assertEqual(ca.credentials("github.com"), "saved")
        with mock.patch.object(ca, "send", revoked), self.assertRaises(ca.Unauthorized):
            ca.rest("github.com", "GET", "user")
        self.assertEqual((ca.credentials("github.com"), self.keychain), (None, {}))

    def test_expiring_tokens_are_renewed(self):
        os.environ["GH_TOKEN"] = ""
        ca.save_signin("github.com", {"token": "old", "refresh": "r1", "expires": time.time() + 3600, "via": "browser"})
        sent = []

        def send(method, url, body=None, headers=None):
            sent.append((url, body, (headers or {}).get("Authorization")))
            if url.endswith("/login/oauth/access_token"):
                return response(200, {"access_token": "new", "refresh_token": "r2", "expires_in": 28800})
            return response(401 if headers["Authorization"] == "Bearer old" else 200, ME)

        with mock.patch.object(ca, "send", send):
            self.assertEqual(ca.rest("github.com", "GET", "user"), ME)  # refused, renewed, asked again
        self.assertEqual([auth for _, _, auth in sent], ["Bearer old", None, "Bearer new"])
        self.assertEqual(dict(ca.urllib.parse.parse_qsl(sent[1][1].decode())),
                         {"client_id": ca.CLIENT_ID, "grant_type": "refresh_token", "refresh_token": "r1"})
        self.assertEqual(ca.load_signin("github.com")["refresh"], "r2")
        # About to expire: renewed before it's sent. A spent refresh token signs out.
        ca.save_signin("github.com", {"token": "new", "refresh": "r2", "expires": time.time() + 10, "via": "browser"})
        with mock.patch.object(ca, "send", lambda *_: response(200, {"error": "bad_refresh_token"})):
            self.assertFalse(ca.refresh("github.com", "new"))
        renewed = lambda *_: response(200, {"access_token": "newer", "expires_in": 28800})
        with mock.patch.object(ca, "send", renewed):
            self.assertEqual(ca.credentials("github.com"), "newer")

    def test_send_names_what_went_wrong(self):
        with mock.patch.object(ca.OPENER, "open", side_effect=TimeoutError()):
            with self.assertRaisesRegex(ca.GitHubError, "^GitHub didn't answer in 120s$"):
                SEND("GET", "https://api.github.com/user")
        with mock.patch.object(ca.OPENER, "open", side_effect=ca.urllib.error.URLError("Name or service not known")):
            with self.assertRaisesRegex(ca.GitHubError, "^can't reach api.github.com: Name or service not known$"):
                SEND("GET", "https://api.github.com/user")
        with mock.patch.object(ca.OPENER, "open") as opened:
            SEND("GET", "https://api.github.com/user")
        self.assertEqual(opened.call_args.kwargs, {"timeout": 120})
        # A redirect to another host doesn't take the token with it.
        handler = ca.SameHostRedirects()
        req = ca.urllib.request.Request("https://api.github.com/a", headers={"Authorization": "Bearer t"})
        same = handler.redirect_request(req, None, 302, "Found", {}, "https://api.github.com/b")
        other = handler.redirect_request(req, None, 302, "Found", {}, "https://objects.example/b")
        self.assertEqual((same.get_header("Authorization"), other.get_header("Authorization")), ("Bearer t", None))

    def test_packaged_app_finds_the_systems_ca_roots(self):
        missing = ca.ssl.DefaultVerifyPaths(None, None, "SSL_CERT_FILE", "/nowhere/cert.pem", "SSL_CERT_DIR", "/nowhere")
        with tempfile.NamedTemporaryFile() as roots, mock.patch.object(ca, "CA_FILES", ("/nowhere/a.crt", roots.name)), \
                mock.patch.object(ca.ssl, "create_default_context") as context:
            with mock.patch.object(ca.ssl, "get_default_verify_paths", return_value=missing):
                ca.tls()
            context.return_value.load_verify_locations.assert_called_once_with(roots.name)
            context.reset_mock()
            ca.tls()  # OpenSSL found its own: left as it is
            context.return_value.load_verify_locations.assert_not_called()

    def test_ssh_over_the_https_port_is_github_com(self):
        # GitHub's SSH-over-443 setup: Host github.com, Hostname ssh.github.com. Its API is still github.com's.
        fake = FakeGitHub()
        with mock.patch.object(ca, "send", fake), mock.patch.object(ca, "ssh_hostname", lambda alias: "ssh.github.com"):
            self.assertEqual(ca.resolve("git@github.com:acme/repo.git"), "github.com/acme/repo")
            self.assertEqual(ca.resolve("ssh://git@ssh.github.com:443/acme/repo.git"), "github.com/acme/repo")
            with tempfile.TemporaryDirectory() as d:
                subprocess.run(["git", "-C", d, "init", "-q"], check=True)
                subprocess.run(["git", "-C", d, "remote", "add", "origin", "git@github.com:acme/local.git"], check=True)
                self.assertEqual(ca.resolve(d), "github.com/acme/local")

    def test_requests_that_merge_are_sent_once(self):
        # A rate limit on the merge itself: no waiting it out and sending it again, when the repo may have been
        # removed or set inactive meanwhile. The next poll looks again first.
        for mode in ("force", ""):
            fake, sent = FakeGitHub(reactions=THUMBS), []
            ca.HELD.clear()  # each mode on its own

            def send(method, url, body=None, headers=None, fake=fake, sent=sent):
                answer = fake(method, url, body, headers)
                what = fake.calls[-1][0]
                if what == "graphql enable auto" or what.startswith("PUT ") and what.endswith("/merge"):
                    sent.append(what)
                    return response(429, {"message": "slow down"}, {"retry-after": "1"})
                return answer

            with self.subTest(mode=mode), mock.patch.object(ca, "send", send), mock.patch.object(ca.time, "sleep"):
                said = ca.merge(REPO, fake.pr(7), mode, live=lambda sent=sent: not sent)
                self.assertEqual(len(sent), 1, sent)
                self.assertEqual(said, "MERGE FAILED: rate limited by GitHub; not merging until the next poll")

    def test_no_auto_merge_once_the_repo_stops_being_watched(self):
        # Removed or set inactive while GitHub was asked for the merge state: nothing that merges is sent after.
        for mode, kw in (("", {}), ("", {"queue": True}), ("force", {"queue": True}),
                         ("", {"auto_error": "Pull request Auto merge is not allowed for this repository"})):
            fake = FakeGitHub(reactions=THUMBS, **kw)
            live = lambda: not any(what == "graphql merge state" for what, _ in fake.calls)
            with mock.patch.object(ca, "send", fake):
                said = ca.merge(REPO, fake.pr(7), mode, live)
            self.assertEqual((said, fake.merges()), ("no longer watched; not merging", []), (mode, kw))

    def test_a_token_one_host_refuses_still_works_on_another(self):
        os.environ["GH_ENTERPRISE_TOKEN"] = "shared"
        send = lambda method, url, body=None, headers=None: response(401 if "one.example" in url else 200, ME)
        with mock.patch.object(ca, "send", send):
            with self.assertRaises(ca.Unauthorized):
                ca.rest("one.example", "GET", "user")
            self.assertEqual(ca.rest("two.example", "GET", "user"), ME)
            self.assertIsNone(ca.credentials("one.example"))

    def test_a_401_for_a_token_already_replaced_signs_nothing_out(self):
        # Signed out and in again while a request with the old token was on its way: its 401 is about that token.
        os.environ["GH_TOKEN"] = ""
        ca.save_signin("github.com", {"token": "old", "via": "browser"})
        told, sent = [], []
        ca.SIGNED_OUT.append(told.append)

        def send(method, url, body=None, headers=None):
            sent.append(headers["Authorization"])
            if headers["Authorization"] == "Bearer old":
                ca.save_signin("github.com", {"token": "new", "via": "browser"})
                return response(401, {"message": "Bad credentials"})
            return response(200, ME)

        with mock.patch.object(ca, "send", send):
            self.assertEqual(ca.rest("github.com", "GET", "user"), ME)
        self.assertEqual((sent, told), (["Bearer old", "Bearer new"], []))
        self.assertNotIn("github.com", ca.REFUSED)
        self.assertEqual((ca.credentials("github.com"), ca.load_signin("github.com")["token"]), ("new", "new"))

    def test_accounts_keep_their_own_sign_ins_refusals_and_rate_limits(self):
        # The web version's accounts: each request goes out with the account in use's token, and a 401 or a rate
        # limit for one leaves the host's own sign-in, and $GH_TOKEN, alone.
        with ca.as_account("work"):
            self.assertEqual(ca.env_token("github.com"), (None, None))
            ca.save_signin("github.com", {"token": "work-token", "via": "browser"})
        self.assertEqual(set(self.keychain), {"github.com@work"})
        sent = []

        def send(method, url, body=None, headers=None):
            sent.append(headers["Authorization"])
            if headers["Authorization"] == "Bearer work-token":
                return response(401, {"message": "Bad credentials"})
            return response(200, ME)

        with mock.patch.object(ca, "send", send):
            with ca.as_account("work"), self.assertRaises(ca.Unauthorized):
                ca.rest("github.com", "GET", "user")
            self.assertEqual(ca.rest("github.com", "GET", "user"), ME)
        self.assertEqual(sent, ["Bearer work-token", "Bearer test-token"])
        self.assertEqual((ca.REFUSED, ca.SIGNINS["github.com@work"]), ({"github.com@work"}, None))
        ca.HELD["github.com@work"] = time.time() + 600
        with ca.as_account("work"), self.assertRaisesRegex(ca.GitHubError, "^rate limited"):
            ca.held("github.com")
        ca.held("github.com")  # not the host's own

    def test_a_newer_sign_in_in_the_file_wins_over_an_older_keychain_one(self):
        os.environ["GH_TOKEN"] = ""
        ca.save_signin("github.com", {"token": "old", "via": "browser"})
        refusing = lambda action, host, secret=None: None if action == "save" else self.fake_keychain(action, host, secret)
        with mock.patch.object(ca, "keychain", refusing):  # locked by now: the new one goes in the file
            ca.save_signin("github.com", {"token": "new", "via": "browser"})
        self.assertIn("github.com", ca.token_file())
        ca.SIGNINS.clear()  # the next start
        self.assertEqual((ca.load_signin("github.com")["token"], ca.load_signin("github.com")["where"]), ("new", ca.TOKENS))
        # The old one is still in the keychain behind it: a sign-out that can't remove it says so.
        self.keychain_stuck = True
        with self.assertRaisesRegex(ca.SignInFailed, f"^Couldn't remove the saved sign-in from {ca.WHERE},"):
            ca.sign_out("github.com")
        self.assertNotIn("github.com", ca.token_file())
        self.keychain_stuck = False

    def test_sign_out_fails_closed_on_a_locked_keyring(self):
        # secret-tool clear exits 1 both for "nothing there" and for a locked keyring or no D-Bus session; only an
        # empty stderr means gone. A sign-in that may be in the keychain then stays; one kept in the file doesn't.
        locked = subprocess.CompletedProcess([], 1, "", "Cannot get secret of a locked object")
        with mock.patch.object(ca, "keychain", KEYCHAIN), mock.patch.object(ca.sys, "platform", "linux"), \
                mock.patch("shutil.which", return_value="/usr/bin/secret-tool"), \
                mock.patch.object(ca, "run_quiet", return_value=locked):
            ca.SIGNINS["github.com"] = {"token": "kept", "via": "browser", "where": ca.WHERE}
            with self.assertRaisesRegex(ca.SignInFailed, "^Couldn't remove the saved sign-in from your keyring"):
                ca.sign_out("github.com")
            self.assertEqual(ca.SIGNINS["github.com"]["token"], "kept")
            ca.write_token_file({"ghe.example": "secret"})
            ca.SIGNINS["ghe.example"] = {"token": "filed", "via": "pasted", "where": ca.TOKENS}
            # Kept in the file, but an older one may sit in the keychain behind it: still stuck. The file's goes.
            with self.assertRaisesRegex(ca.SignInFailed, "^Couldn't remove the saved sign-in from your keyring"):
                ca.sign_out("ghe.example")
            self.assertEqual((ca.token_file(), ca.SIGNINS["ghe.example"]["token"]), ({}, "filed"))

    def test_sign_out_keeps_a_sign_in_it_cant_remove(self):
        os.environ["GH_TOKEN"] = ""
        ca.save_signin("github.com", {"token": "kept", "via": "browser"})
        self.keychain_stuck = True
        with self.assertRaisesRegex(ca.SignInFailed, f"^Couldn't remove the saved sign-in from {ca.WHERE}, so it's"
                                                     " still signed in.$"):
            ca.sign_out("github.com")
        self.assertEqual(ca.credentials("github.com"), "kept")
        # A 401 for it: refused for the rest of this run, and the log says it's still saved, without the token.
        revoked = lambda method, url, body=None, headers=None: response(401, {"message": "Bad credentials"})
        with mock.patch.object(ca, "send", revoked), self.assertRaises(ca.Unauthorized) as e:
            ca.rest("github.com", "GET", "user")
        self.assertIn(f"couldn't remove the saved sign-in from {ca.WHERE}", str(e.exception))
        self.assertNotIn("kept", str(e.exception))
        self.assertIsNone(ca.credentials("github.com"))
        self.keychain_stuck = False
        # Kept in the file, which can't be rewritten: the same.
        with mock.patch.object(ca, "keychain", side_effect=lambda action, *_: True if action == "delete" else None):
            ca.save_signin("ghe.example", {"token": "filed", "via": "pasted"})
            with mock.patch.object(ca, "write_token_file", side_effect=OSError("read-only")), \
                    self.assertRaisesRegex(ca.SignInFailed, f"^Couldn't remove the saved sign-in from {re.escape(ca.TOKENS)},"):
                ca.sign_out("ghe.example")
            self.assertEqual(ca.credentials("ghe.example"), "filed")
        # No keychain on this machine at all: nothing was kept there, so there's nothing to remove.
        with mock.patch.object(ca.sys, "platform", "linux"), mock.patch("shutil.which", return_value=None):
            self.assertTrue(KEYCHAIN("delete", "github.com"))

    def test_errors_read_as_gh_worded_them(self):
        url = "https://api.github.com/repos/o/r"
        self.assertEqual(ca.error_text(404, url, b'{"message": "Not Found"}'), f"HTTP 404: Not Found ({url})")
        self.assertEqual(ca.error_text(502, url, b"<html>"), f"HTTP 502: Bad Gateway ({url})")
        self.assertEqual(ca.error_text(422, url, b'{"message": "Validation Failed", "errors": [{"code": "already_exists"}]}'),
                         f"HTTP 422: Validation Failed ({url}); already_exists")
        with mock.patch.object(ca, "send", lambda *_: response(200, {"errors": [{"message": "a", "path": ["x", 0]},
                                                                                 {"message": "b"}]})):
            with self.assertRaises(ca.GitHubError) as e:
                ca.graphql("github.com", "query{x}")
        self.assertEqual((str(e.exception), e.exception.messages), ("GraphQL: a (x.0); b", ["a", "b"]))

    def device_flow(self, *answers, start=None):
        """sign_in() against GitHub's device flow answering each check with the next of answers.
        Returns (what it returned or the SignInFailed message, every request sent, the waits asked for)."""
        start = start or {"device_code": "dc", "user_code": "WDJB-MJHT", "verification_uri": "https://github.com/login/device",
                          "expires_in": 900, "interval": 5}
        polls, sent, waits, shown = list(answers), [], [], []

        def send(method, url, body=None, headers=None):
            fields = dict(ca.urllib.parse.parse_qsl(body.decode())) if body and url.endswith(("code", "token")) else None
            sent.append((url, fields))
            if url.endswith("/login/device/code"):
                return response(200, start)
            if url.endswith("/login/oauth/access_token"):
                return response(200, polls.pop(0))
            return FakeGitHub()(method, url, body, headers)

        os.environ["GH_TOKEN"] = ""
        with mock.patch.object(ca, "send", send):
            try:
                result = ca.sign_in("github.com", lambda code, url: shown.append((code, url)),
                                    lambda seconds: waits.append(seconds) or (seconds == "cancel"))
            except ca.SignInFailed as e:
                result = str(e)
        return result, sent, waits, shown

    def test_device_flow_signs_in(self):
        who, sent, waits, shown = self.device_flow({"error": "authorization_pending"}, {"error": "slow_down", "interval": 10},
                                                   {"access_token": "gho_x", "token_type": "bearer", "scope": "repo,workflow"})
        self.assertEqual(who, {"login": "watcher", "via": "browser", "scopes": ["repo", "workflow"], "where": "your keyring"})
        self.assertEqual(shown, [("WDJB-MJHT", "https://github.com/login/device")])
        self.assertEqual(waits, [5, 5, 10])  # slow_down: GitHub's new interval from then on
        self.assertEqual(sent[0], ("https://github.com/login/device/code", {"client_id": ca.CLIENT_ID, "scope": "repo workflow"}))
        self.assertEqual(sent[1][1], {"client_id": ca.CLIENT_ID, "device_code": "dc",
                                      "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
        self.assertEqual(sent[-1][0], "https://api.github.com/user")  # checked before it's called signed in
        self.assertEqual(ca.load_signin("github.com")["token"], "gho_x")
        self.assertNotIn("gho_x", pathlib.Path(ca.TOKENS).read_text() if os.path.exists(ca.TOKENS) else "")

    def test_device_flow_says_why_it_failed(self):
        for answer, says in (({"error": "access_denied"}, "Sign-in was declined on GitHub."),
                             ({"error": "expired_token"}, "The code expired before it was entered. Start again for a new one."),
                             ({"error": "device_flow_disabled"}, "prherd's GitHub app can't sign in this way right now. "
                                                                 "Paste a token instead."),
                             ({"error": "incorrect_device_code", "error_description": "The device_code provided is not valid."},
                              "GitHub didn't sign you in: The device_code provided is not valid.")):
            result, _, _, _ = self.device_flow(answer)
            self.assertEqual(result, says, answer)
            self.assertIsNone(ca.load_signin("github.com"))
        result, _, _, _ = self.device_flow(start={"error": "device_flow_disabled"})
        self.assertEqual(result, "prherd's GitHub app can't sign in this way right now. Paste a token instead.")
        # Out of time by its own clock too, if GitHub never says so.
        with mock.patch.object(ca.time, "monotonic", side_effect=[0, 1000]):
            result, _, _, _ = self.device_flow({"error": "authorization_pending"})
        self.assertEqual(result, "The code expired before it was entered. Start again for a new one.")
        os.environ["GH_TOKEN"] = ""
        with mock.patch.object(ca, "send", mock.Mock(side_effect=ca.GitHubError("can't reach github.com: offline"))):
            with self.assertRaisesRegex(ca.SignInFailed, "^Couldn't start signing in: can't reach github.com: offline$"):
                ca.sign_in("github.com", print, lambda _: False)

    def test_device_flow_can_be_cancelled(self):
        os.environ["GH_TOKEN"] = ""
        sent = []
        send = lambda method, url, body=None, headers=None: sent.append(url) or response(200, {
            "device_code": "dc", "user_code": "C-D", "verification_uri": "https://github.com/login/device", "interval": 5})
        with mock.patch.object(ca, "send", send), self.assertRaisesRegex(ca.SignInFailed, "^Sign-in cancelled.$"):
            ca.sign_in("github.com", lambda *_: None, lambda seconds: True)
        self.assertEqual(sent, ["https://github.com/login/device/code"])  # never asked for the token

    def test_pasted_token_and_gh_signin(self):
        os.environ["GH_TOKEN"] = ""
        for junk in ("", "  ", "two words"):
            with self.assertRaisesRegex(ca.SignInFailed, "doesn't look like a token"):
                ca.use_token("github.com", junk)
        with mock.patch.object(ca, "send", FakeGitHub()):
            self.assertEqual(ca.use_token("ghe.example", " ghp_x \n")["login"], "watcher")
        self.assertEqual(ca.load_signin("ghe.example")["token"], "ghp_x")
        refused = lambda *_: response(401, {"message": "Bad credentials"})
        with mock.patch.object(ca, "send", refused), self.assertRaisesRegex(ca.SignInFailed, "^GitHub didn't accept that token"):
            ca.use_token("github.com", "ghp_bad")
        self.assertIsNone(ca.load_signin("github.com"))  # not kept
        gh = subprocess.CompletedProcess([], 0, "gho_from_gh\n", "")
        with mock.patch.object(ca, "find_gh", return_value="/usr/bin/gh"), mock.patch("subprocess.run", return_value=gh) as ran, \
                mock.patch.object(ca, "send", FakeGitHub()):
            self.assertEqual(ca.use_gh("github.com")["via"], "gh")
        self.assertEqual(ran.call_args.args[0], ["/usr/bin/gh", "auth", "token", "--hostname", "github.com"])
        with mock.patch.object(ca, "find_gh", return_value=None), self.assertRaisesRegex(ca.SignInFailed, "gh isn't signed in"):
            ca.use_gh("github.com")
        with mock.patch.object(ca, "find_gh", return_value="/usr/bin/gh"), \
                mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 1, "", "not logged in")):
            self.assertIsNone(ca.gh_token("github.com"))

    def test_sign_ins_are_kept_in_the_keychain_or_a_private_file(self):
        os.environ["GH_TOKEN"] = ""
        ca.save_signin("github.com", {"token": "kc", "via": "browser"})
        self.assertEqual(list(self.keychain), ["github.com"])
        self.assertFalse(os.path.exists(ca.TOKENS))
        self.assertEqual(ca.load_signin("github.com")["where"], ca.WHERE)
        # No keychain to use: a file only this user can read, written that way from the start.
        with mock.patch.object(ca, "keychain", side_effect=lambda action, *_: True if action == "delete" else None):
            ca.save_signin("ghe.example", {"token": "file", "via": "pasted"})
            self.assertEqual(os.stat(ca.TOKENS).st_mode & 0o777, 0o600)
            ca.SIGNINS.clear()
            self.assertEqual((ca.load_signin("ghe.example")["token"], ca.load_signin("ghe.example")["where"]),
                             ("file", ca.TOKENS))
            ca.sign_out("ghe.example")
            self.assertIsNone(ca.load_signin("ghe.example"))
        ca.sign_out("github.com")
        self.assertEqual((self.keychain, ca.credentials("github.com")), ({}, None))
        # The settings file never holds one.
        with mock.patch.object(ca, "CONFIG", f"{self.home.name}/prherd.json"):
            ca.save_settings(ca.load_settings())
            self.assertNotIn("kc", pathlib.Path(ca.CONFIG).read_text())

    def test_keychain_commands_never_put_the_secret_in_an_argument(self):
        real = KEYCHAIN
        done = lambda out="": subprocess.CompletedProcess([], 0, out, "")
        with mock.patch.object(ca.sys, "platform", "darwin"), mock.patch.object(ca, "run_quiet") as ran:
            ran.side_effect = [done(), done("s3cret\n")]
            self.assertTrue(real("save", "github.com", "s3cret"))
        argv, stdin = ran.call_args_list[0].args
        self.assertEqual(argv, ["/usr/bin/security", "-i"])
        self.assertIn("-w s3cret", stdin)
        self.assertTrue(all("s3cret" not in " ".join(call.args[0]) for call in ran.call_args_list))
        with mock.patch.object(ca.sys, "platform", "linux"), mock.patch.object(ca.shutil, "which", return_value="/usr/bin/secret-tool"), \
                mock.patch.object(ca, "run_quiet") as ran:
            ran.side_effect = [done(), done("s3cret")]
            self.assertTrue(real("save", "github.com", "s3cret"))
            self.assertEqual(ran.call_args_list[0].args, (["/usr/bin/secret-tool", "store", "--label=prherd: github.com",
                                                           "service", "prherd", "host", "github.com"], "s3cret"))
            ran.side_effect = [subprocess.CompletedProcess([], 1, "", "")]
            self.assertEqual(real("read", "github.com"), "")  # nothing saved
            ran.side_effect = [None]
            self.assertIsNone(real("read", "github.com"))  # no keyring running: fall back to the file
        with mock.patch.object(ca.sys, "platform", "linux"), mock.patch.object(ca.shutil, "which", return_value=None):
            self.assertIsNone(real("read", "github.com"))

    def test_headless_needs_a_sign_in(self):
        os.environ["GH_TOKEN"] = ""
        with mock.patch.object(ca, "send", offline), self.assertRaises(SystemExit) as e:
            ca.main(["--headless", "octo/direct-repo"])
        self.assertEqual(str(e.exception), "not signed in to github.com: set GH_TOKEN, or sign in from the window")
        with mock.patch.object(ca, "send", offline), self.assertRaises(SystemExit) as e:
            ca.main(["--headless", "ghe.example/o/r"])
        self.assertEqual(str(e.exception), "not signed in to ghe.example: set GH_ENTERPRISE_TOKEN, or sign in from the window")

    def test_rest_listings_follow_every_page(self):
        pages = {"https://api.github.com/repos/o/r/issues/7/comments?per_page=100":
                 ([{"id": 1}], '<https://api.github.com/repositories/9/issues/7/comments?page=2>; rel="next", <x>; rel="last"'),
                 "https://api.github.com/repositories/9/issues/7/comments?page=2": ([{"id": 2}], "")}
        asked = []

        def send(method, url, body=None, headers=None):
            asked.append(url)
            items, link = pages[url]
            return response(200, items, {"link": link} if link else {})

        with mock.patch.object(ca, "send", send):
            self.assertEqual(ca.api("github.com", "repos/o/r/issues/7/comments?per_page=100"), [{"id": 1}, {"id": 2}])
        self.assertEqual(asked, list(pages))

    def test_version(self):
        with self.assertRaises(SystemExit), mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            ca.parse(["--version"])
        self.assertEqual(out.getvalue().strip(), f"prherd {ca.__version__}")

    def test_request_review_posts_comment(self):
        fake = FakeGitHub()
        with mock.patch.object(ca, "send", fake):
            self.assertEqual(ca.request_review(REPO, "7"), "asked Codex for a review")
        self.assertEqual(fake.calls, [("POST repos/octo/direct-repo/issues/7/comments", {"body": "@codex review"})])
        with mock.patch.object(ca, "send", FakeGitHub(fail=["comments"])):
            self.assertTrue(ca.request_review(REPO, "7").startswith("review request FAILED: HTTP 422: boom"))

    def settle(self, root, done, what="the window never settled"):
        """Pump the window until done() is true."""
        deadline = time.time() + 10
        while not done():
            self.assertLess(time.time(), deadline, what)
            root.update()
            time.sleep(0.01)

    def texts(self, widget):
        """The text of every label under widget, in the order they were made."""
        from tkinter import ttk
        own = [str(widget.cget("text"))] if isinstance(widget, ttk.Label) and str(widget.cget("text")) else []
        return own + [text for child in widget.winfo_children() for text in self.texts(child)]

    def test_merge_sheet_merges_exactly_what_it_lists(self):
        other = "0123456789abcdef0123456789abcdef01234567"
        more = [{"number": 8, "labels": [{"name": "do-not-merge"}]}, {"number": 9, "headRefOid": other}]
        # Queue merges like Force here, without auto-merge. Only Admin bypasses branch protection, and the sheet
        # says which; to GitHub the two are the same request, which an admin's account is let past protection with.
        for mode, says in (("", "Queue mode"), ("force", "Force mode"), ("admin", "Admin mode")):
            fake = FakeGitHub(more=more)

            def check(root, tree, buttons, wait_for):
                app = root.app
                wait_for("Awaiting Codex")  # no go-ahead: Merge now doesn't wait for one
                app.mode_var.set(mode)
                app.control(mode=mode)
                tree.selection_set([f"{REPO}#{n}" for n in (7, 8, 9)])
                app.merge_now()
                said = self.texts(app.sheet.top)
                self.assertIn("Merge 2 pull requests now?", said)
                self.assertIn(says, said)
                bypasses = any("bypass" in text and "still applies" not in text for text in said)
                self.assertEqual(bypasses, mode == "admin")
                self.assertLessEqual({HEAD[:7], other[:7], "#8"}, set(said))
                self.assertEqual(app.sheet.merge_button.cget("text"), "Merge 2 now")
                app.sheet.merge_button.invoke()
                self.assertIsNone(app.sheet)
                self.settle(root, lambda: len(fake.merges()) == 2, "never merged")

            with mock.patch.object(ca.MergeSheet, "ARMED", 0):  # nobody here double-clicks
                self.window(fake, check)
            self.assertEqual(fake.merges(), [merged(7, HEAD), merged(9, other)], mode)

    def test_merge_now_stops_for_a_repo_set_inactive_since(self):
        fake = FakeGitHub(reactions=THUMBS)

        def check(root, tree, buttons, wait_for):
            app = root.app
            wait_for("Thumbs up")
            tree.selection_set(ROW)
            app.merge_now()
            with mock.patch.object(app, "bg") as later:  # confirmed, but its worker hasn't got to the merge
                app.sheet.merge_button.invoke()
            app.set_active([REPO], False)
            later.call_args.args[0](*later.call_args.args[1:])
            self.logged(root, "no longer watched; not merging")

        with mock.patch.object(ca.MergeSheet, "ARMED", 0):
            self.window(fake, check)
        self.assertEqual(fake.merges(), [])

    def test_merge_sheet_cancels_unless_merge_has_the_focus(self):
        fake = FakeGitHub(reactions=THUMBS)

        def check(root, tree, buttons, wait_for):
            app = root.app
            wait_for("Thumbs up")
            tree.selection_set(ROW)
            for key in ("<Return>", "<Escape>"):
                app.merge_now()
                root.update()
                sheet = app.sheet
                self.assertEqual(str(root.grab_current()), str(sheet.top))  # the main window waits behind it
                self.assertEqual(str(sheet.top.focus_lastfor()), str(sheet.cancel_button))  # Cancel is the default
                sheet.top.focus_lastfor().focus_force()  # the app has the focus, as it does with someone at it
                sheet.top.event_generate(key)
                self.assertIsNone(app.sheet)
                self.assertFalse(sheet.top.winfo_exists())
                self.assertIsNone(root.grab_current())
            app.merge_now()
            root.update()
            sheet = app.sheet
            sheet.merge_button.focus_force()  # Tab, or a click: only then does Return merge
            sheet.top.event_generate("<Return>")
            sheet.merge_button.invoke()
            self.assertIs(app.sheet, sheet)  # but not this soon after it opened: that's a double click landing on it
            root.update()
            self.assertEqual(fake.merges(), [])
            sheet.opened -= sheet.ARMED
            sheet.top.event_generate("<Return>")
            self.assertIsNone(app.sheet)
            self.settle(root, fake.merges, "never merged")

        self.window(fake, check)
        self.assertEqual(fake.merges(), [merged()])

    def test_detail_panel_shows_the_selected_pr(self):
        fake = FakeGitHub(reactions=THUMBS, auto={"enabledAt": AFTER}, more=[{"number": 8, "headRefName": "fix/cart"}])
        other = f"{REPO}#8"

        def check(root, tree, buttons, wait_for):
            from tkinter import font
            app, detail = root.app, root.app.detail
            up = lambda: str(detail.frame) in map(str, app.body.panes())
            wait_for("Thumbs up")
            root.update()
            self.assertFalse(up())  # nothing selected: no pane
            tree.selection_set(ROW)
            root.update()
            self.assertTrue(up())
            pr, said = app.prs[ROW], self.texts(detail.frame)
            self.assertEqual(detail.card_title.cget("text"), "Cleared — queued to merge")
            for text in ("octo/direct-repo", "#7", "t", "main", *ca.headline(pr, "👍")[1:],
                         *(text for _, *texts in ca.readiness(pr, "👍") for text in texts if text)):
                self.assertIn(text, said)
            # The times poll() looked up reach the timeline, through the events queue.
            self.assertEqual(app.details[REPO][7]["cleared_at"], AFTER)
            now = time.time()
            self.assertTrue(ca.when(PUSHED, now))
            self.assertEqual([(what.cget("text"), at.cget("text")) for row, _, _, what, at in detail.events
                              if row.winfo_manager()],
                             [("Head bfd4fae pushed", ca.when(PUSHED, now)),
                              ("Codex gave a thumbs-up", ca.when(AFTER, now)),
                              ("Auto-merge queued behind checks", ca.when(AFTER, now))])
            self.assertEqual(detail.hold.cget("text"), "Don't merge")
            self.assertTrue(detail.merge.instate(["!disabled"]))

            tree.selection_set([ROW, other])
            root.update()
            self.assertFalse(up())  # several: the selection bar has their actions
            tree.selection_set(other)
            root.update()
            self.assertTrue(up())
            self.assertEqual((detail.number.cget("text"), detail.branch.cget("text")), ("#8", "fix/cart"))
            buttons["Close"].invoke()
            root.update()
            self.assertEqual((tree.selection(), up()), ((), False))

            # A window too narrow to keep the PR column beside the pane goes without it, and gets it back when widened.
            tree.selection_set(ROW)
            root.update()
            app.body.sashpos(0, 440)
            root.geometry("800x500")
            self.settle(root, lambda: not up(), "the pane stayed in a narrow window")
            app.body.sashpos(0, 232)
            root.geometry("1180x720")
            self.settle(root, up, "the pane never came back")
            default = font.nametofont("TkDefaultFont")
            cut = ca.elide("a title that goes on " * 9, default, 120)
            self.assertTrue(cut.endswith("…") and default.measure(cut) <= 120, cut)
            self.assertEqual(ca.elide("short", default, 500), "short")

        self.window(fake, check)

    def test_detail_panel_buttons_obey_the_verdict(self):
        fake = StatefulGitHub(reactions=THUMBS, labels=["do-not-merge"])

        def held(root, tree, buttons, wait_for):
            app, detail = root.app, root.app.detail
            wait_for("Don't merge")
            tree.selection_set(ROW)
            root.update()
            self.assertEqual(detail.card_title.cget("text"), "Held — won't merge")
            self.assertEqual(detail.hold.cget("text"), "Allow merge")
            self.assertTrue(detail.merge.instate(["disabled"]))
            detail.merge.invoke()
            self.assertIsNone(app.sheet)  # Merge now is off: it asked nothing
            # poll() looks nothing up for a held PR, and the timeline says so.
            self.assertEqual(app.details[REPO], {})
            self.assertEqual((detail.blank.winfo_manager(), detail.blank.cget("text")),
                             ("pack", "Not looked up while the pull request is held."))
            detail.hold.invoke()
            wait_for("Thumbs up")
            root.update()
            self.assertEqual(detail.hold.cget("text"), "Don't merge")
            self.assertEqual(detail.blank.winfo_manager(), "")
            self.assertTrue(detail.merge.instate(["!disabled"]))
            detail.merge.invoke()
            self.assertIn("Merge this pull request now?", self.texts(app.sheet.top))
            app.sheet.cancel_button.invoke()

        self.window(fake, held)
        self.assertEqual((fake.labels, fake.merges()), ([], []))

        def conflicting(root, tree, buttons, wait_for):
            detail = root.app.detail
            wait_for("Merge conflict")
            tree.selection_set(ROW)
            root.update()
            self.assertEqual(detail.card_title.cget("text"), "Blocked by a merge conflict")
            self.assertEqual(detail.hold.cget("text"), "Don't merge")
            self.assertTrue(detail.merge.instate(["disabled"]))

        self.window(FakeGitHub(mergeable="CONFLICTING"), conflicting)

    def test_detail_panel_can_draw_every_check_and_event(self):
        pr = {"number": 7, "headRefOid": HEAD, "baseRefName": "main", "autoMergeRequest": {"enabledAt": AFTER}}
        detail = {"pushed": PUSHED, "reviewing_at": AFTER, "cleared_at": AFTER}
        for v in ca.VERDICTS:
            for kind in ({}, {"isDraft": True}, {"mergeable": "UNKNOWN"}, {"autoMergeRequest": None}):
                tones = [tone for tone, _, _ in ca.readiness(dict(pr, **kind), v)]
                tones += [ca.headline(dict(pr, **kind), v, merging)[0] for merging in (True, False)]
                for tone in tones:
                    self.assertTrue(tone in ca.Detail.MARKS or tone == "hold", tone)  # only the card is ever "hold"
                    for palette in ca.PALETTE.values():
                        self.assertLessEqual({f"{tone}-fg", f"{tone}-bg"}, set(palette))
            self.assertEqual({tone for _, tone, _ in ca.timeline(pr, v, detail)} - {"none"},
                             {"warn", "acc"} | ({"ok"} if v in ca.GO_AHEADS else set()))
        self.assertLessEqual(set(ca.Detail.MARKS.values()), set(ca.ICONS))
        self.assertEqual(ca.inset(((0, 12, 24, 12), ("o", 12, 12, 10)), 0.5), ((6, 12, 18, 12), ("o", 12, 12, 5)))

    def test_when(self):
        noon = time.mktime((*time.localtime()[:3], 12, 0, 0, 0, 0, -1))  # today's, here
        iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(noon))
        self.assertEqual(ca.when(iso, noon + 3600), "12:00")  # today: the time of day
        self.assertEqual(ca.when(iso, noon + 3 * 86400), "3d ago")
        self.assertEqual(ca.when(iso, noon + 20 * 86400), "2w ago")
        for bad in (None, "", "yesterday"):
            self.assertEqual(ca.when(bad, noon), "")

    def test_detail_width_round_trips_and_falls_back(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ca, "CONFIG", f"{d}/s.json"):
            ca.save_settings({"detail": 400})
            self.assertEqual(ca.load_settings()["detail"], 400)
            for bad in (20, 9000, "400", True, 400.5, None):
                pathlib.Path(ca.CONFIG).write_text(json.dumps({"detail": bad}))
                self.assertEqual(ca.load_settings()["detail"], 320, bad)

    def test_cli_flags_last_for_this_run_only(self):
        # --admin once must not leave every later launch bypassing branch protection.
        def check(root, tree, buttons, wait_for):
            wait_for("Thumbs up")
            app = root.app
            self.assertEqual((app.live["mode"], app.interval), ("admin", 7))
            app.save()
            self.assertEqual({k: self.saved()[k] for k in ("mode", "interval")}, {"mode": "", "interval": 300})
            app.mode_var.set("force")  # chosen in the window: that one is saved
            app.control(mode="force")
            app.interval_var.set(90)
            app.retime()
            self.assertEqual({k: self.saved()[k] for k in ("mode", "interval")}, {"mode": "force", "interval": 90})

        with tempfile.TemporaryDirectory() as d:
            config = f"{d}/s.json"
            pathlib.Path(config).write_text(json.dumps({"mode": "", "interval": 300}))
            self.window(FakeGitHub(reactions=THUMBS), check, mode="admin", interval=7, config=config)

    def test_interval_field_survives_what_can_be_typed(self):
        def check(root, tree, buttons, wait_for):
            wait_for("Thumbs up")
            app = root.app
            for typed, seconds in (("inf", 3600), ("1e400", 3600), ("99999999999999999999", ca.MAX_INTERVAL),
                                   ("abc", 3600), ("0", 1)):
                app.interval = 3600
                app.interval_var.set(typed)
                self.assertEqual(app.seconds(), seconds, typed)
                app.retime()  # neither raises nor stops the polling
                app.schedule()
                self.assertIn(app.timer, root.tk.call("after", "info"))
                app.save()
                self.assertLessEqual(self.saved()["interval"], ca.MAX_INTERVAL)

        self.window(FakeGitHub(reactions=THUMBS), check)

    def test_worker_failures_are_logged(self):
        # gh gone after launch: a button's action fails in its thread, and says so rather than dying quietly.
        def check(root, tree, buttons, wait_for):
            wait_for("Thumbs up")
            app = root.app
            tree.selection_set(ROW)
            with mock.patch.object(ca, "send", mock.Mock(side_effect=FileNotFoundError("no gh"))):
                app.ask_codex()
                self.logged(root, "failed: FileNotFoundError('no gh')")

        self.window(FakeGitHub(reactions=THUMBS), check)

    def test_args(self):
        self.assertEqual(ca.parse(["--admin", "--force", "a/b"]).mode, "force")
        self.assertEqual((ca.parse([]).mode, ca.parse([]).interval), (None, None))  # saved settings apply
        self.assertEqual(ca.parse(["--interval", "5", "a/b", "c/d"]).repos, ["a/b", "c/d"])
        for bad in (["--interval", "0"], ["--interval", "x"], ["--unknown"]):
            with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
                ca.parse(bad)

    def test_settings_round_trip(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ca, "CONFIG", f"{d}/sub/s.json"):
            self.assertEqual(ca.load_settings(), {"repos": [], "inactive": [], "inactive_open": True,
                                                  "mode": "", "interval": 60,
                                                  "merging": True, "geometry": None, "detail": 320,
                                                  "appearance": "system",
                                                  "view": "all", "sidebar": 232, "log": True,
                                                  "notify": dict.fromkeys(ca.NOTIFY_KINDS, True), "menubar": True})
            saved = {"repos": [REPO], "inactive": [REPO], "inactive_open": False,
                     "mode": "admin", "interval": 5, "merging": False, "geometry": "800x600+0+0",
                     "detail": 400,
                     "appearance": "dark", "view": "attention", "sidebar": 300, "log": False,
                     "notify": dict(dict.fromkeys(ca.NOTIFY_KINDS, True), cleared=False), "menubar": False}
            ca.save_settings(saved)
            self.assertEqual(ca.load_settings(), saved)

    def test_bad_settings_are_not_trusted_or_overwritten(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ca, "CONFIG", f"{d}/s.json"):
            # Repos must be resolved ones: "" or a "#" would make a row the window takes for a PR, or no row at all.
            pathlib.Path(ca.CONFIG).write_text(json.dumps({
                "mode": "foo", "interval": 0, "repos": [1, "h/a/b", "a/b", "h/a/b#1", ""], "appearance": "blue"}))
            s = ca.load_settings()
            self.assertEqual((s["mode"], s["interval"], s["repos"]), ("", 60, ["h/a/b"]))  # "foo" would force-merge
            for bad in ("no", "false", 0, None, 1):  # only true, or nothing saved, means merge
                pathlib.Path(ca.CONFIG).write_text(json.dumps({"merging": bad}))
                self.assertIs(ca.load_settings()["merging"], False, bad)
            pathlib.Path(ca.CONFIG).write_text("{}")
            self.assertIs(ca.load_settings()["merging"], True)
            for bad in (10 ** 17, 86401, -5):  # past what Tk's timer can count: every launch would crash
                pathlib.Path(ca.CONFIG).write_text(json.dumps({"interval": bad}))
                self.assertEqual(ca.load_settings()["interval"], 60, bad)
            for bad in ("garbage", "800x600", 3):  # Tk raises on a geometry it can't read
                pathlib.Path(ca.CONFIG).write_text(json.dumps({"geometry": bad}))
                self.assertIsNone(ca.load_settings()["geometry"], bad)
            pathlib.Path(ca.CONFIG).write_text(json.dumps({"geometry": "900x600+-1500+40"}))  # a display to the left
            self.assertEqual(ca.load_settings()["geometry"], "900x600+-1500+40")
            self.assertEqual(s["appearance"], "system")
            for bad in ("Dark", 1, None, ["dark"]):
                pathlib.Path(ca.CONFIG).write_text(json.dumps({"appearance": bad}))
                self.assertEqual(ca.load_settings()["appearance"], "system")
            pathlib.Path(ca.CONFIG).write_text("{oops")
            with self.assertRaises(SystemExit):
                ca.load_settings()
            self.assertEqual(pathlib.Path(ca.CONFIG).read_text(), "{oops")

    def test_settings_fall_back_to_pre_rename_file(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ca, "CONFIG", f"{d}/prherd.json"):
            pathlib.Path(f"{d}/codex-automerge.json").write_text('{"repos": ["h/a/b"]}')
            self.assertEqual(ca.load_settings()["repos"], ["h/a/b"])
            self.assertFalse(pathlib.Path(f"{d}/codex-automerge.json").exists())  # moved, can't resurface
            pathlib.Path(ca.CONFIG).unlink()
            self.assertEqual(ca.load_settings()["repos"], [])

    def test_procfile(self):
        procfile = pathlib.Path(__file__).with_name("Procfile").read_text()
        self.assertIn("prherd: ./prherd.py --headless --admin owner/repo", procfile)

    def test_row_values_head_and_age(self):
        pr = {"isDraft": False, "autoMergeRequest": None, "author": None, "headRefOid": HEAD, "updatedAt": PUSHED}
        now = time.mktime(time.strptime("2026-10-26 14:17:58 UTC", "%Y-%m-%d %H:%M:%S %Z")) - time.timezone
        self.assertEqual(ca.row_values(pr, "👍", now)[3:], ("bfd4fae", "3h"))
        self.assertEqual(ca.row_values(dict(pr, headRefOid=None, updatedAt=None), "👍", now)[3:], ("", ""))

    def test_age(self):
        now = 1_800_000_000
        for seconds, shown in ((30, "now"), (120, "2m"), (3 * 3600, "3h"), (2 * 86400, "2d"), (21 * 86400, "3w"),
                               (800 * 86400, "2y"), (-300, "now")):  # the last: GitHub's clock ahead of this one
            iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - seconds))
            self.assertEqual(ca.age(iso, now), shown, iso)
        for unreadable in (None, "", "yesterday", 5):
            self.assertEqual(ca.age(unreadable, now), "")

    def test_short_drops_only_github_com(self):
        self.assertEqual(ca.short(REPO), "octo/direct-repo")
        self.assertEqual(ca.short("github.example/acme/local-repo"), "github.example/acme/local-repo")

    def test_matches_views_and_search(self):
        pr = {"number": 214, "title": "Checkout: remember the address", "headRefName": "feat/remember",
              "author": {"login": "mira-k"}}
        shown = {view: [v for v in ca.VERDICTS if ca.matches(pr, v, view, "")] for view in ca.VIEWS}
        self.assertEqual(shown, {"all": list(ca.VERDICTS), "ready": ["👍", "no major issues"], "reviewing": ["👀"],
                                 "attention": ["merge conflict", "?"], "waiting": [None], "held": ["don't merge"]})
        for query in ("checkout", "REMEMBER", "feat/", "mira", "214", "#214", "mira  checkout", " "):
            self.assertTrue(ca.matches(pr, "👍", "all", query), query)
        for query in ("cart", "#215", "mira cart"):  # every word has to be there
            self.assertFalse(ca.matches(pr, "👍", "all", query), query)
        self.assertFalse(ca.matches(pr, "👀", "ready", "checkout"))  # in the search, not in the view
        # As the fake gh lists a PR: no branch. And a deleted account's PR has no author.
        self.assertTrue(ca.matches({"number": 7, "title": "t", "author": None}, None, "waiting", "#7 t"))

    def test_kind_of(self):
        kinds = lambda log: [ca.kind_of(line) for line in log.splitlines()]
        self.assertEqual(kinds(run(FakeGitHub(reactions=THUMBS))[1]), ["poll", "codex", "merge"])
        self.assertEqual(kinds(run(FakeGitHub(reactions=[dict(THUMBS[0], content="eyes")]))[1]), ["poll", "review"])
        self.assertEqual(kinds(run(FakeGitHub())[1]), ["poll", "poll"])
        self.assertEqual(kinds(run(FakeGitHub(labels=["do-not-merge"], auto={"enabledAt": AFTER}))[1]),
                         ["poll", "poll", "merge"])
        self.assertEqual(kinds(run(FakeGitHub(mergeable="CONFLICTING"))[1]), ["poll", "conflict"])
        self.assertEqual(kinds(run(FakeGitHub(mergeable="CONFLICTING", fail=["POST .*/comments"]))[1]), ["poll", "error"])
        self.assertEqual(kinds(run(FakeGitHub(fail=["^GET"]))[1]), ["poll", "error"])
        self.assertEqual(kinds(run(FakeGitHub(fail=["graphql list"]))[1]), ["error"])
        self.assertEqual(kinds(run(FakeGitHub(reactions=THUMBS, fail=["enable auto"]))[1]), ["poll", "codex", "error"])
        for msg, kind in (("asked Codex for a review", "review"), ("review request FAILED: boom", "error"),
                          ("merged now (force)", "merge"), ("not merged — enabled auto-merge", "merge"),
                          ("can't add octo/x: boom", "error"), ("poll crashed; retrying next interval", "error"),
                          ("marked don't merge", "info"), ("branch updated", "info"), ("opened in browser", "info"),
                          # A notification's line ends with a PR's title, which doesn't get to say what kind it is.
                          ("notified: Merged #7 · Retry failed uploads", "notice"),
                          ("notified: Merge conflict on #7 · t", "notice"),
                          ("can't notify: Codex cleared #7 · t", "error")):
            self.assertEqual(ca.kind_of(msg), kind, msg)

    def test_split_log(self):
        self.assertEqual(ca.split_log(f"  {ROW}: marked don't merge; skipping"),
                         ("octo/direct-repo#7", "marked don't merge; skipping"))
        self.assertEqual(ca.split_log(f"{REPO}: failed to list open PRs; retrying (HTTP 502: boom)"),
                         ("octo/direct-repo", "failed to list open PRs; retrying (HTTP 502: boom)"))
        self.assertEqual(ca.split_log("ghe.example/a/b#3: branch updated"), ("ghe.example/a/b#3", "branch updated"))
        for msg in ("poll crashed; retrying next interval (boom)", "can't add octo/x: boom"):  # about no one PR
            self.assertEqual(ca.split_log(msg), ("", msg))

    def test_whoami(self):
        with mock.patch.object(ca, "send", FakeGitHub()):
            self.assertEqual(ca.whoami(), "watcher")
        unusable = [FakeGitHub(fail=["^GET"]), lambda *_: response(200, []), lambda *_: response(200, b""),
                    lambda *_: response(401, {"message": "Bad credentials"}), lambda *_: response(200, b"<html>")]
        for send in unusable:
            with mock.patch.object(ca, "send", send), mock.patch.object(ca, "REJECTED", set()):
                self.assertEqual(ca.whoami(), "")

    def test_every_look_can_be_drawn(self):
        # Each verdict, view and log kind names an icon and colors: all of them exist, in both palettes.
        for look in (*ca.VERDICTS.values(), *ca.VIEWS.values()):
            self.assertIn(look["icon"], ca.ICONS)
        for palette in ca.PALETTE.values():
            self.assertLessEqual({view["color"] for view in ca.VIEWS.values()}, set(palette))
            for tone in [look["tone"] for look in ca.VERDICTS.values()] + [tone for _, tone, _ in ca.KINDS]:
                self.assertLessEqual({f"{tone}-fg", f"{tone}-bg"}, set(palette))
        for name, shapes in ca.ICONS.items():
            png = ca.draw((("#4F46E5", 2, shapes),), 16, 16)
            self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n", name)
            self.assertEqual(png[16:24], (16).to_bytes(4, "big") * 2, name)  # its width and height
        self.assertEqual(ca.mix("#000000", "#FFFFFF", 0.5), "#808080")

    def test_layout_settings_round_trip_and_fall_back(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ca, "CONFIG", f"{d}/s.json"):
            layout = lambda: {key: ca.load_settings()[key] for key in ("view", "sidebar", "log")}
            ca.save_settings({"view": "attention", "sidebar": 300, "log": False})
            self.assertEqual(layout(), {"view": "attention", "sidebar": 300, "log": False})
            for bad in ({"view": "everything"}, {"view": ["all"]}, {"view": None}, {"sidebar": 20}, {"sidebar": 9000},
                        {"sidebar": "300"}, {"sidebar": True}, {"sidebar": 300.5}, {"log": "no"}, {"log": None}):
                pathlib.Path(ca.CONFIG).write_text(json.dumps(bad))
                self.assertEqual(layout(), {"view": "all", "sidebar": 232, "log": True}, bad)

    def test_window_view_and_search_filter_the_tree(self):
        conflicting = {"number": 8, "title": "Cart badge", "headRefName": "fix/cart", "mergeable": "CONFLICTING"}
        other = f"{REPO}#8"

        def check(root, tree, buttons, wait_for):
            app = root.app
            listed = lambda: list(tree.get_children(REPO)) if tree.exists(REPO) else []
            counts = lambda: {key: str(row.count.cget("text")) for key, row in app.view_rows.items()}
            wait_for("Thumbs up")
            self.assertEqual(listed(), [ROW, other])
            self.assertEqual(tree.set(other, "codex"), "Merge conflict")
            self.assertEqual(counts(), {"all": "2", "ready": "1", "reviewing": "0", "attention": "1", "waiting": "0",
                                        "held": "0"})
            app.pick_view("attention")
            self.assertEqual(listed(), [other])
            app.pick_view("held")
            self.assertEqual(listed(), [])  # a repo with nothing in the view isn't listed either
            app.pick_view("all")
            for query, found in (("CART", [other]), ("fix/", [other]), ("#7", [ROW]), ("octocat", [ROW, other]),
                                 ("nothing like it", []), ("", [ROW, other])):
                app.query.set(query)
                self.assertEqual(listed(), found, query)
            app.pick_view("ready")
            app.query.set("cart")  # both at once: the conflicting PR isn't ready
            self.assertEqual(listed(), [])
            self.assertEqual(counts()["attention"], "1")  # the counts are of the views, whatever the search

        self.window(FakeGitHub(reactions=THUMBS, more=[conflicting]), check)

    def test_window_selection_bar_and_countdown(self):
        other = f"{REPO}#8"

        def check(root, tree, buttons, wait_for):
            app = root.app
            wait_for("Thumbs up")
            root.update()
            self.assertRegex(app.poll_button.cget("text"), r"^Poll now · \d+[sm]$")
            tree.selection_set(ROW)
            root.update()
            self.assertFalse(app.selection_bar.winfo_ismapped())  # one PR: the right-click menu has its actions
            tree.selection_set([ROW, other])
            root.update()
            self.assertTrue(app.selection_bar.winfo_ismapped())
            self.assertEqual(app.selected.cget("text"), "2 selected")
            offered = {text for text, button in buttons.items() if button.master is app.selection_bar
                       and button.winfo_ismapped()}  # the icon that clears the selection keeps its name as text
            self.assertEqual(offered, {"Request Codex review", "Don't merge", "Update branch", "Merge now…",
                                       "Clear selection"})

        self.window(FakeGitHub(reactions=THUMBS, more=[{"number": 8}]), check)

    def test_notify_setting_round_trips_and_falls_back(self):
        on = dict.fromkeys(ca.NOTIFY_KINDS, True)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ca, "CONFIG", f"{d}/s.json"):
            ca.save_settings({"notify": dict(on, merged=False, cleared=False)})
            self.assertEqual(ca.load_settings()["notify"], dict(on, merged=False, cleared=False))
            for bad in ("all", None, 1, ["merged"], {"merged": "no"}, {"conflict": 0, "other": False}):
                pathlib.Path(ca.CONFIG).write_text(json.dumps({"mode": "admin", "repos": ["h/a/b"], "notify": bad}))
                s = ca.load_settings()
                self.assertEqual(s["notify"], on, bad)
                self.assertEqual((s["mode"], s["repos"]), ("admin", ["h/a/b"]), bad)  # the rest is kept

    def test_can_merge(self):
        def ask(answer):
            fake = FakeGitHub()
            if isinstance(answer, str):
                fake.permission = answer
            else:
                fake.answer = lambda *_: response(200, answer)
            with mock.patch.object(ca, "send", fake):
                return ca.can_merge(REPO), fake.calls

        answer, calls = ask("ADMIN")
        self.assertIs(answer, True)
        self.assertEqual(calls, [("graphql can merge", {"owner": "octo", "name": "direct-repo"})])
        for permission, can in (("MAINTAIN", True), ("WRITE", True), ("TRIAGE", False), ("READ", False)):
            self.assertIs(ask(permission)[0], can, permission)
        # GitHub failed, or said something else: unknown, not "can't".
        for answer in ({"errors": [{"message": "Could not resolve to a Repository"}]}, [], {}, {"data": None},
                       {"data": {"repository": None}}, {"data": {"repository": {"viewerPermission": None}}}, ""):
            self.assertIsNone(ask(answer)[0], answer)
        with mock.patch.object(ca, "send", mock.Mock(side_effect=ca.GitHubError("GitHub didn't answer in 120s"))):
            self.assertIsNone(ca.can_merge(REPO))

    def test_gh_found_outside_path(self):  # opened from Finder, PATH lacks Homebrew
        with mock.patch("shutil.which", return_value=None), \
                mock.patch("os.access", side_effect=lambda p, _: p == "/usr/local/bin/gh"):
            self.assertEqual(ca.find_gh(), "/usr/local/bin/gh")
        with mock.patch("shutil.which", return_value=None), mock.patch("os.access", return_value=False):
            self.assertIsNone(ca.find_gh())  # not installed: nothing to import
        with mock.patch("shutil.which", return_value="bin/gh"):
            self.assertEqual(ca.find_gh(), os.path.abspath("bin/gh"))  # PATH wins, made absolute

    def test_demo_api_answers_what_prherd_asks(self):  # the stand-in the README screenshot is taken against
        import importlib.util
        spec = importlib.util.spec_from_file_location("demo_api", pathlib.Path(__file__).parent / "scripts/demo-api/server.py")
        demo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(demo)
        server = demo.serve()
        self.addCleanup(server.shutdown)
        with mock.patch.dict(os.environ, {"PRHERD_API_URL": server.url}), mock.patch.object(ca, "send", SEND), \
                mock.patch.object(demo, "GONE", {211}):
            logs = []
            rows = ca.poll("github.com/octo-org/storefront", logs.append, lambda: None)
            self.assertEqual({pr["number"]: v for pr, v in rows},
                             {214: "👍", 213: "👀", 208: "merge conflict"}, logs)
            self.assertFalse(ca.can_merge("github.com/octo-org/docs"))
            self.assertTrue(ca.can_merge("github.com/octo-org/api"))
            self.assertEqual(ca.pr_state("github.com/octo-org/storefront", 211)["state"], "MERGED")
            self.assertEqual({pr["number"]: pr["author"]["login"] for pr in ca.open_prs("github.com/octo-org/docs")},
                             {41: "mira-k", 39: "app/dependabot"})
            self.assertEqual(ca.whoami("github.com"), "demo")

    def test_can_notify(self):
        with mock.patch.object(ca.sys, "platform", "darwin"), mock.patch("os.access", return_value=True) as access:
            self.assertTrue(ca.can_notify())
        access.assert_called_once_with("/usr/bin/osascript", os.X_OK)
        for platform in ("linux", "win32"):
            with mock.patch.object(ca.sys, "platform", platform):
                with mock.patch("shutil.which", return_value="/usr/bin/notify-send"):
                    self.assertTrue(ca.can_notify())
                with mock.patch("shutil.which", return_value=None):
                    self.assertFalse(ca.can_notify())

    def test_reveal(self):
        done = lambda code, err="": subprocess.CompletedProcess([], code, "", err)
        path = os.path.join(os.sep, "home", "me", ".config", "prherd.json")
        for platform, argv in (("darwin", ["/usr/bin/open", "-R", path]),
                               ("win32", ["explorer", f"/select,{os.path.normpath(path)}"]),
                               ("linux", ["xdg-open", os.path.dirname(path)])):
            with mock.patch.object(ca.sys, "platform", platform), \
                    mock.patch("subprocess.run", return_value=done(0)) as run:
                self.assertEqual(ca.reveal(path), "")
            self.assertEqual(run.call_args.args[0], argv)
        with mock.patch.object(ca.sys, "platform", "linux"):
            with mock.patch("subprocess.run", return_value=done(4, "no method available")):
                self.assertEqual(ca.reveal(path), f"can't show {path}: no method available")
            with mock.patch("subprocess.run", side_effect=FileNotFoundError(2, "No such file", "xdg-open")):
                self.assertIn("can't show", ca.reveal(path))
        with mock.patch.object(ca.sys, "platform", "win32"), mock.patch("subprocess.run", return_value=done(1)):
            self.assertEqual(ca.reveal(path), "")  # Explorer exits 1 when it worked

    def bare_window(self, fake, check, config=None):
        """window(), launched with no repos passed, and none saved unless config is a settings file that has some."""
        gui = ca.gui
        with mock.patch.object(ca, "gui", lambda targets, mode, interval: gui([], mode, interval)):
            self.window(fake, check, config=config)

    def until(self, root, done, what):
        """Pump the window until done() is true."""
        deadline = time.time() + 10
        while not done():
            self.assertLess(time.time(), deadline, f"never {what}")
            root.update()
            time.sleep(0.01)

    def kin(self, widget, kind):
        """Every widget of a kind under widget."""
        found = [child for child in widget.winfo_children() if isinstance(child, kind)]
        return found + [w for child in widget.winfo_children() for w in self.kin(child, kind)]

    def saved(self):
        return json.loads(pathlib.Path(ca.CONFIG).read_text())

    def test_first_run_shows_only_while_there_are_no_repos(self):
        import threading
        answer = threading.Event()

        def checks():
            answer.wait(10)
            return [(False, "Signed in to GitHub", "sign in below")]

        def check(root, tree, buttons, wait_for):
            app = root.app
            first = app.first_run
            up = lambda: (first.up, bool(first.screen.winfo_manager()), bool(app.table.winfo_manager()),
                          str(app.sidebar) in app.body.panes(), bool(app.heading.winfo_manager()))
            root.update()
            self.assertEqual(up(), (True, True, False, False, False))  # it, and none of what it stands in for
            # The setup checks: asked off the Tk thread, pending until they answer.
            rows = lambda: [(row.title.cget("text"), row.found.cget("text"), row.problem.winfo_manager())
                            for row in first.checks]
            self.assertEqual(rows(), [("Signed in to GitHub", "checking…", "")])
            answer.set()
            self.until(root, lambda: rows()[0][1] != "checking…", "showed the checks")
            self.assertEqual(rows(), [("Signed in to GitHub", "", "grid")])
            self.assertEqual(first.checks[0].problem.cget("text"), "sign in below")
            # A repo that can't be added says so here: the log, where it's also said, is put away.
            self.assertTrue(first.entry.bind("<Return>"))
            app.new_repo.set("octo/missing")
            first.add()
            self.assertEqual(first.status.cget("text"), "Adding octo/missing…")
            self.until(root, lambda: str(first.status.cget("style")) == "Problem.TLabel", "said it failed")
            self.assertIn("Can't add octo/missing: HTTP 422: boom", first.status.cget("text"))
            self.assertEqual(up(), (True, True, False, False, False))
            # Adding one brings the table and the rest of the window back.
            app.new_repo.set("octo/direct-repo")
            first.add()
            self.until(root, lambda: tree.exists(ROW), "listed the repo")
            self.assertEqual(up(), (False, False, True, True, True))
            self.assertEqual(app.body.panes()[0], str(app.sidebar))
            self.assertEqual(self.saved()["repos"], [REPO])
            # And removing the last one is a first run again.
            app.remove([REPO])
            root.update()
            self.assertEqual(up(), (True, True, False, False, False))
            self.assertEqual(first.status.cget("text"), first.HINT)
            self.assertEqual(self.saved()["repos"], [])

        with mock.patch.object(ca, "setup_checks", checks):
            self.bare_window(FakeGitHub(reactions=THUMBS, fail=["octo/missing"]), check)

    def test_window_asks_for_a_sign_in_and_signs_in_with_the_browser(self):
        from tkinter import ttk
        os.environ["GH_TOKEN"] = ""
        fake = FakeGitHub(reactions=THUMBS)
        fake.approved = False
        config = f"{self.home.name}/prherd.json"
        pathlib.Path(config).write_text(json.dumps({"repos": [REPO]}))

        def check(root, tree, buttons, wait_for):
            app = root.app
            self.until(root, lambda: app.signin_banner.winfo_manager(), "asked for a sign-in")
            self.assertEqual(app.signin_banner.bold.cget("text"), "Not signed in to github.com.")
            self.logged(root, "github.com: not signed in; its repos wait until you sign in")
            self.assertEqual([what for what, _ in fake.calls], [])  # nothing asked of GitHub signed out
            app.sign_in("github.com")
            window = app.signing
            self.until(root, lambda: window.code.cget("text") == "WDJB-MJHT", "showed the code")
            self.assertEqual(str(window.open_button.cget("state")), "normal")
            with mock.patch.object(ca.webbrowser, "open") as opened:
                window.open_button.invoke()
            opened.assert_called_once_with("https://github.com/login/device")
            self.assertEqual(root.clipboard_get(), "WDJB-MJHT")
            fake.approved = True
            self.until(root, lambda: app.signing is None, "closed the sign-in")
            wait_for("Thumbs up")  # polled at once
            self.assertEqual((app.signin_banner.winfo_manager(), app.login.cget("text")), ("", "watcher"))
            self.logged(root, "github.com: signed in as watcher")
            self.assertEqual(self.keychain and ca.load_signin("github.com")["token"], "gho_signed_in")

            # The Account pane says who, how, where it's kept and what it may do; and signs out.
            app.settings()
            prefs = app.prefs
            prefs.pane.set("account")
            prefs.show_pane()
            said = lambda: " ".join(self.texts(prefs.account_cards))
            self.until(root, lambda: "Signed in as watcher" in said(), "said who's signed in")
            self.assertIn("Signed in as watcher with your browser · kept in your keyring\nPermissions: repo, workflow", said())
            self.assertIn("repo", self.texts(prefs.panes["account"]))
            self.keychain_stuck = True  # it can't be removed: still signed in, and the pane says why
            next(b for b in self.kin(prefs.account_cards, ttk.Button) if b.cget("text") == "Sign out").invoke()
            self.until(root, lambda: "Couldn't remove the saved sign-in" in said(), "said why it's still signed in")
            self.assertIn("Signed in as watcher", said())
            self.assertEqual(self.keychain and ca.load_signin("github.com")["token"], "gho_signed_in")
            self.keychain_stuck = False
            sign_out = next(b for b in self.kin(prefs.account_cards, ttk.Button) if b.cget("text") == "Sign out")
            sign_out.invoke()
            self.until(root, lambda: app.signin_banner.winfo_manager(), "asked for a sign-in again")
            self.until(root, lambda: "Not signed in." in said(), "said it's signed out")
            self.assertEqual(self.keychain, {})
            self.assertEqual({b.cget("text") for b in self.kin(prefs.account_cards, ttk.Button)},
                             {"Sign in…", "Paste a token…"} | ({"Use gh's sign-in"} if ca.find_gh() else set()))

            # A token GitHub stops taking: the banner, not a failure every poll.
            ca.save_signin("github.com", {"token": "revoked", "via": "pasted"})
            app.signed_out.clear()
            fake.answer = lambda *_: response(401, {"message": "Bad credentials"})
            app.refresh(REPO)
            self.until(root, lambda: app.signin_banner.winfo_manager(), "asked for a sign-in after a 401")
            self.assertIsNone(ca.load_signin("github.com"))

        self.bare_window(fake, check, config=config)

    def test_window_signs_in_with_a_pasted_token_and_says_what_failed(self):
        os.environ["GH_TOKEN"] = ""
        fake = FakeGitHub()

        def check(root, tree, buttons, wait_for):
            app = root.app
            app.sign_in("ghe.example")  # an Enterprise server: there's no browser sign-in to offer there
            window = app.signing
            self.assertFalse(window.browser)
            said = " ".join(self.texts(window.top))
            self.assertIn("classic token with the repo and workflow scopes", said)
            self.assertIn("Fine-grained tokens can't read check suites", said)
            window.token.set("ghp_bad")
            fake.answer = lambda *_: response(401, {"message": "Bad credentials"})
            window.go_button.invoke()
            self.until(root, lambda: "accept" in window.status.cget("text"), "said it failed")
            self.assertEqual(str(window.status.cget("style")), "Problem.TLabel")
            fake.answer = lambda host, what, payload: FakeGitHub.answer(fake, host, what, payload)
            ca.REJECTED.clear()
            window.entry.event_generate("<Return>")
            self.until(root, lambda: app.signing is None, "closed once signed in")
            self.assertEqual(ca.load_signin("ghe.example")["via"], "pasted")
            # Cancel stops a browser sign-in that's waiting.
            fake.approved = False
            app.sign_in("github.com")
            window = app.signing
            self.until(root, lambda: window.code.cget("text") == "WDJB-MJHT", "showed the code")
            window.cancel_button.invoke()
            self.assertTrue(window.stop.is_set())
            self.assertIsNone(app.signing)
            # A repo on a host there's no sign-in for yet: adding it asks to sign in there, then adds it. From the
            # sidebar's + too, whose open-or-closed flag is its own.
            app.toggle_add()
            app.toggle_add()
            app.new_repo.set("new.example/acme/tools")
            app.add()
            self.until(root, lambda: app.signing and app.signing.host == "new.example", "asked to sign in to the new host")
            self.logged(root, "can't add new.example/acme/tools: not signed in to new.example")
            app.signing.token.set("ghp_new")
            app.signing.go_button.invoke()
            self.until(root, lambda: "new.example/acme/tools" in app.repos, "added it once signed in")
            app.log("still listening")  # through drain(): the window still handles what workers send
            self.logged(root, "still listening")

        self.window(fake, check)

    def test_first_run_stays_away_while_launch_repos_arrive(self):
        def watching(root, tree, buttons, wait_for):
            first = root.app.first_run
            self.assertFalse(first.up)  # the repo passed at launch is still being looked up: not a first run
            wait_for("Thumbs up")
            self.assertEqual((first.up, first.screen), (False, None))  # never built

        self.window(FakeGitHub(reactions=THUMBS), watching)

        def unresolved(root, tree, buttons, wait_for):
            first = root.app.first_run
            self.until(root, lambda: first.up, "showed the first run")  # the one repo passed can't be added
            self.assertIn("Can't add octo/direct-repo", first.status.cget("text"))

        with mock.patch.object(ca, "setup_checks", lambda: []):
            self.window(FakeGitHub(fail=["GET repos/octo/direct-repo$"]), unresolved)

    def test_settings_window_acts_through_the_app(self):
        import tkinter as tk
        from tkinter import ttk

        def check(root, tree, buttons, wait_for):
            app = root.app
            wait_for("Thumbs up")
            gear = next(b for b in self.kin(app.sidebar, ttk.Button)
                        if b.cget("image") and str(b.cget("image")[0]) == str(app.icon("sliders", "text-3", 15)))
            gear.invoke()
            prefs = app.prefs
            gear.invoke()
            app.settings()
            self.assertIs(app.prefs, prefs)  # opened once; after that it's brought forward
            self.assertEqual(len(self.kin(root, tk.Toplevel)), 1)
            switch = lambda pane: self.kin(prefs.panes[pane], ttk.Checkbutton)

            # Appearance: applied at once, to this window too, and saved.
            for look in ("dark", "light"):
                prefs.looks[look][0].event_generate("<Button-1>", x=5, y=5)
                root.update()
                self.assertEqual((app.appearance, app.dark, self.saved()["appearance"]), (look, look == "dark", look))
                self.assertEqual(str(prefs.top.cget("background")).upper(), ca.PALETTE[look]["win"])
                self.assertEqual(str(prefs.canvas.cget("background")).upper(), ca.PALETTE[look]["win"])
                self.assertIn("selected", prefs.looks[look][1].state())

            # The interval is the toolbar's own variable.
            [spin] = self.kin(prefs.panes["general"], ttk.Spinbox)
            self.assertEqual(str(spin.cget("textvariable")), str(app.interval_var))

            # Merge mode, from here and from the toolbar: each shows in the other.
            lit = lambda: {mode for mode, parts in prefs.mode_cards.items() if "selected" in parts[0].state()}
            self.assertEqual(lit(), {""})
            prefs.mode_cards["admin"][1].invoke()  # its radio button
            root.update()
            self.assertEqual((app.mode_var.get(), app.live["mode"], self.saved()["mode"]), ("admin",) * 3)
            self.assertEqual((lit(), bool(app.admin_banner.winfo_manager()), bool(prefs.admin_note.winfo_manager())),
                             ({"admin"}, True, True))
            prefs.mode_cards["force"][3].event_generate("<Button-1>", x=2, y=2)  # anywhere else on a card
            self.assertEqual((app.live["mode"], self.saved()["mode"], lit()), ("force", "force", {"force"}))
            toolbar = next(r for r in self.kin(root, ttk.Radiobutton)
                           if r.winfo_toplevel() is root and r.cget("text") == "Queue")
            toolbar.invoke()
            self.assertEqual((app.live["mode"], lit(), bool(prefs.admin_note.winfo_manager())), ("", {""}, False))

            # Auto-merge: the toolbar's switch and this one are one variable.
            [auto] = switch("merging")
            auto.invoke()
            self.assertEqual((app.merging.get(), app.live["merging"], self.saved()["merging"]), (False,) * 3)
            self.assertTrue(app.paused_banner.winfo_manager())
            auto.invoke()
            self.assertEqual((app.live["merging"], self.saved()["merging"]), (True, True))

            # Notifications: a switch a kind, kept on the App and saved.
            on = dict.fromkeys(ca.NOTIFY_KINDS, True)
            self.assertEqual(app.notify, on)
            switch("notify")[ca.NOTIFY_KINDS.index("cleared")].invoke()
            self.assertEqual(app.notify, dict(on, cleared=False))
            self.assertEqual(self.saved()["notify"], dict(on, cleared=False))

            # Open at login: written off the Tk thread, and the switch then shows what's true.
            login = switch("general")[0]  # then, on macOS, Show in menu bar
            self.assertFalse(prefs.login.get())
            enabled.return_value = True
            login.invoke()
            self.until(root, lambda: login_item.called and "selected" in login.state(), "wrote the login item")
            login_item.assert_called_once_with(True)
            enabled.return_value = False  # as when writing it failed
            login.invoke()
            self.until(root, lambda: login_item.call_count == 2 and not prefs.login.get(), "re-read the login item")
            self.assertEqual(login_item.call_args.args, (False,))

            # Repositories: gh is asked what its account may do there, and the list is the App's own.
            self.until(root, lambda: prefs.repo_rows[REPO].badge.cget("text") == "Can merge", "showed merge rights")
            self.assertEqual(app.rights, {REPO: True})
            self.assertEqual(prefs.repo_rows[REPO].note.cget("text"), "1 open")
            [trash] = self.kin(prefs.repo_rows[REPO], ttk.Button)
            trash.invoke()
            self.assertEqual((app.repos, list(prefs.repo_rows), list(app.repo_rows), self.saved()["repos"]),
                             ([], [], [], []))
            self.assertTrue(app.first_run.up)
            prefs.new_repo.set("octo/direct-repo")
            prefs.add()
            self.until(root, lambda: REPO in prefs.repo_rows and tree.exists(ROW), "added it back")
            self.assertEqual((app.repos, list(app.repo_rows), app.first_run.up), ([REPO], [REPO], False))

            # Closed, it leaves nothing behind that the App would still call.
            root.tk.call(prefs.top.protocol("WM_DELETE_WINDOW"))  # its close box
            self.assertIsNone(app.prefs)
            self.assertEqual((self.kin(root, tk.Toplevel), app.followers), ([], [app.first_run.told]))
            self.assertFalse({prefs.paint, prefs.told} & {*app.painters, *app.followers})
            app.pick_view("ready")  # renders, and tells whoever follows
            app.settings()
            self.assertIsNot(app.prefs, prefs)

        with mock.patch.object(ca, "login_item", return_value="opens at login") as login_item, \
                mock.patch.object(ca, "login_item_enabled", return_value=False) as enabled, \
                mock.patch.object(ca, "can_merge", return_value=True):
            self.window(FakeGitHub(reactions=THUMBS), check)

    def test_settings_window_says_when_merge_rights_are_unknown_or_missing(self):
        answers = iter([None, False])

        def check(root, tree, buttons, wait_for):
            app = root.app
            wait_for("Thumbs up")
            for badge, rights in (("Unknown", {}), ("Can't merge", {REPO: False})):
                app.settings()
                self.assertEqual(app.prefs.repo_rows[REPO].badge.cget("text"), "Checking…")
                self.until(root, lambda: app.prefs.repo_rows[REPO].badge.cget("text") == badge, f"said {badge}")
                self.assertEqual(app.rights, rights)
                app.prefs.close()

        with mock.patch.object(ca, "can_merge", lambda repo: next(answers)):
            self.window(FakeGitHub(reactions=THUMBS), check)

    def test_settings_panes_cover_every_mode_and_notification(self):
        self.assertEqual(set(ca.Settings.MODE_HELP), {value for _, value in ca.MODES})
        self.assertEqual(tuple(ca.Settings.NOTIFY_HELP), ca.NOTIFY_KINDS)
        self.assertEqual([look for look, _ in ca.Settings.LOOKS], ["light", "dark", "system"])
        self.assertEqual({look for look, _ in ca.Settings.LOOKS}, set(ca.APPEARANCES))
        for _, _, icon in ca.Settings.PANES:
            self.assertIn(icon, ca.ICONS)
        self.assertEqual(ca.FirstRun.CHECKS, ("Signed in to GitHub",))  # as setup_checks() titles them
        for send in (FakeGitHub(), FakeGitHub(fail=["user"])):
            with mock.patch.object(ca, "send", send):
                self.assertEqual(tuple(title for _, title, _ in ca.setup_checks()), ca.FirstRun.CHECKS)

    def test_inactive_setting_round_trips_and_falls_back(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ca, "CONFIG", f"{d}/s.json"):
            idle = lambda: [ca.load_settings()[key] for key in ("inactive", "inactive_open")]
            ca.save_settings({"repos": ["h/a/b", "h/c/d", "h/e/f"], "inactive": ["h/e/f", "h/a/b"],
                              "inactive_open": False})
            self.assertEqual(idle(), [["h/a/b", "h/e/f"], False])  # in the repo list's order
            # Only a listed repo can be inactive: anything else would be a repo no list shows, never polled.
            for bad in (["h/x/y"], "h/a/b", {"h/a/b": True}, [["h/a/b"]], [1], None, 3):
                pathlib.Path(ca.CONFIG).write_text(json.dumps({"repos": ["h/a/b"], "inactive": bad}))
                self.assertEqual(idle(), [[], True], bad)
            for bad in ("no", 0, None):  # only false folds the group away
                pathlib.Path(ca.CONFIG).write_text(json.dumps({"inactive_open": bad}))
                self.assertIs(ca.load_settings()["inactive_open"], True, bad)

    def repo_menu(self, app):
        """Open the repo menu on the sidebar's row for REPO; return its entries' states by label."""
        import tkinter as tk
        with mock.patch.object(tk.Menu, "tk_popup", autospec=True):  # a real popup is modal on macOS
            app.pop_repo_menu([REPO], mock.Mock(x_root=0, y_root=0))
        menu = app.repo_menu
        return {menu.entrycget(i, "label"): menu.entrycget(i, "state")
                for i in range(menu.index("end") + 1) if menu.type(i) == "command"}

    def test_window_sets_a_repo_inactive_and_active_again(self):
        fake = FakeGitHub(reactions=THUMBS)
        listings = lambda: sum(what == "graphql list" for what, _ in fake.calls)

        def check(root, tree, buttons, wait_for):
            app = root.app
            wait_for("Thumbs up")
            counts = lambda: {str(row.count.cget("text")) for row in app.view_rows.values()}
            group = lambda: (app.repo_rows[REPO].master, app.idle_head.winfo_manager(), app.idle_list.winfo_manager())
            states = self.repo_menu(app)
            self.assertEqual([states[label] for label in ("Refresh", "Set inactive", "Set active")],
                             ["normal", "normal", "disabled"])
            self.assertEqual(group(), (app.repo_list, "", ""))  # no group while nothing is inactive
            polled, rows, epoch = listings(), app.rows[REPO], app.epochs.get(REPO, 0)

            # Inactive: still listed and saved, in its own group, with nothing of it in the table or the counts.
            app.repo_menu.invoke("Set inactive")
            self.assertEqual((app.repos, app.inactive, tree.exists(REPO), counts()), ([REPO], {REPO}, False, {"0"}))
            self.assertEqual((self.saved()["repos"], self.saved()["inactive"]), ([REPO], [REPO]))
            self.assertEqual(group(), (app.idle_list, "pack", "pack"))
            self.assertEqual(str(app.idle_count.cget("text")), "1")
            self.assertFalse(app.first_run.up)  # a repo that isn't polled is still a repo
            states = self.repo_menu(app)
            self.assertEqual([states[label] for label in ("Refresh", "Set inactive", "Set active")],
                             ["disabled", "disabled", "normal"])

            # Nothing polls it: not a tick, not Poll now, not a refresh, not a poll that was already under way.
            app.poll_now()
            self.assertFalse(app.busy)
            app.refresh(REPO)
            app.poll_all([REPO])
            app.events.put(("prs", REPO, rows, {}, epoch))  # as from a poll that began before it was set inactive
            self.until(root, app.events.empty, "drained the events")
            root.update()
            self.assertEqual((listings(), app.rows, tree.exists(REPO), fake.merges()), (polled, {}, False, []))

            # Picked in the sidebar, it says why it's empty and offers to watch it again.
            app.pick_repo(REPO)
            self.assertEqual((app.subtitle.cget("text"), app.empty_title.cget("text"), app.wake_button.winfo_manager()),
                             ("Inactive · not polled", "Inactive", "pack"))

            # The group folds away to its heading, and that's saved.
            app.idle_fold.invoke()
            self.assertEqual((group(), self.saved()["inactive_open"]), ((app.idle_list, "pack", ""), False))
            self.assertEqual(str(app.idle_count.cget("text")), "1")
            app.idle_fold.invoke()
            self.assertEqual((group(), self.saved()["inactive_open"]), ((app.idle_list, "pack", "pack"), True))

            # Active again: polled at once, and back among the watched.
            app.wake_button.invoke()
            wait_for("Thumbs up")
            self.assertEqual((app.inactive, self.saved()["inactive"], listings()), (set(), [], polled + 1))
            self.assertEqual(group(), (app.repo_list, "", ""))
            self.assertEqual(app.wake_button.winfo_manager(), "")

            # What its pull requests did while it wasn't watched is no news, whichever poll is the first since.
            # Not the one begun on setting it active, here held back: this refresh gets in ahead of it, and the
            # list from before isn't what it's compared with.
            before = [(rows[0][0], None)]  # #7 as it was last seen: not yet cleared by Codex
            app.notice(REPO, time.monotonic(), before, app.epochs[REPO])
            epoch = app.epochs[REPO]
            app.set_active([REPO], False)
            with mock.patch.object(app, "bg"):
                app.set_active([REPO], True)
            # Nor a poll from before it was set inactive that only ends now: its list isn't shown or compared.
            app.events.put(("prs", REPO, [], {}, epoch))
            app.notice(REPO, time.monotonic(), before, epoch)
            app.refresh(REPO)
            self.until(root, app.events.empty, "drained the events")
            self.notified.assert_not_called()
            self.assertEqual(([v for _, v in app.rows[REPO]], sorted(app.seen[REPO])), (["👍"], [7]))
            app.notice(REPO, time.monotonic(), before, app.epochs[REPO])  # whereas a list of this epoch is compared
            app.refresh(REPO)
            self.assertEqual(self.notified.call_args_list, [mock.call("Codex cleared #7", "octo/direct-repo · t")])

            # Failed lookups are counted afresh too: one from before isn't the first of the two that are news.
            failing = [(rows[0][0], "?")]
            self.notified.reset_mock()
            app.notice(REPO, time.monotonic(), failing, app.epochs[REPO])
            app.set_active([REPO], False)
            with mock.patch.object(app, "bg"):
                app.set_active([REPO], True)
            app.notice(REPO, time.monotonic(), failing, app.epochs[REPO])
            self.notified.assert_not_called()
            app.notice(REPO, time.monotonic(), failing, app.epochs[REPO])
            self.assertEqual(self.notified.call_args_list,
                             [mock.call("Lookup failed for #7", "octo/direct-repo · t")])

            # Nor is what an old poll learns once its epoch has passed: here, that #7 merged, while gh is asked.
            def state(repo, number):
                app.set_active([REPO], False)
                with mock.patch.object(app, "bg"):
                    app.set_active([REPO], True)
                return {"state": "MERGED", "title": "t", "number": number}

            self.notified.reset_mock()
            merged, seen = app.merged, dict(app.seen[REPO])
            with mock.patch.object(ca, "pr_state", state):
                app.notice(REPO, time.monotonic(), [], app.epochs[REPO])
            self.until(root, app.events.empty, "drained the events")
            self.notified.assert_not_called()
            self.assertEqual((app.merged, app.seen[REPO]), (merged, seen))
            app.refresh(REPO)

            # Set active and removed before its poll began: that poll doesn't run, and doesn't list it again.
            app.set_active([REPO], False)
            polled = listings()
            with mock.patch.object(app, "bg") as later:
                app.set_active([REPO], True)
            app.remove([REPO])
            later.call_args.args[0](*later.call_args.args[1:])
            self.until(root, app.events.empty, "drained the events")
            root.update()
            self.assertEqual((app.repos, self.saved()["repos"], listings()), ([], [], polled))
            app.new_repo.set("octo/direct-repo")
            app.add()
            wait_for("Thumbs up")

            # A poll is told when its repo stops being watched as it was, and that holds if it's watched again.
            with mock.patch.object(ca, "poll", return_value=None) as polled:
                app.poll_all([REPO])
            live = polled.call_args.args[4]
            self.assertTrue(live())
            app.set_active([REPO], False)
            self.assertFalse(live())
            with mock.patch.object(app, "bg"):
                app.set_active([REPO], True)
            self.assertFalse(live())
            app.set_active([REPO], False)

            # Adding an inactive repo by name is asking to watch it.
            app.new_repo.set("octo/direct-repo")
            app.add()
            wait_for("Thumbs up")
            self.assertEqual((app.repos, app.inactive), ([REPO], set()))

            # Set inactive just as a tick's poll gets to it, before the poll has its epoch: still not polled.
            def late(repo, epoch_of=app.epoch_of):
                app.set_active([REPO], False)
                return epoch_of(repo)

            polled = listings()
            with mock.patch.object(app, "epoch_of", late):
                app.poll_all([REPO])
            self.assertEqual((app.inactive, listings()), ({REPO}, polled))
            self.assertFalse(app.epoch_of(REPO)[1]())  # and no poll of an inactive repo is one to carry on with

        self.window(fake, check)

    def test_inactive_repos_are_not_polled_from_launch(self):
        fake = FakeGitHub(reactions=THUMBS)

        def check(root, tree, buttons, wait_for):
            app = root.app
            self.until(root, lambda: app.repos == [REPO], "listed the saved repo")
            root.update()
            self.assertEqual((app.inactive, app.first_run.up, tree.exists(REPO)), ({REPO}, False, False))
            app.poll_now()
            self.until(root, app.events.empty, "drained the events")
            self.assertEqual([what for what, _ in fake.calls if what.startswith("graphql")], [])
            # Folded away, as saved: the heading and its count, without the rows.
            self.assertEqual((app.idle_head.winfo_manager(), app.idle_list.winfo_manager(),
                              str(app.idle_count.cget("text"))), ("pack", "", "1"))
            self.assertEqual((app.empty_title.cget("text"), app.empty_text.cget("text")),
                             ("Nothing is polled", "Every repository is inactive."))

        gui = ca.gui
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(ca, "gui", lambda targets, mode, interval: gui([], mode, interval)):
            config = f"{d}/s.json"
            pathlib.Path(config).write_text(json.dumps({"repos": [REPO], "inactive": [REPO], "inactive_open": False}))
            self.window(fake, check, config=config)

    def test_a_repo_passed_at_launch_is_watched_though_saved_inactive(self):
        def check(root, tree, buttons, wait_for):
            wait_for("Thumbs up")
            self.assertEqual((root.app.repos, root.app.inactive, self.saved()["inactive"]), ([REPO], set(), []))

        with tempfile.TemporaryDirectory() as d:
            config = f"{d}/s.json"
            pathlib.Path(config).write_text(json.dumps({"repos": [REPO], "inactive": [REPO]}))
            self.window(FakeGitHub(reactions=THUMBS), check, config=config)

        def unlisted(root, tree, buttons, wait_for):  # the launch's own listing of it hasn't come: listed, then woken
            app = root.app
            app.inactive.add(REPO)
            with mock.patch.object(app, "refresh"):
                app.show(REPO, wake=True)
            wait_for("Thumbs up")
            self.assertEqual((app.repos, app.inactive), ([REPO], set()))

        self.bare_window(FakeGitHub(reactions=THUMBS), unlisted)

    def test_poll_is_cut_short_once_its_repo_is_no_longer_watched(self):
        # GUI: set inactive or removed while this poll was running. Nothing more is asked of the repo or done to it.
        fake = FakeGitHub(reactions=THUMBS, mergeable="CONFLICTING", more=[{"number": 8}])
        with mock.patch.object(ca, "send", fake):
            self.assertIsNone(ca.poll(REPO, lambda _: None, lambda: "", live=lambda: False))
        self.assertEqual([what for what, _ in fake.calls], ["graphql list"])
        fake, answers, logs = FakeGitHub(reactions=THUMBS, more=[{"number": 8}]), iter([True, True, True, True, False]), []
        with mock.patch.object(ca, "send", fake):  # listed, #7, #7's merge (before and after its merge state), not #8
            self.assertIsNone(ca.poll(REPO, logs.append, lambda: "", live=lambda: next(answers)))
        self.assertEqual(fake.merges(), [queued(7)])
        self.assertEqual(logs[-1], f"{REPO}: no longer watched; skipping the rest of this poll")
        self.assertEqual(ca.kind_of(logs[-1]), "poll")
        fake, answers, logs = FakeGitHub(mergeable="CONFLICTING"), iter([True, True, False]), []
        with mock.patch.object(ca, "send", fake):  # listed, #7, then not its conflict comment: the lookups took a while
            ca.poll(REPO, logs.append, lambda: "", live=lambda: next(answers, False))
        self.assertEqual((fake.comments_posted(), logs[-1]),
                         ([], f"  {REPO}#7: merge conflict; no longer watched, not commenting"))

    def test_merge_is_not_started_once_its_repo_is_no_longer_watched(self):
        pr = {"number": 7, "headRefOid": HEAD}
        fake = FakeGitHub()  # while the labels were re-checked
        with mock.patch.object(ca, "send", fake):
            self.assertEqual(ca.merge(REPO, pr, "", live=lambda: False), "no longer watched; not merging")
        self.assertEqual(fake.merges(), [])
        fake, answers = FakeGitHub(auto_error="Auto merge is not allowed for this repository"), iter([True, True, False])
        with mock.patch.object(ca, "send", fake):  # or while auto-merge was refused: no falling back to merging now
            self.assertEqual(ca.merge(REPO, pr, "", live=lambda: next(answers)), "no longer watched; not merging")
        self.assertEqual(fake.merges(), [queued()])
        fake, answers = FakeGitHub(), iter([True, False])
        with mock.patch.object(ca, "send", fake):  # or while GitHub was asked whether it can merge
            self.assertEqual(ca.merge(REPO, pr, "force", live=lambda: next(answers)), "no longer watched; not merging")
        self.assertEqual(fake.merges(), [])

    def test_settings_window_switches_a_repo_inactive_and_back(self):
        asked = mock.Mock(return_value=True)

        def check(root, tree, buttons, wait_for):
            app = root.app
            wait_for("Thumbs up")
            app.set_active([REPO], False)
            app.settings()
            prefs = app.prefs
            prefs.pane.set("repos")
            prefs.show_pane()
            root.update()
            look = lambda: (prefs.repo_rows[REPO].master, prefs.repo_rows[REPO].on.get(),
                            prefs.repo_rows[REPO].note.cget("text"), prefs.repo_rows[REPO].badge.winfo_manager(),
                            prefs.idle_box.winfo_manager())
            # In the card of its own, switched off, and gh isn't asked what its account may do there.
            self.assertEqual(look(), (prefs.idle_list, False, "not polled", "", "pack"))
            asked.assert_not_called()
            prefs.repo_rows[REPO].switch.invoke()
            wait_for("Thumbs up")
            self.until(root, lambda: prefs.repo_rows[REPO].badge.cget("text") == "Can merge", "showed merge rights")
            self.assertEqual(look(), (prefs.repo_list, True, "1 open", "grid", ""))
            self.assertEqual((app.inactive, self.saved()["inactive"]), (set(), []))
            # A double click's second click isn't a second switch: the rows have just closed up under it.
            prefs.moved = time.monotonic()  # as the first click left it, however long the poll above took
            prefs.repo_rows[REPO].switch.invoke()
            self.assertEqual((app.inactive, prefs.repo_rows[REPO].on.get()), (set(), True))
            prefs.moved = 0  # a moment later
            prefs.repo_rows[REPO].switch.invoke()
            self.assertEqual(look(), (prefs.idle_list, False, "not polled", "", "pack"))
            self.assertEqual((app.inactive, self.saved()["inactive"]), ({REPO}, [REPO]))

        with mock.patch.object(ca, "can_merge", asked):
            self.window(FakeGitHub(reactions=THUMBS), check)

    def test_reorder_moves_within_a_group(self):
        a, b, c, d, x = "h/o/a", "h/o/b", "h/o/c", "h/o/d", "h/o/x"
        repos, idle = [a, x, b, c, d], {x}  # x is inactive: in a group of its own, it keeps its place
        r = lambda chosen, to: ca.reorder(repos, idle, chosen, to)
        self.assertEqual(r([b], "up"), [b, x, a, c, d])
        self.assertEqual(r([a], "up"), repos)  # already first
        self.assertEqual(r([a], "down"), [b, x, a, c, d])
        self.assertEqual(r([d], "down"), repos)
        self.assertEqual(r([c], "top"), [c, x, a, b, d])
        self.assertEqual(r([a], "bottom"), [b, x, c, d, a])
        self.assertEqual(r([d], 1), [a, x, d, b, c])  # an index into the group without it: a, b, c
        self.assertEqual(r([a], 99), [b, x, c, d, a])
        # Several: each goes a place unless another chosen one is in its way, or they go together in list order.
        self.assertEqual(r([b, d], "up"), [b, x, a, d, c])
        self.assertEqual(r([a, b], "up"), repos)
        self.assertEqual(r([a, c], "down"), [b, x, a, d, c])
        self.assertEqual(r([d, b], "top"), [b, x, d, a, c])
        self.assertEqual(r([a, c], 1), [b, x, a, c, d])
        self.assertEqual(ca.reorder(repos, idle, [x], "top"), repos)  # alone in its group

    def reorder_window(self, check):
        """window() watching three repos, a, b and REPO in that order, each polled once."""
        def ready(root, tree, buttons, wait_for):
            wait_for("Thumbs up")
            self.until(root, lambda: {A, B, REPO} <= set(root.app.rows), "polled every repo")
            root.update()
            check(root, root.app, tree)

        A, B = "github.com/octo/a", "github.com/octo/b"
        with tempfile.TemporaryDirectory() as d:
            config = f"{d}/s.json"
            pathlib.Path(config).write_text(json.dumps({"repos": [A, B]}))
            self.window(FakeGitHub(reactions=THUMBS), ready, config=config)

    def order(self, app, tree):
        """The repos' order as saved, and as the sidebar and the table show it. All three are always the same."""
        rows = {str(row): repo for repo, row in app.repo_rows.items()}
        shown = [rows[str(w)] for w in app.repo_list.pack_slaves()]
        saved = self.saved()["repos"]
        self.assertEqual((app.repos, saved, shown, list(tree.get_children())), (app.repos,) * 4)
        return [ca.short(repo).split("/")[1] for repo in app.repos]

    def test_window_reorders_repos_by_keys_and_menu_and_undoes(self):
        import tkinter as tk
        A, B = "github.com/octo/a", "github.com/octo/b"

        def check(root, app, tree):
            said = lambda: app.said.cget("text")
            self.assertEqual(self.order(app, tree), ["a", "b", "direct-repo"])

            # Alt+Down on a's row in the sidebar: one place down, said, saved, and the row keeps the focus.
            row = app.repo_rows[A]
            row.focus_force()
            root.update()
            row.event_generate("<Alt-Down>")
            root.update()
            self.assertEqual(self.order(app, tree), ["b", "a", "direct-repo"])
            self.assertEqual(said(), f"Moved octo/a to position 2 of 3. {ca.App.UNDO} undoes it.")
            self.assertIs(root.focus_get(), app.repo_rows[A])
            row.event_generate("<Alt-Down>")
            row.event_generate("<Alt-Down>")  # already last
            self.assertEqual(self.order(app, tree), ["b", "direct-repo", "a"])
            self.assertEqual(said(), "octo/a is already at position 3 of 3.")

            # Undo, twice, with the platform's key: back as it was, and nothing more to undo.
            for _ in range(2):
                row.event_generate("<<Undo>>")
            self.assertEqual(self.order(app, tree), ["a", "b", "direct-repo"])
            self.assertEqual(said(), "Undid moving octo/a.")
            row.event_generate("<<Undo>>")
            self.assertEqual(said(), "Nothing to undo.")

            # The repo menu offers the moves that would change something, and they do.
            app.menu_repos = [REPO]
            with mock.patch.object(tk.Menu, "tk_popup", autospec=True):
                app.pop_repo_menu([REPO], mock.Mock(x_root=0, y_root=0))
            states = {label: app.repo_menu.entrycget(label, "state") for label, _ in app.MOVES}
            self.assertEqual(states, {"Move up": "normal", "Move down": "disabled", "Move to top": "normal",
                                      "Move to bottom": "disabled"})
            app.repo_menu.invoke("Move to top")
            self.assertEqual(self.order(app, tree), ["direct-repo", "a", "b"])

            # In the table, Alt+Up moves every selected repo, and the selection stays.
            tree.selection_set([A, B])
            tree.focus_force()
            root.update()
            tree.event_generate("<Alt-Up>")
            self.assertEqual(self.order(app, tree), ["a", "b", "direct-repo"])
            self.assertEqual(tree.selection(), (A, B))
            self.assertEqual(said(),
                             f"Moved octo/a to position 1 of 3; octo/b to position 2 of 3. {ca.App.UNDO} undoes it.")

            # With the table filtered a move still goes by the whole list, as the sidebar shows it: no surprises
            # when the filter's cleared.
            app.pick_view("held")
            self.assertEqual(tree.get_children(), ())
            app.move([B], "top")
            app.pick_view("all")
            self.assertEqual(self.order(app, tree), ["b", "a", "direct-repo"])

            # A removal is undone too: back in its place, and polled again.
            app.set_active([A], False)
            app.remove([A])
            self.assertEqual(self.order(app, tree), ["b", "direct-repo"])
            tree.event_generate("<<Undo>>")  # a's row went with it
            self.assertEqual((app.repos, app.inactive, self.saved()["inactive"]), ([B, A, REPO], {A}, [A]))
            self.assertEqual(said(), "Undid removing octo/a.")

            # If the order can't be saved, nothing changes, and it says why.
            app.set_active([A], True)
            self.until(root, lambda: A in app.rows, "polled a again")
            undoable = len(app.history)
            with mock.patch.object(ca, "save_settings", side_effect=OSError("disk full")):
                app.move([REPO], "top")
            self.assertEqual(self.order(app, tree), ["b", "a", "direct-repo"])
            self.assertEqual((said(), len(app.history)), ("Couldn't save that, so nothing changed: disk full",
                                                          undoable))

        self.reorder_window(check)

    def test_window_reorders_repos_by_dragging(self):
        def check(root, app, tree):
            drag = app.side_drag
            said = lambda: app.said.cget("text")
            rows = lambda: [app.repo_rows[repo] for repo in app.repos]

            def drag_to(row, y, then):
                row.event_generate("<ButtonPress-1>", x=5, y=5, rootx=row.winfo_rootx() + 5,
                                   rooty=row.winfo_rooty() + 5)
                root.update()
                for at in (row.winfo_rooty() + 12, y):  # past the slop, then to where it goes
                    row.event_generate("<B1-Motion>", x=5, y=5, rootx=row.winfo_rootx() + 5, rooty=at)
                    root.update()
                then()
                row.event_generate("<ButtonRelease-1>", x=5, y=5)
                root.update()

            # Picked up, aimed below the last row with a line there, and dropped: last, and saved.
            a, b, last = rows()
            line = lambda: drag.lines[app.repo_list].winfo_manager()
            seen = []
            drag_to(a, last.winfo_rooty() + last.winfo_height() - 2, lambda: seen.append((said(), line())))
            self.assertEqual(seen, [("octo/a: position 3 of 3.", "place")])
            self.assertEqual(self.order(app, tree), ["b", "direct-repo", "a"])
            self.assertEqual(said(), f"Moved octo/a to position 3 of 3. {ca.App.UNDO} undoes it.")
            self.assertEqual((line(), app.only), ("", None))  # the line's gone; a drag isn't a click

            # Escape while dragging puts it back, and the release after does nothing: not even a click.
            b, last, a = rows()
            drag_to(b, last.winfo_rooty() + last.winfo_height() - 2, lambda: b.event_generate("<Escape>"))
            self.assertEqual(self.order(app, tree), ["b", "direct-repo", "a"])
            self.assertEqual((said(), line(), app.only), ("Cancelled. octo/b is back at position 1 of 3.", "", None))

            # Near the canvas's edge the list scrolls.
            with mock.patch.object(app.side_canvas, "yview_scroll") as scrolled:
                edge = app.side_canvas.winfo_rooty() + app.side_canvas.winfo_height() - 2
                drag_to(b, edge, lambda: None)
            scrolled.assert_called_with(1, "units")
            self.assertIsNone(drag.timer)

            # A press and release where it started is the click it always was: the repo is picked.
            b = app.repo_rows[app.repos[0]]
            b.event_generate("<ButtonPress-1>", x=5, y=5, rootx=b.winfo_rootx() + 5, rooty=b.winfo_rooty() + 5)
            b.event_generate("<ButtonRelease-1>", x=5, y=5)
            self.assertEqual(app.only, app.repos[0])

        self.reorder_window(check)

    def test_window_and_settings_work_from_the_keyboard(self):
        import tkinter as tk
        from tkinter import ttk

        def check(root, app, tree):
            # Tab reaches the sidebar's rows, and the table comes before the log under it.
            reached, at = [], app.search
            for _ in range(80):
                at = at.tk_focusNext()
                if at in reached:
                    break
                reached.append(at)
            names = [str(w) for w in reached]
            self.assertIn(str(app.view_rows["ready"]), names)
            self.assertIn(str(app.repo_rows[REPO]), names)
            self.assertLess(names.index(str(tree)), names.index(str(app.disclosure)))

            # A view's row: Return picks it, Down goes to the next row.
            row = app.view_rows["ready"]
            row.focus_force()
            root.update()
            self.assertIn("focus", row.state())  # its ring
            row.event_generate("<Return>")
            self.assertEqual(app.view, "ready")
            row.event_generate("<Down>")
            root.update()
            self.assertIs(root.focus_get(), app.view_rows["reviewing"])
            app.pick_view("all")

            # The table keeps its focus row through a poll, and has the usual keys.
            tree.focus_force()
            tree.focus(ROW)
            tree.selection_set(ROW)
            app.render()
            self.assertEqual(tree.focus(), ROW)
            tree.event_generate("<<Copy>>")
            self.assertEqual(root.clipboard_get(), "https://github.com/octo/direct-repo/pull/7")
            with mock.patch.object(tk.Menu, "tk_popup", autospec=True) as popup:
                tree.event_generate("<Shift-F10>")
            self.assertIs(popup.call_args.args[0], app.pr_menu)
            tree.event_generate("<Escape>")
            self.assertEqual(tree.selection(), ())

            # Settings: its tabs, a repo's line, switch and remove button all take the focus, and Alt+Up moves the
            # line's repo there too, saying so under the list.
            app.settings()
            prefs = app.prefs
            tabs = [w for w in self.kin(prefs.strip, ttk.Radiobutton)]
            self.assertTrue(all(str(tab.cget("takefocus")) != "0" for tab in tabs))
            next(tab for tab in tabs if tab.cget("text") == "Repositories").invoke()
            root.update()
            line = prefs.repo_rows[REPO].line
            for widget in (line, prefs.repo_rows[REPO].switch, *self.kin(line, ttk.Button)):
                self.assertNotEqual(str(widget.cget("takefocus")), "0")
            line.focus_force()
            root.update()
            line.event_generate("<Alt-Up>")
            root.update()
            self.assertEqual(self.order(app, tree), ["a", "direct-repo", "b"])
            shown = {str(row): repo for repo, row in prefs.repo_rows.items()}
            self.assertEqual([shown[str(w)] for w in prefs.repo_list.pack_slaves()], app.repos)
            self.assertEqual(prefs.repo_note.cget("text"),
                             f"Moved octo/direct-repo to position 2 of 3. {ca.App.UNDO} undoes it.")
            # The appearance names are radio buttons now: Space chooses one.
            prefs.looks["dark"][1].invoke()
            self.assertEqual((app.appearance, prefs.look.get()), ("dark", "dark"))
            prefs.close()

        self.reorder_window(check)

if __name__ == "__main__":
    unittest.main()
