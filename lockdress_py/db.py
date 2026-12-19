"""Postgres plumbing shared by every phase: config, connections, fast clones with a disk guard, catalog probes."""
from __future__ import annotations

import ctypes
import os
import signal
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import psycopg
from psycopg import sql

from . import guard
from .paths import safe_ident  # noqa: F401 - re-exported for callers
PG_ENV = Path(os.environ.get("LOCKDRESS_PG_ENV", str(Path.home() / ".config" / "lockdress" / "pg.env")))


class NoPassword(RuntimeError):
    """The rehearsal cluster must use password (scram) auth: no silent reliance on trust."""


def pg_password() -> str:
    """PGPASSWORD from the environment, else from the local env file (KEY=VALUE, never printed). It is also put in
    os.environ so child processes (alembic, pgbench, psql) authenticate the same way."""
    pw = os.environ.get("PGPASSWORD")
    if not pw and PG_ENV.is_file():
        for line in PG_ENV.read_text().splitlines():
            k, _, v = line.partition("=")
            if k.strip() == "PGPASSWORD" and v.strip():
                pw = v.strip().strip('"')
    if not pw:
        raise NoPassword(f"no Postgres password: set PGPASSWORD or write PGPASSWORD=... to {PG_ENV}")
    os.environ["PGPASSWORD"] = pw
    return pw

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = {"100k": ("lockdress_tpl_100k", 100_000), "1m": ("lockdress_tpl_1m", 1_000_000)}
MAX_ROWS = 1_000_000  # disk safety: never seed more than 1M rows

INVALID_SQL = """
SELECT i.indexrelid::regclass::text FROM pg_index i
JOIN pg_class c ON c.oid = i.indexrelid JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE NOT i.indisvalid AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg_toast%'
ORDER BY 1
"""

SCHEMA_LINES_SQL = """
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
)
SELECT line FROM cols UNION ALL SELECT * FROM idx UNION ALL SELECT * FROM cons ORDER BY 1
"""

ORPHAN_CIC_SQL = """
SELECT pid, state, coalesce(wait_event_type, '-') || ':' || coalesce(wait_event, '-')
FROM pg_stat_activity
WHERE datname = current_database() AND pid <> pg_backend_pid()
  AND query ~* 'CREATE\\s+(UNIQUE\\s+)?INDEX\\s+CONCURRENTLY'
"""


def _default_cmd(local: str, fallback: list[str]) -> list[str]:
    p = ROOT / local
    return [str(p)] if p.exists() else fallback


@dataclass
class Config:
    host: str = os.environ.get("PGHOST", "127.0.0.1")
    port: int = int(os.environ.get("PGPORT", "55432"))
    user: str = os.environ.get("PGUSER", "postgres")
    template: str = "lockdress_tpl_100k"
    schemas: list[str] = field(default_factory=lambda: ["public"])
    prefix: str = "ld"
    alembic_cmd: list[str] = field(default_factory=lambda: _default_cmd(".venv/bin/alembic", ["alembic"]))
    pgbench_cmd: list[str] = field(default_factory=lambda: _default_cmd("scripts/pg.sh", ["pgbench"])
                                   + (["pgbench"] if (ROOT / "scripts/pg.sh").exists() else []))
    psql_cmd: list[str] = field(default_factory=lambda: _default_cmd("scripts/pg.sh", ["psql"])
                                + (["psql"] if (ROOT / "scripts/pg.sh").exists() else []))
    pg_ctl_cmd: list[str] | None = None
    disk_path: str = str(ROOT)
    min_free: int = guard.MIN_FREE_BYTES

    def conninfo(self, db: str, app: str = "lockdress") -> str:
        return psycopg.conninfo.make_conninfo(host=self.host, port=self.port, user=self.user, password=pg_password(),
                                              dbname=safe_ident(db), application_name=app, options="-c jit=off")

    def url(self, db: str, app: str = "lockdress-migration") -> str:
        from urllib.parse import quote
        return (f"postgresql+psycopg://{quote(self.user, safe='')}:{quote(pg_password(), safe='')}"
                f"@{self.host}:{self.port}/{safe_ident(db)}?application_name={quote(app, safe='')}")


def connect(cfg: Config, db: str, app: str = "lockdress") -> psycopg.Connection:
    return psycopg.connect(cfg.conninfo(db, app), autocommit=True)


def set_pdeathsig() -> None:  # pragma: no cover - runs in the child between fork and exec
    """Child dies with SIGKILL when its parent dies: a kill -9 of the orchestrator leaves no orphan processes."""
    try:
        ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG
    except OSError:
        pass


def popen(cmd: list[str], log: Path | None = None, env: dict[str, str] | None = None, cwd: Path | None = None,
          new_session: bool = False) -> subprocess.Popen:
    out = open(log, "w") if log else subprocess.DEVNULL  # noqa: SIM115 - handed to the child, closed below
    try:
        return subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT, env=env, cwd=cwd,
                                preexec_fn=set_pdeathsig, start_new_session=new_session)
    finally:
        if log:
            out.close()


# ---------- clones ----------

def list_clones(cfg: Config) -> list[str]:
    with connect(cfg, "postgres") as c:
        rows = c.execute("SELECT datname FROM pg_database WHERE NOT datistemplate").fetchall()
    return sorted(r[0] for r in rows if guard.is_clone(r[0]))


DROP_ATTEMPTS = 6
RETRY_PAUSE_S = 0.75
TERMINATE_SQL = ("SELECT pg_terminate_backend(pid, %s) FROM pg_stat_activity "
                 "WHERE datname = %s AND pid <> pg_backend_pid()")
TERMINATE_WAIT_MS = 3000


def _retry_in_use(what: Callable[[], None], attempts: int, pause: float, sleep: Callable[[float], None]) -> int:
    """Run `what`, retrying only on ObjectInUse (a session still attached). Returns the attempt that succeeded."""
    for i in range(1, attempts + 1):
        try:
            what()
            return i
        except psycopg.errors.ObjectInUse:
            if i == attempts:
                raise
            sleep(pause)
    raise ValueError("attempts must be >= 1")


def _terminate(c: psycopg.Connection, db: str) -> None:
    """Terminate every other session on `db` and wait (up to 3 s each) until it is really gone."""
    c.execute(TERMINATE_SQL, (TERMINATE_WAIT_MS, db))


def drop_on(c: psycopg.Connection, db: str, attempts: int = DROP_ATTEMPTS, pause: float = RETRY_PAUSE_S,
            sleep: Callable[[float], None] = time.sleep) -> int:
    """Race-free drop: refuse new connections, terminate the existing ones, then DROP ... WITH (FORCE). A traffic
    backend that takes longer than FORCE's own 5 s grace to exit raises ObjectInUse: retried a few times."""
    ident = sql.Identifier(db)

    def once() -> None:
        try:
            c.execute(sql.SQL("ALTER DATABASE {} WITH ALLOW_CONNECTIONS false").format(ident))
        except psycopg.errors.InvalidCatalogName:
            return  # nothing to drop
        _terminate(c, db)
        c.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(ident))
    return _retry_in_use(once, attempts, pause, sleep)


def drop(cfg: Config, db: str) -> None:
    with connect(cfg, "postgres") as c:
        drop_on(c, db)


def drop_all_clones(cfg: Config) -> list[str]:
    gone = list_clones(cfg)
    for db in gone:
        drop(cfg, db)
    return gone


def disk_check(cfg: Config) -> int:
    return guard.check(cfg.disk_path, cfg.min_free, on_low=lambda: drop_all_clones(cfg))


def clone(cfg: Config, db: str, template: str | None = None) -> None:
    """Fresh clone of the template. FILE_COPY: no WAL for the copy (disk), one checkpoint instead."""
    if not guard.is_clone(db):
        raise ValueError(f"refusing to (re)create {db!r}: clone names must start with {guard.CLONE_PREFIXES}")
    disk_check(cfg)
    with connect(cfg, "postgres") as c:
        drop_on(c, db)
        create_clone_on(c, db, template or cfg.template)


def create_clone_on(c: psycopg.Connection, db: str, template: str, attempts: int = DROP_ATTEMPTS,
                    pause: float = RETRY_PAUSE_S, sleep: Callable[[float], None] = time.sleep) -> int:
    """CREATE DATABASE ... TEMPLATE fails with ObjectInUse while anything is connected to the template:
    terminate those sessions and retry."""
    stmt = sql.SQL("CREATE DATABASE {} TEMPLATE {} STRATEGY = FILE_COPY").format(sql.Identifier(db), sql.Identifier(template))

    def once() -> None:
        _terminate(c, template)
        c.execute(stmt)
    return _retry_in_use(once, attempts, pause, sleep)


def seed_template(cfg: Config, scale: str, force: bool = False) -> dict[str, Any]:
    name, rows = TEMPLATES[scale]
    if rows > MAX_ROWS:  # pragma: no cover - guarded by the table above
        raise ValueError("refusing to seed more than 1M rows")
    with connect(cfg, "postgres") as c:
        exists = c.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone()
        if exists and not force:
            return {"template": name, "rows": rows, "created": False}
        disk_check(cfg)
        if exists:
            c.execute(sql.SQL("ALTER DATABASE {} IS_TEMPLATE false").format(sql.Identifier(name)))
            c.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
        c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    t0 = time.monotonic()
    subprocess.run([*cfg.psql_cmd, "-h", cfg.host, "-p", str(cfg.port), "-U", cfg.user, "-d", name, "-qX",
                    "-v", "ON_ERROR_STOP=1", "-v", f"rows={rows}", "-f", str(ROOT / "rehearsal/seed_v2.sql")],
                   check=True, capture_output=True)
    with connect(cfg, "postgres") as c:
        c.execute(sql.SQL("ALTER DATABASE {} IS_TEMPLATE true ALLOW_CONNECTIONS true").format(sql.Identifier(name)))
        size = c.execute("SELECT pg_database_size(%s)", (name,)).fetchone()[0]
    return {"template": name, "rows": rows, "created": True, "seconds": round(time.monotonic() - t0, 1), "bytes": size}


# ---------- probes ----------

def invalid_indexes(conn: psycopg.Connection) -> list[str]:
    return [r[0] for r in conn.execute(INVALID_SQL).fetchall()]


def alembic_version(conn: psycopg.Connection) -> str | None:
    if conn.execute("SELECT to_regclass('alembic_version')").fetchone()[0] is None:
        return None
    return conn.execute("SELECT string_agg(version_num, ',' ORDER BY version_num) FROM alembic_version").fetchone()[0]


def schema_lines(cfg: Config, conn: psycopg.Connection) -> list[str]:
    return [r[0] for r in conn.execute(SCHEMA_LINES_SQL, {"schemas": cfg.schemas}).fetchall()]


def user_tables(cfg: Config, conn: psycopg.Connection) -> list[str]:
    rows = conn.execute("""SELECT format('%%I.%%I', n.nspname, c.relname) FROM pg_class c
                           JOIN pg_namespace n ON n.oid = c.relnamespace
                           WHERE c.relkind IN ('r','p') AND n.nspname = ANY(%(s)s) AND c.relname <> 'alembic_version'
                           ORDER BY 1""", {"s": cfg.schemas}).fetchall()
    return [r[0] for r in rows]


def data_checksums(cfg: Config, conn: psycopg.Connection) -> dict[str, str | None]:
    out = {}
    for t in user_tables(cfg, conn):
        q = sql.SQL("SELECT md5(string_agg(x::text, E'\\n' ORDER BY x::text)) FROM {} x").format(sql.SQL(t))
        out[t] = conn.execute(q).fetchone()[0]
    return out


def fingerprint(cfg: Config, conn: psycopg.Connection, with_data: bool = True) -> dict[str, Any]:
    import hashlib
    lines = schema_lines(cfg, conn)
    fp: dict[str, Any] = {"schema_sha": hashlib.sha256("\n".join(lines).encode()).hexdigest(), "schema_lines": len(lines),
                          "alembic_version": alembic_version(conn)}
    if with_data:
        sums = data_checksums(cfg, conn)
        fp["data"] = sums
        fp["data_sha"] = hashlib.sha256("\n".join(f"{k}={v}" for k, v in sorted(sums.items())).encode()).hexdigest()
    return fp


def relfilenodes(cfg: Config, conn: psycopg.Connection) -> dict[str, int]:
    rows = conn.execute("""SELECT format('%%I.%%I', n.nspname, c.relname), pg_relation_filenode(c.oid) FROM pg_class c
                           JOIN pg_namespace n ON n.oid = c.relnamespace
                           WHERE c.relkind IN ('r','p') AND n.nspname = ANY(%(s)s)""", {"s": cfg.schemas}).fetchall()
    return {k: v for k, v in rows}


def rewritten_tables(before: dict[str, int], after: dict[str, int]) -> list[str]:
    """Tables whose relfilenode changed: Postgres rewrote them (ACCESS EXCLUSIVE for the whole copy)."""
    return sorted(t for t, node in before.items() if t in after and after[t] != node)


def orphan_cic(conn: psycopg.Connection) -> str | None:
    rows = conn.execute(ORPHAN_CIC_SQL).fetchall()
    return "; ".join(f"pid {p} state={s} wait={w}" for p, s, w in rows) or None


def cic_phase(conn: psycopg.Connection) -> str | None:
    r = conn.execute("SELECT phase FROM pg_stat_progress_create_index WHERE datname = current_database() LIMIT 1").fetchone()
    return r[0] if r else None


def wait_for(fn: Callable[[], Any], timeout: float, step: float = 0.05) -> Any:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return None
