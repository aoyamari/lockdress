"""Validation of user-supplied paths and names before they reach the filesystem, Postgres or a subprocess."""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

_IDENT = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def allowed_roots() -> list[str]:
    roots = [os.getcwd(), tempfile.gettempdir(), os.environ.get("LOCKDRESS_WORKDIR", "")]
    return [os.path.realpath(r) for r in roots if r]


def safe_path(p: str | os.PathLike) -> Path:
    """Resolve `p` (symlinks included) and require it to sit under the working dir, the temp dir or
    LOCKDRESS_WORKDIR. The result is absolute, so it can never be read as a command-line option."""
    real = os.path.realpath(os.fspath(p))
    for root in allowed_roots():
        if real == root or real.startswith(root + os.sep):
            return Path(real)
    raise ValueError(f"path outside the allowed roots: {p}")


def safe_ident(name: str) -> str:
    """A plain lowercase Postgres identifier (database names we create, drop or connect to)."""
    if not _IDENT.match(name):
        raise ValueError(f"not a plain identifier: {name!r}")
    return name
