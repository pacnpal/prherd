"""What the UI shows, from what prherd.poll() returned: the same tables and wording as the desktop window."""

from __future__ import annotations

import time
from typing import Any

from app.engine import prherd

# prherd's verdicts are emoji and phrases. The API names them with plain keys.
KEYS = {"👍": "thumbs", "no major issues": "clean", "👀": "reviewing", "merge conflict": "conflict",
        "?": "failed", "don't merge": "held", None: "waiting"}


def verdict(v: Any) -> dict[str, str]:
    meta = prherd.VERDICTS[v]
    return {"key": KEYS[v], "label": meta["label"], "tone": meta["tone"], "icon": meta["icon"]}


def views() -> list[dict[str, Any]]:
    return [{"key": key, "label": view["label"], "icon": view["icon"],
             "verdicts": None if view["verdicts"] is None else [KEYS[v] for v in view["verdicts"]]}
            for key, view in prherd.VIEWS.items()]


def pr_row(repo: str, pr: dict, v: Any, detail: dict | None, merging: bool, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    _, author, state, head, age = prherd.row_values(pr, v, now)
    tone, title, note = prherd.headline(pr, v, merging)
    return {
        "id": f"{repo}#{pr['number']}",
        "repo": repo,
        "number": pr["number"],
        "title": pr.get("title") or "",
        "url": f"https://{repo}/pull/{pr['number']}",
        "branch": pr.get("headRefName") or "",
        "base": pr.get("baseRefName") or "",
        "author": author,
        "state": state,
        "head": head,
        "head_oid": pr.get("headRefOid") or "",
        "age": age,
        "verdict": verdict(v),
        "headline": {"tone": tone, "title": title, "note": note},
        "readiness": [{"tone": t, "title": ti, "note": n} for t, ti, n in prherd.readiness(pr, v)],
        "timeline": [{"at": at, "when": prherd.when(at, now), "tone": t, "text": text}
                     for at, t, text in prherd.timeline(pr, v, detail)],
    }


def repo_status(active: bool, snap: Any) -> str:
    """The sidebar icon's meaning: paused, waiting (first poll), failed, attention, or ok."""
    if not active:
        return "paused"
    if snap is None or snap.polled_at is None:
        return "waiting"
    if snap.failed:
        return "failed"
    if any(v in ("merge conflict", "?") for _, v in snap.rows):
        return "attention"
    return "ok"
