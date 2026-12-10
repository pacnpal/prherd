"""prherd.py, the engine: every GitHub call, verdict and merge goes through it, unchanged.

The image copies it next to this package. From a source checkout it's the one at the repo's root.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from app.config import get_settings

# prherd keeps sign-ins in $XDG_CONFIG_HOME/prherd-signin.json when there's no keyring, as in a container.
# Read once, at import, so set it first: on the data volume, unless the environment already says where.
os.environ.setdefault("XDG_CONFIG_HOME", str(get_settings().data_dir.resolve() / "config"))

try:
    import prherd
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import prherd

__all__ = ["prherd"]
