"""Process configuration: environment variables prefixed PRHERD_, fixed for the process lifetime.

What can change while it runs (repos, merge mode, interval, Auto-merge) lives in SQLite instead (app.db).
"""

from __future__ import annotations

import functools
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PRHERD_", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8080
    # SQLite and the saved GitHub sign-ins live here. The image points it at the /data volume.
    data_dir: Path = Path("data")
    # The built SPA, served as the catch-all. Unset or missing: the API alone is served.
    frontend_dir: Path | None = None
    # The release tag, set by the image build. Empty: prherd.py's own __version__.
    version: str = ""

    # Who may reach the UI and API (see app.auth). Loopback is always allowed from loopback.
    # Extra hostnames the Host and Origin headers may name, comma-separated: a reverse proxy's or tunnel's name.
    allowed_hosts: str = ""
    # Let devices on the local network in by a private IP address (http://192.168.1.20:8080).
    allow_private_lan: bool = False
    # Peers treated as loopback, comma-separated CIDRs: the Docker bridge gateway that a 127.0.0.1-published port
    # arrives from. Trust only that one address, never a whole network.
    trusted_proxies: str = ""

    # When a sign-in token is required on /api. auto: once the UI is reachable off this machine
    # (allowed_hosts or allow_private_lan). always / off: as named.
    auth: Literal["auto", "always", "off"] = "auto"
    # A break-glass token that always works, instead of the one minted and printed at first start.
    admin_token: str = ""

    @property
    def extra_hosts(self) -> set[str]:
        return {h.strip().lower() for h in self.allowed_hosts.split(",") if h.strip()}

    @property
    def db_path(self) -> Path:
        return self.data_dir / "prherd.db"


@functools.lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
