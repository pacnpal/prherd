"""Who may reach prherd. Two layers, as in mcpelevator:

1. Host/Origin allowlist on every request (a DNS-rebinding defense). Loopback names pass only when the peer
   itself is loopback (or a trusted proxy such as the Docker bridge gateway). PRHERD_ALLOWED_HOSTS adds names,
   and PRHERD_ALLOW_PRIVATE_LAN lets private-network peers in by a private IP address.
2. A sign-in token on /api and /mcp, required once the UI is reachable off this machine (PRHERD_AUTH=auto), always
   (always) or never (off). The first start that needs one mints it and prints it to the container log.
   /api/health and /api/auth/status stay open.

A merge can't be undone, so with the token required nothing that changes GitHub runs without it.
"""

from __future__ import annotations

import functools
import hashlib
import ipaddress
import secrets
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException
from sqlmodel import Session, select
from starlette.requests import Request
from starlette.responses import JSONResponse

from app import db
from app.config import Settings, get_settings

LOOPBACK_NAMES = {"localhost", "127.0.0.1", "::1"}
IP = ipaddress.IPv4Address | ipaddress.IPv6Address


@functools.lru_cache(maxsize=4)
def trusted_networks(raw: str) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    nets = []
    for cidr in raw.split(","):
        try:
            nets.append(ipaddress.ip_network(cidr.strip(), strict=False))
        except ValueError:
            pass  # blank or malformed: skipped, never widened to "everything"
    return tuple(nets)


def ip_or_none(text: str | None) -> IP | None:
    try:
        return ipaddress.ip_address((text or "").strip("[]"))
    except ValueError:
        return None


def loopback_peer(peer: IP | None, settings: Settings) -> bool:
    return peer is not None and (peer.is_loopback or any(peer in n for n in trusted_networks(settings.trusted_proxies)))


def hostname(value: str) -> str:
    """The name in a Host header or an Origin's netloc, without the port: example.com, 10.0.0.2, ::1."""
    return (urlsplit(f"//{value}").hostname or "").lower()


def host_allowed(name: str, peer: IP | None, settings: Settings) -> bool:
    if name in settings.extra_hosts:
        return True
    if name in LOOPBACK_NAMES:
        return loopback_peer(peer, settings)
    literal = ip_or_none(name)
    return bool(settings.allow_private_lan and literal is not None and literal.is_private and not literal.is_loopback
                and peer is not None and (peer.is_private or loopback_peer(peer, settings)))


def request_allowed(request: Request, settings: Settings) -> bool:
    peer = ip_or_none(request.client.host if request.client else None)
    if not host_allowed(hostname(request.headers.get("host", "")), peer, settings):
        return False
    origin = request.headers.get("origin")  # "null" has no hostname, so it's refused
    return origin is None or host_allowed(urlsplit(origin).hostname or "", peer, settings)


async def host_guard(request: Request, call_next):
    if not request_allowed(request, get_settings()):
        return JSONResponse({"detail": "This address isn't allowed. See PRHERD_ALLOWED_HOSTS."}, status_code=403)
    return await call_next(request)


def enforced(settings: Settings | None = None) -> bool:
    """Is a sign-in token required on /api right now?"""
    settings = settings or get_settings()
    return settings.auth == "always" or settings.auth == "auto" and bool(
        settings.extra_hosts or settings.allow_private_lan)


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def bearer(request: Request) -> str:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


def valid(token: str, s: Session) -> bool:
    admin = get_settings().admin_token
    if admin and secrets.compare_digest(token, admin):
        return True
    return bool(token) and s.exec(select(db.Token).where(db.Token.token_hash == hash_token(token))).first() is not None


def require_token(request: Request, s: Session = Depends(db.get_session)) -> None:
    """FastAPI dependency on every /api route that isn't public."""
    if enforced() and not valid(bearer(request), s):
        raise HTTPException(401, "Sign in with the token from the container log.", {"WWW-Authenticate": "Bearer"})


def mint(s: Session, name: str = "admin") -> str:
    """A new token, its plaintext returned this once. Tokens already minted keep working."""
    raw = "prh_" + secrets.token_urlsafe(32)
    s.add(db.Token(name=name, token_hash=hash_token(raw), prefix=raw[:10]))
    s.commit()
    return raw


def ensure_token(s: Session) -> str | None:
    """Mint the first token if one is required and there's none. Its plaintext, once, or None."""
    if not enforced() or get_settings().admin_token or s.exec(select(db.Token)).first() is not None:
        return None
    return mint(s)
