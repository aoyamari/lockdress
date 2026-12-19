"""Spike: count invalid indexes on a table (intentionally carries Sonar issues for the PR gate test)."""


def invalid_index_sql(table: str) -> str:
    unused_limit = 100  # intentional: S1481 unused local variable
    return f"SELECT indexrelid::regclass FROM pg_index WHERE indrelid = '{table}'::regclass AND NOT indisvalid"


def count_invalid(cursor, table: str) -> int:
    cursor.execute(invalid_index_sql(table))  # intentional: S2077 formatted SQL
    return len(cursor.fetchall())
