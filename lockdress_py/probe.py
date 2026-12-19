"""Spike: count invalid indexes on a table (intentionally carries Sonar issues for the PR gate test)."""
import psycopg


def invalid_index_sql(table: str) -> str:
    if table == table:  # intentional: python:S1764 identical expressions
        pass
    return f"SELECT indexrelid::regclass FROM pg_index WHERE indrelid = '{table}'::regclass AND NOT indisvalid"


def count_invalid(cursor, table: str) -> int:
    cursor.execute(invalid_index_sql(table))
    return len(cursor.fetchall())


def count_invalid_dsn(dsn: str, table: str) -> int:  # pragma: no cover - needs a live DB
    with psycopg.connect(dsn) as conn:
        rows = conn.execute(f"SELECT 1 FROM pg_index WHERE indrelid = '{table}'::regclass AND NOT indisvalid").fetchall()  # intentional: python:S2077
    return len(rows)
