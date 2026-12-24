"""The MCP server, driven over HTTP as a client would."""

import pytest

from app.engine import prherd
from app.watcher import Snapshot
from tests.test_api import client, pr  # noqa: F401  (client is a fixture)

HEADERS = {"accept": "application/json, text/event-stream"}


def rpc(c, method, params=None, **headers):
    return c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
                  headers=HEADERS | headers)


def call(c, tool, **arguments):
    """(is it an error, the structured result or the error's text)"""
    result = rpc(c, "tools/call", {"name": tool, "arguments": arguments}).json()["result"]
    if result.get("isError"):
        return True, result["content"][0]["text"]
    out = result["structuredContent"]
    return False, out["result"] if set(out) == {"result"} else out


@pytest.fixture
def mcp(client):  # noqa: F811
    assert client.put("/api/mcp", json={"enabled": True}).json() == {"enabled": True, "token_required": False}
    return client


def test_off_until_turned_on(client):  # noqa: F811
    assert client.get("/api/mcp").json()["enabled"] is False
    assert rpc(client, "tools/list").status_code == 404
    client.put("/api/mcp", json={"enabled": True})
    init = rpc(client, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                      "clientInfo": {"name": "t", "version": "1"}}).json()["result"]
    assert init["serverInfo"]["name"] == "prherd" and "can't be undone" in init["instructions"]
    client.put("/api/mcp", json={"enabled": False})
    assert rpc(client, "tools/list").status_code == 404


def test_same_guard_and_token_as_the_api(make_client):
    with make_client(auth="always", admin_token="s3cret") as c:
        admin = {"authorization": "Bearer s3cret"}
        c.put("/api/mcp", json={"enabled": True}, headers=admin)
        r = rpc(c, "tools/list")
        assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
        assert rpc(c, "tools/list", **admin).status_code == 200
        assert rpc(c, "tools/list", **admin, host="evil.example").status_code == 403
        assert rpc(c, "tools/list", **admin, origin="https://evil.example").status_code == 403
        # A client's own token works until it's revoked, and can't revoke itself.
        assert c.post("/api/tokens", json={"name": "Claude"}).status_code == 401
        mine = {"authorization": "Bearer " + c.post("/api/tokens", json={"name": "Claude"}, headers=admin).json()["token"]}
        assert rpc(c, "tools/list", **mine).status_code == 200
        [row] = c.get("/api/tokens", headers=mine).json()
        assert row["name"] == "Claude" and row["current"] and "token" not in row and "token_hash" not in row
        assert c.delete(f"/api/tokens/{row['id']}", headers=mine).status_code == 409
        assert c.delete(f"/api/tokens/{row['id']}", headers=admin).status_code == 200
        assert rpc(c, "tools/list", **mine).status_code == 401


def test_tools_say_what_they_change_and_cannot_grant_access(mcp):
    tools = {t["name"]: t for t in rpc(mcp, "tools/list").json()["result"]["tools"]}
    assert all(t["description"] and "readOnlyHint" in t["annotations"] for t in tools.values())
    assert tools["merge_pull_requests"]["annotations"]["destructiveHint"] is True
    assert tools["list_pull_requests"]["annotations"]["readOnlyHint"] is True
    assert not [name for name in tools if "mcp" in name or "tokens" in name]


def test_repositories_and_settings(mcp):
    assert call(mcp, "add_repository", target="o/a")[1]["id"] == "github.com/o/a"
    call(mcp, "add_repository", target="o/b")
    assert call(mcp, "reorder_repositories", order=["github.com/o/b"]) == (False, ["github.com/o/b", "github.com/o/a"])
    assert call(mcp, "update_repository", repo="github.com/o/a", active=False)[1]["active"] is False
    assert [r["status"] for r in call(mcp, "list_repositories")[1]] == ["waiting", "paused"]
    [available] = call(mcp, "list_available_repositories", search="O/C")[1]
    assert [r["name"] for r in available["repos"]] == ["o/c"]
    # What a route refuses comes back as an error the client can read.
    assert call(mcp, "remove_repository", repo="o/a")[0]
    assert "local checkout" in call(mcp, "add_repository", target="/etc")[1]
    assert "interval" in call(mcp, "update_settings", interval=0)[1]
    assert call(mcp, "remove_repository", repo="github.com/o/a") == (False, {"ok": True})
    assert call(mcp, "update_settings", mode="admin", auto_merge=False)[1] == {
        "mode": "admin", "interval": 60, "auto_merge": False}
    assert call(mcp, "update_settings", mode="queue")[1]["mode"] == ""
    assert call(mcp, "list_accounts")[1][0]["login"] == "octocat"
    assert call(mcp, "get_activity", limit=1)[0] is False
    assert call(mcp, "github_sign_in_status") == (False, {"state": "none"})
    assert "isn't connected" in call(mcp, "disconnect_account", host="github.com", login="nobody")[1]


def test_pull_requests_merge_only_at_the_head_seen(mcp, monkeypatch):
    call(mcp, "add_repository", target="o/a")
    mcp.app.state.watcher.snapshots["github.com/o/a"] = Snapshot(
        rows=[(pr(1), "👍"), (pr(2), "don't merge")], polled_at=1.0)
    assert call(mcp, "get_overview")[1]["verdicts"] == {"thumbs": 1, "held": 1}
    [one] = call(mcp, "list_pull_requests", verdict="thumbs")[1]
    assert call(mcp, "get_pull_request", pr=one["id"])[1]["readiness"]
    merged, marked = [], []
    monkeypatch.setattr(prherd, "merge", lambda repo, p, mode, live: merged.append(p["number"]) or "merged now (force)")
    monkeypatch.setattr(prherd, "mark", lambda repo, n, dont: marked.append((repo, n, dont)) or "marked")
    assert "new commits" in call(mcp, "merge_pull_requests", heads={one["id"]: "0ld"})[1][0]["result"]
    assert "not merged" in call(mcp, "merge_pull_requests", heads={"github.com/o/a#2": one["head_oid"]})[1][0]["result"]
    assert merged == []
    assert call(mcp, "merge_pull_requests", heads={one["id"]: one["head_oid"]})[1][0]["result"] == "merged now (force)"
    assert merged == [1]
    # Only watched repos: a client can't use prherd's sign-in on any other.
    assert "isn't watched" in call(mcp, "hold_pull_requests", prs=["github.com/o/a#1", "github.com/x/y#1"])[1]
    assert marked == []
    assert call(mcp, "hold_pull_requests", prs=[one["id"]])[1][0]["result"] == "marked"
