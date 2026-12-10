"""prherd's web control plane: a FastAPI app around prherd.py."""

from __future__ import annotations


def version() -> str:
    """The release tag the image was built from, else prherd.py's own version."""
    from app.config import get_settings
    from app.engine import prherd

    return get_settings().version or prherd.__version__
