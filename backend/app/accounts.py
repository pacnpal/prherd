"""Several GitHub accounts a host, each repo polled and merged as one of them.

prherd keeps each account's sign-in apart under host@login (prherd.as_account). Connecting one signs in under a
temporary name first, since who it is is only known once GitHub says, then moves it under its login. The host's
own sign-in, "" here, is the environment's GH_TOKEN, if one is set.
"""

from __future__ import annotations

import secrets

from sqlmodel import Session, select

from app import db
from app.engine import prherd

# What each of GitHub's repo permissions lets prherd do: merge, label and comment take write.
RANK = (("admin", 3), ("maintain", 2), ("push", 1))


def names(s: Session, host: str) -> list[str]:
    """The accounts connected for host, the host's own ("") first if there's a token for it."""
    connected = [row.login for row in s.exec(select(db.Account).where(db.Account.host == host)
                                             .order_by(db.Account.added_at))]
    own = [""] if prherd.signed_in(host) else []
    return own + connected


def describe(host: str, name: str) -> dict:
    """An account as the UI lists it: who GitHub says it is, how it was connected, or what's wrong with it."""
    env = prherd.env_token(host)[0] if not name else None
    out = {"host": host, "name": name, "login": name, "env": env, "via": "", "scopes": None, "error": ""}
    with prherd.as_account(name):
        try:
            return out | prherd.account(host)
        except prherd.Unauthorized:
            return out | {"error": f"GitHub refused ${env}." if env else "GitHub refused this sign-in. Connect it again."}
        except prherd.GitHubError as e:
            return out | {"error": f"Couldn't check it: {e}"}


def permission(repo: dict) -> int:
    granted = repo.get("permissions") or {}
    return next((rank for key, rank in RANK if granted.get(key)), 0)


def best(s: Session, host: str, nwo: str, only: str | None = None) -> tuple[str, dict] | None:
    """The connected account that can do the most in host/nwo, and GitHub's repo for it; the first listed on a tie.
    None if no account can see it."""
    found = None
    for name in [only] if only is not None else names(s, host):
        with prherd.as_account(name):
            try:
                repo = prherd.rest(host, "GET", f"repos/{nwo}")
            except prherd.GitHubError:  # no access (404), refused, or GitHub unreachable: try the next one
                continue
        if repo and (found is None or permission(repo) > permission(found[1])):
            found = (name, repo)
    return found


def adopt(s: Session, host: str, temporary: str, login: str) -> None:
    """Move a sign-in made under a temporary name to its login, replacing an older one for the same account."""
    with prherd.as_account(temporary):
        saved = prherd.signin(host)
    if not saved:
        return
    with prherd.as_account(login):
        prherd.save_signin(host, saved)
    with prherd.as_account(temporary):
        prherd.delete_signin(host)
    if s.get(db.Account, f"{host}@{login}") is None:
        s.add(db.Account(id=f"{host}@{login}", host=host, login=login))
        s.commit()


def connect(s: Session, host: str, sign_in) -> dict:
    """Sign in with sign_in(host) -> prherd.account(), under a temporary name, then keep it under its login."""
    temporary = f"new-{secrets.token_hex(4)}"
    with prherd.as_account(temporary):
        who = sign_in(host)
    adopt(s, host, temporary, who["login"])
    return who


def disconnect(s: Session, host: str, name: str) -> None:
    """Sign an account out and forget it. Raises prherd.SignInFailed if its sign-in can't be removed."""
    with prherd.as_account(name):
        prherd.sign_out(host)
    if row := s.get(db.Account, f"{host}@{name}"):
        s.delete(row)
        s.commit()


def reassign(s: Session) -> list[tuple[str, str]]:
    """Give each repo whose account isn't connected the best one that is. Returns [(repo, account)] it moved."""
    moved, connected = [], {}
    for row in db.repos(s):
        host, nwo = row.id.split("/", 1)
        if host not in connected:
            connected[host] = names(s, host)
        if row.account in connected[host]:
            continue
        if found := best(s, host, nwo):
            row.account = found[0]
            s.add(row)
            moved.append((row.id, found[0]))
    s.commit()
    return moved


def label(name: str) -> str:
    return f"@{name}" if name else "the default sign-in"
