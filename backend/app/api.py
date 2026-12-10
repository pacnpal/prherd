"""The /api routes. Each one writes desired state to SQLite or acts on GitHub through prherd, then wakes the watcher.

Routes are plain (sync) functions: prherd's GitHub calls block, so FastAPI runs them on its thread pool.
"""

from __future__ import annotations

import os
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session
from starlette.requests import Request

from app import auth, db, version, views
from app.engine import prherd

public = APIRouter(prefix="/api")
router = APIRouter(prefix="/api", dependencies=[Depends(auth.require_token)])


def state(request: Request):
    return request.app.state


# --- public ------------------------------------------------------------------------------------------------------


@public.get("/health")
def health() -> dict:
    return {"status": "ok", "version": version()}


@public.get("/auth/status")
def auth_status(request: Request, s: Session = Depends(db.get_session)) -> dict:
    required = auth.enforced()
    return {"required": required, "ok": not required or auth.valid(auth.bearer(request), s)}


# --- what's being watched ----------------------------------------------------------------------------------------


def hosts(s: Session) -> list[str]:
    """The GitHub hosts to be signed in to: each watched repo's, and the default one first."""
    found = [prherd.default_host()] + [r.id.split("/", 1)[0] for r in db.repos(s)]
    return list(dict.fromkeys(found))


@router.get("/state")
def get_state(request: Request, s: Session = Depends(db.get_session)) -> dict:
    watcher = state(request).watcher
    conf = db.settings(s)
    merging = conf["auto_merge"]
    now = time.time()
    repos, prs = [], []
    with watcher.lock:
        for row in db.repos(s):
            snap = watcher.snapshots.get(row.id) if row.active else None
            repos.append({"id": row.id, "name": prherd.short(row.id), "active": row.active,
                          "status": views.repo_status(row.active, snap),
                          "open": len(snap.rows) if snap else 0,
                          "polled_at": snap.polled_at if snap else None,
                          "polling": watcher.polling == row.id})
            for pr, v in snap.rows if snap else []:
                prs.append(views.pr_row(row.id, pr, v, snap.details.get(pr["number"]), merging, now))
        next_in = None if watcher.next_poll_at is None else max(0, round(watcher.next_poll_at - now))
    return {"version": version(), "settings": conf, "modes": [{"label": l, "value": v} for l, v in prherd.MODES],
            "max_interval": prherd.MAX_INTERVAL, "hosts": hosts(s), "repos": repos, "prs": prs,
            "views": views.views(), "next_poll_in": next_in, "merged_today": watcher.merged_today()}


@router.get("/log")
def get_log(after: int = 0, s: Session = Depends(db.get_session)) -> list[dict]:
    return [{"id": line.id, "at": line.at, "text": line.text, "kind": line.kind}
            for line in db.log_lines(s, after)]


class Settings(BaseModel):
    mode: Literal["", "force", "admin"] | None = None
    interval: int | None = Field(default=None, ge=1, le=prherd.MAX_INTERVAL)
    auto_merge: bool | None = None


@router.patch("/settings")
def patch_settings(body: Settings, request: Request, s: Session = Depends(db.get_session)) -> dict:
    changes = body.model_dump(exclude_none=True)
    db.save_settings(s, changes)
    if "interval" in changes or changes.get("auto_merge"):
        state(request).watcher.poll_now()  # a new interval starts now; resumed merging needn't wait a whole one
    return db.settings(s)


@router.post("/poll")
def poll_now(request: Request) -> dict:
    state(request).watcher.poll_now()
    return {"ok": True}


# --- repositories ------------------------------------------------------------------------------------------------


class NewRepo(BaseModel):
    target: str = Field(min_length=1, max_length=500)


def resolve(target: str) -> str:
    """prherd.resolve(), without its local-checkout case: a path here names the server's disk, not the user's."""
    target = target.strip()
    if os.path.isdir(os.path.expanduser(target)) or target.startswith(("/", ".", "~")):
        raise HTTPException(422, "Give owner/repo or a URL. A local checkout only works in the desktop app.")
    try:
        return prherd.resolve(target)
    except prherd.Unauthorized as e:
        raise HTTPException(409, f"Sign in to {e.host} first, in Settings → Account.") from None
    except RuntimeError as e:
        raise HTTPException(422, str(e)) from None


@router.post("/repos")
def add_repo(body: NewRepo, request: Request, s: Session = Depends(db.get_session)) -> dict:
    row = db.add_repo(s, resolve(body.target))
    state(request).watcher.poll_now()
    return {"id": row.id, "name": prherd.short(row.id), "active": row.active}


class RepoChange(BaseModel):
    active: bool


@router.patch("/repos/{repo_id:path}")
def patch_repo(repo_id: str, body: RepoChange, request: Request, s: Session = Depends(db.get_session)) -> dict:
    row = s.get(db.Repo, repo_id)
    if row is None:
        raise HTTPException(404, f"{repo_id} isn't watched")
    row.active = body.active
    s.add(row)
    s.commit()
    watcher = state(request).watcher
    if body.active:
        watcher.poll_now()  # polled right away, as in the window
    else:
        watcher.forget(repo_id)
    return {"id": row.id, "active": row.active}


@router.delete("/repos/{repo_id:path}")
def delete_repo(repo_id: str, request: Request, s: Session = Depends(db.get_session)) -> dict:
    if row := s.get(db.Repo, repo_id):
        s.delete(row)
        s.commit()
    state(request).watcher.forget(repo_id)
    return {"ok": True}


class Order(BaseModel):
    order: list[str]


@router.put("/repos-order")
def put_order(body: Order, s: Session = Depends(db.get_session)) -> list[str]:
    db.reorder(s, body.order)
    return [r.id for r in db.repos(s)]


# --- acting on pull requests ---------------------------------------------------------------------------------------


class Action(BaseModel):
    action: Literal["merge", "review", "hold", "allow", "update"]
    prs: list[str] = Field(min_length=1, max_length=100)  # "host/owner/name#number"


def parse_pr(pr_id: str) -> tuple[str, int]:
    repo, _, number = pr_id.rpartition("#")
    if not repo or not number.isdigit():
        raise HTTPException(422, f"{pr_id} isn't host/owner/name#number")
    return repo, int(number)


@router.post("/prs/actions")
def act(body: Action, request: Request, s: Session = Depends(db.get_session)) -> list[dict]:
    """Act on each PR, as the window's menu does. Merge now merges at the head the last poll saw, so GitHub refuses
    it if someone has pushed since, and skips a PR showing Don't merge or Merge conflict. It uses --admin only in
    Admin mode, and behaves as Force otherwise."""
    watcher = state(request).watcher
    mode = "admin" if db.settings(s)["mode"] == "admin" else "force"
    results = []
    for pr_id in body.prs:
        repo, number = parse_pr(pr_id)
        if body.action == "merge":
            seen = watcher.find(repo, number)
            if seen is None:
                result = "not merged — not in the last poll"
            elif seen[1] in ("don't merge", "merge conflict"):
                result = f"not merged — {views.verdict(seen[1])['label']}"
            else:
                result = prherd.merge(repo, seen[0], mode, lambda repo=repo: db.is_active(repo))
        elif body.action == "review":
            result = prherd.request_review(repo, number)
        elif body.action in ("hold", "allow"):
            result = prherd.mark(repo, number, body.action == "hold")
        else:
            result = prherd.update_branch(repo, number)
        watcher.log(f"{pr_id}: {result}")
        results.append({"pr": pr_id, "result": result, "kind": prherd.kind_of(result)})
    watcher.poll_now()
    return results


# --- GitHub sign-in ----------------------------------------------------------------------------------------------


class Host(BaseModel):
    host: str = Field(min_length=1, max_length=255, pattern=r"^[A-Za-z0-9.-]+$")


class PastedToken(Host):
    token: str = Field(min_length=1, max_length=1000)


@router.get("/account")
def get_account(host: str) -> dict:
    name = prherd.env_token(host)[0]
    out = {"host": host, "env": name, "device_flow": host == "github.com", "signed_in": False}
    try:
        who = prherd.account(host)
    except prherd.Unauthorized:
        return out | {"error": f"GitHub refused ${name}" if name else ""}
    except prherd.GitHubError as e:
        return out | {"error": f"Couldn't check: {e}"}
    return out | who | {"signed_in": True}


@router.post("/signin/device")
def start_device(body: Host, request: Request) -> dict:
    if body.host != "github.com":
        raise HTTPException(422, f"{body.host} has no prherd app to approve. Paste a token instead.")
    return state(request).signins.start(body.host).public()


@router.get("/signin/device")
def device_status(host: str, request: Request) -> dict:
    flow = state(request).signins.status(host)
    return flow.public() if flow else {"state": "none"}


@router.delete("/signin/device")
def cancel_device(host: str, request: Request) -> dict:
    state(request).signins.cancel(host)
    return {"ok": True}


@router.post("/signin/token")
def paste_token(body: PastedToken, request: Request) -> dict:
    try:
        who = prherd.use_token(body.host, body.token)
    except prherd.SignInFailed as e:
        raise HTTPException(422, str(e)) from None
    state(request).watcher.log(f"{body.host}: signed in as {who['login']}")
    state(request).watcher.poll_now()
    return who | {"signed_in": True}


@router.post("/signout")
def sign_out(body: Host, request: Request) -> dict:
    try:
        prherd.sign_out(body.host)
    except prherd.SignInFailed as e:
        raise HTTPException(409, str(e)) from None
    state(request).watcher.log(f"{body.host}: signed out")
    return {"ok": True}
