"""One process, one port: /api, and the built SPA as the catch-all. The watcher polls on a thread beside it."""

from __future__ import annotations

import os
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles

from app import api, auth, db, version
from app.config import get_settings
from app.engine import prherd
from app.signin import SignIns
from app.watcher import Watcher


def announce_token() -> None:
    with db.session() as s:
        token = auth.ensure_token(s)
    if not auth.enforced():
        return
    if token:
        print("[prherd] The UI is reachable off this machine, so it needs a sign-in token.\n"
              f"[prherd] Your token, shown this once: {token}\n"
              "[prherd] Lost it? docker exec <container> python -m app.mint", flush=True)
    elif get_settings().admin_token:
        print("[prherd] Sign-in is required; use PRHERD_ADMIN_TOKEN.", flush=True)
    else:
        print("[prherd] Sign-in is required; use the token printed at first start, or mint another with "
              "python -m app.mint.", flush=True)


def seed_repos(watcher: Watcher, targets: str) -> None:
    """PRHERD_REPOS: repos to watch, added at each start if they aren't already. Resolving one asks GitHub."""
    for target in targets.replace(",", " ").split():
        try:
            repo = prherd.resolve(target)
        except RuntimeError as e:
            watcher.log(f"{target}: can't add from PRHERD_REPOS ({e})")
            continue
        with db.session() as s:
            if s.get(db.Repo, repo) is None:
                db.add_repo(s, repo)
                watcher.log(f"{repo}: added from PRHERD_REPOS")
    watcher.poll_now()


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.get_engine()
    announce_token()
    watcher = Watcher()
    app.state.watcher = watcher
    app.state.signins = SignIns(lambda host, login: (watcher.log(f"{host}: signed in as {login}"),
                                                     watcher.poll_now()))
    watcher.log(f"prherd {version()} watching for a go-ahead from bot id {prherd.BOT_ID}")
    watcher.start()
    if targets := os.environ.get("PRHERD_REPOS", "").strip():
        threading.Thread(target=seed_repos, args=(watcher, targets), daemon=True).start()
    yield
    watcher.stop()


class SPA(StaticFiles):
    """The built SvelteKit app: a file if there is one, else index.html for the client-side router."""

    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except HTTPException as e:
            if e.status_code != 404 or path.startswith("api"):
                raise
            return await super().get_response("index.html", scope)


def create_app() -> FastAPI:
    app = FastAPI(title="prherd", version=version(), lifespan=lifespan, docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def guard(request, call_next):
        response = await auth.host_guard(request, call_next)
        # Merge buttons must never load in someone else's frame.
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Content-Security-Policy", "frame-ancestors 'none'")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    # Before the SPA mount, so /api wins over the client-side router.
    app.include_router(api.public)
    app.include_router(api.router)
    frontend = get_settings().frontend_dir
    if frontend and (frontend / "index.html").is_file():
        app.mount("/", SPA(directory=frontend, html=True), name="spa")
    return app


app = create_app()
