import os
import tempfile

# Before anything imports app.engine, which points prherd's sign-in file at the data dir once, at import.
os.environ["PRHERD_DATA_DIR"] = tempfile.mkdtemp(prefix="prherd-test-")
for name in ("GH_TOKEN", "GITHUB_TOKEN", "PRHERD_REPOS", "PRHERD_AUTH", "PRHERD_ALLOWED_HOSTS"):
    os.environ.pop(name, None)

import pytest  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from app import config, db  # noqa: E402
from app.watcher import Watcher  # noqa: E402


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
