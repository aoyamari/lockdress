"""Disk watermark guard: refuse to clone and drop every throwaway clone when free disk falls below the floor."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

MIN_FREE_BYTES = int(float(os.environ.get("LOCKDRESS_MIN_FREE_GB", "1.5")) * 1024**3)
CLONE_PREFIXES = ("ld_", "ldtest_", "ldplug_", "ldnight_")


class DiskLow(RuntimeError):
    """Free disk under the watermark: the run stops and the clones are dropped."""


def free_bytes(path: Path | str = "/") -> int:
    return shutil.disk_usage(path).free


def is_clone(name: str) -> bool:
    return name.startswith(CLONE_PREFIXES)


def check(path: Path | str = "/", floor: int = MIN_FREE_BYTES, on_low=None) -> int:
    """Return free bytes; below `floor` call `on_low()` (cleanup) and raise DiskLow."""
    free = free_bytes(path)
    if free < floor:
        if on_low is not None:
            on_low()
        raise DiskLow(f"free disk {free / 1024**3:.2f} GB < watermark {floor / 1024**3:.2f} GB: clones dropped, run stopped")
    return free
