"""prherd's web control plane: a FastAPI app around prherd.py."""

from __future__ import annotations


def version() -> str:
    """prherd.py's own version, which the image build stamps with its release tag (Dockerfile). Not an environment
    variable: a container recreated with an older one's settings would carry that version over."""
    from app.engine import prherd

    return prherd.__version__
