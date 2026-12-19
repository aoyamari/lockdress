"""Traffic profiles on a `load` clone plus a 50 ms lock sampler.

Profiles (all run pgbench OLTP on orders + customers; two add a lock holder that starts just before the migration):
  oltp      pgbench only
  longread  + one long read that holds ACCESS SHARE on orders and customers for `hold_s`
  idle      + one idle-in-transaction session that touched orders and customers, idle for `hold_s`
The sampler counts only *traffic* backends waiting on a lock; the migration's own waits are kept apart.
"""
from __future__ import annotations

import json
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import psycopg

from .db import ROOT, Config, connect, popen

PROFILES = ("oltp", "longread", "idle")
APP_MIGRATION = "lockdress-migration"
APP_HOLDER = "lockdress-holder"
OWN_APPS = (APP_MIGRATION, "lockdress-sampler", "lockdress")

SAMPLE_SQL = """
SELECT clock_timestamp(),
  (SELECT coalesce(json_agg(json_build_object('pid', pid, 'qs', query_start,
            'wait_ms', round((extract(epoch FROM clock_timestamp() - state_change) * 1000)::numeric, 1),
            'app', application_name)), '[]')
     FROM pg_stat_activity
     WHERE datname = current_database() AND wait_event_type = 'Lock' AND pid <> pg_backend_pid()),
  (SELECT coalesce(json_agg(DISTINCT format('%%s %%s', l.relation::regclass, l.mode)), '[]')
     FROM pg_locks l JOIN pg_class c ON c.oid = l.relation JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE l.database = (SELECT oid FROM pg_database WHERE datname = current_database())
       AND n.nspname = ANY(%(schemas)s) AND c.relkind IN ('r','p')
       AND l.mode IN ('ShareLock','ShareRowExclusiveLock','ExclusiveLock','AccessExclusiveLock'))
"""


class Sampler(threading.Thread):
    def __init__(self, cfg: Config, db: str, path: Path, interval: float = 0.05):
        super().__init__(daemon=True)
        self.cfg, self.db, self.path, self.interval = cfg, db, path, interval
        self.stop_evt = threading.Event()
        self.samples: list[dict[str, Any]] = []

    def run(self) -> None:
        with connect(self.cfg, self.db, "lockdress-sampler") as conn, open(self.path, "w") as f:
            conn.execute("SET lock_timeout = '50ms'")
            while not self.stop_evt.is_set():
                t0 = time.monotonic()
                try:
                    ts, waiters, strong = conn.execute(SAMPLE_SQL, {"schemas": self.cfg.schemas}).fetchone()
                    s = {"ts": ts.isoformat(), "waiters": waiters, "strong": strong}
                except psycopg.Error as e:  # never block on what we watch
                    s = {"ts": time.time(), "error": str(e).strip()}
                self.samples.append(s)
                f.write(json.dumps(s, default=str) + "\n")
                time.sleep(max(0.0, self.interval - (time.monotonic() - t0)))

    def finish(self) -> list[dict[str, Any]]:
        self.stop_evt.set()
        self.join(5)
        return self.samples


class Holder(threading.Thread):
    """The long read or idle-in-transaction session of a profile."""

    def __init__(self, cfg: Config, db: str, kind: str, hold_s: float):
        super().__init__(daemon=True)
        self.cfg, self.db, self.kind, self.hold_s = cfg, db, kind, hold_s
        self.ready = threading.Event()
        self.error: str | None = None

    def run(self) -> None:
        try:
            with psycopg.connect(self.cfg.conninfo(self.db, APP_HOLDER)) as c:
                if self.kind == "longread":
                    self.ready.set()
                    c.execute("SELECT pg_sleep(%s) FROM (SELECT 1 FROM orders LIMIT 1) a, (SELECT 1 FROM customers LIMIT 1) b",
                              (self.hold_s,))
                else:
                    c.execute("SELECT 1 FROM orders LIMIT 1")
                    c.execute("SELECT 1 FROM customers LIMIT 1")
                    self.ready.set()
                    time.sleep(self.hold_s)  # idle in transaction
                c.rollback()
        except psycopg.Error as e:
            self.error = str(e).strip()
            self.ready.set()


def pgbench(cfg: Config, db: str, d: Path, rows: int, clients: int = 8, seconds: int = 120):
    for old in d.glob("pgbench_log*"):
        old.unlink()
    script = ROOT / "rehearsal" / "pgbench_v2.sql"
    return popen([*cfg.pgbench_cmd, "-n", "-c", str(clients), "-j", str(max(1, clients // 2)), "-T", str(seconds),
                  "-D", f"rows={rows}", "-f", str(script), "-l", "--log-prefix=pgbench_log",
                  "-h", cfg.host, "-p", str(cfg.port), "-U", cfg.user, db], log=d / "pgbench.txt", cwd=d)  # -d = --debug


def stop(proc, grace_s: float = 10) -> None:
    """terminate -> wait -> kill -> wait: the process (and with it its connections) is gone when this returns."""
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(grace_s)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(grace_s)


def quiesce(bench, sampler: Sampler | None, holder: Holder | None, hold_s: float) -> None:
    """Stop every source of traffic on a clone (pgbench, sampler, lock holder) before it is dropped.
    Safe to call twice and on a half-started run."""
    stop(bench)
    if sampler is not None and sampler.is_alive():
        sampler.finish()
    if holder is not None and holder.is_alive():
        holder.join(hold_s + 5)


def read_pgbench_logs(d: Path) -> list[str]:
    return [ln for f in sorted(d.glob("pgbench_log*")) for ln in f.read_text(errors="ignore").splitlines()]
