"""The polling loop: prherd.poll() over every active repo, every interval, on one background thread.

It reads what to do from SQLite at the start of each pass and before each merge, so the API only writes desired
state and wakes it. What GitHub said on the last poll of each repo is kept in memory for the UI.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from app import db
from app.engine import prherd

MERGED = re.compile(r"(\S+?)#\d+: merged now")


@dataclass
class Snapshot:
    rows: list[tuple[dict, Any]] = field(default_factory=list)  # [(pr, verdict)] from prherd.poll()
    details: dict[int, dict] = field(default_factory=dict)  # number -> prherd.verdict_detail()
    polled_at: float | None = None
    failed: bool = False


class Watcher:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.halt = threading.Event()
        self.snapshots: dict[str, Snapshot] = {}
        self.next_poll_at: float | None = None
        self.polling: str | None = None
        self.merged: tuple[str, dict[str, int]] = ("", {})  # prherd.merged_today()'s tally
        self.thread: threading.Thread | None = None
        prherd.SIGNED_OUT.append(self.signed_out)

    def signed_out(self, host: str) -> None:
        """prherd says a sign-in stopped working. It's called on the thread that found out, as that account."""
        name = prherd.ACCOUNT.get()
        who = f"@{name}" if name else "the default sign-in"
        self.log(f"{host}: GitHub refused {who}; connect it again in GitHub accounts")

    def log(self, msg: str) -> None:
        """A line for the activity log: printed for the container log, and kept in SQLite for the UI."""
        print(prherd.stamp(msg), flush=True)
        db.append_log(msg.strip(), prherd.kind_of(msg))
        if m := MERGED.search(msg):
            with self.lock:
                self.merged = prherd.merged_today(self.merged, time.strftime("%F"), m[1])

    def merged_today(self) -> int:
        with self.lock:
            self.merged = prherd.merged_today(self.merged, time.strftime("%F"))
            return sum(self.merged[1].values())

    def start(self) -> None:
        self.thread = threading.Thread(target=self.run, name="prherd-watcher", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.halt.set()
        self.wake.set()

    def poll_now(self) -> None:
        self.wake.set()

    def forget(self, repo: str) -> None:
        with self.lock:
            self.snapshots.pop(repo, None)

    def merge_mode(self) -> str | None:
        """Asked by prherd.poll() right before each merge: the mode, or None while Auto-merge is off."""
        with db.session() as s:
            conf = db.settings(s)
        return conf["mode"] if conf["auto_merge"] else None

    def run(self) -> None:
        while not self.halt.is_set():
            with db.session() as s:
                interval = db.settings(s)["interval"]
                active = [(r.id, r.account) for r in db.repos(s) if r.active]
            self.next_poll_at = None
            for repo, account in active:
                if self.halt.is_set():
                    return
                with prherd.as_account(account):
                    self.poll_one(repo)
            self.next_poll_at = time.time() + interval
            self.wake.wait(interval)
            self.wake.clear()

    def poll_one(self, repo: str) -> None:
        details: dict[int, dict] = {}
        with self.lock:
            self.polling = repo
        try:
            rows = prherd.poll(repo, self.log, self.merge_mode, details, lambda: db.is_active(repo))
        except Exception as e:  # a bug must not stop every other repo's polling
            self.log(f"{repo}: poll crashed ({e!r}); retrying next poll")
            rows = None
        with self.lock:
            self.polling = None
            if not db.is_active(repo):  # set inactive or removed while it ran
                self.snapshots.pop(repo, None)
                return
            snap = self.snapshots.setdefault(repo, Snapshot())
            snap.polled_at, snap.failed = time.time(), rows is None
            if rows is not None:
                snap.rows, snap.details = rows, details

    def find(self, repo: str, number: int) -> tuple[dict, Any] | None:
        """A PR and its verdict as the last poll saw them."""
        with self.lock:
            snap = self.snapshots.get(repo)
            return next(((pr, v) for pr, v in (snap.rows if snap else []) if pr["number"] == number), None)
