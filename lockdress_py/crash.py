"""Crash matrix.

  client-check  kill -9 of the Alembic client mid CREATE INDEX CONCURRENTLY, client_connection_check_interval=1s
  client        same without the check interval (the CIC backend is orphaned and keeps going)
  postmaster    pg_ctl stop -m immediate mid CIC, restart with WAL replay
  createdb      kill -9 of the client, then postmaster immediate, mid CREATE DATABASE ... TEMPLATE

Each index crash is followed by a naive retry on a copy (the IF NOT EXISTS trap: rc 0 over an INVALID index)
and by lockdress recovery: DROP INDEX CONCURRENTLY every invalid index, upgrade twice, compare fingerprints.
"""
from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql

from . import db as D
from .migrations import alembic, upgrade

CRASH_MODES = ("client-check", "client", "postmaster", "createdb")


class Blocker:
    """Open transaction holding ROW EXCLUSIVE: CIC parks in 'waiting for writers before build'."""

    def __init__(self, cfg: D.Config, db: str, table: str = "orders"):
        self.conn = psycopg.connect(cfg.conninfo(db, "lockdress-blocker"))
        self.conn.execute(sql.SQL("LOCK TABLE {} IN ROW EXCLUSIVE MODE").format(sql.Identifier(table)))

    def release(self) -> None:
        try:
            self.conn.rollback()
            self.conn.close()
        except psycopg.Error:
            pass  # the server may be gone (postmaster crash)


def recover(cfg: D.Config, alembic_dir: Path, db: str, d: Path, want_version: str | None) -> dict[str, Any]:
    """Drop invalid indexes concurrently, then upgrade twice. Never 'converged' while an invalid index remains."""
    with D.connect(cfg, db) as c:
        inv = D.invalid_indexes(c)
        for ix in inv:
            c.execute(sql.SQL("DROP INDEX CONCURRENTLY IF EXISTS {}").format(sql.SQL(ix)))  # regclass text, already quoted
    rc1 = upgrade(cfg, alembic_dir, db, d / "recover.1.txt")
    rc2 = upgrade(cfg, alembic_dir, db, d / "recover.2.txt")
    with D.connect(cfg, db) as c:
        left = D.invalid_indexes(c)
        fp = D.fingerprint(cfg, c, with_data=False)
    ok = rc1 == 0 and rc2 == 0 and not left and (want_version is None or fp["alembic_version"] == want_version)
    note = None if ok else f"rc={rc1},{rc2} invalid_left={left} version={fp['alembic_version']} want={want_version}"
    return {"dropped_invalid": inv, "retry_rc": [rc1, rc2], "invalid_left": left, "converged": ok, "note": note, "fingerprint": fp}


def naive_retry(cfg: D.Config, alembic_dir: Path, crashed: str, d: Path) -> dict[str, Any]:
    """Copy the crashed DB and just re-run `upgrade head`, as a deploy script would."""
    copy = f"{crashed}_naive"
    D.clone(cfg, copy, template=crashed)
    try:
        rc = upgrade(cfg, alembic_dir, copy, d / "naive.txt")
        with D.connect(cfg, copy) as c:
            return {"rc": rc, "invalid_after": D.invalid_indexes(c), "version": D.alembic_version(c),
                    "trap": rc == 0 and bool(D.invalid_indexes(c))}
    finally:
        D.drop(cfg, copy)


def _client(cfg: D.Config, alembic_dir: Path, db: str, d: Path, check_interval: str | None) -> dict[str, Any]:
    notes: list[str] = []
    if check_interval:
        with D.connect(cfg, "postgres") as c:
            c.execute(sql.SQL("ALTER DATABASE {} SET client_connection_check_interval = {}")
                      .format(sql.Identifier(db), sql.Literal(check_interval)))
    blocker = Blocker(cfg, db)
    p = alembic(cfg, alembic_dir, db, d / "alembic.txt", "upgrade", "head")
    with D.connect(cfg, db) as c:
        phase = D.wait_for(lambda: D.cic_phase(c), 15)
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        time.sleep(2)
        orphan = D.orphan_cic(c)
        notes.append(f"CIC backend 2 s after client kill -9: {orphan or 'gone'}")
        blocker.release()
        if orphan:
            gone = D.wait_for(lambda: not D.orphan_cic(c), 60, 0.2)
            notes.append("orphan CIC backend kept running and finished after the blocker released" if gone
                         else "orphan CIC backend still running after 60 s")
        inv, ver = D.invalid_indexes(c), D.alembic_version(c)
    if orphan and not inv and ver is None:
        notes.append("index built while alembic_version is empty: the retry must be idempotent")
    return {"phase_at_crash": phase, "orphan_backend": orphan, "invalid_after_crash": inv, "version_after_crash": ver, "notes": notes}


def _restart(cfg: D.Config, log: Path) -> tuple[int, list[str]]:
    log.write_text("")  # one log per restart: only this crash's recovery lines
    t0 = time.monotonic()
    # the restarted server outlives this run: it must not inherit run markers (LOCKDRESS_PLUG) or look like an orphan
    env = {k: v for k, v in os.environ.items() if k != "LOCKDRESS_PLUG"}
    subprocess.run([*cfg.pg_ctl_cmd, "-l", str(log), "-w", "start"], check=True, capture_output=True, env=env)
    ms = round((time.monotonic() - t0) * 1000)
    lines = [ln.split("LOG:", 1)[-1].strip() for ln in log.read_text(errors="ignore").splitlines()
             if re.search(r"was interrupted|redo starts|redo done|ready to accept|not properly shut down", ln)]
    return ms, lines


def _postmaster(cfg: D.Config, alembic_dir: Path, db: str, d: Path) -> dict[str, Any]:
    if not cfg.pg_ctl_cmd:
        raise SystemExit("crash mode postmaster needs --pg-ctl (a command that controls the server at host:port)")
    blocker = Blocker(cfg, db)
    p = alembic(cfg, alembic_dir, db, d / "alembic.txt", "upgrade", "head")
    with D.connect(cfg, db) as c:
        phase = D.wait_for(lambda: D.cic_phase(c), 15)
    subprocess.run([*cfg.pg_ctl_cmd, "stop", "-m", "immediate"], check=True, capture_output=True)
    blocker.release()
    arc = p.wait(60)
    ms, wal = _restart(cfg, d / "server-restart.log")
    with D.connect(cfg, db) as c:
        inv, ver = D.invalid_indexes(c), D.alembic_version(c)
    return {"phase_at_crash": phase, "orphan_backend": None, "invalid_after_crash": inv, "version_after_crash": ver,
            "notes": [f"alembic client rc={arc} after stop -m immediate", f"restart incl. WAL replay {ms} ms",
                      *[f"log: {x}" for x in wal]]}


CREATEDB_CHILD = (
    "import sys, psycopg\n"
    "from psycopg import sql\n"
    "c = psycopg.connect(sys.argv[1], autocommit=True)\n"
    "c.execute(sql.SQL('CREATE DATABASE {} TEMPLATE {} STRATEGY = FILE_COPY')"
    ".format(sql.Identifier(sys.argv[2]), sql.Identifier(sys.argv[3])))\n"
)

ORPHAN_DIRS_SQL = """
SELECT f FROM pg_ls_dir('base') f
WHERE f ~ '^[0-9]+$' AND f::oid NOT IN (SELECT oid FROM pg_database)
"""


def reclaim_orphan_dirs(cfg: D.Config, since: float) -> list[dict[str, Any]]:
    """Delete base/<oid> dirs no pg_database row owns, created after `since` (this rehearsal's own leftovers).
    Only for a local server we control (pg_ctl given): Postgres never cleans these up itself."""
    import shutil
    if not cfg.pg_ctl_cmd:
        return []
    with D.connect(cfg, "postgres") as c:
        datadir = Path(c.execute("SHOW data_directory").fetchone()[0])
        orphans = [r[0] for r in c.execute(ORPHAN_DIRS_SQL).fetchall()]
    out = []
    for oid in orphans:
        p = datadir / "base" / oid
        if p.is_dir() and p.stat().st_mtime >= since:
            size = sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
            shutil.rmtree(p)
            out.append({"dir": f"base/{oid}", "bytes": size})
    return out


def _createdb_attempt(cfg: D.Config, target: str, how: str, d: Path) -> dict[str, Any]:
    """Start CREATE DATABASE target TEMPLATE cfg.template in a child, kill it (client or postmaster) mid copy."""
    target, template = D.safe_ident(target), D.safe_ident(cfg.template)
    code = CREATEDB_CHILD  # constant: names travel as argv and are quoted with sql.Identifier in the child
    with D.connect(cfg, "postgres") as c:
        c.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(target)))
        p = D.popen([sys.executable, "-c", code, cfg.conninfo("postgres", "lockdress-createdb"), target, template],
                    log=d / f"createdb_{how}.txt")
        seen = D.wait_for(lambda: c.execute("SELECT 1 FROM pg_stat_activity WHERE application_name = 'lockdress-createdb' "
                                            "AND query ILIKE 'CREATE DATABASE%%' AND state = 'active'").fetchone(), 10, 0.005)
    hit = p.poll() is None and bool(seen)
    notes = []
    if how == "client":
        p.kill()
        p.wait()
        time.sleep(1)
    else:
        if not cfg.pg_ctl_cmd:
            raise SystemExit("createdb crash needs --pg-ctl")
        subprocess.run([*cfg.pg_ctl_cmd, "stop", "-m", "immediate"], check=True, capture_output=True)
        p.wait(30)
        ms, wal = _restart(cfg, d / "server-restart-createdb.log")
        notes += [f"restart incl. WAL replay {ms} ms", *[f"log: {x}" for x in wal]]
    with D.connect(cfg, "postgres") as c:
        row = c.execute("SELECT datconnlimit FROM pg_database WHERE datname = %s", (target,)).fetchone()
        orphans = [r[0] for r in c.execute(ORPHAN_DIRS_SQL).fetchall()]
    state = "absent" if row is None else ("invalid (datconnlimit=-2)" if row[0] == -2 else "present")
    return {"kill": how, "hit_mid_copy": hit, "db_after_kill": state, "orphan_base_dirs": orphans, "notes": notes}


def _createdb(cfg: D.Config, d: Path) -> dict[str, Any]:
    target = f"{cfg.prefix}_crash_createdb_t"
    since = time.time() - 1
    attempts = [_createdb_attempt(cfg, target, "client", d)]
    if cfg.pg_ctl_cmd:
        attempts.append(_createdb_attempt(cfg, target, "postmaster", d))
    reclaimed = reclaim_orphan_dirs(cfg, since)
    # recovery = the normal clone path (DROP IF EXISTS FORCE + CREATE), then prove the clone equals the template
    D.clone(cfg, target)
    try:
        with D.connect(cfg, target) as c:
            got = D.fingerprint(cfg, c)
        with D.connect(cfg, cfg.template) as c:
            want = D.fingerprint(cfg, c)
    finally:
        D.drop(cfg, target)
    with D.connect(cfg, "postgres") as c:
        orphans_left = [r[0] for r in c.execute(ORPHAN_DIRS_SQL).fetchall()]
    same = got["schema_sha"] == want["schema_sha"] and got["data_sha"] == want["data_sha"]
    notes = [f"{a['kill']} kill: hit mid copy={a['hit_mid_copy']}, db after kill={a['db_after_kill']}, "
             f"orphan base dirs={a['orphan_base_dirs'] or 'none'}" for a in attempts]
    notes += [n for a in attempts for n in a["notes"]]
    notes += [f"reclaimed orphan {r['dir']} ({r['bytes'] / 1024**2:.1f} MB)" for r in reclaimed]
    return {"phase_at_crash": "CREATE DATABASE ... TEMPLATE (FILE_COPY)", "orphan_backend": None, "invalid_after_crash": [],
            "attempts": attempts, "notes": notes,
            "recovery": {"converged": same and not orphans_left, "clone_equals_template": same, "reclaimed": reclaimed,
                         "orphan_base_dirs": orphans_left,
                         "note": None if same and not orphans_left else f"clone==template {same}, orphan dirs {orphans_left}"}}


def crash_run(cfg: D.Config, alembic_dir: Path, mode: str, d: Path, want_version: str | None) -> dict[str, Any]:
    if mode not in CRASH_MODES:
        raise ValueError(f"unknown crash mode {mode!r}; pick from {CRASH_MODES}")
    d.mkdir(parents=True, exist_ok=True)
    if mode == "createdb":
        return {"mode": mode, **_createdb(cfg, d)}
    db = f"{cfg.prefix}_crash_{mode.replace('-', '_')}"
    D.clone(cfg, db)
    try:
        if mode == "postmaster":
            res = _postmaster(cfg, alembic_dir, db, d)
        else:
            res = _client(cfg, alembic_dir, db, d, "1s" if mode == "client-check" else None)
        res["naive_retry"] = naive_retry(cfg, alembic_dir, db, d) if res["invalid_after_crash"] else None
        return {"mode": mode, "db": db, **res, "recovery": recover(cfg, alembic_dir, db, d, want_version)}
    finally:
        D.drop(cfg, db)
