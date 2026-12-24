"""The /api routes. Each one writes desired state to SQLite or acts on GitHub through prherd, then wakes the watcher.

Routes are plain (sync) functions: prherd's GitHub calls block, so FastAPI runs them on its thread pool.
"""

from __future__ import annotations

import os
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, select
from starlette.requests import Request

from app import accounts, auth, db, version, views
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


def account_hosts(s: Session) -> list[str]:
    """hosts(), then any other host an account is connected for."""
    return list(dict.fromkeys(hosts(s) + [row.host for row in s.exec(select(db.Account))]))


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
            repos.append({"id": row.id, "name": prherd.short(row.id), "active": row.active, "account": row.account,
                          "status": views.repo_status(row.active, snap),
                          "open": len(snap.rows) if snap else 0,
                          "polled_at": snap.polled_at if snap else None,
                          "polling": watcher.polling == row.id,
                          "signed_out": (row.id.split("/", 1)[0], row.account) in watcher.refused})
            for pr, v in snap.rows if snap else []:
                prs.append(views.pr_row(row.id, pr, v, snap.details.get(pr["number"]), merging, now))
        next_in = None if watcher.next_poll_at is None else max(0, round(watcher.next_poll_at - now))
        notices = list(watcher.notices)
    return {"version": version(), "settings": conf, "modes": [{"label": l, "value": v} for l, v in prherd.MODES],
            "max_interval": prherd.MAX_INTERVAL, "hosts": hosts(s), "repos": repos, "prs": prs,
            "views": views.views(), "next_poll_in": next_in, "merged_today": watcher.merged_today(),
            "notices": notices}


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
    account: str | None = None  # a login, "" for the default sign-in, or None to pick the one that can merge
    active: bool = True  # False lists it without polling it, as Undo does for a repo that was inactive


def locate(s: Session, target: str, account: str | None = None) -> tuple[str, str, bool]:
    """A typed repo -> (host/owner/name as GitHub names it now, the account to use, whether it can merge there).
    Without an account named, every connected one is asked and the one with the most access wins. A path names the
    server's disk, not the user's, so a local checkout only works in the desktop app."""
    target = target.strip()
    if os.path.isdir(os.path.expanduser(target)) or target.startswith(("/", ".", "~")):
        raise HTTPException(422, "Give owner/repo or a URL. A local checkout only works in the desktop app.")
    parsed = prherd.parse_target(target)
    if not parsed:
        raise HTTPException(422, f"Can't tell which repo {target} is. Give owner/repo or a URL.")
    host, nwo = prherd.remote_host(parsed[0], parsed[2]), parsed[1]
    if not accounts.names(s, host) and not account:
        raise HTTPException(409, f"Connect a GitHub account for {host} first, in GitHub accounts.")
    found = accounts.best(s, host, nwo, account)
    if found is None:
        who = accounts.label(account) if account is not None else "any connected account"
        raise HTTPException(422, f"{nwo} isn't on {host}, or {who} can't see it.")
    url = found[1].get("html_url") or ""
    if "://" not in url:
        raise HTTPException(422, f"Can't resolve {target}.")
    return url.split("://", 1)[1].rstrip("/"), found[0], accounts.permission(found[1]) > 0


@router.post("/repos")
def add_repo(body: NewRepo, request: Request, s: Session = Depends(db.get_session)) -> dict:
    repo_id, account, can_merge = locate(s, body.target, body.account)
    row = db.add_repo(s, repo_id, account, body.active)
    if row.active:
        state(request).watcher.poll_now()
    return {"id": row.id, "name": prherd.short(row.id), "active": row.active, "account": row.account,
            "can_merge": can_merge}


class RepoChange(BaseModel):
    active: bool | None = None
    account: str | None = None


@router.patch("/repos/{repo_id:path}")
def patch_repo(repo_id: str, body: RepoChange, request: Request, s: Session = Depends(db.get_session)) -> dict:
    row = s.get(db.Repo, repo_id)
    if row is None:
        raise HTTPException(404, f"{repo_id} isn't watched")
    can_merge = None
    if body.account is not None and body.account != row.account:
        host, nwo = row.id.split("/", 1)
        if body.account not in accounts.names(s, host):
            raise HTTPException(422, f"{accounts.label(body.account)} isn't connected for {host}.")
        found = accounts.best(s, host, nwo, body.account)
        if found is None:
            raise HTTPException(422, f"{accounts.label(body.account)} can't see {nwo}.")
        row.account, can_merge = body.account, accounts.permission(found[1]) > 0
        state(request).watcher.forget(repo_id)  # what the old account saw
    if body.active is not None:
        row.active = body.active
    s.add(row)
    s.commit()
    watcher = state(request).watcher
    if row.active:
        watcher.poll_now()  # polled right away, as in the window
    else:
        watcher.forget(repo_id)
    return {"id": row.id, "active": row.active, "account": row.account, "can_merge": can_merge}


@router.post("/repos/{repo_id:path}/refresh")
def refresh_repo(repo_id: str, request: Request, s: Session = Depends(db.get_session)) -> dict:
    """Refresh, as in the window: poll the repo now and show what's found, without merging. The next poll merges."""
    row = s.get(db.Repo, repo_id)
    if row is None or not row.active:
        raise HTTPException(409, f"{repo_id} isn't watched, so it isn't polled.")
    state(request).watcher.poll_as(row.id, row.account, merging=False)
    return {"ok": True}


@router.delete("/repos/{repo_id:path}")
def delete_repo(repo_id: str, request: Request, s: Session = Depends(db.get_session)) -> dict:
    if row := s.get(db.Repo, repo_id):
        s.delete(row)
        s.commit()
    state(request).watcher.forget(repo_id)
    return {"ok": True}


@router.get("/repos-available")
def available_repos(s: Session = Depends(db.get_session)) -> list[dict]:
    """Each connected account's repos to pick one to add, most recently pushed first, those already watched left
    out. An account GitHub refuses or can't reach lists none, with why."""
    watched = {r.id for r in db.repos(s)}
    out = []
    for host in account_hosts(s):
        for name in accounts.names(s, host):
            repos, error = [], ""
            with prherd.as_account(name):
                try:
                    listed = prherd.api(host, "user/repos?sort=pushed&direction=desc&per_page=100")  # every page
                except prherd.GitHubError as e:
                    listed, error = [], str(e)
            for repo in listed:
                url = repo.get("html_url") or ""
                repo_id = url.split("://", 1)[1].rstrip("/") if "://" in url else ""
                if repo_id and repo_id not in watched:
                    repos.append({"id": repo_id, "name": repo.get("full_name") or prherd.short(repo_id),
                                  "pushed_at": repo.get("pushed_at"), "private": bool(repo.get("private")),
                                  "can_merge": accounts.permission(repo) > 0})
            out.append({"host": host, "name": name, "repos": repos, "error": error})
    return out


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
    heads: dict[str, str] = {}  # Merge now: each PR's head commit as the person confirming it saw it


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
    if body.action == "merge" and (missing := [pr for pr in body.prs if pr not in body.heads]):
        raise HTTPException(422, f"Merge now needs the head commit you confirmed for {', '.join(missing)}.")
    for pr_id in body.prs:
        repo, number = parse_pr(pr_id)
        account = db.account_of(repo)
        with prherd.as_account(account):
            result = act_on(watcher, body.action, mode, repo, number, body.heads.get(pr_id, ""), account)
        watcher.log(f"{pr_id}: {result}")
        results.append({"pr": pr_id, "result": result, "kind": prherd.kind_of(result)})
    watcher.poll_now()
    return results


def act_on(watcher, action: str, mode: str, repo: str, number: int, confirmed: str = "", account: str = "") -> str:
    """One PR's action, as the account its repo is watched with. Merge now merges only the head confirmed: a poll
    that saw a newer push since the page showed it means that push wasn't confirmed, so it isn't merged."""
    if action == "merge":
        seen = watcher.find(repo, number)
        if seen is None:
            return "not merged — not in the last poll"
        if seen[0].get("headRefOid") != confirmed:
            return "not merged — new commits since you confirmed it; look again"
        if seen[1] in ("don't merge", "merge conflict"):
            return f"not merged — {views.verdict(seen[1])['label']}"
        return prherd.merge(repo, seen[0], mode, lambda: db.watched_as(repo, account))
    if action == "review":
        return prherd.request_review(repo, number)
    if action in ("hold", "allow"):
        return prherd.mark(repo, number, action == "hold")
    return prherd.update_branch(repo, number)


# --- the MCP server, and tokens for its clients ------------------------------------------------------------------


class McpSwitch(BaseModel):
    enabled: bool


@router.get("/mcp")
def get_mcp(s: Session = Depends(db.get_session)) -> dict:
    return {"enabled": db.mcp_enabled(s), "token_required": auth.enforced()}


@router.put("/mcp")
def put_mcp(body: McpSwitch, request: Request, s: Session = Depends(db.get_session)) -> dict:
    db.save_settings(s, {"mcp": body.enabled})
    state(request).watcher.log(f"MCP server turned {'on' if body.enabled else 'off'}")
    return get_mcp(s)


class NewToken(BaseModel):
    name: str = Field(min_length=1, max_length=100)


def describe_token(row: db.Token, request: Request) -> dict:
    return {"id": row.id, "name": row.name, "prefix": row.prefix, "created_at": row.created_at,
            "current": row.token_hash == auth.hash_token(auth.bearer(request))}


@router.get("/tokens")
def get_tokens(request: Request, s: Session = Depends(db.get_session)) -> list[dict]:
    """The sign-in tokens, never their plaintext. current: the one this request signed in with."""
    return [describe_token(row, request) for row in s.exec(select(db.Token).order_by(db.Token.id))]


@router.post("/tokens")
def add_token(body: NewToken, s: Session = Depends(db.get_session)) -> dict:
    """A new sign-in token. This response is the only place its plaintext appears."""
    return {"token": auth.mint(s, body.name)}


@router.delete("/tokens/{token_id}")
def delete_token(token_id: int, request: Request, s: Session = Depends(db.get_session)) -> dict:
    if row := s.get(db.Token, token_id):
        if describe_token(row, request)["current"]:
            raise HTTPException(409, "You're signed in with this token. Sign in with another to revoke it.")
        s.delete(row)
        s.commit()
    return {"ok": True}


# --- GitHub sign-in ----------------------------------------------------------------------------------------------


class Host(BaseModel):
    host: str = Field(min_length=1, max_length=255, pattern=r"^[A-Za-z0-9.-]+$")


class PastedToken(Host):
    token: str = Field(min_length=1, max_length=1000)


@router.get("/accounts")
def get_accounts(s: Session = Depends(db.get_session)) -> list[dict]:
    """Every connected account, each host's in the order they were connected, with how many repos use it."""
    using: dict[tuple[str, str], int] = {}
    for row in db.repos(s):
        key = (row.id.split("/", 1)[0], row.account)
        using[key] = using.get(key, 0) + 1
    return [accounts.describe(host, name) | {"repos": using.get((host, name), 0)}
            for host in account_hosts(s) for name in accounts.names(s, host)]


def connected(watcher, s: Session, host: str, login: str) -> None:
    """A new or renewed account: log it, give it any repo left without one, add PRHERD_REPOS it can now see, poll."""
    watcher.log(f"{host}: connected @{login}")
    for repo, account in accounts.reassign(s):
        watcher.log(f"{repo}: now watched as {accounts.label(account)}")
    seed(watcher, os.environ.get("PRHERD_REPOS", ""), quiet=True)


def seed(watcher, targets: str, quiet: bool = False) -> None:
    """PRHERD_REPOS: repos to watch, added if they aren't already, each as the account that can merge there.
    quiet: say nothing about the ones still out of reach, as after connecting an account that isn't theirs."""
    for target in targets.replace(",", " ").split():
        with db.session() as s:
            try:
                repo, account, _ = locate(s, target)
            except HTTPException as e:
                if not quiet:
                    watcher.log(f"{target}: can't add from PRHERD_REPOS ({e.detail})")
                continue
            if s.get(db.Repo, repo) is None:
                db.add_repo(s, repo, account)
                watcher.log(f"{repo}: added from PRHERD_REPOS, watched as {accounts.label(account)}")
    watcher.poll_now()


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


@router.post("/accounts/token")
def paste_token(body: PastedToken, request: Request, s: Session = Depends(db.get_session)) -> dict:
    try:
        who = accounts.connect(s, body.host, lambda host: prherd.use_token(host, body.token))
    except prherd.SignInFailed as e:
        raise HTTPException(422, str(e)) from None
    connected(state(request).watcher, s, body.host, who["login"])
    return accounts.describe(body.host, who["login"])


@router.delete("/accounts")
def disconnect(host: str, name: str, request: Request, s: Session = Depends(db.get_session)) -> dict:
    """Sign an account out. Its repos move to another connected account that can see them, if there is one."""
    if not name:
        raise HTTPException(422, "The default sign-in comes from the environment. Unset GH_TOKEN to remove it.")
    try:
        accounts.disconnect(s, host, name)
    except prherd.SignInFailed as e:
        raise HTTPException(409, str(e)) from None
    watcher = state(request).watcher
    watcher.log(f"{host}: disconnected @{name}")
    moved = accounts.reassign(s)
    for repo, account in moved:
        watcher.log(f"{repo}: now watched as {accounts.label(account)}")
    watcher.poll_now()
    return {"ok": True, "moved": [{"repo": repo, "account": account} for repo, account in moved]}
