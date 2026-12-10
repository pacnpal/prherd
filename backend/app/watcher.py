"""The polling loop: prherd.poll() over every active repo, every interval, on one background thread.

It reads what to do from SQLite at the start of each pass and before each merge, so the API only writes desired
state and wakes it. What GitHub said on the last poll of each repo is kept in memory for the UI.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from app import db
from app.engine import prherd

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
        # What prherd.notices() found worth a notification, newest last, for browsers to show. Each poll is compared
        # with the repo's last good one (seen), as in the window; failed lookups in a row are counted in streaks.
        self.notices: deque[dict] = deque(maxlen=100)
        self.noticed = 0
        self.seen: dict[str, dict] = {}
        self.streaks: dict = {}
        self.refused: set[tuple[str, str]] = set()  # (host, account) GitHub said no to: not polled till it's back
        # ponytail: one poll at a time, the loop's or a Refresh's, so notices() never compares two at once
        self.polls = threading.Lock()
        self.thread: threading.Thread | None = None
        prherd.SIGNED_OUT.append(self.signed_out)

    def signed_out(self, host: str) -> None:
        """prherd says a sign-in stopped working. It's called on the thread that found out, as that account."""
        name = prherd.ACCOUNT.get()
        who = f"@{name}" if name else "the default sign-in"
        with self.lock:
            self.refused.add((host, name))
        self.log(f"{host}: GitHub refused {who}; connect it again in GitHub accounts")

    def log(self, msg: str) -> None:
        """A line for the activity log: printed for the container log, and kept in SQLite for the UI."""
        print(prherd.stamp(msg), flush=True)
        db.append_log(msg.strip(), prherd.kind_of(msg))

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
        """Drop what was seen of repo: removed, set inactive or moved to another account. Watched again, its first
        poll is compared with nothing, so what happened meanwhile isn't announced."""
        with self.lock:
            self.snapshots.pop(repo, None)
            self.seen.pop(repo, None)
            for key in [key for key in self.streaks if key[0] == repo]:
                del self.streaks[key]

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
                self.poll_as(repo, account)
            self.next_poll_at = time.time() + interval
            self.wake.wait(interval)
            self.wake.clear()

    def poll_as(self, repo: str, account: str, merging: bool = True) -> None:
        """Poll repo as account, unless GitHub refused that account: then it waits for it to be connected again,
        rather than every poll failing. merging=False is Refresh: look now, merge on the next poll."""
        host = repo.split("/", 1)[0]
        with prherd.as_account(account):
            if not prherd.signed_in(host):
                with self.lock:
                    self.refused.add((host, account))
                return
            with self.lock:
                self.refused.discard((host, account))
            self.poll_one(repo, self.merge_mode if merging else lambda: None, account)

    def poll_one(self, repo: str, merge_mode=None, account: str | None = None) -> None:
        """Poll repo as account (the prherd.as_account() around this), by default the one it's watched with. If it's set inactive, removed or moved to another
        account meanwhile, prherd stops before its next comment or merge, and what it saw is dropped: that
        account may not be the one meant to act there any more."""
        details: dict[int, dict] = {}
        account = db.account_of(repo) if account is None else account

        def live() -> bool:
            return db.is_active(repo) and db.account_of(repo) == account

        with self.polls:
            with self.lock:
                self.polling = repo
            try:
                rows = prherd.poll(repo, self.log, merge_mode or self.merge_mode, details, live)
                if live():
                    self.notice(repo, rows)
            except Exception as e:  # a bug must not stop every other repo's polling
                self.log(f"{repo}: poll crashed ({e!r}); retrying next poll")
                rows = None
        with self.lock:
            self.polling = None
            if not live():  # set inactive, removed or given another account while it ran
                self.snapshots.pop(repo, None)
                return
            snap = self.snapshots.setdefault(repo, Snapshot())
            snap.polled_at, snap.failed = time.time(), rows is None
            if rows is not None:
                snap.rows, snap.details = rows, details

    def notice(self, repo: str, rows) -> None:
        """Keep what this poll of repo is worth notifying about, and count its merges, whoever merged them.
        notices() asks GitHub about each PR that left the list, so it runs as the repo's account."""
        found = prherd.notices(repo, self.seen.get(repo), rows, self.streaks, state=prherd.pr_state)
        if rows is not None:  # a listing that failed is no list to compare the next one with
            self.seen[repo] = {pr["number"]: (pr, v) for pr, v in rows}
        with self.lock:
            for kind, title, body in found:
                if kind == "merged":
                    self.merged = prherd.merged_today(self.merged, time.strftime("%F"), repo)
                self.noticed += 1
                self.notices.append({"id": self.noticed, "kind": kind, "title": title, "body": body, "repo": repo})

    def find(self, repo: str, number: int) -> tuple[dict, Any] | None:
        """A PR and its verdict as the last poll saw them."""
        with self.lock:
            snap = self.snapshots.get(repo)
            return next(((pr, v) for pr, v in (snap.rows if snap else []) if pr["number"] == number), None)
