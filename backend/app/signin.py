"""GitHub's device flow, run on a thread per host while the browser shows the code and polls for the outcome.
Each sign-in connects one more account: whichever one is signed in to GitHub in the browser that enters the code."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Callable

from sqlmodel import Session

from app import accounts, db
from app.engine import prherd


@dataclass
class Flow:
    state: str = "starting"  # starting, waiting, done, failed, cancelled
    code: str = ""
    url: str = ""
    error: str = ""
    login: str = ""
    cancel: threading.Event = field(default_factory=threading.Event)

    def public(self) -> dict:
        return {"state": self.state, "code": self.code, "url": self.url, "error": self.error, "login": self.login}


class SignIns:
    def __init__(self, signed_in: Callable[[Session, str, str], None]) -> None:
        self.lock = threading.Lock()
        self.flows: dict[str, Flow] = {}
        self.signed_in = signed_in  # (session, host, login), once a sign-in works

    def start(self, host: str) -> Flow:
        with self.lock:
            flow = self.flows.get(host)
            if flow and flow.state in ("starting", "waiting"):
                return flow  # one at a time per host: a second tab sees the same code
            flow = self.flows[host] = Flow()
        threading.Thread(target=self.run, args=(host, flow), name=f"signin-{host}", daemon=True).start()
        return flow

    def run(self, host: str, flow: Flow) -> None:
        def show(code: str, url: str) -> None:
            flow.code, flow.url, flow.state = code, url, "waiting"

        with db.session() as s:
            try:
                who = accounts.connect(s, host, lambda host: prherd.sign_in(host, show, flow.cancel.wait))
            except prherd.SignInFailed as e:
                flow.state, flow.error = ("cancelled" if flow.cancel.is_set() else "failed"), str(e)
                return
            self.signed_in(s, host, who["login"])
        flow.state, flow.login = "done", who["login"]

    def status(self, host: str) -> Flow | None:
        return self.flows.get(host)

    def cancel(self, host: str) -> None:
        if flow := self.flows.get(host):
            flow.cancel.set()
