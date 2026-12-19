"""Run a dress rehearsal of an Alembic migration directory against throwaway clones of a template DB.

Phases: preflight (invalid indexes on the clone) -> clean run under pgbench load with a lock sampler ->
optional crash rehearsals (client kill -9 with/without client_connection_check_interval, postmaster
immediate stop) each followed by recovery (DROP INDEX CONCURRENTLY invalid ones, retry twice) ->
catalog fingerprint compared to the clean run. The Alembic env must read its URL from LOCKDRESS_DB_URL.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import shlex
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql

from . import report as rpt

CRASH_MODES = ("client", "client-check", "postmaster")

INVALID_SQL = """
SELECT i.indexrelid::regclass::text FROM pg_index i
JOIN pg_class c ON c.oid = i.indexrelid JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE NOT i.indisvalid AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg_toast%'
ORDER BY 1
"""

SCHEMA_FP_SQL = """
WITH cols AS (
  SELECT format('col %%s.%%s.%%s %%s notnull=%%s default=%%s identity=%%s', n.nspname, c.relname, a.attname,
                format_type(a.atttypid, a.atttypmod), a.attnotnull, pg_get_expr(d.adbin, d.adrelid), a.attidentity) AS line
  FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace
  LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
  WHERE n.nspname = ANY(%(schemas)s) AND c.relkind IN ('r','p') AND a.attnum > 0 AND NOT a.attisdropped
), idx AS (
  SELECT format('idx %%s valid=%%s ready=%%s live=%%s', pg_get_indexdef(i.indexrelid), i.indisvalid, i.indisready, i.indislive)
  FROM pg_index i JOIN pg_class c ON c.oid = i.indrelid JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE n.nspname = ANY(%(schemas)s)
), cons AS (
  SELECT format('con %%s.%%s %%s', c.relname, k.conname, pg_get_constraintdef(k.oid))
  FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE n.nspname = ANY(%(schemas)s)
), allx AS (SELECT * FROM cols UNION ALL SELECT * FROM idx UNION ALL SELECT * FROM cons)
SELECT md5(string_agg(line, E'\\n' ORDER BY line)), count(*) FROM allx
"""

SAMPLE_SQL = """
SELECT clock_timestamp(),
  (SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'),
  (SELECT coalesce(max(extract(epoch FROM clock_timestamp() - state_change)) * 1000, 0)
     FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'),
  (SELECT coalesce(json_agg(json_build_object('pid', l.pid, 'mode', l.mode, 'granted', l.granted,
                                              'app', a.application_name, 'query', left(a.query, 60))), '[]')
     FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid
     WHERE l.relation = to_regclass(%(table)s)
       AND l.mode IN ('ShareLock','ShareUpdateExclusiveLock','ShareRowExclusiveLock','ExclusiveLock','AccessExclusiveLock'))
"""

ORPHAN_SQL = """
SELECT pid, state, coalesce(wait_event_type, '-') || ':' || coalesce(wait_event, '-')
FROM pg_stat_activity
WHERE datname = current_database() AND pid <> pg_backend_pid()
  AND query ~* 'CREATE\\s+(UNIQUE\\s+)?INDEX\\s+CONCURRENTLY'
"""


def _root() -> Path:
    return Path(__file__).resolve().parent.parent


def _default_cmd(local: str, fallback: str) -> list[str]:
    p = _root() / local
    return [str(p)] if p.exists() else [fallback]


@dataclass
class Config:
    alembic_dir: Path
    template: str = "tpl_1m"
    table: str = "orders"
    host: str = os.environ.get("PGHOST", "127.0.0.1")
    port: int = int(os.environ.get("PGPORT", "55432"))
    user: str = os.environ.get("PGUSER", "postgres")
    schemas: list[str] = field(default_factory=lambda: ["public"])
    workload: Path = field(default_factory=lambda: _root() / "rehearsal" / "pgbench_orders.sql")
    clients: int = 8
    duration_s: int = 14
    migrate_at_s: float = 3.0
    crashes: list[str] = field(default_factory=list)
    out: Path = field(default_factory=lambda: _root() / "runs" / "rehearse")
    alembic_cmd: list[str] = field(default_factory=lambda: _default_cmd(".venv/bin/alembic", "alembic"))
    pgbench_cmd: list[str] = field(default_factory=lambda: [str(_root() / "scripts/pg.sh"), "pgbench"]
                                   if (_root() / "scripts/pg.sh").exists() else ["pgbench"])
    pg_ctl_cmd: list[str] | None = None  # needed for the postmaster crash; must control the server at host:port
    prefix: str = "ld"
    keep: bool = False

    def conninfo(self, db: str, app: str = "lockdress") -> str:
        return psycopg.conninfo.make_conninfo(host=self.host, port=self.port, user=self.user, dbname=db,
                                              application_name=app, options="-c jit=off")

    def url(self, db: str) -> str:
        return f"postgresql+psycopg://{self.user}@{self.host}:{self.port}/{db}"


# ---------- DB helpers ----------

def connect(cfg: Config, db: str, app: str = "lockdress") -> psycopg.Connection:
    return psycopg.connect(cfg.conninfo(db, app), autocommit=True)


def clone(cfg: Config, db: str) -> None:
    with connect(cfg, "postgres") as c:
        c.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(db)))
        c.execute(sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(sql.Identifier(db), sql.Identifier(cfg.template)))


def drop(cfg: Config, db: str) -> None:
    with connect(cfg, "postgres") as c:
        c.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(db)))


def invalid_indexes(conn: psycopg.Connection) -> list[str]:
    return [r[0] for r in conn.execute(INVALID_SQL).fetchall()]


def alembic_version(conn: psycopg.Connection) -> str | None:
    if conn.execute("SELECT to_regclass('alembic_version')").fetchone()[0] is None:
        return None
    return conn.execute("SELECT string_agg(version_num, ',' ORDER BY version_num) FROM alembic_version").fetchone()[0]


def fingerprint(cfg: Config, conn: psycopg.Connection) -> dict[str, Any]:
    md5, n = conn.execute(SCHEMA_FP_SQL, {"schemas": cfg.schemas}).fetchone()
    data_md5 = None
    if conn.execute("SELECT to_regclass(%s)", (cfg.table,)).fetchone()[0] is not None:
        t = sql.Identifier(*cfg.table.split("."))
        data_md5 = conn.execute(sql.SQL("SELECT md5(string_agg(x::text, E'\\n' ORDER BY x::text)) FROM {} x").format(t)).fetchone()[0]
    return {"schema_md5": md5, "schema_lines": n, "data_md5": data_md5, "alembic_version": alembic_version(conn)}


def orphan_cic(conn: psycopg.Connection) -> str | None:
    rows = conn.execute(ORPHAN_SQL).fetchall()
    return "; ".join(f"pid {p} state={s} wait={w}" for p, s, w in rows) or None


def cic_phase(conn: psycopg.Connection) -> str | None:
    r = conn.execute("SELECT phase FROM pg_stat_progress_create_index WHERE datname = current_database() LIMIT 1").fetchone()
    return r[0] if r else None


def wait_for(fn, timeout: float, step: float = 0.05):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return None


# ---------- processes ----------

def alembic(cfg: Config, db: str, log: Path, *args: str) -> subprocess.Popen:
    env = {**os.environ, "LOCKDRESS_DB_URL": cfg.url(db)}
    with open(log, "w") as f:  # the child keeps its own copy of the fd
        return subprocess.Popen([*cfg.alembic_cmd, "-c", str(cfg.alembic_dir / "alembic.ini"), *args],
                                env=env, stdout=f, stderr=subprocess.STDOUT, start_new_session=True)


def alembic_run(cfg: Config, db: str, log: Path, timeout: float = 600) -> int:
    p = alembic(cfg, db, log, "upgrade", "head")
    try:
        return p.wait(timeout)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        return -9


class Sampler(threading.Thread):
    """Samples lock waiters + strong locks on the watched table every interval into a JSONL file."""

    def __init__(self, cfg: Config, db: str, path: Path, interval: float = 0.1):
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
                    ts, waiting, mx, strong = conn.execute(SAMPLE_SQL, {"table": self.cfg.table}).fetchone()
                    s = {"ts": ts.isoformat(), "waiting": waiting, "max_wait_ms": round(float(mx), 1), "strong_locks": strong}
                except psycopg.Error as e:  # never block on the table we watch
                    s = {"ts": time.time(), "error": str(e).strip()}
                self.samples.append(s)
                f.write(json.dumps(s) + "\n")
                time.sleep(max(0.0, self.interval - (time.monotonic() - t0)))

    def finish(self) -> list[dict[str, Any]]:
        self.stop_evt.set()
        self.join(5)
        return self.samples


class Blocker:
    """Open transaction holding ROW EXCLUSIVE on the table: CIC must wait for it ('waiting for writers')."""

    def __init__(self, cfg: Config, db: str):
        self.conn = psycopg.connect(cfg.conninfo(db, "lockdress-blocker"))
        self.conn.execute(sql.SQL("LOCK TABLE {} IN ROW EXCLUSIVE MODE").format(sql.Identifier(*cfg.table.split("."))))
        self.pid = self.conn.info.backend_pid

    def release(self) -> None:
        try:
            self.conn.rollback()
            self.conn.close()
        except psycopg.Error:
            pass  # server may already be gone (postmaster crash)


# ---------- phases ----------

def clean_run(cfg: Config, db: str, d: Path) -> dict[str, Any]:
    d.mkdir(parents=True, exist_ok=True)
    for old in d.glob("pgbench_log*"):
        old.unlink()
    clone(cfg, db)
    sampler = Sampler(cfg, db, d / "locks.jsonl")
    sampler.start()
    with open(d / "pgbench.txt", "w") as out:
        bench = subprocess.Popen([*cfg.pgbench_cmd, "-n", "-c", str(cfg.clients), "-j", str(max(1, cfg.clients // 2)),
                                  "-T", str(cfg.duration_s), "-f", str(cfg.workload.resolve()), "-l",
                                  "--log-prefix=pgbench_log", "-h", cfg.host, "-p", str(cfg.port), "-U", cfg.user, "-d", db],
                                 cwd=d, stdout=out, stderr=subprocess.STDOUT)
    time.sleep(cfg.migrate_at_s)
    s = int(time.time() * 1000)
    rc = alembic_run(cfg, db, d / "alembic.txt")
    e = int(time.time() * 1000)
    bench.wait(cfg.duration_s + 60)
    samples = sampler.finish()
    lines = [ln for f in sorted(d.glob("pgbench_log*")) for ln in f.read_text().splitlines()]
    load = rpt.summarize_load(rpt.parse_pgbench_log(lines), samples, (s, e))
    with connect(cfg, db) as c:
        res = {"db": db, "rc": rc, "load": load, "invalid_indexes_after": invalid_indexes(c), "fingerprint": fingerprint(cfg, c)}
    (d / "summary.json").write_text(json.dumps(res, indent=2))
    return res


def recover(cfg: Config, db: str, d: Path, want_version: str | None) -> dict[str, Any]:
    """Drop invalid indexes concurrently, then upgrade twice. Refuses to call it converged (i.e. would refuse
    to stamp) while any invalid index remains."""
    with connect(cfg, db) as c:
        inv = invalid_indexes(c)
        for ix in inv:
            c.execute(sql.SQL("DROP INDEX CONCURRENTLY IF EXISTS {}").format(sql.SQL(ix)))  # ix is a regclass::text, already quoted
    rc1 = alembic_run(cfg, db, d / "recover.1.txt")
    rc2 = alembic_run(cfg, db, d / "recover.2.txt")
    with connect(cfg, db) as c:
        left = invalid_indexes(c)
        fp = fingerprint(cfg, c)
    ok = rc1 == 0 and rc2 == 0 and not left and (want_version is None or fp["alembic_version"] == want_version)
    note = None if ok else f"rc={rc1},{rc2} invalid_left={left} version={fp['alembic_version']} want={want_version}"
    return {"dropped_invalid": inv, "retry_rc": [rc1, rc2], "invalid_left": left, "converged": ok, "note": note,
            "fingerprint": fp}


def _crash_client(cfg: Config, db: str, d: Path, check_interval: str | None) -> dict[str, Any]:
    notes: list[str] = []
    clone(cfg, db)
    if check_interval:
        with connect(cfg, "postgres") as c:
            c.execute(sql.SQL("ALTER DATABASE {} SET client_connection_check_interval = {}")
                      .format(sql.Identifier(db), sql.Literal(check_interval)))
    blocker = Blocker(cfg, db)
    p = alembic(cfg, db, d / "alembic.txt", "upgrade", "head")
    with connect(cfg, db) as c:
        phase = wait_for(lambda: cic_phase(c), 10)
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        time.sleep(2)
        orphan = orphan_cic(c)
        notes.append(f"CIC backend 2 s after client kill -9: {orphan or 'gone'}")
        blocker.release()
        if orphan:
            gone = wait_for(lambda: not orphan_cic(c), 30, 0.2)
            notes.append("orphan CIC backend kept running and finished after the blocker released" if gone
                         else "orphan CIC backend still running after 30 s")
        inv = invalid_indexes(c)
        ver = alembic_version(c)
    if orphan and not inv and ver is None:
        notes.append("index exists while alembic_version is empty: a retry must be idempotent (IF NOT EXISTS)")
    return {"phase_at_crash": phase, "orphan_backend": orphan, "invalid_after_crash": inv,
            "version_after_crash": ver, "notes": notes}


def _crash_postmaster(cfg: Config, db: str, d: Path) -> dict[str, Any]:
    if not cfg.pg_ctl_cmd:
        raise SystemExit("--crash postmaster needs --pg-ctl (a command that controls the server at host:port)")
    clone(cfg, db)
    blocker = Blocker(cfg, db)
    p = alembic(cfg, db, d / "alembic.txt", "upgrade", "head")
    with connect(cfg, db) as c:
        phase = wait_for(lambda: cic_phase(c), 10)
    t0 = time.monotonic()
    subprocess.run([*cfg.pg_ctl_cmd, "stop", "-m", "immediate"], check=True, capture_output=True)
    blocker.release()
    arc = p.wait(60)
    subprocess.run([*cfg.pg_ctl_cmd, "-l", str(d / "server-restart.log"), "-w", "start"], check=True, capture_output=True)
    restart_ms = round((time.monotonic() - t0) * 1000)
    with connect(cfg, db) as c:
        inv, ver = invalid_indexes(c), alembic_version(c)
    return {"phase_at_crash": phase, "orphan_backend": None, "invalid_after_crash": inv, "version_after_crash": ver,
            "notes": [f"alembic client rc={arc} after postmaster stop -m immediate", f"restart incl. crash recovery {restart_ms} ms"]}


def crash_run(cfg: Config, mode: str, d: Path, want_version: str | None) -> dict[str, Any]:
    d.mkdir(parents=True, exist_ok=True)
    db = f"{cfg.prefix}_crash_{mode.replace('-', '_')}"
    if mode == "client":
        res = _crash_client(cfg, db, d, None)
    elif mode == "client-check":
        res = _crash_client(cfg, db, d, "1s")
    elif mode == "postmaster":
        res = _crash_postmaster(cfg, db, d)
    else:
        raise ValueError(f"unknown crash mode {mode!r}; pick from {CRASH_MODES}")
    res = {"mode": mode, "db": db, **res, "recovery": recover(cfg, db, d, want_version)}
    if not cfg.keep:
        drop(cfg, db)
    return res


def rehearse(cfg: Config) -> dict[str, Any]:
    cfg.out.mkdir(parents=True, exist_ok=True)
    started = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    pre_db = f"{cfg.prefix}_preflight"
    clone(cfg, pre_db)
    with connect(cfg, pre_db) as c:
        pre = {"invalid_indexes": invalid_indexes(c), "alembic_version_before": alembic_version(c)}
    drop(cfg, pre_db)
    report: dict[str, Any] = {"alembic_dir": str(cfg.alembic_dir), "template": cfg.template, "table": cfg.table,
                              "started_at": started, "preflight": pre, "crashes": []}
    if not pre["invalid_indexes"]:
        clean_db = f"{cfg.prefix}_clean"
        report["clean"] = clean_run(cfg, clean_db, cfg.out / "clean")
        if not cfg.keep:
            drop(cfg, clean_db)
        want = report["clean"]["fingerprint"]["alembic_version"]
        for mode in cfg.crashes:
            report["crashes"].append(crash_run(cfg, mode, cfg.out / f"crash_{mode}", want))
    report["verdict"], report["reasons"] = rpt.verdict(report)
    (cfg.out / "report.json").write_text(json.dumps(report, indent=2))
    (cfg.out / "report.md").write_text(rpt.render_markdown(report))
    return report


def preflight(cfg: Config, db: str) -> list[str]:
    """Invalid indexes on a live DB; callers refuse to `alembic upgrade`/`stamp` while this is non-empty."""
    with connect(cfg, db) as c:
        return invalid_indexes(c)


def split_cmd(s: str | None) -> list[str] | None:
    return shlex.split(s) if s else None
