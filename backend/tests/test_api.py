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
def client(make_client, monkeypatch):
    monkeypatch.setattr(prherd, "resolve", lambda target: f"github.com/{target.strip()}")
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


def test_signed_out_add_says_sign_in(client, monkeypatch):
    def refuse(target):
        raise prherd.Unauthorized("github.com", "no token")
    monkeypatch.setattr(prherd, "resolve", refuse)
    r = client.post("/api/repos", json={"target": "o/a"})
    assert r.status_code == 409 and "Sign in" in r.json()["detail"]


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
    results = client.post("/api/prs/actions", json={
        "action": "merge", "prs": ["github.com/o/a#1", "github.com/o/a#2", "github.com/o/a#9"]}).json()
    assert calls == [("github.com/o/a", "abcdef1234567890", "force")]  # Queue mode merges as Force
    assert [r["result"] for r in results] == ["merged now (force)", "not merged — Don't merge",
                                              "not merged — not in the last poll"]
    log = client.get("/api/log").json()  # newest first, as in the window
    assert [(l["text"], l["kind"]) for l in log[:3]][::-1][0] == ("github.com/o/a#1: merged now (force)", "merge")
    assert client.get("/api/state").json()["merged_today"] == 1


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


def test_merge_mode_follows_auto_merge(client):
    watcher = client.app.state.watcher
    client.patch("/api/settings", json={"mode": "force"})
    assert watcher.merge_mode() == "force"
    client.patch("/api/settings", json={"auto_merge": False})
    assert watcher.merge_mode() is None
