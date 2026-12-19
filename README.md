# Lockdress

Overnight Postgres migration dress-rehearsal and lock/crash prover. Engine target v1: Alembic (Python).

Status: spike (Night Shift hackathon). See `notes/SPIKE-REPORT.md`.

## Dev

```sh
npm ci && npm run typecheck && mkdir -p coverage && npm test
uv venv .venv && uv pip install --python .venv/bin/python pytest pytest-cov
.venv/bin/python -m pytest --cov --cov-report=xml:coverage/coverage.xml
```

License: MIT.
