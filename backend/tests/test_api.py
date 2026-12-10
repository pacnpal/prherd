import json

import pytest

from app import db
from app.engine import prherd
from app.watcher import Snapshot


def pr(number, **extra):
    return {"id": f"PR{number}", "number": number, "title": f"PR {number}", "headRefOid": "abcdef1234567890",
            "headRefName": "feature", "baseRefName": "main", "isDraft": False, "autoMergeRequest": None,
            "mergeable": "MERGEABLE", "updatedAt": "2026-12-10T10:00:00Z", "labels": [],
            "author": {"login": "someone", "is_bot": False}} | extra


@pytest.fixture
def client(make_client, github, monkeypatch):
    """Signed in with $GH_TOKEN as octocat, who can merge in o/a, o/b and o/c."""
    monkeypatch.setenv("GH_TOKEN", "env-token")
    github.users["env-token"] = ("octocat", {"o/a": "push", "o/b": "push", "o/c": "push"})
    with make_client() as c:
        yield c


def test_settings_saved_and_validated(client):
    assert client.patch("/api/settings", json={"mode": "admin", "interval": 30}).json() == {
        "mode": "admin", "interval": 30, "auto_merge": True}
    assert client.patch("/api/settings", json={"mode": "yolo"}).status_code == 422
    assert client.patch("/api/settings", json={"interval": 0}).status_code == 422
    assert client.get("/api/state").json()["settings"]["mode"] == "admin"


def test_repos_add_order_pause_remove(client):
    for name in ("o/a", "o/b", "o/c"):
        assert client.post("/api/repos", json={"target": name}).status_code == 200
    assert client.post("/api/repos", json={"target": "/etc"}).status_code == 422  # never the server's disk
    assert client.put("/api/repos-order", json={"order": ["github.com/o/c"]}).json() == [
        "github.com/o/c", "github.com/o/a", "github.com/o/b"]
    assert client.patch("/api/repos/github.com/o/a", json={"active": False}).json()["active"] is False
    repos = {r["id"]: r for r in client.get("/api/state").json()["repos"]}
    assert repos["github.com/o/a"]["status"] == "paused" and repos["github.com/o/b"]["status"] == "waiting"
    client.delete("/api/repos/github.com/o/a")
    assert [r["name"] for r in client.get("/api/state").json()["repos"]] == ["o/c", "o/b"]


def test_signed_out_add_says_connect_an_account(client, monkeypatch):
    monkeypatch.delenv("GH_TOKEN")
    r = client.post("/api/repos", json={"target": "o/a"})
    assert r.status_code == 409 and r.json()["detail"] == "Connect a GitHub account for github.com first, in GitHub accounts."


def test_each_repo_is_watched_as_the_account_that_can_merge_there(client, github, monkeypatch):
    github.users["work-token"] = ("worker", {"o/a": "pull", "work/api": "admin"})
    github.users["side-token"] = ("sidekick", {"o/a": "admin"})
    for token in ("work-token", "side-token"):
        assert client.post("/api/accounts/token", json={"host": "github.com", "token": token}).status_code == 200
    listed = client.get("/api/accounts").json()
    assert [(a["name"], a["login"], a["env"]) for a in listed] == [
        ("", "octocat", "GH_TOKEN"), ("worker", "worker", None), ("sidekick", "sidekick", None)]
    # Each repo goes to the account with the most access; a tie to the first listed.
    added = {t: client.post("/api/repos", json={"target": t}).json() for t in ("o/a", "work/api", "o/b")}
    assert {t: (r["account"], r["can_merge"]) for t, r in added.items()} == {
        "o/a": ("sidekick", True), "work/api": ("worker", True), "o/b": ("", True)}
    r = client.post("/api/repos", json={"target": "secret/repo"})
    assert r.status_code == 422 and r.json()["detail"] == "secret/repo isn't on github.com, or any connected account can't see it."
    # Moved by hand, to an account that can only read there: allowed, and said.
    moved = client.patch("/api/repos/github.com/o/a", json={"account": "worker"}).json()
    assert (moved["account"], moved["can_merge"]) == ("worker", False)
    assert client.patch("/api/repos/github.com/o/a", json={"account": "nobody"}).status_code == 422
    # Polls and actions go out as the repo's account.
    seen = []
    monkeypatch.setattr(prherd, "mark", lambda repo, n, dont: seen.append(("act", repo, prherd.ACCOUNT.get())) or "marked")
    monkeypatch.setattr(prherd, "poll", lambda repo, *rest: seen.append(("poll", repo, prherd.ACCOUNT.get())) or [])
    client.post("/api/prs/actions", json={"action": "hold", "prs": ["github.com/work/api#1", "github.com/o/b#2"]})
    watcher = client.app.state.watcher
    monkeypatch.setattr(watcher.wake, "wait", lambda timeout=None: watcher.halt.set())  # one pass, then stop
    watcher.run()
    assert seen == [("act", "github.com/work/api", "worker"), ("act", "github.com/o/b", ""),
                    ("poll", "github.com/o/a", "worker"), ("poll", "github.com/work/api", "worker"),
                    ("poll", "github.com/o/b", "")]
    # Disconnecting worker moves work/api to nobody (no one else sees it) and o/a back to sidekick.
    r = client.delete("/api/accounts", params={"host": "github.com", "name": "worker"}).json()
    assert r["moved"] == [{"repo": "github.com/o/a", "account": "sidekick"}]
    assert [a["name"] for a in client.get("/api/accounts").json()] == ["", "sidekick"]
    assert client.delete("/api/accounts", params={"host": "github.com", "name": ""}).status_code == 422


def test_state_lists_last_poll_with_window_wording(client):
    client.post("/api/repos", json={"target": "o/a"})
    client.app.state.watcher.snapshots["github.com/o/a"] = Snapshot(
        rows=[(pr(1), "👍"), (pr(2, mergeable="CONFLICTING"), "merge conflict")], polled_at=1.0)
    state = client.get("/api/state").json()
    assert state["repos"][0]["status"] == "attention" and state["repos"][0]["open"] == 2
    one, two = state["prs"]
    assert one["verdict"] == {"key": "thumbs", "label": "Thumbs up", "tone": "ok", "icon": "thumb"}
    assert one["headline"]["title"] == "Cleared — merges on the next poll"
    assert one["url"] == "https://github.com/o/a/pull/1" and one["head"] == "abcdef1"
    assert two["verdict"]["key"] == "conflict" and two["readiness"][1]["tone"] == "bad"


def test_merge_now_uses_the_polled_head_and_skips_held(client, monkeypatch):
    client.post("/api/repos", json={"target": "o/a"})
    client.app.state.watcher.snapshots["github.com/o/a"] = Snapshot(
        rows=[(pr(1), None), (pr(2), "don't merge")], polled_at=1.0)
    calls = []
    monkeypatch.setattr(prherd, "merge", lambda repo, p, mode, live: calls.append((repo, p["headRefOid"], mode))
                        or "merged now (force)")
    prs = ["github.com/o/a#1", "github.com/o/a#2", "github.com/o/a#9"]
    assert client.post("/api/prs/actions", json={"action": "merge", "prs": prs}).status_code == 422
    seen = dict.fromkeys(prs, "abcdef1234567890")
    results = client.post("/api/prs/actions", json={"action": "merge", "prs": prs, "heads": seen}).json()
    assert calls == [("github.com/o/a", "abcdef1234567890", "force")]  # Queue mode merges as Force
    assert [r["result"] for r in results] == ["merged now (force)", "not merged — Don't merge",
                                              "not merged — not in the last poll"]
    # A push the last poll saw after the page showed the PR wasn't confirmed: not merged.
    stale = client.post("/api/prs/actions", json={"action": "merge", "prs": prs[:1], "heads": {prs[0]: "0ld"}})
    assert stale.json()[0]["result"] == "not merged — new commits since you confirmed it; look again"
    assert len(calls) == 1
    log = client.get("/api/log").json()  # newest first, as in the window
    assert ("github.com/o/a#1: merged now (force)", "merge") in [(l["text"], l["kind"]) for l in log]


def test_other_actions_route_to_prherd(client, monkeypatch):
    seen = []
    monkeypatch.setattr(prherd, "mark", lambda repo, n, dont: seen.append(("mark", n, dont)) or "marked")
    monkeypatch.setattr(prherd, "request_review", lambda repo, n: seen.append(("review", n)) or "asked")
    client.post("/api/prs/actions", json={"action": "hold", "prs": ["github.com/o/a#3"]})
    client.post("/api/prs/actions", json={"action": "review", "prs": ["github.com/o/a#4"]})
    assert seen == [("mark", 3, True), ("review", 4)]
    assert client.post("/api/prs/actions", json={"action": "hold", "prs": ["nope"]}).status_code == 422


def test_device_flow_only_on_github_com(client):
    assert client.post("/api/signin/device", json={"host": "ghe.example.com"}).status_code == 422
    assert client.get("/api/signin/device", params={"host": "github.com"}).json() == {"state": "none"}


def test_watcher_drops_a_repo_set_inactive_mid_poll(client, monkeypatch):
    client.post("/api/repos", json={"target": "o/a"})
    watcher = client.app.state.watcher

    def poll(repo, log, mode, details, live):
        with db.session() as s:
            row = s.get(db.Repo, repo)
            row.active = False
            s.add(row)
            s.commit()
        return None
    monkeypatch.setattr(prherd, "poll", poll)
    watcher.poll_one("github.com/o/a")
    assert "github.com/o/a" not in watcher.snapshots


def test_polls_notify_as_the_window_does_and_refresh_never_merges(client, monkeypatch):
    client.post("/api/repos", json={"target": "o/a"})
    watcher = client.app.state.watcher
    lists = iter([[(pr(1), None), (pr(2), None)], [(pr(1), "👍"), (pr(2), "merge conflict")], [(pr(2), "merge conflict")]])
    modes = []
    monkeypatch.setattr(prherd, "poll", lambda repo, log, mode, details, live: modes.append(mode()) or next(lists))
    monkeypatch.setattr(prherd, "pr_state", lambda repo, n: {"state": "MERGED", "title": f"PR {n}"})
    assert client.post("/api/repos/github.com/o/a/refresh").status_code == 200  # the first poll: nothing to compare
    watcher.poll_as("github.com/o/a", "")
    watcher.poll_as("github.com/o/a", "")  # #1 left the list, and GitHub says it merged
    state = client.get("/api/state").json()
    assert [(n["kind"], n["title"], n["body"]) for n in state["notices"]] == [
        ("cleared", "Codex cleared #1", "o/a · PR 1"), ("conflict", "Merge conflict on #2", "o/a · PR 2"),
        ("merged", "Merged #1", "o/a · PR 1")]
    assert state["merged_today"] == 1  # counted whoever merged it
    assert modes == [None, "", ""]  # Refresh never merges; the loop merges in Queue mode

    # GitHub stops taking the account: its repos wait for it, rather than every poll failing.
    monkeypatch.setattr(prherd, "signed_in", lambda host: False)
    watcher.poll_as("github.com/o/a", "")
    assert client.get("/api/state").json()["repos"][0]["signed_out"] and len(modes) == 3
    monkeypatch.setattr(prherd, "signed_in", lambda host: True)
    watcher.forget("github.com/o/a")  # set inactive and back: what happened meanwhile isn't announced
    lists = iter([[]])
    watcher.poll_as("github.com/o/a", "")
    state = client.get("/api/state").json()
    assert not state["repos"][0]["signed_out"] and len(state["notices"]) == 3
    client.patch("/api/repos/github.com/o/a", json={"active": False})
    assert client.post("/api/repos/github.com/o/a/refresh").status_code == 409


def test_a_poll_stops_when_its_repo_moves_to_another_account(client, github, monkeypatch):
    github.users["other-token"] = ("hubot", {"o/a": "pull"})
    client.post("/api/accounts/token", json={"host": "github.com", "token": "other-token"})
    client.post("/api/repos", json={"target": "o/a"})
    watcher = client.app.state.watcher
    asked = []

    def poll(repo, log, mode, details, live):
        asked.append(live())
        client.patch("/api/repos/github.com/o/a", json={"account": "hubot"})  # switched while it runs
        asked.append(live())  # prherd asks before each comment or merge
        return [(pr(1), "👍")]
    monkeypatch.setattr(prherd, "poll", poll)
    watcher.poll_as("github.com/o/a", "")
    assert asked == [True, False]
    assert "github.com/o/a" not in watcher.snapshots and "github.com/o/a" not in watcher.seen


def test_merge_now_stops_when_its_repo_moves_to_another_account(client, github, monkeypatch):
    github.users["other-token"] = ("hubot", {"o/a": "pull"})
    client.post("/api/accounts/token", json={"host": "github.com", "token": "other-token"})
    client.post("/api/repos", json={"target": "o/a"})
    client.app.state.watcher.snapshots["github.com/o/a"] = Snapshot(rows=[(pr(1), "👍")], polled_at=1.0)
    asked = []

    def merge(repo, p, mode, live):
        asked.append(live())
        client.patch("/api/repos/github.com/o/a", json={"account": "hubot"})  # switched mid-merge
        asked.append(live())  # prherd asks right before the merge itself
        return "not merged — stopped"
    monkeypatch.setattr(prherd, "merge", merge)
    client.post("/api/prs/actions", json={"action": "merge", "prs": ["github.com/o/a#1"],
                                          "heads": {"github.com/o/a#1": "abcdef1234567890"}})
    assert asked == [True, False]


def test_undo_puts_a_repo_back_as_it_was_in_one_request(client, github, monkeypatch):
    github.users["other-token"] = ("hubot", {"o/a": "pull"})
    client.post("/api/accounts/token", json={"host": "github.com", "token": "other-token"})
    woken = []
    monkeypatch.setattr(client.app.state.watcher, "poll_now", lambda: woken.append(1))
    row = client.post("/api/repos", json={"target": "github.com/o/a", "account": "hubot", "active": False}).json()
    assert (row["account"], row["active"], row["can_merge"]) == ("hubot", False, False)
    assert not woken  # an inactive repo isn't polled, so nothing merges before it's switched on
    repo = client.get("/api/state").json()["repos"][0]
    assert (repo["account"], repo["active"]) == ("hubot", False)


def test_merge_mode_follows_auto_merge(client):
    watcher = client.app.state.watcher
    client.patch("/api/settings", json={"mode": "force"})
    assert watcher.merge_mode() == "force"
    client.patch("/api/settings", json={"auto_merge": False})
    assert watcher.merge_mode() is None


def test_oauth_sign_in_connects_each_account_and_keeps_renewing_it(client, github, monkeypatch):
    """GitHub's device flow is how an account is connected, one more each time, whoever approves the code in the
    browser. Each keeps its refresh token under its own login, so an expiring token renews as that account."""
    import time as clock

    from app import accounts

    connected = []
    for login, repos in (("worker", {"work/api": "admin"}), ("sidekick", {"side/app": "push"})):
        flow = client.post("/api/signin/device", json={"host": "github.com"}).json()
        assert flow["state"] in ("starting", "waiting")
        github.approver = (login, repos)
        for _ in range(200):
            flow = client.get("/api/signin/device", params={"host": "github.com"}).json()
            if flow["state"] not in ("starting", "waiting"):
                break
            clock.sleep(0.01)
        assert (flow["state"], flow["login"], flow["code"]) == ("done", login, "ABCD-1234")
        github.approver = None
        connected.append(login)
    listed = client.get("/api/accounts").json()
    assert [(a["name"], a["via"]) for a in listed] == [("", "GH_TOKEN"), ("worker", "browser"), ("sidekick", "browser")]
    saved = json.loads(open(prherd.TOKENS).read())
    assert sorted(saved) == ["github.com@sidekick", "github.com@worker"]  # no temporary name left behind

    assert client.post("/api/repos", json={"target": "work/api"}).json()["account"] == "worker"
    # worker's token is about to expire: the next request renews it first, still as worker.
    with prherd.as_account("worker"):
        prherd.SIGNINS["github.com@worker"]["expires"] = clock.time()
        assert prherd.rest("github.com", "GET", "repos/work/api")["html_url"] == "https://github.com/work/api"
        renewed = prherd.signin("github.com")
    assert renewed["token"] == "oauth-3" and renewed["refresh"] == "refresh-3" and renewed["via"] == "browser"
    assert accounts.describe("github.com", "worker")["login"] == "worker"


def test_log_pages_forward_without_skipping(client):
    first = client.get("/api/log").json()[0]["id"]
    for i in range(7):
        db.append_log(f"line {i}", "info")
    from app.db import log_lines
    with db.session() as s:
        page = log_lines(s, first, limit=3)
        assert [l.text for l in page] == ["line 2", "line 1", "line 0"]  # the oldest unread, newest first
        rest = log_lines(s, page[0].id, limit=10)
        assert [l.text for l in rest] == [f"line {i}" for i in (6, 5, 4, 3)]


def test_available_repos_are_all_of_each_accounts_unwatched_ones_newest_push_first(client, github):
    github.users["work-token"] = ("worker", {"work/api": "admin", "o/a": "pull"})
    client.post("/api/accounts/token", json={"host": "github.com", "token": "work-token"})
    client.post("/api/repos", json={"target": "o/b"})
    listed = {a["name"]: [(r["id"], r["can_merge"]) for r in a["repos"]]
              for a in client.get("/api/repos-available").json()}
    # octocat's three come two a page: o/c, on the second, is listed too.
    assert listed == {"": [("github.com/o/a", True), ("github.com/o/c", True)],
                      "worker": [("github.com/work/api", True), ("github.com/o/a", False)]}
