"""SQLite, the source of truth for what to watch and how. The watcher reads it every pass, so a change made
through the API takes effect on the next poll without restarting anything."""

from __future__ import annotations

import functools
import json
import time
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Field, Session, SQLModel, create_engine, select

from app.config import get_settings

MODES = ("", "force", "admin")  # prherd.MODES' values: Queue, Force, Admin
DEFAULTS: dict[str, Any] = {"mode": "", "interval": 60, "auto_merge": True}
LOG_KEEP = 2000


class Repo(SQLModel, table=True):
    id: str = Field(primary_key=True)  # host/owner/name, as prherd.resolve() names it
    position: int = 0
    active: bool = True
    account: str = ""  # the login it's polled and merged as; "" is the host's own sign-in (GH_TOKEN)


class Account(SQLModel, table=True):
    """A GitHub account connected for a host. Its sign-in is prherd's, saved under host@login."""
    id: str = Field(primary_key=True)  # host@login
    host: str = Field(index=True)
    login: str
    added_at: float = Field(default_factory=time.time)


class Setting(SQLModel, table=True):
    key: str = Field(primary_key=True)
    value: str  # JSON


class Token(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str
    token_hash: str = Field(index=True)
    prefix: str
    created_at: float = Field(default_factory=time.time)


class LogLine(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    at: float = Field(default_factory=time.time)
    text: str
    kind: str


@functools.lru_cache(maxsize=1)
def get_engine() -> Engine:
    path = get_settings().db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    with engine.begin() as conn:  # columns added since a table was made: create_all only makes missing tables
        have = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(repo)")}
        if "account" not in have:
            conn.exec_driver_sql("ALTER TABLE repo ADD COLUMN account VARCHAR NOT NULL DEFAULT ''")
    return engine


def session() -> Session:
    return Session(get_engine())


def get_session():  # FastAPI dependency
    with session() as s:
        yield s


def settings(s: Session) -> dict[str, Any]:
    saved = {row.key: json.loads(row.value) for row in s.exec(select(Setting))}
    return {key: saved.get(key, default) for key, default in DEFAULTS.items()}


def save_settings(s: Session, changes: dict[str, Any]) -> None:
    for key, value in changes.items():
        row = s.get(Setting, key) or Setting(key=key, value="")
        row.value = json.dumps(value)
        s.add(row)
    s.commit()


def mcp_enabled(s: Session) -> bool:
    """Whether /mcp answers. Apart from settings(), so the merge settings routes and tools can't change it."""
    row = s.get(Setting, "mcp")
    return row is not None and json.loads(row.value) is True


def repos(s: Session) -> list[Repo]:
    return list(s.exec(select(Repo).order_by(Repo.position)))


def add_repo(s: Session, repo_id: str, account: str = "", active: bool = True) -> Repo:
    """Watch repo_id as account, at the end of the list, or list it inactive. One already there is updated, in
    one commit, so no poll sees it half set up."""
    row = s.get(Repo, repo_id)
    if row is None:
        row = Repo(id=repo_id, position=max((r.position for r in repos(s)), default=-1) + 1)
    row.active, row.account = active, account
    s.add(row)
    s.commit()
    s.refresh(row)
    return row


def reorder(s: Session, order: list[str]) -> None:
    """Put the repos in order: those named first, as named, then any it left out, as they were."""
    rows = repos(s)
    rank = {repo_id: i for i, repo_id in enumerate(order)}
    for i, row in enumerate(sorted(rows, key=lambda r: (rank.get(r.id, len(rank)), r.position))):
        row.position = i
        s.add(row)
    s.commit()


def account_of(repo_id: str) -> str:
    with session() as s:
        row = s.get(Repo, repo_id)
        return row.account if row else ""


def watched_as(repo_id: str, account: str) -> bool:
    """Whether repo_id is still active and watched as account: what prherd asks before each comment or merge,
    so one started as an account stops once the repo is set inactive, removed or moved to another."""
    with session() as s:
        row = s.get(Repo, repo_id)
        return bool(row and row.active and row.account == account)


def append_log(text: str, kind: str) -> LogLine:
    with session() as s:
        line = LogLine(text=text, kind=kind)
        s.add(line)
        s.commit()
        s.refresh(line)
        if line.id and line.id % 100 == 0:  # trim now and then, not on every line
            for old in s.exec(select(LogLine).where(LogLine.id <= line.id - LOG_KEEP)):
                s.delete(old)
            s.commit()
        return line


def log_lines(s: Session, after: int = 0, limit: int = 500) -> list[LogLine]:
    """Newest first. With after, the oldest lines past it instead, so a reader that missed more than limit pages
    through them in order rather than skipping some; it asks again with the newest id it got."""
    if not after:
        return list(s.exec(select(LogLine).order_by(LogLine.id.desc()).limit(limit)))
    rows = list(s.exec(select(LogLine).where(LogLine.id > after).order_by(LogLine.id).limit(limit)))
    return rows[::-1]
