"""Append-only JSONL ledger with fsync. Idempotency key per (migration, scale, profile, step).

A step runs only if its key has no `done` record. Its result is written with flush + fsync before the step
returns, so an orchestrator that re-invokes a finished step (killed before its own checkpoint) gets the stored
result back instead of redoing the work.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Callable


def key(migration: str, scale: str, profile: str, step: str) -> str:
    return f"{migration}|{scale}|{profile}|{step}"


class Ledger:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def records(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text().splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue  # a torn last line from a kill -9 mid-write is ignored
        return out

    def append(self, rec: dict[str, Any]) -> None:
        line = json.dumps({**rec, "ts": time.time(), "pid": os.getpid()}, default=str) + "\n"
        with open(self.path, "a+b") as f:
            if f.tell() > 0:  # a kill -9 mid write leaves a torn line: close it so this record stays parseable
                f.seek(-1, os.SEEK_END)
                if f.read(1) != b"\n":
                    line = "\n" + line
            f.write(line.encode())
            f.flush()
            os.fsync(f.fileno())

    def done(self, k: str) -> dict[str, Any] | None:
        return next((r for r in reversed(self.records()) if r["key"] == k and r["status"] == "done"), None)

    def run(self, k: str, fn: Callable[[], Any]) -> tuple[Any, bool]:
        """(result, ran). Skips (and records the skip) when the key is already done."""
        prev = self.done(k)
        if prev is not None:
            self.append({"key": k, "status": "skipped"})
            return prev["result"], False
        self.append({"key": k, "status": "started"})
        result = fn()
        self.append({"key": k, "status": "done", "result": result})
        return result, True


def audit(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Repeated completed steps = a key started again after it was done, or done twice."""
    done_at: dict[str, int] = {}
    repeats: list[str] = []
    started: dict[str, int] = {}
    for i, r in enumerate(records):
        k, st = r["key"], r["status"]
        if st == "started":
            started[k] = started.get(k, 0) + 1
            if k in done_at:
                repeats.append(k)
        elif st == "done":
            if k in done_at:
                repeats.append(k)
            done_at[k] = i
    interrupted = sorted(k for k, n in started.items() if n > 1 and k not in repeats)
    return {"keys_done": len(done_at), "repeated_completed_steps": sorted(set(repeats)),
            "skipped_reinvocations": sum(1 for r in records if r["status"] == "skipped"),
            "interrupted_then_rerun": interrupted}
