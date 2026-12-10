import os
import tempfile

# Before anything imports app.engine, which points prherd's sign-in file at the data dir once, at import.
os.environ["PRHERD_DATA_DIR"] = tempfile.mkdtemp(prefix="prherd-test-")
for name in ("GH_TOKEN", "GITHUB_TOKEN", "PRHERD_REPOS", "PRHERD_AUTH", "PRHERD_ALLOWED_HOSTS"):
    os.environ.pop(name, None)

import json  # noqa: E402
import re  # noqa: E402

import pytest  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from app import config, db  # noqa: E402
from app.engine import prherd  # noqa: E402
from app.watcher import Watcher  # noqa: E402


class FakeGitHub:
    """Stands in for GitHub at prherd.send(): each token signs in as a login that can see some repos.
    users: {token: (login, {"owner/name": "admin" | "push" | "pull"})}."""

    def __init__(self):
        self.users: dict[str, tuple[str, dict[str, str]]] = {}
        self.sent: list[tuple[str, str]] = []  # (login, path)
        self.approver: tuple[str, dict[str, str]] | None = None  # who's signed in to GitHub in the browser
        self.issued = 0

    def grant(self, user: tuple[str, dict[str, str]]) -> tuple[int, dict, bytes]:
        """A new expiring OAuth token and its refresh token, as GitHub's app tokens come."""
        self.issued += 1
        token, renew = f"oauth-{self.issued}", f"refresh-{self.issued}"
        self.users[token] = self.users[renew] = user
        return 200, {}, json.dumps({"access_token": token, "refresh_token": renew, "expires_in": 28800,
                                    "token_type": "bearer", "scope": "repo,workflow"}).encode()

    def oauth(self, path: str, form: dict[str, str]) -> tuple[int, dict, bytes]:
        if path == "login/device/code":
            assert form["client_id"] == prherd.CLIENT_ID and form["scope"] == "repo workflow"
            return 200, {}, json.dumps({"device_code": "dev-1", "user_code": "ABCD-1234", "interval": 0.01,
                                        "verification_uri": "https://github.com/login/device"}).encode()
        if form.get("grant_type") == "refresh_token":
            user = self.users.pop(form["refresh_token"], None)  # each refresh token works once
            return self.grant(user) if user else (200, {}, b'{"error": "bad_refresh_token"}')
        if self.approver is None:
            return 200, {}, b'{"error": "authorization_pending"}'
        return self.grant(self.approver)

    def send(self, method, url, body=None, headers=None):
        if m := re.fullmatch(r"https://github\.com/(login/.+)", url):
            from urllib.parse import parse_qsl
            return self.oauth(m[1], dict(parse_qsl(body.decode())))
        token = (headers or {}).get("Authorization", "").removeprefix("Bearer ")
        if token not in self.users:
            return 401, {}, b'{"message": "Bad credentials"}'
        login, repos = self.users[token]
        path = re.sub(r"^https://api\.github\.com/", "", url)
        self.sent.append((login, path))
        if path == "user":
            return 200, {"x-oauth-scopes": "repo, workflow"}, json.dumps({"login": login}).encode()
        def describe(nwo):
            level = repos[nwo]
            perms = {"admin": level == "admin", "maintain": False, "push": level in ("admin", "push"), "pull": True}
            return {"html_url": f"https://github.com/{nwo}", "full_name": nwo, "permissions": perms}
        if path.startswith("user/repos?"):  # listed in the order they were last pushed to, two a page
            page = int(m[1]) if (m := re.search(r"[?&]page=(\d+)", path)) else 1
            listed = list(repos)[(page - 1) * 2:page * 2]
            more = len(repos) > page * 2
            link = {"link": f'<{url.split("&page=")[0]}&page={page + 1}>; rel="next"'} if more else {}
            return 200, link, json.dumps([describe(nwo) for nwo in listed]).encode()
        if (m := re.fullmatch(r"repos/([^/]+/[^/]+)", path)) and m[1] in repos:
            return 200, {}, json.dumps(describe(m[1])).encode()
        return 404, {}, b'{"message": "Not Found"}'


@pytest.fixture
def github(monkeypatch, tmp_path):
    """A fake GitHub, and prherd's sign-ins kept in a file of this test's own, never a real keychain."""
    fake = FakeGitHub()
    monkeypatch.setattr(prherd, "send", fake.send)
    monkeypatch.setattr(prherd, "keychain", lambda action, key, secret=None: True if action == "delete" else None)
    monkeypatch.setattr(prherd, "TOKENS", str(tmp_path / "signin.json"))
    for name in ("SIGNINS", "HELD"):
        monkeypatch.setattr(prherd, name, {})
    for name in ("REJECTED", "REFUSED"):
        monkeypatch.setattr(prherd, name, set())
    return fake


@pytest.fixture
def make_client(monkeypatch, tmp_path):
    """A client on a fresh database, with the watcher's thread never started (so nothing reaches GitHub)."""
    monkeypatch.setattr(Watcher, "start", lambda self: None)

    def make(peer="127.0.0.1", **env):
        monkeypatch.setenv("PRHERD_DATA_DIR", str(tmp_path))
        for key, value in env.items():
            monkeypatch.setenv(f"PRHERD_{key.upper()}", value)
        config.get_settings.cache_clear()
        db.get_engine.cache_clear()
        from app.main import create_app

        return TestClient(create_app(), base_url="http://127.0.0.1:8080", client=(peer, 50000))

    yield make
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()
