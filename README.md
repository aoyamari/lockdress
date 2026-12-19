# Lockdress

Overnight Postgres migration dress-rehearsal and lock/crash prover. Engine target v1: Alembic (Python).

Status: spike (Night Shift hackathon). See `notes/SPIKE-REPORT.md`.

## Rehearse an Alembic dir

The Alembic `env.py` must read its URL from `LOCKDRESS_DB_URL` (see `rehearsal/migrations/env_common.py`).
Every run works on throwaway clones of a template DB (`CREATE DATABASE … TEMPLATE`), never on the template itself.

```sh
scripts/pg.sh pg_ctl -l pg/server.log -w start          # local PG 16 on 55432
.venv/bin/python -m lockdress_py.cli rehearse rehearsal/migrations/v2_cic \
    --crash client,client-check,postmaster --pg-ctl "scripts/pg.sh pg_ctl"
# -> runs/rehearse/v2_cic/report.{json,md}; exit 1 on FAIL
.venv/bin/python -m lockdress_py.cli preflight --db mydb  # exit 3 while an invalid index exists: do not upgrade/stamp
.venv/bin/python -m lockdress_py.cli lint migrations/versions/*.py
```

Phases: preflight (invalid indexes) → clean run under pgbench load with a 100 ms lock sampler → crash rehearsals
(`client` = kill -9 of the Alembic client, `client-check` = same with `client_connection_check_interval=1s`,
`postmaster` = `pg_ctl stop -m immediate`, only on a scratch server) → recovery (`DROP INDEX CONCURRENTLY` every
invalid index, upgrade twice) → catalog fingerprint compared with the clean run. FAIL when: an invalid index exists
before or after, Alembic fails, more than 500 blocked backend-ms during the migration, recovery does not converge,
or the schema fingerprint drifts.

## Dev

```sh
npm ci && npm run typecheck && mkdir -p coverage && npm test
uv venv .venv && uv pip install --python .venv/bin/python -e . pytest pytest-cov
.venv/bin/python -m pytest --cov --cov-report=xml:coverage/coverage.xml
```

License: MIT.
